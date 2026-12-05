"""P4 job handlers (addendum §1.3, §8.5).

A handler delegates to an existing ``omicsops``/``targetops`` callable **only**
where a clean ``callable(job_context)`` entry point exists. Two stages have one
and are wired to mirror their ``hepato`` CLI commands over on-disk artifacts:

- ``p4.rank.run``     -> ``rank_run`` (ticket 11): load tier config, read the DE
  csv / pseudobulk parquet / pathway csv / cohort manifest, ``load_networks`` +
  ``rank_candidates``, ``write_candidates``.
- ``p4.validate.run`` -> ``validate_run`` (ticket 12): ``validate_targets`` over
  the discovery candidates + validation DE, then write the validation results,
  the re-tiered candidates and the discovery ``replicate_in`` column.

Input paths come from job ``params`` (``config``/``de``/``pb``/``pw``/``cohort``
for rank; ``config``/``tiers_config``/``candidates``/``validation_de``/
``discovery_de`` for validate), defaulting to the same ``rk.DEFAULT_*`` paths the
CLI uses. A missing input artifact fails the job with structured code
``missing_input_artifact`` (it never "succeeds" ranking nothing). Network /
external-evidence behaviour is exactly the CLI's — ``rank_candidates`` is called
with ``networks`` only (no ``external``), so Open Targets / HPA / PubMed are
reached only as the CLI reaches them, and disabled cleanly by config.

The remaining P4 stages (cohort build, QC, scVI, annotation, pseudobulk, DE,
pathways) are driven by the Typer CLI over ``.h5ad``/parquet/csv intermediates and
take DataFrames, not a job context — there is no clean in-process callable, so
they raise a structured ``engine_not_available`` error rather than fabricate a
result.
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path

from apps.api.errors import ApiError
from apps.workers.context import JobContext
from apps.workers.registry import Handler


def _tracking_uri() -> str:
    """MLflow tracking URI from the environment (default ./mlruns, as the CLI)."""
    return os.environ.get("MLFLOW_TRACKING_URI", "./mlruns")


def _fingerprint(paths: list[str]) -> str:
    """sha256 over each input path and its bytes; identifies a resume's inputs."""
    h = hashlib.sha256()
    for p in paths:
        h.update(str(p).encode("utf-8"))
        h.update(Path(p).read_bytes())
    return h.hexdigest()


def _resume_outputs_present(ctx: JobContext, fingerprint: str) -> bool:
    """J6: a resumed run may skip work when the checkpoint matches inputs on disk.

    The checkpoint must record the same input ``fingerprint`` and every recorded
    output must still exist; otherwise the handler recomputes.
    """
    cp = ctx.resume_checkpoint or {}
    if cp.get("input_fingerprint") != fingerprint:
        return False
    recorded = [cp.get(k) for k in ("output", "graph_output", "validation_output",
                                    "candidates_output", "discovery_output")]
    recorded = [r for r in recorded if r]
    if not recorded:
        return False
    return all(Path(r).exists() for r in recorded)


def _engine_not_available(kind: str) -> Handler:
    def _handler(ctx: JobContext) -> None:
        from apps.api.errors import EngineNotAvailable

        ctx.log(f"P4 stage {kind!r} has no clean in-process callable")
        raise EngineNotAvailable(
            f"P4 stage {kind!r} is not available in-process; run it via the hepato CLI",
            details={"kind": kind},
            job_id=ctx.job_id,
        )

    return _handler


def _missing(ctx: JobContext, required: dict[str, str]) -> None:
    """Fail the job (missing_input_artifact) when any required path is absent."""
    missing = [path for path in required.values() if not Path(path).exists()]
    if missing:
        ctx.log(f"missing input artifacts: {missing}")
        raise ApiError(
            "missing input artifacts",
            code="missing_input_artifact",
            details={"missing": missing},
            job_id=ctx.job_id,
        )


def _rank_run(ctx: JobContext) -> None:
    """Real P4 handler: evidence-tiered target ranking (mirrors ``rank_run``)."""
    import pandas as pd
    from targetops.provenance import log_run, new_run_id
    from targetops.ranking import rank as rk

    params = ctx.params
    config = params.get("config") or str(rk.DEFAULT_CONFIG)
    de_path = params.get("de") or str(rk.DEFAULT_DE)
    pb_path = params.get("pb") or str(rk.DEFAULT_PB)
    pw_path = params.get("pw") or str(rk.DEFAULT_PW)
    cohort_path = params.get("cohort") or str(
        rk.REPO_ROOT / "outputs" / "hcc-discovery-v0.1" / "cohort_manifest.csv"
    )
    _missing(ctx, {"de": de_path, "pseudobulk": pb_path, "pathway": pw_path,
                   "cohort": cohort_path})

    fingerprint = _fingerprint([de_path, pb_path, pw_path, cohort_path])
    if _resume_outputs_present(ctx, fingerprint):
        ctx.report_progress(100, "succeeded")
        ctx.log("resume: rank outputs present and inputs unchanged; skipping")
        return

    ctx.report_progress(10, "load_tier_config")
    cfg = rk.load_tier_config(config)

    ctx.report_progress(25, "read_inputs")
    de = pd.read_csv(de_path)
    pb_df = pd.read_parquet(pb_path)
    pw = pd.read_csv(pw_path)
    cohort = pd.read_csv(cohort_path)
    ctx.log(f"loaded de={len(de)} pseudobulk={len(pb_df)} pathway={len(pw)} "
            f"cohort={len(cohort)}")

    ctx.report_progress(40, "load_networks")
    networks = rk.load_networks(cfg)

    ctx.report_progress(55, "rank_candidates")
    run_id = new_run_id()
    cand, graph = rk.rank_candidates(
        de, pb_df, pw, cfg, run_id, networks=networks, cohort=cohort
    )

    ctx.report_progress(80, "write_candidates")
    out, graph_out = rk.write_candidates(cand, graph, cfg)
    tiers = cand["tier"].value_counts().to_dict() if not cand.empty else {}
    mlflow_run_id = log_run(
        "11 target ranking",
        {"config": config},
        {"candidates": len(cand), **{f"tier_{k}": v for k, v in tiers.items()}},
        [out, graph_out],
        tracking_uri=_tracking_uri(),
    )
    ctx.checkpoint({
        "stage": "rank",
        "candidates": len(cand),
        "tier_counts": tiers,
        "output": str(out),
        "graph_output": str(graph_out),
        "input_fingerprint": fingerprint,
        "mlflow_run_id": mlflow_run_id,
    })
    ctx.report_progress(100, "succeeded")
    ctx.log(f"candidates={len(cand)} tiers={tiers} -> {out}")


def _validate_run(ctx: JobContext) -> None:
    """Real P4 handler: independent validation (mirrors ``validate_run``)."""
    import pandas as pd
    from targetops.provenance import log_run, new_run_id
    from targetops.ranking import rank as rk
    from targetops.ranking import validate as va

    params = ctx.params
    out_dir = rk.REPO_ROOT / "outputs" / "hcc-discovery-v0.1"
    tiers_config = params.get("tiers_config") or str(rk.DEFAULT_CONFIG)
    candidates_path = params.get("candidates") or str(rk.DEFAULT_OUT)
    val_de_path = params.get("validation_de") or str(
        out_dir / "validation" / "differential_expression.csv"
    )
    discovery_path = params.get("discovery_de") or str(rk.DEFAULT_DE)
    _missing(ctx, {"candidates": candidates_path, "validation_de": val_de_path,
                   "discovery_de": discovery_path})

    fingerprint = _fingerprint([candidates_path, val_de_path, discovery_path,
                                tiers_config])
    if _resume_outputs_present(ctx, fingerprint):
        ctx.report_progress(100, "succeeded")
        ctx.log("resume: validate outputs present and inputs unchanged; skipping")
        return

    ctx.report_progress(15, "load_tier_config")
    tcfg = rk.load_tier_config(tiers_config)

    ctx.report_progress(30, "read_inputs")
    candidates = pd.read_csv(candidates_path)
    val_de = pd.read_csv(val_de_path)
    discovery = pd.read_csv(discovery_path)

    ctx.report_progress(50, "validate_targets")
    run_id = new_run_id()
    results, stats = va.validate_targets(candidates, val_de, tcfg, run_id)

    ctx.report_progress(75, "write_results")
    val_out = Path(tcfg["validation_output"])
    val_out.parent.mkdir(parents=True, exist_ok=True)
    results.to_csv(val_out, index=False)
    va.apply_validation_to_candidates(candidates, results, tcfg).to_csv(
        candidates_path, index=False
    )
    va.fill_replicate_in(discovery, results).to_csv(discovery_path, index=False)

    mlflow_run_id = log_run(
        "12 independent validation",
        {"cohort": "GSE326201"},
        {f"validation_{k}": v for k, v in stats.items()},
        [val_out],
        tracking_uri=_tracking_uri(),
    )
    ctx.checkpoint({
        "stage": "validate",
        "stats": stats,
        "validation_output": str(val_out),
        "candidates_output": candidates_path,
        "discovery_output": discovery_path,
        "input_fingerprint": fingerprint,
        "mlflow_run_id": mlflow_run_id,
    })
    ctx.report_progress(100, "succeeded")
    ctx.log(f"validation {stats} -> {val_out}")


def p4_handler(kind: str) -> Handler:
    """Return the handler for a P4 stage kind.

    ``p4.rank.run`` and ``p4.validate.run`` have clean callables and are wired for
    real; every other stage is honestly ``engine_not_available``.
    """
    if kind == "p4.rank.run":
        return _rank_run
    if kind == "p4.validate.run":
        return _validate_run
    return _engine_not_available(kind)


def _cohort_audit(ctx: JobContext) -> None:
    """Real P6 handler: cohort availability audit (SPEC §2.1, addendum §1.2).

    Reads the frozen ``cohort_manifest.csv`` named by ``params['manifest']`` and
    runs :func:`riskops.manifest.audit_availability`. The audit counts are
    checkpointed onto the job (never predeclared). A missing manifest fails the
    job with ``missing_input_artifact``.
    """
    from riskops.manifest import audit_availability, load_manifest

    params = ctx.params
    manifest_path = params.get("manifest")
    if not manifest_path:
        raise ApiError(
            "manifest path is required",
            code="missing_input_artifact",
            details={"param": "manifest"},
            job_id=ctx.job_id,
        )
    _missing(ctx, {"manifest": manifest_path})

    ctx.report_progress(25, "load_manifest")
    manifest = load_manifest(manifest_path)

    ctx.report_progress(60, "audit_availability")
    audit = audit_availability(manifest)

    ctx.report_progress(90, "checkpoint")
    ctx.checkpoint({"stage": "audit", "audit": audit.model_dump()})
    ctx.report_progress(100, "succeeded")
    ctx.log(f"cohort audit {audit.summary()}")


def p6_handler(kind: str) -> Handler:
    """Return the handler for a P6 stage kind.

    ``p6.cohort.audit`` has a clean callable (``riskops`` manifest audit) and is
    wired for real; the DL/imaging/training stages remain ``engine_not_available``.
    """
    if kind == "p6.cohort.audit":
        return _cohort_audit
    return _engine_not_available(kind)