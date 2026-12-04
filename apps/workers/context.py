"""Job execution context passed to a handler (addendum §1.3, §8.5).

A handler is ``callable(job_context)``. The context exposes exactly the four
operations the contract names — ``report_progress(pct, stage)``, ``log(msg)``,
``checkpoint(obj)``, ``is_cancel_requested()`` — plus read-only access to the
job's ``kind``/``params`` and the ``resumed`` stage/checkpoint.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass
class JobContext:
    job_id: str
    kind: str
    params: dict
    resumed_from: str | None
    start_stage: str
    start_checkpoint: dict | None
    # injected callables bound to the store
    _report_progress: Any
    _log: Any
    _checkpoint: Any
    _is_cancel_requested: Any

    def report_progress(self, pct: int, stage: str) -> None:
        self._report_progress(self.job_id, pct, stage)

    def log(self, msg: str) -> None:
        self._log(self.job_id, msg)

    def checkpoint(self, obj: dict) -> None:
        self._checkpoint(self.job_id, obj)

    def is_cancel_requested(self) -> bool:
        return self._is_cancel_requested(self.job_id)

    @property
    def resume_checkpoint(self) -> dict | None:
        """The checkpoint carried over from the job this run resumes (J6)."""
        return self.start_checkpoint