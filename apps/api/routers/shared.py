"""Shared routers: health, projects, datasets, evidence, model-cards, audits, reports."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Response

from apps.api.auth import Principal, authenticate, get_settings, require_role
from apps.api.db import JobStore
from apps.api.deps import clamp_limit, get_store
from apps.api.errors import EngineNotAvailable
from apps.api.settings import Settings

router = APIRouter(prefix="/api/v1")


def _research_header(response: Response) -> None:
    response.headers["X-Research-Use-Only"] = "true"


# -- health (no auth) -----------------------------------------------------
health_router = APIRouter()


@health_router.get("/health/live")
def live() -> dict:
    return {"status": "live"}


@health_router.get("/health/ready")
def ready(store: JobStore = Depends(get_store)) -> dict:
    # Ready checks the DB is reachable.
    with store.engine.connect() as conn:
        conn.exec_driver_sql("SELECT 1")
    return {"status": "ready"}


# -- projects -------------------------------------------------------------
@router.get("/projects")
def list_projects(
    principal: Principal = Depends(authenticate),
    cursor: str | None = Query(default=None),
    limit: int | None = Query(default=None),
    settings: Settings = Depends(get_settings),
) -> dict:
    limit = clamp_limit(limit, settings.list_page_default, settings.list_page_max)
    # A principal sees only its own projects (admin sees all configured ones).
    visible = sorted(principal.projects)
    rows = [{"id": p, "name": p} for p in visible]
    offset = _offset(cursor)
    page = rows[offset : offset + limit]
    next_cursor = _next_cursor(offset, len(page), len(rows))
    return {"items": page, "next_cursor": next_cursor}


# -- datasets -------------------------------------------------------------
@router.post("/datasets", status_code=201)
def create_dataset(
    body: dict,
    response: Response,
    principal: Principal = Depends(require_role("researcher", "admin")),
    store: JobStore = Depends(get_store),
) -> dict:
    project_id = body.get("project_id")
    if not project_id:
        raise EngineNotAvailable("dataset registration requires a project", status_code=422,
                                 code="validation_error")
    from apps.api.auth import require_project_access

    require_project_access(project_id, principal)
    store.append_audit(principal.sub, principal.role, project_id, "dataset", "create",
                       details={"name": body.get("name")})
    _research_header(response)
    return {"id": body.get("name"), "project_id": project_id, "registered": True}


@router.get("/datasets")
def list_datasets(
    principal: Principal = Depends(authenticate),
    cursor: str | None = Query(default=None),
    limit: int | None = Query(default=None),
    settings: Settings = Depends(get_settings),
) -> dict:
    # No per-project dataset registry exists yet; this is intentionally empty and
    # therefore leaks no project-owned data. When datasets become project-owned,
    # scope this to principal.projects like /jobs.
    limit = clamp_limit(limit, settings.list_page_default, settings.list_page_max)
    return {"items": [], "next_cursor": None}


# -- evidence (backed by evidencegraph store) ----------------------------
@router.get("/evidence")
def list_evidence(
    response: Response,
    namespace: str | None = Query(default=None),
    q: str | None = Query(default=None),
    cursor: str | None = Query(default=None),
    limit: int | None = Query(default=None),
    principal: Principal = Depends(authenticate),
    settings: Settings = Depends(get_settings),
) -> dict:
    # GLOBAL resource: the evidence graph is a shared, cross-project knowledge
    # layer (addendum §8.6), not project-owned data, so it is not scoped by
    # project. Every authenticated principal may read it.
    limit = clamp_limit(limit, settings.list_page_default, settings.list_page_max)
    graph = _graph(settings)
    data = graph.to_json()
    nodes = data["nodes"]
    if namespace:
        nodes = [n for n in nodes if n["id"].upper().startswith(namespace.upper() + ":")]
    if q:
        ql = q.lower()
        nodes = [n for n in nodes if ql in n["id"].lower()]
    offset = _offset(cursor)
    page = nodes[offset : offset + limit]
    _research_header(response)
    return {"items": page, "next_cursor": _next_cursor(offset, len(page), len(nodes))}


@router.get("/evidence/{entity_id}")
def get_evidence(
    entity_id: str,
    response: Response,
    principal: Principal = Depends(authenticate),
    settings: Settings = Depends(get_settings),
) -> dict:
    graph = _graph(settings)
    data = graph.to_json()
    node = next((n for n in data["nodes"] if n["id"] == entity_id), None)
    edges = [e for e in data["edges"] if e["source"] == entity_id or e["target"] == entity_id]
    _research_header(response)
    return {"node": node, "edges": edges}


# -- model-cards (backed by modelcards loader) ---------------------------
@router.get("/model-cards")
def list_model_cards(
    response: Response,
    cursor: str | None = Query(default=None),
    limit: int | None = Query(default=None),
    principal: Principal = Depends(authenticate),
    settings: Settings = Depends(get_settings),
) -> dict:
    # GLOBAL resource: model cards are read from the repo
    # (experiments/model_cards/), are not project-owned, and are shared across
    # projects, so they are intentionally not project-scoped.
    limit = clamp_limit(limit, settings.list_page_default, settings.list_page_max)
    cards = _load_cards(settings)
    offset = _offset(cursor)
    page = cards[offset : offset + limit]
    _research_header(response)
    return {"items": page, "next_cursor": _next_cursor(offset, len(page), len(cards))}


@router.get("/model-cards/{card_id}")
def get_model_card(
    card_id: str,
    response: Response,
    principal: Principal = Depends(authenticate),
    settings: Settings = Depends(get_settings),
) -> dict:
    from apps.api.errors import NotFound

    for card in _load_cards(settings):
        if card["id"] == card_id:
            _research_header(response)
            return card
    raise NotFound(f"model card {card_id} not found")


# -- audits (admin only) --------------------------------------------------
@router.get("/audits")
def list_audits(
    cursor: str | None = Query(default=None),
    limit: int | None = Query(default=None),
    principal: Principal = Depends(require_role("admin")),
    store: JobStore = Depends(get_store),
    settings: Settings = Depends(get_settings),
) -> dict:
    limit = clamp_limit(limit, settings.list_page_default, settings.list_page_max)
    items, next_cursor = store.list_audits(cursor, limit)
    return {"items": items, "next_cursor": next_cursor}


# -- reports (engine not available) --------------------------------------
@router.get("/reports")
def list_reports(
    principal: Principal = Depends(authenticate),
) -> dict:
    raise EngineNotAvailable("interactive reports engine is not available")


@router.get("/reports/{report_id}")
def get_report(
    report_id: str,
    principal: Principal = Depends(authenticate),
) -> dict:
    raise EngineNotAvailable("interactive reports engine is not available")


# -- experiments / models (engine not available) -------------------------
@router.get("/experiments")
def list_experiments(principal: Principal = Depends(authenticate)) -> dict:
    raise EngineNotAvailable("experiment tracking UI is not available; use MLflow")


@router.get("/models")
def list_models(principal: Principal = Depends(authenticate)) -> dict:
    raise EngineNotAvailable("model registry is not available; see /api/v1/model-cards")


# -- helpers --------------------------------------------------------------
def _graph(settings: Settings):
    from evidencegraph.store import EvidenceGraph

    return EvidenceGraph(settings.database_url)


def _load_cards(settings: Settings) -> list[dict]:
    from pathlib import Path

    from modelcards.card import load_model_card

    cards: list[dict] = []
    directory = Path(settings.model_cards_dir)
    if not directory.exists():
        return cards
    for path in sorted(directory.glob("*.yaml")):
        if path.name == "TEMPLATE.yaml":
            continue
        try:
            card = load_model_card(path)
        except Exception:  # noqa: BLE001 - skip invalid cards in the listing
            continue
        cards.append({"id": f"{card.name}-{card.version}", **card.model_dump()})
    return cards


def _offset(cursor: str | None) -> int:
    from apps.api.db import _decode_cursor

    return _decode_cursor(cursor)


def _next_cursor(offset: int, page_len: int, total: int) -> str | None:
    from apps.api.db import _encode_cursor

    nxt = offset + page_len
    return _encode_cursor(nxt) if nxt < total else None