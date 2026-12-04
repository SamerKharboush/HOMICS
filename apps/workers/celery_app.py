"""Celery application + task, configured from REDIS_URL (addendum §3.1, §4.2).

The Celery import is guarded: importing this module without Celery installed
raises a clear error, but nothing in the API/test path imports it unless the
Celery executor is selected.
"""
from __future__ import annotations


def make_celery_app(redis_url: str):
    try:
        from celery import Celery
    except ImportError as exc:  # pragma: no cover - celery is an optional dep
        raise RuntimeError(
            "Celery is not installed; install celery to use the Celery executor"
        ) from exc

    app = Celery("hepato", broker=redis_url, backend=redis_url)
    app.conf.update(task_serializer="json", result_serializer="json", accept_content=["json"])
    return app


def register_tasks(app) -> None:
    """Attach the run_job task to a Celery app (called by the worker bootstrap)."""

    from apps.api.db import JobStore, make_engine
    from apps.workers.executors import run_job
    from apps.workers.registry import build_default_registry

    store = JobStore(make_engine("sqlite:///hepato_jobs.db"))
    registry = build_default_registry()

    @app.task(name="apps.workers.tasks.run_job")
    def _run_job(job_id: str) -> None:
        run_job(store, registry, job_id)