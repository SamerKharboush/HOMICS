"""P6 multimodal HCC risk routers (SPEC §8.1 + addendum §8.5 addition).

Cohort/audit/job creation reuse the generic job model; the P6 engine is not
available in-process, so handlers fail with ``engine_not_available`` and read
endpoints return the structured 501 body. ``GET /hcc/models/{id}`` is the
addendum §8.5 addition.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Header, Response

from apps.api.auth import Principal, authenticate, require_project_access
from apps.api.db import JobStore
from apps.api.deps import get_executor, get_store
from apps.api.errors import ApiError, EngineNotAvailable, Forbidden
from apps.api.routers.jobs import _public_job, _research_header, require_idempotency_key
from apps.workers.executors import Executor

router = APIRouter(prefix="/api/v1")


def _create_job(body: dict, default_kind: str, area: str, principal: Principal,
                store: JobStore, executor: Executor, idempotency_key: str | None) -> dict:
    if principal.role == "viewer":
        raise Forbidden("viewer role may not create jobs")
    project_id = body.get("project_id")
    if not project_id:
        raise ApiError("project_id is required", code="validation_error", status_code=422)
    require_project_access(project_id, principal)
    kind = body.get("kind") or default_kind
    require_idempotency_key(idempotency_key)
    job = store.create_job(project_id, kind, body.get("params") or {},
                           idempotency_key=idempotency_key)
    store.append_audit(principal.sub, principal.role, project_id, "job", "submit",
                       resource_id=job["id"], details={"kind": kind, "area": area})
    executor.submit(job["id"])
    return _public_job(job)


@router.post("/hcc/cohorts", status_code=201)
def hcc_cohorts(body: dict, response: Response,
                principal: Principal = Depends(authenticate),
                store: JobStore = Depends(get_store)) -> dict:
    if principal.role == "viewer":
        raise Forbidden("viewer role may not create cohorts")
    project_id = body.get("project_id")
    if not project_id:
        raise ApiError("project_id is required", code="validation_error", status_code=422)
    require_project_access(project_id, principal)
    store.append_audit(principal.sub, principal.role, project_id, "hcc_cohort", "create",
                       details={"name": body.get("name")})
    _research_header(response)
    return {"id": body.get("name"), "project_id": project_id, "registered": True,
            "engine": "hcc"}


@router.post("/hcc/cohort-audit", status_code=201)
def hcc_cohort_audit(body: dict, response: Response,
                     idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
                     principal: Principal = Depends(authenticate),
                     store: JobStore = Depends(get_store),
                     executor: Executor = Depends(get_executor)) -> dict:
    job = _create_job(body, "p6.cohort.audit", "hcc_audit", principal, store, executor,
                      idempotency_key)
    _research_header(response)
    return job


@router.post("/hcc/imaging/jobs", status_code=201)
def hcc_imaging_jobs(body: dict, response: Response,
                     idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
                     principal: Principal = Depends(authenticate),
                     store: JobStore = Depends(get_store),
                     executor: Executor = Depends(get_executor)) -> dict:
    job = _create_job(body, "p6.imaging.run", "hcc_imaging", principal, store, executor,
                      idempotency_key)
    _research_header(response)
    return job


@router.post("/hcc/transcriptomics/jobs", status_code=201)
def hcc_transcriptomics_jobs(body: dict, response: Response,
                             idempotency_key: str | None = Header(default=None,
                                                                  alias="Idempotency-Key"),
                             principal: Principal = Depends(authenticate),
                             store: JobStore = Depends(get_store),
                             executor: Executor = Depends(get_executor)) -> dict:
    job = _create_job(body, "p6.transcriptomics.run", "hcc_transcriptomics", principal,
                      store, executor, idempotency_key)
    _research_header(response)
    return job


@router.post("/hcc/models/train", status_code=201)
def hcc_models_train(body: dict, response: Response,
                     idempotency_key: str | None = Header(default=None,
                                                          alias="Idempotency-Key"),
                     principal: Principal = Depends(authenticate),
                     store: JobStore = Depends(get_store),
                     executor: Executor = Depends(get_executor)) -> dict:
    job = _create_job(body, "p6.models.train", "hcc_models", principal, store, executor,
                      idempotency_key)
    _research_header(response)
    return job


@router.get("/hcc/validation/{validation_id}")
def hcc_validation(validation_id: str, response: Response,
                   principal: Principal = Depends(authenticate)) -> dict:
    raise EngineNotAvailable("HCC validation engine is not available",
                            details={"id": validation_id})


@router.get("/hcc/risk-reports/{report_id}")
def hcc_risk_reports(report_id: str, response: Response,
                     principal: Principal = Depends(authenticate)) -> dict:
    raise EngineNotAvailable("HCC risk-report engine is not available",
                            details={"id": report_id})


@router.get("/hcc/models/{model_id}")
def hcc_models(model_id: str, response: Response,
               principal: Principal = Depends(authenticate)) -> dict:
    # Addendum §8.5 addition. The model registry is not implemented; model cards
    # are the available substitute at /api/v1/model-cards.
    raise EngineNotAvailable("HCC model registry is not available; see /api/v1/model-cards",
                            details={"id": model_id})