"""Bearer-token authentication and RBAC (addendum §5.4).

A token resolves to a :class:`Principal` with a role (``viewer`` | ``researcher``
| ``admin``) and the set of projects it may access. Every resource belongs to a
project; a principal without access to that project receives **404, not 403**
(J7) so resource existence is not leaked across projects.

Role rules:
- ``viewer``    — GET only.
- ``researcher``— may create jobs in its own projects.
- ``admin``     — everything, and the only role that may read the audit log.
"""
from __future__ import annotations

from dataclasses import dataclass

from fastapi import Depends, Request

from apps.api.errors import Forbidden, Unauthorized
from apps.api.settings import ROLES, Settings


@dataclass(frozen=True)
class Principal:
    sub: str
    role: str
    projects: frozenset[str]

    def has_project(self, project_id: str) -> bool:
        return self.role == "admin" or project_id in self.projects


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


def authenticate(request: Request, settings: Settings = Depends(get_settings)) -> Principal:
    header = request.headers.get("authorization", "")
    if not header.lower().startswith("bearer "):
        raise Unauthorized("missing bearer token")
    token = header.split(" ", 1)[1].strip()
    record = settings.auth_tokens.get(token)
    if record is None:
        raise Unauthorized("invalid token")
    role = record.get("role", "viewer")
    if role not in ROLES:
        raise Unauthorized(f"unknown role {role!r}")
    projects = frozenset(record.get("projects", []))
    return Principal(sub=record.get("sub", "unknown"), role=role, projects=projects)


def require_role(*allowed: str):
    """Dependency factory: require the principal's role to be one of ``allowed``."""

    def _dep(principal: Principal = Depends(authenticate)) -> Principal:
        if principal.role not in allowed:
            raise Forbidden(
                f"role {principal.role!r} not permitted; requires one of {list(allowed)}"
            )
        return principal

    return _dep


def require_project_access(project_id: str, principal: Principal) -> None:
    """404 (not 403) when the principal cannot see ``project_id`` (J7)."""
    from apps.api.errors import NotFound

    if not principal.has_project(project_id):
        raise NotFound(f"project {project_id} not found")