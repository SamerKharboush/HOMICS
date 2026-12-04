"""Application settings loaded from the environment (addendum §5.4, §8.5).

Secrets come from environment variables only, never a config file or a log line.
The token registry is intentionally simple for now: a JSON object mapping a
bearer token to ``{"sub", "role", "projects"}``. In a real deployment this is a
proper identity provider; here it is configuration so the app is runnable and
testable without one.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]

# Role hierarchy used by the RBAC dependency (addendum §5.4).
ROLES = ("viewer", "researcher", "admin")


def _parse_tokens(raw: str | None) -> dict[str, dict]:
    if not raw:
        return {}
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError("AUTH_TOKENS must be a JSON object")
    return data


def _parse_origins(raw: str | None) -> list[str]:
    if not raw:
        return []
    return [o.strip() for o in raw.split(",") if o.strip()]


@dataclass
class Settings:
    """Runtime configuration for the API application."""

    database_url: str = "sqlite://"
    # token -> {"sub": str, "role": "viewer|researcher|admin", "projects": [str]}
    auth_tokens: dict[str, dict] = field(default_factory=dict)
    redis_url: str | None = None
    executor: str = "synchronous"  # "synchronous" | "celery"
    model_cards_dir: Path = REPO_ROOT / "experiments" / "model_cards"
    # Deployment environment: "development" | "production". In production the app
    # refuses to start without auth tokens, a non-wildcard CORS allow-list and a
    # non-sqlite DATABASE_URL (addendum §5.4).
    hepato_env: str = "development"
    # CORS allow-list (comma-separated origins). Empty -> no cross-origin access
    # (fail closed); the literal "*" enables any origin.
    allowed_origins: list[str] = field(default_factory=list)
    # Pagination DESIGN PARAMETERS (addendum §1.3 J3, §8.5).
    list_page_default: int = 100
    list_page_max: int = 1000
    log_page_default: int = 200
    log_page_max: int = 1000

    @classmethod
    def from_env(cls) -> Settings:
        return cls(
            database_url=os.environ.get("DATABASE_URL", "sqlite://"),
            auth_tokens=_parse_tokens(os.environ.get("AUTH_TOKENS")),
            redis_url=os.environ.get("REDIS_URL"),
            executor=os.environ.get("HEPATO_EXECUTOR", "synchronous"),
            model_cards_dir=Path(
                os.environ.get("HEPATO_MODEL_CARDS_DIR", str(cls.model_cards_dir))
            ),
            hepato_env=os.environ.get("HEPATO_ENV", "development"),
            allowed_origins=_parse_origins(os.environ.get("ALLOWED_ORIGINS")),
        )