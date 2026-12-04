"""Executors: an in-process synchronous executor and a Celery executor.

Both run a registered handler for a job and drive the job store through the
addendum §8.5 state machine. The synchronous executor runs the handler inline on
a worker thread (used by tests and single-process dev). The Celery executor
dispatches to a Celery task; its import is guarded so tests need no broker.
"""
from __future__ import annotations

import threading
from abc import ABC, abstractmethod

from apps.api.db import JobStore
from apps.workers.context import JobContext
from apps.workers.registry import HandlerRegistry


def _build_context(store: JobStore, job: dict) -> JobContext:
    checkpoint = job.get("checkpoint")
    return JobContext(
        job_id=job["id"],
        kind=job["kind"],
        params=job.get("params") or {},
        resumed_from=job.get("resumed_from"),
        start_stage=(checkpoint or {}).get("stage") or job.get("stage") or "queued",
        start_checkpoint=checkpoint,
        _report_progress=store.report_progress,
        _log=store.append_log,
        _checkpoint=store.set_checkpoint,
        _is_cancel_requested=lambda jid: store.get_job(jid)["state"] == "cancelling",
    )


def run_job(store: JobStore, registry: HandlerRegistry, job_id: str) -> None:
    """Execute one job: queued -> running -> terminal, honouring cancellation."""
    job = store.get_job(job_id)
    if job["state"] != "queued":
        return
    store.set_state(job_id, "running", stage=job.get("stage") or "running")
    ctx = _build_context(store, store.get_job(job_id))
    handler = registry.get(ctx.kind)
    try:
        if handler is None:
            from apps.api.errors import EngineNotAvailable

            raise EngineNotAvailable(
                f"no handler registered for kind {ctx.kind!r}",
                details={"kind": ctx.kind},
                job_id=job_id,
            )
        handler(ctx)
    except Exception as exc:  # noqa: BLE001 - any handler failure fails the job (J4)
        from apps.api.errors import ApiError

        if isinstance(exc, ApiError):
            error = {"code": exc.code, "message": exc.message, "details": exc.details,
                     "job_id": exc.job_id or job_id}
        else:
            error = {"code": "handler_error", "message": str(exc), "details": {},
                     "job_id": job_id}
        # A cancel request that surfaced as an error still lands cancelled.
        if store.get_job(job_id)["state"] == "cancelling":
            store.set_state(job_id, "cancelled")
        else:
            store.fail_job(job_id, error)
        return
    # Handler returned normally: respect a pending cancel, else succeed.
    if store.get_job(job_id)["state"] == "cancelling":
        store.set_state(job_id, "cancelled")
    else:
        store.report_progress(job_id, 100, "succeeded")
        store.set_state(job_id, "succeeded")


class Executor(ABC):
    @abstractmethod
    def submit(self, job_id: str) -> None: ...


class SynchronousExecutor(Executor):
    """Runs each job on a daemon thread; the submit call returns immediately."""

    def __init__(self, store: JobStore, registry: HandlerRegistry) -> None:
        self.store = store
        self.registry = registry

    def submit(self, job_id: str) -> None:
        thread = threading.Thread(
            target=run_job, args=(self.store, self.registry, job_id), daemon=True
        )
        thread.start()


class CeleryExecutor(Executor):
    """Dispatches jobs to a Celery worker. Import guarded (no broker in tests)."""

    def __init__(self, store: JobStore, registry: HandlerRegistry, redis_url: str) -> None:
        self.store = store
        self.registry = registry
        self.redis_url = redis_url
        self._app = None

    def _celery(self):
        if self._app is None:
            from apps.workers.celery_app import make_celery_app

            self._app = make_celery_app(self.redis_url)
        return self._app

    def submit(self, job_id: str) -> None:
        from apps.workers.celery_app import TASK_NAME

        self._celery().send_task(TASK_NAME, kwargs={"job_id": job_id})


def build_executor(settings, store: JobStore, registry: HandlerRegistry) -> Executor:
    if settings.executor == "celery":
        if not settings.redis_url:
            raise ValueError("executor=celery requires REDIS_URL")
        return CeleryExecutor(store, registry, settings.redis_url)
    return SynchronousExecutor(store, registry)