"""Real-process fixtures: a live uvicorn API and a real Celery worker subprocess.

Both share a file SQLite database and a kombu filesystem broker under a
module-scoped tmp dir (started once per module). Only the processes started here
are terminated in teardown. Each test gets its own sub-directory via
``E2E.subdir`` so input/output files never collide.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

import pytest

from tests.end_to_end.helpers import free_port, poll, submit

TOKEN = "e2e-token"
TOKENS = {TOKEN: {"sub": "e2e", "role": "admin", "projects": ["p1"]}}


@dataclass
class E2E:
    base: str
    token: str
    tmp: Path
    api_log: Path
    worker_log: Path

    def subdir(self, name: str) -> Path:
        d = self.tmp / name
        d.mkdir(parents=True, exist_ok=True)
        return d


def _env(tmp: Path) -> dict:
    broker = tmp / "broker"
    broker.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    env.update(
        DATABASE_URL="sqlite:///" + (tmp / "app.db").as_posix(),
        AUTH_TOKENS=json.dumps(TOKENS),
        HEPATO_EXECUTOR="celery",
        REDIS_URL="filesystem://",
        CELERY_BROKER_URL="filesystem://",
        CELERY_BROKER_TRANSPORT_OPTIONS=json.dumps(
            {"data_folder_in": str(broker), "data_folder_out": str(broker),
             "control_folder": str(broker / "control")}
        ),
        MLFLOW_DISABLE_AGENT_HINT="1",
        # Module-scoped fixture: set isolation explicitly (autouse function-scoped
        # fixture has not run yet, so dict(os.environ) would miss these).
        MLFLOW_TRACKING_URI=str(tmp / "mlruns"),
        HEPATO_RUN_MANIFEST=str(tmp / "run_manifest.json"),
    )
    return env


@pytest.fixture(scope="module")
def e2e(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("e2e")
    env = _env(tmp)
    port = free_port()
    api_log = tmp / "api.log"
    worker_log = tmp / "worker.log"
    root = Path(__file__).resolve().parents[2]

    api = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "apps.api.main:app", "--port", str(port),
         "--host", "127.0.0.1"],
        cwd=root, env=env, stdout=api_log.open("w"), stderr=subprocess.STDOUT, text=True,
    )
    worker = subprocess.Popen(
        [sys.executable, "-m", "celery", "-A", "apps.workers.celery_app", "worker",
         "--pool=solo", "--loglevel=INFO"],
        cwd=root, env=env, stdout=worker_log.open("w"), stderr=subprocess.STDOUT, text=True,
    )
    base = f"http://127.0.0.1:{port}"
    try:
        deadline = time.time() + 120
        while time.time() < deadline:
            if api.poll() is not None:
                break
            time.sleep(0.3)
        # Confirm the worker is consuming: a job must reach a terminal state.
        ready = submit(base, TOKEN, "p4.cohort.build", {}, key="readiness")
        assert ready.status_code == 201, ready.text
        job = poll(base, TOKEN, ready.json()["id"], timeout=90)
        assert job.get("state") in ("succeeded", "failed", "cancelled"), job
        yield E2E(base=base, token=TOKEN, tmp=tmp,
                  api_log=api_log, worker_log=worker_log)
    finally:
        for proc in (api, worker):
            proc.terminate()
        for proc in (api, worker):
            try:
                proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                proc.kill()
        for proc in (api, worker):
            if proc.stdout:
                try:
                    proc.stdout.close()
                except Exception:  # noqa: BLE001
                    pass


__all__ = ["E2E", "TOKEN"]