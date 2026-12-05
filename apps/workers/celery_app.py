"""Celery application + ``run_job`` task (addendum §3.1, §4.2).

A module-level ``app`` is built from ``CELERY_BROKER_URL`` (falling back to
``REDIS_URL``) so ``celery -A apps.workers.celery_app worker`` can run jobs. The
broker is overridable via ``CELERY_BROKER_URL`` so a filesystem/memory broker can
be used in tests. ``register_tasks`` attaches ``run_job`` at import and uses the
same ``Settings`` as the API, so the worker and API see the same jobs.
"""
from __future__ import annotations

import json
import os

# Registered task name; the API-side executor and this worker must agree on it.
TASK_NAME = "apps.workers.tasks.run_job"


def _broker_url() -> str:
    return (
        os.environ.get("CELERY_BROKER_URL")
        or os.environ.get("REDIS_URL")
        or "redis://localhost:6379/0"
    )


def _broker_transport_options() -> dict:
    """Kombu transport options from ``CELERY_BROKER_TRANSPORT_OPTIONS`` (JSON).

    The filesystem broker (``CELERY_BROKER_URL=filesystem://``) needs
    ``data_folder_in``/``data_folder_out``; they are supplied here so a real
    worker and the API-side executor can share a tmp broker without Redis.
    """
    raw = os.environ.get("CELERY_BROKER_TRANSPORT_OPTIONS")
    return json.loads(raw) if raw else {}


def make_celery_app(broker_url: str):
    try:
        from celery import Celery
    except ImportError as exc:  # pragma: no cover - celery is an optional dep
        raise RuntimeError(
            "Celery is not installed; install celery[redis] to use the Celery executor"
        ) from exc

    # The filesystem broker is a transport, not a result backend; using it as
    # the backend makes Celery try to import a ``filesystem`` backend module.
    backend = None if broker_url.startswith("filesystem") else broker_url
    app = Celery("hepato", broker=broker_url, backend=backend)
    app.conf.update(task_serializer="json", result_serializer="json", accept_content=["json"])
    options = _broker_transport_options()
    if options:
        app.conf.broker_transport_options = options
    return app


def register_tasks(app) -> None:
    """Attach the ``run_job`` task to a Celery app (called at import)."""

    from apps.api.db import JobStore, make_engine
    from apps.api.settings import Settings
    from apps.workers.executors import run_job
    from apps.workers.registry import build_default_registry

    store = JobStore(make_engine(Settings.from_env().database_url))
    registry = build_default_registry()

    @app.task(name=TASK_NAME)
    def _run_job(job_id: str) -> None:
        run_job(store, registry, job_id)


try:
    app = make_celery_app(_broker_url())
    register_tasks(app)
except ImportError as exc:  # pragma: no cover - surfaced only without celery
    raise RuntimeError(
        "Celery is not installed; install celery[redis] to run the worker"
    ) from exc