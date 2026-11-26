"""Independent validation and the v0.1 research report (ticket 12).

Validation uses GSE326201 patient-paired pseudobulk DE: the discovery-definition
contrast (tumour epithelium vs the same compartment) and a lineage-matched
contrast (tumour epithelium vs adjacent hepatocytes). Replication,
non-replication and contradictory signals are all written to CSV and reported.
"""
from __future__ import annotations

import logging
import os
from pathlib import Path

import anndata as ad
import pandas as pd
import yaml

from targetops.ranking import rank

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_OUT_DIR = REPO_ROOT / "outputs" / "hcc-discovery-v0.1"
DEFAULT_CONFIG = REPO_ROOT / "configs" / "scrna" / "de.yaml"
DEFAULT_TIERS = REPO_ROOT / "configs" / "targets" / "tiers.yaml"
NON_CLAIMS = (
    "Research and decision support only. No output is a diagnosis, prescription "
    "or treatment selection."
)
logger = logging.getLogger(__name__)


def _sign(value: float) -> int:
    return 1 if value > 0 else -1 if value < 0 else 0


LINEAGE_CELL_TYPE = "lineage_matched"
RESULT_COLUMNS = [
    "gene", "cell_type", "tier", "discovery_log2FC", "discovery_padj",
    "validation_log2FC", "validation_padj", "validation_contrast", "outcome",
    "lineage_log2FC", "lineage_padj", "lineage_outcome", "cohort", "run_id",
]


def _call(disc_lfc: float, hit: pd.Series | None) -> str:
    """replicated / contradictory / non_replicating / not_testable for one test."""
    if hit is None or pd.isna(hit["padj"]):
        return "not_testable"
    ci_ok = float(hit["CI low"]) * float(hit["CI high"]) > 0
    significant = float(hit["padj"]) < 0.05 and ci_ok
    same = _sign(disc_lfc) == _sign(float(hit["log2FC"]))
    if significant:
        return "replicated" if same else "contradictory"
    return "non_replicating"


def validate_targets(
    candidates: pd.DataFrame,
    validation_de: pd.DataFrame,
    cfg: dict,
    run_id: str,
    top_n: int | None = None,
) -> tuple[pd.DataFrame, dict]:
    """Test candidates in the second cohort; never hide contradictory results.

    ``outcome`` uses the discovery-definition contrast for the candidate's compartment
    (validation rows whose ``cell_type`` equals the candidate's). ``lineage_outcome``
    uses the lineage-matched tumour-vs-adjacent-hepatocyte contrast: a candidate that
    is not higher in tumour than in adjacent hepatocytes is a hepatocyte-lineage gene,
    not a tumour-specific one.
    """
    n = int(top_n or cfg.get("validation_top_n", 10))
    top = candidates.sort_values(["tier", "composite_score"], ascending=[True, False]).head(n)
    val = validation_de.copy()
    val["cell_type"] = val["cell_type"].astype(str)
    val["gene"] = val["gene"].astype(str)
    val = val.sort_values("padj", na_position="last").drop_duplicates(
        ["cell_type", "gene"], keep="first"
    )
    lookup = {(r["cell_type"], r["gene"]): r for _, r in val.iterrows()}
    rows: list[dict] = []
    for _, cand in top.iterrows():
        gene, cell_type = str(cand["gene"]), str(cand["cell_type"])
        disc = float(cand["log2FC"])
        hit = lookup.get((cell_type, gene))
        lin = lookup.get((LINEAGE_CELL_TYPE, gene))
        rows.append({
            "gene": gene, "cell_type": cell_type, "tier": cand["tier"],
            "discovery_log2FC": disc, "discovery_padj": cand["padj"],
            "validation_log2FC": None if hit is None else float(hit["log2FC"]),
            "validation_padj": None if hit is None else float(hit["padj"]),
            "validation_contrast": None if hit is None else str(hit.get("contrast", "")),
            "outcome": _call(disc, hit),
            "lineage_log2FC": None if lin is None else float(lin["log2FC"]),
            "lineage_padj": None if lin is None else float(lin["padj"]),
            "lineage_outcome": _call(disc, lin),
            "cohort": "GSE326201", "run_id": run_id,
        })
    results = pd.DataFrame(rows, columns=RESULT_COLUMNS)
    counts = results["outcome"].value_counts().to_dict() if not results.empty else {}
    lineage = results["lineage_outcome"].value_counts().to_dict() if not results.empty else {}
    stats = {
        "tested": len(results),
        "replicated": counts.get("replicated", 0),
        "contradictory": counts.get("contradictory", 0),
        "non_replicating": counts.get("non_replicating", 0),
        "not_testable": counts.get("not_testable", 0),
        "lineage_tumour_up": lineage.get("replicated", 0),
        "lineage_tumour_down": lineage.get("contradictory", 0),
        "lineage_not_significant": lineage.get("non_replicating", 0),
        "lineage_not_testable": lineage.get("not_testable", 0),
    }
    return results, stats


def fill_replicate_in(de: pd.DataFrame, results: pd.DataFrame) -> pd.DataFrame:
    """Mark discovery DE rows replicated in the second cohort (patient-level DE)."""
    out = de.copy()
    # A CSV round-trip turns an all-empty replicate_in column into float NaN.
    out["replicate_in"] = (
        out["replicate_in"].astype(object).where(out["replicate_in"].notna(), "")
        if "replicate_in" in out else ""
    )
    ok = results[results["outcome"] == "replicated"]
    for row in ok.itertuples(index=False):
        mask = (out["gene"].astype(str) == str(row.gene)) & \
               (out["cell_type"].astype(str) == str(row.cell_type))
        out.loc[mask, "replicate_in"] = f"{row.cohort}:{row.cell_type}"
    return out


def apply_validation_to_candidates(
    candidates: pd.DataFrame,
    results: pd.DataFrame,
    cfg: dict,
) -> pd.DataFrame:
    """Write replication into candidates and recompute tiers after validation."""
    out = candidates.copy()
    # A CSV round-trip turns an all-empty replicate_in column into float NaN.
    out["replicate_in"] = (
        out["replicate_in"].astype(object).where(out["replicate_in"].notna(), "")
        if "replicate_in" in out else ""
    )
    out["lineage_specific"] = None
    lineage_map = {"replicated": True, "non_replicating": False, "contradictory": False}
    for row in results.itertuples(index=False):
        mask = (out["gene"].astype(str) == str(row.gene)) & \
               (out["cell_type"].astype(str) == str(row.cell_type))
        if row.outcome == "replicated":
            out.loc[mask, "replicate_in"] = f"{row.cohort}:{row.cell_type}"
        lineage = lineage_map.get(str(getattr(row, "lineage_outcome", "")))
        if lineage is not None:
            out.loc[mask, "lineage_specific"] = lineage
    out["tier"] = out.apply(lambda r: rank._tier(r, cfg.get("tiers", {})), axis=1)
    out["composite_score"] = out.apply(
        lambda r: rank._composite(r, cfg.get("weights", {})), axis=1
    )
    return out.sort_values(["tier", "composite_score"], ascending=[True, False]).reset_index(
        drop=True
    )[rank.OUTPUT_COLUMNS]


def _read(path: Path, default: object) -> object:
    if not path.exists():
        return default
    try:
        if path.suffix == ".csv":
            return pd.read_csv(path)
        if path.suffix == ".json":
            return yaml.safe_load(path.read_text("utf-8"))
        if path.suffix == ".parquet":
            return pd.read_parquet(path)
    except Exception as exc:  # noqa: BLE001 - report must survive a missing/corrupt artifact
        logger.warning("could not read %s for report: %s", path, exc)
    return default


def _fmt(value: object, digits: int = 3) -> str:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return "unknown"
    if isinstance(value, float):
        return f"{value:.{digits}g}"
    return str(value)


def _mlflow_scvi_metrics(tracking_uri: str = "./mlruns") -> dict:
    """Recover the integration run from MLflow when the manifest is incomplete."""
    os.environ.setdefault("MLFLOW_ALLOW_FILE_STORE", "true")
    os.environ.setdefault("MLFLOW_DISABLE_AGENT_HINT", "1")
    try:
        import mlflow

        mlflow.set_tracking_uri(tracking_uri)
        client = mlflow.MlflowClient()
        for exp in client.search_experiments():
            for run in client.search_runs([exp.experiment_id], max_results=50):
                name = str(run.data.tags.get("mlflow.runName", "")).lower()
                if "scvi" in name:
                    return {"run_id": run.info.run_id, "metrics": dict(run.data.metrics)}
    except Exception as exc:  # noqa: BLE001 - report must survive unavailable tracking store
        logger.warning("MLflow integration metrics unavailable: %s", exc)
    return {}


def write_research_report(
    output_dir: Path | str = DEFAULT_OUT_DIR,
    cfg: dict | None = None,
    tiers_cfg: dict | None = None,
) -> Path:
    """Generate research_report.md from outputs only; no hand-typed numbers."""
    out_dir = Path(output_dir)
    tiers_cfg = tiers_cfg or rank.load_tier_config()
    cfg = cfg or yaml.safe_load(DEFAULT_CONFIG.read_text("utf-8"))
    de = _read(out_dir / "differential_expression.csv", pd.DataFrame())
    pw = _read(out_dir / "pathway_activity.csv", pd.DataFrame())
    cand = _read(out_dir / "target_candidates.csv", pd.DataFrame())
    val = _read(out_dir / "validation" / "validation_results.csv", pd.DataFrame())
    skipped = _read(out_dir / "de_skipped.csv", pd.DataFrame())
    cohort = _read(out_dir / "cohort_manifest.csv", pd.DataFrame())
    qc_patient = _read(out_dir / "qc_patient_summary.csv", pd.DataFrame())
    qc_sample = _read(out_dir / "qc_sample_summary.csv", pd.DataFrame())
    annotations = _read(out_dir / "cell_annotations.parquet", pd.DataFrame())
    runs = _read(out_dir / "run_manifest.json", {}) or {}
    graph = _read(out_dir / "evidence_graph.json", {}) or {}

    lines: list[str] = [
        "# HCC Single-Cell Discovery v0.1 — research report",
        "",
        "Generated by `hepato report build` from `outputs/hcc-discovery-v0.1/`.",
        "",
        NON_CLAIMS,
        "HepatoOmics has not achieved superiority over any tool; no claim of "
        "diagnosis, prescribing or treatment selection is made.",
        "",
        "## Atlas summary and QC",
        "",
    ]
    if isinstance(cohort, pd.DataFrame) and not cohort.empty:
        lines.append(
            f"- Cohort manifest: {len(cohort)} samples, "
            f"{cohort['patient_id'].nunique()} patients "
            f"({cohort['diagnosis'].value_counts().to_dict()})."
        )
    else:
        lines.append("- Cohort manifest: not available in this batch.")
    if isinstance(qc_sample, pd.DataFrame) and not qc_sample.empty:
        passed_col = "n_pass" if "n_pass" in qc_sample else (
            "qc_pass" if "qc_pass" in qc_sample else None
        )
        n_pass = int(qc_sample[passed_col].sum()) if passed_col else None
        lines.append(
            f"- QC sample summary: {len(qc_sample)} samples"
            + (f", {n_pass} cells passed QC" if n_pass is not None else "")
            + "."
        )
    if isinstance(qc_patient, pd.DataFrame) and not qc_patient.empty:
        lines.append(f"- QC patient summary: {qc_patient['patient_id'].nunique()} patients.")
    atlas = out_dir / "annotated_atlas.h5ad"
    if atlas.exists():
        a = ad.read_h5ad(atlas, backed="r")
        lines.append(f"- Annotated atlas: {a.n_obs} cells x {a.n_vars} genes (backed read).")
        if hasattr(a, "file") and a.file is not None:
            a.file.close()
    else:
        lines.append("- Annotated atlas: not available in this batch.")
    lines.extend([
        "",
        "## Integration metrics",
        "",
    ])
    scvi = (runs.get("06 scVI integration") or {}) if isinstance(runs, dict) else {}
    if not scvi:
        scvi = _mlflow_scvi_metrics(cfg.get("mlflow", {}).get("tracking_uri", "./mlruns"))
    metrics = scvi.get("metrics", {}) or {}
    if metrics:
        lines.extend(f"- `{k}` = {_fmt(v)}" for k, v in metrics.items())
        lines.append(f"- MLflow run id: `{scvi.get('run_id', 'unknown')}`.")
    else:
        lines.append("- No scVI MLflow run recorded in `run_manifest.json`; metrics unavailable.")
    lines.extend(["", "## Differential expression", ""])
    if isinstance(de, pd.DataFrame) and not de.empty:
        summary = de.groupby("contrast", observed=True).agg(
            genes=("gene", "nunique"), patients=("n_patients", "max")
        )
        for contrast, row in summary.iterrows():
            lines.append(
                f"- `{contrast}`: {int(row.genes)} tested genes, "
                f"{int(row.patients)} paired patients; "
                f"{(de[(de.contrast == contrast)]['padj'] < 0.05).sum()} at FDR < 0.05."
            )
        lines.append(f"- Designs: {sorted(de['design'].unique().tolist())}.")
        if "replicate_in" in de:
            lines.append(
                f"- Rows marked replicated in a second cohort: "
                f"{int((de['replicate_in'].astype(str).str.len() > 0).sum())}."
            )
    else:
        lines.append("- DE output unavailable.")
    if isinstance(skipped, pd.DataFrame) and not skipped.empty:
        lines.extend(
            f"- Skipped contrast `{r.contrast}` ({r.cell_type}): {r.reason}"
            for r in skipped.itertuples(index=False)
        )
    lines.extend(["", "## Pathways and TF activity", ""])
    if isinstance(pw, pd.DataFrame) and not pw.empty:
        summary = pw.groupby(["source_type"], observed=True).agg(
            sources=("source", "nunique"), rows=("source", "size")
        )
        for source_type, row in summary.iterrows():
            lines.append(
                f"- `{source_type}`: {int(row.sources)} sources, {int(row.rows)} rows; "
                "resources "
                f"{sorted(pw[pw.source_type == source_type]['resource_version'].unique())}."
            )
    else:
        lines.append("- Pathway output unavailable.")
    lines.extend(["", "## Target candidates", ""])
    if isinstance(cand, pd.DataFrame) and not cand.empty:
        counts = cand["tier"].value_counts().to_dict()
        lines.append("- Tier counts: " + ", ".join(f"{k}={v}" for k, v in
                                                    sorted(counts.items())) + ".")
        lines.append("- Top 10 candidates by tier then composite score (real run only):")
        lines.append("")
        lines.append("| Gene | Cell type | Tier | Score | Specificity | Consistency | "
                     "Lineage-specific | Normal-tissue safety |")
        lines.append("|---|---|---|---:|---:|---:|---|---|")
        for _, row in cand.head(10).iterrows():
            lines.append(
                f"| {row['gene']} | {row['cell_type']} | {row['tier']} | "
                f"{_fmt(row['composite_score'])} | "
                f"{_fmt(row['malignant_specificity_log2'])} | "
                f"{_fmt(row['patient_consistency'])} | "
                f"{_fmt(row.get('lineage_specific'))} | "
                f"{_fmt(row.get('normal_tissue_safety'))} |"
            )
        lines.append("")
        lines.append(
            f"- Evidence graph: {graph.get('node_count', 'unknown')} nodes, "
            f"{graph.get('edge_count', 'unknown')} typed edges with provenance."
        )
    else:
        lines.append("- Candidate output unavailable.")
    lines.extend(["", "## Independent validation (GSE326201)", ""])
    if isinstance(val, pd.DataFrame) and not val.empty:
        counts = val["outcome"].value_counts().to_dict()
        lines.append(
            "- Outcomes: " + ", ".join(f"{k}={v}" for k, v in sorted(counts.items())) + "."
        )
        lines.append("")
        if "lineage_outcome" in val:
            lin = val["lineage_outcome"].value_counts().to_dict()
            lines.append(
                "- Lineage-matched check (tumour epithelium vs adjacent hepatocytes, same "
                "patients): " + ", ".join(f"{k}={v}" for k, v in sorted(lin.items())) + ". "
                "`replicated` here means higher in tumour than in normal hepatocytes; "
                "`non_replicating`/`contradictory` mark hepatocyte-lineage genes, which are "
                "not tumour-specific even when they separate malignant cells from immune "
                "or stromal cells."
            )
        lines.append("")
        lines.append(
            "| Gene | Compartment | Tier | Discovery log2FC | Validation log2FC | Outcome | "
            "Lineage log2FC | Lineage outcome |"
        )
        lines.append("|---|---|---|---:|---:|---|---:|---|")
        for _, row in val.iterrows():
            lines.append(
                f"| {row['gene']} | {row['cell_type']} | {row['tier']} | "
                f"{_fmt(row['discovery_log2FC'])} | {_fmt(row['validation_log2FC'])} | "
                f"{row['outcome']} | {_fmt(row.get('lineage_log2FC'))} | "
                f"{row.get('lineage_outcome', 'unknown')} |"
            )
        lines.append("")
        if counts.get("replicated", 0) == 0:
            lines.append("- Replication pending: no tested candidate met the significance and "
                         "direction criteria in GSE326201.")
    else:
        lines.append("- Validation results unavailable; replication pending.")
    cnv_line = "- CNV-backed malignant calls: metrics unavailable."
    if isinstance(annotations, pd.DataFrame) and {"Type", "cell_type"} <= set(annotations):
        study = annotations["Type"].astype(str).eq("Malignant cells")
        # Final label used downstream: epithelial marker label AND CNV-malignant.
        called = annotations["cell_type"].astype(str).eq("malignant")
        tp = int((study & called).sum())
        if int(called.sum()) and int(study.sum()):
            cnv_line = (
                f"- CNV-backed malignant calls: precision {tp / int(called.sum()):.1%} "
                f"({tp}/{int(called.sum())}), recall {tp / int(study.sum()):.1%} "
                f"({tp}/{int(study.sum())}) against study labels "
                "(computed from `cell_annotations.parquet`)."
            )
    lines.extend([
        "",
        "## Limitations",
        "",
        "- GSE151530 is tumour-only. Discovery contrast is malignant vs non-malignant "
        "compartments within the same patient, not tumour vs adjacent. Such contrasts "
        "rank hepatocyte-lineage genes (e.g. secreted plasma proteins) highly; the "
        "lineage-matched validation contrast and the HPA normal-liver flag exist to "
        "expose them, and they must not be read as tumour-specific targets.",
        "- Validation epithelium = CNV-malignant plus hepatocyte-like cells from tumour "
        "samples, because few GSE326201 cells pass the conservative CNV threshold; the "
        "validation cohort was capped at 30,000 cells before QC.",
        "- Normal-tissue safety is a coarse HPA RNA tissue-specificity class: `low` when "
        "enriched in normal liver or broadly expressed, `medium` when enriched elsewhere, "
        "`high` only when not detected in normal tissues. HPA lists only the most "
        "enriched tissues, so liver expression can be missed (e.g. TTR is listed as "
        "choroid-plexus enriched); the lineage-matched contrast is the stronger check.",
        cnv_line,
        "- `hepatocyte` is marker-based, CNV-negative and contaminated by ambient RNA; "
        "it and `unknown` are excluded from all contrasts.",
        "- Missing evidence dimensions are unknown, never zero. LIANA+ is optional and "
        "absent here.",
        "- GSE326201 (10 patients) is replication, not definitive clinical validation.",
        "- Batch-mixing metrics from scVI are NaN with one integrated cohort.",
        "",
        "## Reproduction",
        "",
        "```bash",
        "uv sync",
        "uv run ruff check .",
        "uv run pytest -q",
        "uv run hepato pipeline run --config "
        f"{cfg.get('pipeline_config', 'configs/scrna/pipeline.yaml')}",
        "```",
        "",
        "Each step runs in a separate process. Frozen manifests and checksums are in "
        "`datasets/manifests/`; configs are versioned under `configs/`. External resources "
        "are cached in `data/resources/` (gitignored) with retrieval dates recorded in "
        "the outputs. Run ids are in `outputs/hcc-discovery-v0.1/run_manifest.json`.",
        "",
        NON_CLAIMS,
        "",
    ])
    out = out_dir / Path(tiers_cfg.get("report_output", "research_report.md")).name
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines), encoding="utf-8")
    return out
