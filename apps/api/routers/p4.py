"""P4 target-intelligence routers (SPEC §8.1).

Long operations reuse the generic job model (so the §8.5 state machine and J1–J7
apply). Read endpoints whose engine (atlas, target dossiers) is not exposed
in-process return the structured ``engine_not_available`` body.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Header, Response

from apps.api.auth import Principal, authenticate, get_settings, require_project_access
from apps.api.db import JobStore
from apps.api.deps import get_executor, get_store
from apps.api.errors import ApiError, EngineNotAvailable, Forbidden
from apps.api.routers.jobs import (
    _owned_job,
    _public_job,
    _research_header,
    require_idempotency_key,
)
from apps.api.settings import Settings
from apps.workers.executors import Executor

router = APIRouter(prefix="/api/v1")


@router.post("/scrna/datasets", status_code=201)
def scrna_datasets(
    body: dict,
    response: Response,
    principal: Principal = Depends(authenticate),
    store: JobStore = Depends(get_store),
) -> dict:
    if principal.role == "viewer":
        raise Forbidden("viewer role may not register datasets")
    project_id = body.get("project_id")
    if not project_id:
        raise ApiError("project_id is required", code="validation_error", status_code=422)
    require_project_access(project_id, principal)
    store.append_audit(principal.sub, principal.role, project_id, "dataset", "create",
                       details={"name": body.get("name")})
    _research_header(response)
    return {"id": body.get("name"), "project_id": project_id, "registered": True}


@router.post("/scrna/jobs", status_code=201)
def scrna_jobs(
    body: dict,
    response: Response,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    principal: Principal = Depends(authenticate),
    store: JobStore = Depends(get_store),
    executor: Executor = Depends(get_executor),
) -> dict:
    if principal.role == "viewer":
        raise Forbidden("viewer role may not create jobs")
    project_id = body.get("project_id")
    if not project_id:
        raise ApiError("project_id is required", code="validation_error", status_code=422)
    require_project_access(project_id, principal)
    # Default the scRNA job kind to the first P4 stage when unspecified.
    kind = body.get("kind") or "p4.cohort.build"
    require_idempotency_key(idempotency_key)
    params = body.get("params") or {}
    job = store.create_job(project_id, kind, params, idempotency_key=idempotency_key)
    store.append_audit(principal.sub, principal.role, project_id, "job", "submit",
                       resource_id=job["id"], details={"kind": kind, "area": "scrna"})
    executor.submit(job["id"])
    _research_header(response)
    return _public_job(job)


@router.get("/scrna/jobs/{job_id}")
def scrna_job(
    job_id: str,
    response: Response,
    principal: Principal = Depends(authenticate),
    store: JobStore = Depends(get_store),
) -> dict:
    job = _owned_job(store, job_id, principal)
    _research_header(response)
    return _public_job(job)


@router.get("/scrna/cell-types")
def scrna_cell_types(principal: Principal = Depends(authenticate)) -> None:
    raise EngineNotAvailable("cell-type atlas is not available in-process")


@router.get("/scrna/pathways")
def scrna_pathways(principal: Principal = Depends(authenticate)) -> None:
    raise EngineNotAvailable("pathway atlas is not available in-process")


@router.post("/targets/nominate", status_code=201)
def targets_nominate(
    body: dict,
    response: Response,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    principal: Principal = Depends(authenticate),
    store: JobStore = Depends(get_store),
    executor: Executor = Depends(get_executor),
) -> dict:
    if principal.role == "viewer":
        raise Forbidden("viewer role may not create jobs")
    project_id = body.get("project_id")
    if not project_id:
        raise ApiError("project_id is required", code="validation_error", status_code=422)
    require_project_access(project_id, principal)
    kind = body.get("kind") or "p4.rank.run"
    require_idempotency_key(idempotency_key)
    params = body.get("params") or {}
    job = store.create_job(project_id, kind, params, idempotency_key=idempotency_key)
    store.append_audit(principal.sub, principal.role, project_id, "job", "submit",
                       resource_id=job["id"], details={"kind": kind, "area": "targets"})
    executor.submit(job["id"])
    _research_header(response)
    return _public_job(job)


@router.get("/targets/{target_id}")
def target(target_id: str, response: Response,
           principal: Principal = Depends(authenticate)) -> dict:
    _research_header(response)
    raise EngineNotAvailable("target dossier store is not available in-process")


@router.get("/targets/{target_id}/evidence")
def target_evidence(target_id: str, response: Response,
                    principal: Principal = Depends(authenticate),
                    settings: Settings = Depends(get_settings)) -> dict:
    # Evidence edges for a target come from the shared graph; the dossier
    # itself is engine_not_available, but the graph lookup is real.
    from apps.api.routers.shared import _graph

    graph = _graph(settings)
    data = graph.to_json()
    edges = [e for e in data["edges"] if target_id in (e["source"], e["target"])]
    _research_header(response)
    return {"target_id": target_id, "edges": edges}