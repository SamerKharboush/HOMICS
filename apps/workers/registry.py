"""Handler registry: ``kind`` -> ``callable(job_context)`` (addendum §1.3).

Handlers are registered per kind. The P4 pipeline stages delegate to existing
``omicsops``/``targetops`` callables only where a clean callable exists;
otherwise they raise :class:`EngineNotAvailable` (code ``engine_not_available``).
P5/P6 handlers are ``engine_not_available`` for now.
"""
from __future__ import annotations

from collections.abc import Callable

from apps.workers.context import JobContext

Handler = Callable[[JobContext], None]


class HandlerRegistry:
    def __init__(self) -> None:
        self._handlers: dict[str, Handler] = {}

    def register(self, kind: str, handler: Handler) -> None:
        self._handlers[kind] = handler

    def get(self, kind: str) -> Handler | None:
        return self._handlers.get(kind)

    def kinds(self) -> list[str]:
        return sorted(self._handlers)


def _engine_not_available(kind: str) -> Handler:
    def _handler(ctx: JobContext) -> None:
        from apps.api.errors import EngineNotAvailable

        ctx.log(f"handler for kind {kind!r} is not available")
        raise EngineNotAvailable(
            f"engine for job kind {kind!r} is not available",
            details={"kind": kind},
            job_id=ctx.job_id,
        )

    return _handler


# P4 pipeline stage kinds -> handler. Only stages with a clean, callable entry
# point delegate to the real engine; the rest are engine_not_available.
P4_KINDS = (
    "p4.cohort.build",
    "p4.qc.run",
    "p4.integrate.scvi",
    "p4.annotate.run",
    "p4.pseudobulk.run",
    "p4.de.run",
    "p4.pathways.run",
    "p4.rank.run",
    "p4.validate.run",
)
P5_KINDS = ("p5.call.run", "p5.nlp.run")
P6_KINDS = ("p6.cohort.audit", "p6.imaging.run", "p6.transcriptomics.run",
            "p6.models.train")


def build_default_registry() -> HandlerRegistry:
    """Registry with every known kind registered.

    P4 stages that have a clean callable delegate to it; everything else is a
    structured ``engine_not_available`` handler.
    """
    from apps.workers.handlers import p4_handler, p6_handler

    reg = HandlerRegistry()
    for kind in P4_KINDS:
        reg.register(kind, p4_handler(kind))
    for kind in P5_KINDS:
        reg.register(kind, _engine_not_available(kind))
    for kind in P6_KINDS:
        reg.register(kind, p6_handler(kind))
    return reg