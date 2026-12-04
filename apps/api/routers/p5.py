"""P5 pharmacogenomics routers (SPEC §8.1 + addendum §8.5 additions).

Cohort/job creation reuse the generic job model; the P5 engine is not available
in-process, so handlers fail with ``engine_not_available`` and read endpoints
return the structured 501 body. ``GET /pgx/drug-evidence/{id}`` is the addendum
§8.5 addition.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Header, Response

from apps.api.auth import Principal, authenticate, require_project_access
from apps.api.db import JobStore
from apps.api.deps import get_executor, get_store
from apps.api.errors import ApiError, EngineNotAvailable, Forbidden
from apps.api.routers.jobs import (
    _owned_job,
    _public_job,
    _research_header,
    require_idempotency_key,
)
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


@router.post("/pgx/cohorts", status_code=201)
def pgx_cohorts(body: dict, response: Response,
                principal: Principal = Depends(authenticate),
                store: JobStore = Depends(get_store)) -> dict:
    if principal.role == "viewer":
        raise Forbidden("viewer role may not create cohorts")
    project_id = body.get("project_id")
    if not project_id:
        raise ApiError("project_id is required", code="validation_error", status_code=422)
    require_project_access(project_id, principal)
    store.append_audit(principal.sub, principal.role, project_id, "pgx_cohort", "create",
                       details={"name": body.get("name")})
    _research_header(response)
    return {"id": body.get("name"), "project_id": project_id, "registered": True,
            "engine": "pgx"}


@router.post("/pgx/jobs", status_code=201)
def pgx_jobs(body: dict, response: Response,
             idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
             principal: Principal = Depends(authenticate),
             store: JobStore = Depends(get_store),
             executor: Executor = Depends(get_executor)) -> dict:
    job = _create_job(body, "p5.call.run", "pgx", principal, store, executor, idempotency_key)
    _research_header(response)
    return job


@router.post("/pgx/nlp/jobs", status_code=201)
def pgx_nlp_jobs(body: dict, response: Response,
                 idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
                 principal: Principal = Depends(authenticate),
                 store: JobStore = Depends(get_store),
                 executor: Executor = Depends(get_executor)) -> dict:
    job = _create_job(body, "p5.nlp.run", "pgx_nlp", principal, store, executor, idempotency_key)
    _research_header(response)
    return job


@router.get("/pgx/jobs/{job_id}")
def pgx_job(job_id: str, response: Response,
            principal: Principal = Depends(authenticate),
            store: JobStore = Depends(get_store)) -> dict:
    # Addendum §1.1 lists GET /pgx/jobs/{id}; reuse the generic job lookup with
    # project ownership (J7: cross-project -> 404).
    job = _owned_job(store, job_id, principal)
    _research_header(response)
    return _public_job(job)


@router.get("/pgx/alleles")
def pgx_alleles(principal: Principal = Depends(authenticate)) -> None:
    raise EngineNotAvailable("PGx allele engine is not available")


@router.get("/pgx/diplotypes/{gene}")
def pgx_diplotypes(gene: str, principal: Principal = Depends(authenticate)) -> None:
    raise EngineNotAvailable("PGx diplotype engine is not available")


@router.get("/pgx/phenotypes")
def pgx_phenotypes(principal: Principal = Depends(authenticate)) -> None:
    raise EngineNotAvailable("PGx phenotype engine is not available")


@router.get("/pgx/population-summary")
def pgx_population_summary(principal: Principal = Depends(authenticate)) -> None:
    raise EngineNotAvailable("PGx population engine is not available")


@router.get("/pgx/adverse-events")
def pgx_adverse_events(principal: Principal = Depends(authenticate)) -> None:
    raise EngineNotAvailable("pharmacovigilance engine is not available")


@router.get("/pgx/drug-evidence/{evidence_id}")
def pgx_drug_evidence(evidence_id: str, response: Response,
                      principal: Principal = Depends(authenticate)) -> dict:
    # Addendum §8.5 addition. The PGx drug-evidence engine is not implemented
    # yet; return the structured 501 body.
    raise EngineNotAvailable("drug-evidence engine is not available",
                            details={"id": evidence_id})