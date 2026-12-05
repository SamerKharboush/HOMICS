"""Jobs router: generic job lifecycle per addendum §8.5 and §1.3 (J1–J7)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Header, Query, Response

from apps.api.auth import Principal, authenticate, get_settings, require_project_access
from apps.api.db import JobStore
from apps.api.deps import clamp_limit, get_executor, get_store
from apps.api.errors import NotFound
from apps.api.settings import Settings
from apps.workers.executors import Executor

router = APIRouter(prefix="/api/v1")


def require_idempotency_key(idempotency_key: str | None) -> None:
    """Idempotency-Key is REQUIRED on POST job endpoints (addendum §8.5)."""
    if not idempotency_key:
        from apps.api.errors import ApiError

        raise ApiError(
            "Idempotency-Key header is required on POST job endpoints",
            code="idempotency_key_required",
            status_code=400,
        )


# Params are echoed back in the job JSON; a pathologically deep structure would
# overflow the JSON serializer (HTTP 500). Reject it as a client error instead.
MAX_PARAM_DEPTH = 100


def _param_depth(value: object) -> int:
    """Iterative max nesting depth of dict/list containers (never recurses)."""
    max_depth = 0
    stack: list[tuple[object, int]] = [(value, 1)]
    while stack:
        node, depth = stack.pop()
        if isinstance(node, dict):
            max_depth = max(max_depth, depth)
            stack.extend((v, depth + 1) for v in node.values())
        elif isinstance(node, list):
            max_depth = max(max_depth, depth)
            stack.extend((v, depth + 1) for v in node)
    return max_depth


def require_shallow_params(params: object) -> None:
    if _param_depth(params) > MAX_PARAM_DEPTH:
        from apps.api.errors import ApiError

        raise ApiError(
            f"params nesting exceeds {MAX_PARAM_DEPTH} levels",
            code="params_too_deep",
            status_code=422,
        )


def _research_header(response: Response) -> None:
    response.headers["X-Research-Use-Only"] = "true"


@router.post("/jobs", status_code=201)
def create_job(
    body: dict,
    response: Response,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    principal: Principal = Depends(authenticate),
    store: JobStore = Depends(get_store),
    executor: Executor = Depends(get_executor),
) -> dict:
    if principal.role == "viewer":
        from apps.api.errors import Forbidden

        raise Forbidden("viewer role may not create jobs")
    project_id = body.get("project_id")
    if not project_id:
        from apps.api.errors import ApiError

        raise ApiError("project_id is required", code="validation_error", status_code=422)
    require_project_access(project_id, principal)
    kind = body.get("kind")
    if not kind:
        from apps.api.errors import ApiError

        raise ApiError("kind is required", code="validation_error", status_code=422)
    require_idempotency_key(idempotency_key)
    params = body.get("params") or {}
    require_shallow_params(params)
    job = store.create_job(project_id, kind, params, idempotency_key=idempotency_key)
    store.append_audit(principal.sub, principal.role, project_id, "job", "submit",
                       resource_id=job["id"], details={"kind": kind})
    executor.submit(job["id"])
    _research_header(response)
    return job


@router.get("/jobs")
def list_jobs(
    project_id: str | None = Query(default=None),
    cursor: str | None = Query(default=None),
    limit: int | None = Query(default=None),
    principal: Principal = Depends(authenticate),
    store: JobStore = Depends(get_store),
    settings: Settings = Depends(get_settings),
) -> dict:
    limit = clamp_limit(limit, settings.list_page_default, settings.list_page_max)
    if project_id is not None:
        require_project_access(project_id, principal)
        items, next_cursor = store.list_jobs(project_id, cursor, limit)
    else:
        # No project filter: never return every project's jobs to a non-admin
        # (cross-project leak, addendum §5.4). Admin may see all; everyone else
        # is scoped to the projects the token can access (J7).
        scope = None if principal.role == "admin" else sorted(principal.projects)
        items, next_cursor = store.list_jobs(scope, cursor, limit)
    # Strip to the fields the contract exposes.
    return {"items": [_public_job(j) for j in items], "next_cursor": next_cursor}


@router.get("/jobs/{job_id}")
def get_job(
    job_id: str,
    response: Response,
    principal: Principal = Depends(authenticate),
    store: JobStore = Depends(get_store),
) -> dict:
    job = _owned_job(store, job_id, principal)
    _research_header(response)
    return _public_job(job)


@router.get("/jobs/{job_id}/logs")
def get_job_logs(
    job_id: str,
    cursor: str | None = Query(default=None),
    limit: int | None = Query(default=None),
    principal: Principal = Depends(authenticate),
    store: JobStore = Depends(get_store),
    settings: Settings = Depends(get_settings),
) -> dict:
    _owned_job(store, job_id, principal)
    limit = clamp_limit(limit, settings.log_page_default, settings.log_page_max)
    items, next_cursor = store.list_logs(job_id, cursor, limit)
    return {"items": items, "next_cursor": next_cursor}


@router.get("/jobs/{job_id}/error")
def get_job_error(
    job_id: str,
    principal: Principal = Depends(authenticate),
    store: JobStore = Depends(get_store),
) -> dict:
    job = _owned_job(store, job_id, principal)
    if job["state"] != "failed" or job.get("error") is None:
        raise NotFound(f"job {job_id} has no error")
    err = job["error"]
    body = {"code": err.get("code"), "message": err.get("message"),
            "details": err.get("details", {})}
    if job.get("error", {}).get("job_id") is not None:
        body["job_id"] = err["job_id"]
    else:
        body["job_id"] = job_id
    return {"error": body}


@router.post("/jobs/{job_id}/cancel")
def cancel_job(
    job_id: str,
    response: Response,
    principal: Principal = Depends(authenticate),
    store: JobStore = Depends(get_store),
    executor: Executor = Depends(get_executor),
) -> dict:
    if principal.role == "viewer":
        from apps.api.errors import Forbidden

        raise Forbidden("viewer role may not cancel jobs")
    job = _owned_job(store, job_id, principal)
    store.append_audit(principal.sub, principal.role, job["project_id"], "job", "cancel",
                       resource_id=job_id)
    # J5: running -> cancelling -> cancelled; idempotent on a terminal job.
    if job["state"] == "running":
        job = store.set_state(job_id, "cancelling")
    elif job["state"] == "queued":
        job = store.set_state(job_id, "cancelled")
    # cancelling/cancelled/failed/succeeded: return current state (idempotent).
    _research_header(response)
    return _public_job(job)


@router.post("/jobs/{job_id}/resume")
def resume_job(
    job_id: str,
    response: Response,
    principal: Principal = Depends(authenticate),
    store: JobStore = Depends(get_store),
    executor: Executor = Depends(get_executor),
) -> dict:
    if principal.role == "viewer":
        from apps.api.errors import Forbidden

        raise Forbidden("viewer role may not resume jobs")
    old = _owned_job(store, job_id, principal)
    store.append_audit(principal.sub, principal.role, old["project_id"], "job", "resume",
                       resource_id=job_id)
    new = store.resume_job(job_id)  # J6: new job, resumed_from=old, from checkpoint
    executor.submit(new["id"])
    _research_header(response)
    return _public_job(new)


def _owned_job(store: JobStore, job_id: str, principal: Principal) -> dict:
    job = store.get_job(job_id)  # 404 if missing
    require_project_access(job["project_id"], principal)  # 404 cross-project (J7)
    return job


def _public_job(job: dict) -> dict:
    return {
        "id": job["id"],
        "project_id": job["project_id"],
        "kind": job["kind"],
        "params": job.get("params") or {},
        "state": job["state"],
        "progress": job["progress"],
        "stage": job["stage"],
        "checkpoint": job.get("checkpoint"),
        "error": job.get("error"),
        "resumed_from": job.get("resumed_from"),
        "created_at": job["created_at"].isoformat() if job.get("created_at") else None,
        "updated_at": job["updated_at"].isoformat() if job.get("updated_at") else None,
    }