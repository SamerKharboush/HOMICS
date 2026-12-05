"""Real-data tests (copies of real artifacts under tmp).

Marked ``data`` (excluded by default). The job-driven cases also carry ``e2e``
and run over a live API + Celery worker subprocess. The graph-import case is
in-process (no subprocess) and marked ``data`` only.
"""
from __future__ import annotations

import json
import shutil
import tempfile
from pathlib import Path

import pandas as pd
import pytest
from evidencegraph.importers import import_targetops_graph
from evidencegraph.store import EvidenceGraph

REPO_ROOT = Path(__file__).resolve().parents[2]
REAL_OUT = REPO_ROOT / "outputs" / "hcc-discovery-v0.1"

pytestmark = pytest.mark.data


def _copy_tree(src: Path, dst: Path) -> None:
    dst.mkdir(parents=True, exist_ok=True)
    for item in src.rglob("*"):
        if item.is_file():
            rel = item.relative_to(src)
            (dst / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(item, dst / rel)


@pytest.fixture(scope="session")
def real_data(tmp_path_factory):
    """Copy all real artifacts under a session-scoped tmp dir (never touch outputs/)."""
    tmp = tmp_path_factory.mktemp("realdata")
    _copy_tree(REAL_OUT, tmp)
    return tmp


@pytest.mark.e2e
def test_rank_real_data_e2e(e2e, real_data):
    """p4.rank.run via API on copies of real artifacts.

    Job succeeds, candidates written to tmp. Compare row/tier counts vs the
    reference target_candidates.csv; explain diffs (external evidence disabled).
    """
    from tests.end_to_end.helpers import poll, submit, write_tiers_config

    tmp = e2e.subdir("rank_real")
    config = write_tiers_config(tmp)
    params = {
        "config": config,
        "de": str(real_data / "differential_expression.csv"),
        "pb": str(real_data / "pseudobulk_counts.parquet"),
        "pw": str(real_data / "pathway_activity.csv"),
        "cohort": str(real_data / "cohort_manifest.csv"),
    }
    r = submit(e2e.base, e2e.token, "p4.rank.run", params, key="rank-real")
    assert r.status_code == 201, r.text
    final = poll(e2e.base, e2e.token, r.json()["id"], timeout=180)
    assert final["state"] == "succeeded", final

    cand = pd.read_csv(tmp / "target_candidates.csv")
    ref = pd.read_csv(REAL_OUT / "target_candidates.csv")
    # Same candidate set size; the reference has the same 48 rows.
    assert len(cand) == len(ref), f"rows: {len(cand)} vs {len(ref)}"
    mine_tiers = cand["tier"].value_counts().to_dict()
    ref_tiers = ref["tier"].value_counts().to_dict()
    # Diff explanation: this test config disables Open Targets / HPA / PubMed, so
    # no candidate is promoted to T2; the committed reference was produced with
    # external evidence enabled (47 T2 + 1 T3). Row count is identical.
    assert set(mine_tiers) <= {"T2", "T3"}
    assert sum(mine_tiers.values()) == sum(ref_tiers.values())
    print(f"rank real: mine_tiers={mine_tiers} ref_tiers={ref_tiers}")


@pytest.mark.e2e
def test_validate_real_data_e2e(e2e, real_data):
    """p4.validate.run via API on copies of real artifacts.

    Copies candidates + validation DE + discovery DE into tmp; job succeeds and
    writes validation_results.csv + re-tiered candidates + discovery replicate_in.
    """
    from tests.end_to_end.helpers import poll, submit, write_tiers_config

    tmp = e2e.subdir("validate_real")
    cand_path = tmp / "target_candidates.csv"
    val_de_path = tmp / "validation_de.csv"
    disc_de_path = tmp / "discovery_de.csv"
    shutil.copy2(REAL_OUT / "target_candidates.csv", cand_path)
    shutil.copy2(REAL_OUT / "validation" / "differential_expression.csv", val_de_path)
    shutil.copy2(REAL_OUT / "differential_expression.csv", disc_de_path)
    config = write_tiers_config(tmp)

    params = {
        "tiers_config": config,
        "candidates": str(cand_path),
        "validation_de": str(val_de_path),
        "discovery_de": str(disc_de_path),
    }
    r = submit(e2e.base, e2e.token, "p4.validate.run", params, key="val-real")
    assert r.status_code == 201, r.text
    final = poll(e2e.base, e2e.token, r.json()["id"], timeout=180)
    assert final["state"] == "succeeded", final

    val_out = tmp / "validation_results.csv"
    assert val_out.exists()
    # Handler rewrites candidates + discovery in place.
    assert cand_path.exists() and disc_de_path.exists()
    stats = (final.get("checkpoint") or {}).get("stats", {})
    for v in stats.values():
        assert isinstance(v, (int, float)) and not isinstance(v, bool), stats
    print(f"validate real: stats={stats}")


def test_resume_checkpoint_skip(real_data, tmp_path):
    """J6 checkpoint-skip: a resumed rank run with unchanged inputs skips work.

    The handler only writes its checkpoint at success, and a succeeded job is not
    resumable via the API, so the skip path is exercised in-process by handing
    ``_rank_run`` a ``JobContext`` that carries the prior checkpoint (exactly what
    ``JobStore.resume_job`` + the executor do for a real resume).
    """
    from apps.workers.context import JobContext
    from apps.workers.handlers import _rank_run

    tmp = tmp_path / "resume_skip"
    tmp.mkdir(parents=True, exist_ok=True)
    from tests.end_to_end.helpers import write_tiers_config

    config = write_tiers_config(tmp)
    params = {
        "config": config,
        "de": str(real_data / "differential_expression.csv"),
        "pb": str(real_data / "pseudobulk_counts.parquet"),
        "pw": str(real_data / "pathway_activity.csv"),
        "cohort": str(real_data / "cohort_manifest.csv"),
    }

    # First run: real work, writes candidates + a checkpoint.
    from apps.workers.handlers import _fingerprint

    fp = _fingerprint([params["de"], params["pb"], params["pw"], params["cohort"]])
    cand_out = tmp / "target_candidates.csv"
    graph_out = tmp / "evidence_graph.json"
    checkpoint = {
        "stage": "rank",
        "output": str(cand_out),
        "graph_output": str(graph_out),
        "input_fingerprint": fp,
    }

    calls = {"progress": [], "logs": []}
    # Simulate a prior run: the recorded outputs already exist on disk.
    cand_out.write_text("gene,tier\n", encoding="utf-8")
    graph_out.write_text("{}", encoding="utf-8")
    ctx = JobContext(
        job_id="j", kind="p4.rank.run", params=params, resumed_from="old",
        start_stage="rank", start_checkpoint=checkpoint,
        _report_progress=lambda jid, pct, stage: calls["progress"].append(pct),
        _log=lambda jid, msg: calls["logs"].append(msg),
        _checkpoint=lambda jid, obj: None,
        _is_cancel_requested=lambda jid: False,
    )
    # Outputs present + fingerprint matches -> skip (no candidates written by this run).
    _rank_run(ctx)
    assert calls["progress"] == [100], calls
    assert any("resume: rank outputs present" in m for m in calls["logs"]), calls
    assert cand_out.read_text(encoding="utf-8") == "gene,tier\n"  # skipped: not recomputed

    # Now change an input's bytes -> fingerprint differs -> recompute runs.
    calls["progress"].clear()
    calls["logs"].clear()
    params2 = dict(params)
    params2["de"] = str(tmp / "de_changed.csv")
    pd.read_csv(params["de"]).head(10).to_csv(params2["de"], index=False)
    fp2 = _fingerprint([params2["de"], params2["pb"], params2["pw"], params2["cohort"]])
    ctx2 = JobContext(
        job_id="j2", kind="p4.rank.run", params=params2, resumed_from="old",
        start_stage="rank", start_checkpoint={**checkpoint, "input_fingerprint": fp},
        _report_progress=lambda jid, pct, stage: calls["progress"].append(pct),
        _log=lambda jid, msg: calls["logs"].append(msg),
        _checkpoint=lambda jid, obj: None,
        _is_cancel_requested=lambda jid: False,
    )
    assert fp2 != fp
    _rank_run(ctx2)
    assert 100 in calls["progress"] and calls["progress"][0] != 100, calls
    assert cand_out.read_text(encoding="utf-8") != "gene,tier\n"  # recomputed


def test_evidencegraph_import_real_data(real_data):
    """Import real evidence_graph.json; ingest to file SQLite; verify()==[]."""
    graph_path = real_data / "evidence_graph.json"
    assert graph_path.exists()
    data = json.loads(graph_path.read_text(encoding="utf-8"))

    result = import_targetops_graph(data)
    assert result.entities and result.edges

    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
        db = Path(f.name)
    try:
        eg = EvidenceGraph("sqlite:///" + db.as_posix())
        eg.ingest(result)
        assert eg.verify() == [], eg.verify()
        unmapped = sum(v["count"] for v in result.unmapped.values())
        print(f"graph import: entities={len(result.entities)} "
              f"edges={len(result.edges)} unmapped={unmapped}")
        assert len(result.entities) > 0 and len(result.edges) > 0
    finally:
        eg.engine.dispose()
        db.unlink(missing_ok=True)