"""SQLAlchemy Core storage for the API: generic jobs, job logs and audit records.

One generic job model serves every engine/area (addendum §8.5). The state machine
is exactly as written there::

    queued -> running -> succeeded | failed | cancelled
    running -> cancelling -> cancelled
    failed | cancelled -> queued   (on resume, from the last checkpoint)

Illegal transitions raise :class:`Conflict` (HTTP 409). Progress is monotonic
(J2). ``idempotency_key`` makes a repeated ``(project, key)`` POST return the
original job. Job logs are append-only and paged by an opaque cursor (J3).
"""
from __future__ import annotations

import json
import threading
import uuid
from datetime import UTC, datetime

from evidencegraph.store import normalise_database_url
from sqlalchemy import (
    JSON,
    Column,
    DateTime,
    Index,
    Integer,
    MetaData,
    String,
    Table,
    UniqueConstraint,
    create_engine,
    insert,
    select,
    update,
)
from sqlalchemy.engine import Engine
from sqlalchemy.pool import StaticPool

from apps.api.errors import Conflict, NotFound

metadata = MetaData()

JOBS = Table(
    "jobs",
    metadata,
    Column("id", String, primary_key=True),
    Column("project_id", String, nullable=False),
    Column("kind", String, nullable=False),
    Column("params", JSON, nullable=False, default=dict),
    Column("state", String, nullable=False, default="queued"),
    Column("progress", Integer, nullable=False, default=0),
    Column("stage", String, nullable=False, default="queued"),
    Column("checkpoint", JSON),
    Column("error", JSON),
    Column("resumed_from", String),
    Column("idempotency_key", String),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
    UniqueConstraint("project_id", "idempotency_key", name="uq_job_idempotency"),
    Index("ix_jobs_project", "project_id"),
    Index("ix_jobs_state", "state"),
)

JOB_LOGS = Table(
    "job_logs",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("job_id", String, nullable=False),
    Column("seq", Integer, nullable=False),
    Column("message", String, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Index("ix_job_logs_job", "job_id", "seq"),
)

AUDITS = Table(
    "audits",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("actor", String, nullable=False),
    Column("role", String, nullable=False),
    Column("project_id", String),
    Column("resource", String, nullable=False),
    Column("resource_id", String),
    Column("action", String, nullable=False),
    Column("details", JSON),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Index("ix_audits_created", "created_at"),
)

# Legal state transitions (addendum §8.5). Resume is handled separately because it
# creates a *new* job rather than transitioning the existing one.
TRANSITIONS: dict[str, set[str]] = {
    "queued": {"running", "cancelled"},
    "running": {"succeeded", "failed", "cancelling"},
    "cancelling": {"cancelled"},
    "succeeded": set(),
    "failed": set(),
    "cancelled": set(),
}

TERMINAL = {"succeeded", "failed", "cancelled"}


def _now() -> datetime:
    return datetime.now(UTC)


def make_engine(database_url: str) -> Engine:
    """Build an engine; in-memory SQLite shares one connection across threads."""
    if database_url in ("sqlite://", "sqlite:///:memory:"):
        return create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
    return create_engine(normalise_database_url(database_url), future=True)


def create_schema(engine: Engine) -> None:
    metadata.create_all(engine)


def init_database(database_url: str) -> None:
    """Create the jobs/audit schema and the evidence-graph schema (idempotent).

    Applied path for ``hepato db init`` and the compose ``migrate`` service. Uses
    the same ``create_all`` the stores run for sqlite/tests, so it is safe to run
    repeatedly. ``0001_initial.sql`` is the reference DDL; this is the applied
    path (infrastructure/deploy/README.md).
    """
    from evidencegraph.store import create_schema as create_graph_schema

    engine = make_engine(database_url)
    create_schema(engine)
    create_graph_schema(engine)


class JobStore:
    """Generic job + log + audit store over a SQLAlchemy engine.

    A single re-entrant lock serialises writes so the in-process synchronous
    executor (which runs handlers on worker threads) and request threads never
    corrupt the shared in-memory SQLite connection.
    """

    def __init__(self, engine: Engine) -> None:
        self.engine = engine
        self._lock = threading.RLock()
        create_schema(self.engine)

    # -- jobs -------------------------------------------------------------
    def create_job(
        self,
        project_id: str,
        kind: str,
        params: dict,
        idempotency_key: str | None = None,
        resumed_from: str | None = None,
        stage: str = "queued",
        checkpoint: dict | None = None,
    ) -> dict:
        with self._lock, self.engine.begin() as conn:
            if idempotency_key is not None:
                existing = conn.execute(
                    select(JOBS).where(
                        JOBS.c.project_id == project_id,
                        JOBS.c.idempotency_key == idempotency_key,
                    )
                ).mappings().first()
                if existing is not None:
                    return dict(existing)
            now = _now()
            job_id = f"job_{uuid.uuid4().hex[:16]}"
            conn.execute(
                insert(JOBS).values(
                    id=job_id,
                    project_id=project_id,
                    kind=kind,
                    params=params,
                    state="queued",
                    progress=0,
                    stage=stage or "queued",
                    checkpoint=checkpoint,
                    error=None,
                    resumed_from=resumed_from,
                    idempotency_key=idempotency_key,
                    created_at=now,
                    updated_at=now,
                )
            )
            row = conn.execute(select(JOBS).where(JOBS.c.id == job_id)).mappings().first()
        return dict(row)

    def get_job(self, job_id: str) -> dict:
        with self._lock, self.engine.connect() as conn:
            row = conn.execute(select(JOBS).where(JOBS.c.id == job_id)).mappings().first()
        if row is None:
            raise NotFound(f"job {job_id} not found")
        return dict(row)

    def list_jobs(
        self, project_ids: str | list[str] | None, cursor: str | None, limit: int
    ) -> tuple[list[dict], str | None]:
        """List jobs, optionally scoped to one or more projects.

        ``project_ids`` is a single project id, a list of project ids, or ``None``
        for every project (admin only — the router never passes ``None`` to a
        non-admin). A non-admin principal is always scoped to its own projects so
        one project's jobs never leak to another (addendum §5.4, J7).
        """
        with self._lock, self.engine.connect() as conn:
            stmt = select(JOBS).order_by(JOBS.c.created_at, JOBS.c.id)
            if isinstance(project_ids, str):
                stmt = stmt.where(JOBS.c.project_id == project_ids)
            elif project_ids is not None:
                stmt = stmt.where(JOBS.c.project_id.in_(list(project_ids)))
            rows = [dict(r) for r in conn.execute(stmt).mappings().all()]
        return _paginate(rows, cursor, limit, key=lambda r: r["id"])

    def set_state(self, job_id: str, new_state: str, stage: str | None = None) -> dict:
        with self._lock, self.engine.begin() as conn:
            row = conn.execute(select(JOBS).where(JOBS.c.id == job_id)).mappings().first()
            if row is None:
                raise NotFound(f"job {job_id} not found")
            current = row["state"]
            if new_state == current:
                return dict(row)
            if new_state not in TRANSITIONS.get(current, set()):
                raise Conflict(
                    f"illegal transition {current} -> {new_state}",
                    details={"from": current, "to": new_state},
                    job_id=job_id,
                )
            values = {"state": new_state, "updated_at": _now()}
            if stage is not None:
                values["stage"] = stage
            conn.execute(update(JOBS).where(JOBS.c.id == job_id).values(**values))
            updated = conn.execute(select(JOBS).where(JOBS.c.id == job_id)).mappings().first()
        return dict(updated)

    def report_progress(self, job_id: str, pct: int, stage: str) -> dict:
        pct = max(0, min(100, int(pct)))
        with self._lock, self.engine.begin() as conn:
            row = conn.execute(select(JOBS).where(JOBS.c.id == job_id)).mappings().first()
            if row is None:
                raise NotFound(f"job {job_id} not found")
            # J2: progress is monotonic — never decrease.
            new_progress = max(int(row["progress"]), pct)
            conn.execute(
                update(JOBS)
                .where(JOBS.c.id == job_id)
                .values(progress=new_progress, stage=stage or row["stage"], updated_at=_now())
            )
            updated = conn.execute(select(JOBS).where(JOBS.c.id == job_id)).mappings().first()
        return dict(updated)

    def set_checkpoint(self, job_id: str, checkpoint: dict) -> dict:
        with self._lock, self.engine.begin() as conn:
            row = conn.execute(select(JOBS).where(JOBS.c.id == job_id)).mappings().first()
            if row is None:
                raise NotFound(f"job {job_id} not found")
            conn.execute(
                update(JOBS)
                .where(JOBS.c.id == job_id)
                .values(checkpoint=checkpoint, updated_at=_now())
            )
            updated = conn.execute(select(JOBS).where(JOBS.c.id == job_id)).mappings().first()
        return dict(updated)

    def fail_job(self, job_id: str, error: dict, stage: str | None = None) -> dict:
        with self._lock, self.engine.begin() as conn:
            row = conn.execute(select(JOBS).where(JOBS.c.id == job_id)).mappings().first()
            if row is None:
                raise NotFound(f"job {job_id} not found")
            current = row["state"]
            if current in TERMINAL:
                return dict(row)
            if "failed" not in TRANSITIONS.get(current, set()):
                raise Conflict(
                    f"illegal transition {current} -> failed",
                    details={"from": current, "to": "failed"},
                    job_id=job_id,
                )
            values = {"state": "failed", "error": error, "updated_at": _now()}
            if stage is not None:
                values["stage"] = stage
            conn.execute(update(JOBS).where(JOBS.c.id == job_id).values(**values))
            updated = conn.execute(select(JOBS).where(JOBS.c.id == job_id)).mappings().first()
        return dict(updated)

    def resume_job(self, job_id: str) -> dict:
        """Create a new job resuming ``job_id`` from its last checkpoint (J6)."""
        old = self.get_job(job_id)
        if old["state"] not in ("failed", "cancelled"):
            raise Conflict(
                f"cannot resume job in state {old['state']}",
                details={"state": old["state"]},
                job_id=job_id,
            )
        checkpoint = old.get("checkpoint")
        stage = (checkpoint or {}).get("stage") or old.get("stage") or "queued"
        return self.create_job(
            project_id=old["project_id"],
            kind=old["kind"],
            params=old.get("params") or {},
            resumed_from=old["id"],
            stage=stage,
            checkpoint=checkpoint,
        )

    # -- logs -------------------------------------------------------------
    def append_log(self, job_id: str, message: str) -> None:
        with self._lock, self.engine.begin() as conn:
            row = conn.execute(
                select(JOBS.c.id).where(JOBS.c.id == job_id)
            ).first()
            if row is None:
                raise NotFound(f"job {job_id} not found")
            last = conn.execute(
                select(JOB_LOGS.c.seq)
                .where(JOB_LOGS.c.job_id == job_id)
                .order_by(JOB_LOGS.c.seq.desc())
                .limit(1)
            ).first()
            seq = (last[0] + 1) if last else 0
            conn.execute(
                insert(JOB_LOGS).values(
                    job_id=job_id, seq=seq, message=message, created_at=_now()
                )
            )

    def list_logs(
        self, job_id: str, cursor: str | None, limit: int
    ) -> tuple[list[dict], str | None]:
        # Ensure the job exists (404 otherwise).
        self.get_job(job_id)
        with self._lock, self.engine.connect() as conn:
            rows = [
                dict(r)
                for r in conn.execute(
                    select(JOB_LOGS)
                    .where(JOB_LOGS.c.job_id == job_id)
                    .order_by(JOB_LOGS.c.seq)
                ).mappings().all()
            ]
        return _paginate(rows, cursor, limit, key=lambda r: str(r["seq"]))

    # -- audits -----------------------------------------------------------
    def append_audit(
        self,
        actor: str,
        role: str,
        project_id: str | None,
        resource: str,
        action: str,
        resource_id: str | None = None,
        details: dict | None = None,
    ) -> None:
        with self._lock, self.engine.begin() as conn:
            conn.execute(
                insert(AUDITS).values(
                    actor=actor,
                    role=role,
                    project_id=project_id,
                    resource=resource,
                    resource_id=resource_id,
                    action=action,
                    details=details or {},
                    created_at=_now(),
                )
            )

    def list_audits(self, cursor: str | None, limit: int) -> tuple[list[dict], str | None]:
        with self._lock, self.engine.connect() as conn:
            rows = [
                dict(r)
                for r in conn.execute(select(AUDITS).order_by(AUDITS.c.id)).mappings().all()
            ]
        return _paginate(rows, cursor, limit, key=lambda r: str(r["id"]))


# -- cursor pagination (opaque offset cursor) -----------------------------
def _encode_cursor(offset: int) -> str:
    import base64

    return base64.urlsafe_b64encode(json.dumps({"offset": offset}).encode()).decode()


def _decode_cursor(cursor: str | None) -> int:
    if not cursor:
        return 0
    import base64

    try:
        data = json.loads(base64.urlsafe_b64decode(cursor.encode()).decode())
        return int(data.get("offset", 0))
    except Exception as exc:  # noqa: BLE001 - malformed cursor is a client error
        raise Conflict("invalid cursor", details={"cursor": cursor}) from exc


def _paginate(
    rows: list[dict], cursor: str | None, limit: int, key
) -> tuple[list[dict], str | None]:
    offset = _decode_cursor(cursor)
    page = rows[offset : offset + limit]
    next_offset = offset + len(page)
    next_cursor = _encode_cursor(next_offset) if next_offset < len(rows) else None
    return page, next_cursor