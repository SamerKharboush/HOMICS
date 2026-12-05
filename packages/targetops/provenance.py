"""Run ids and lightweight MLflow logging shared by tickets 09-12."""
from __future__ import annotations

import json
import os
from pathlib import Path
from uuid import uuid4

REPO_ROOT = Path(__file__).resolve().parents[2]
RUN_MANIFEST = REPO_ROOT / "outputs" / "hcc-discovery-v0.1" / "run_manifest.json"


def new_run_id() -> str:
    """Stable, human-readable id used in CSV/JSON outputs and graph edges."""
    return f"hcc-v01-{uuid4().hex[:12]}"


def update_run_manifest(step: str, run_id: str, **extra: object) -> Path:
    """Append/upsert one step in the run manifest (gitignored outputs dir).

    The path can be overridden with ``HEPATO_RUN_MANIFEST`` (used by tests to
    keep runs out of ``outputs/``); the default is the repo manifest.
    """
    path = Path(os.environ.get("HEPATO_RUN_MANIFEST", RUN_MANIFEST))
    path.parent.mkdir(parents=True, exist_ok=True)
    data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    data[step] = {"run_id": run_id, **extra}
    path.write_text(json.dumps(data, indent=2, sort_keys=True), encoding="utf-8")
    return path


def log_run(
    step: str,
    params: dict,
    metrics: dict,
    artifacts: list[Path] | None = None,
    tracking_uri: str = "./mlruns",
    experiment: str = "hcc-discovery-v0.1",
) -> str:
    """Start one MLflow run, log params/metrics/artifacts; return its run id."""
    # MLflow 3.x gates the legacy file store; v0.1 configs use ./mlruns.
    os.environ.setdefault("MLFLOW_ALLOW_FILE_STORE", "true")
    os.environ.setdefault("MLFLOW_DISABLE_AGENT_HINT", "1")
    import mlflow

    mlflow.set_tracking_uri(tracking_uri)
    mlflow.set_experiment(experiment)
    with mlflow.start_run(run_name=step) as run:
        mlflow.log_params({k: str(v) for k, v in params.items()})
        mlflow.log_metrics({k: float(v) for k, v in metrics.items() if v is not None})
        for path in artifacts or []:
            if Path(path).exists():
                mlflow.log_artifact(str(path))
        run_id = run.info.run_id
    update_run_manifest(step, run_id, params=params, metrics=metrics)
    return run_id
