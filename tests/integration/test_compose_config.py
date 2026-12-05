"""Compose config tests: the api service selects the celery executor.

Parses docker-compose.yml with yaml, substitutes .env.example values into the
api service environment, and feeds it to Settings.from_env.
"""
from __future__ import annotations

import re
from pathlib import Path

import yaml

from apps.api.settings import Settings

REPO_ROOT = Path(__file__).resolve().parents[2]
_VAR = re.compile(r"\$\{([A-Za-z0-9_]+)\}")


def _env_example() -> dict[str, str]:
    values: dict[str, str] = {}
    for line in (REPO_ROOT / ".env.example").read_text("utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        values[key.strip()] = val.strip()
    return values


def _substitute(value: str, env: dict[str, str]) -> str:
    return _VAR.sub(lambda m: env.get(m.group(1), ""), value)


def _api_environment() -> dict[str, str]:
    compose = yaml.safe_load((REPO_ROOT / "docker-compose.yml").read_text("utf-8"))
    env = _env_example()
    raw = compose["services"]["api"]["environment"]
    return {k: _substitute(str(v), env) for k, v in raw.items()}


def test_compose_api_env_selects_celery_executor(monkeypatch):
    api_env = _api_environment()
    for key in list(api_env):
        monkeypatch.setenv(key, api_env[key])
    settings = Settings.from_env()
    assert settings.executor == "celery"
    assert settings.redis_url == "redis://redis:6379/0"


def test_api_and_worker_share_broker(monkeypatch):
    compose = yaml.safe_load((REPO_ROOT / "docker-compose.yml").read_text("utf-8"))
    env = _env_example()
    api_env = {k: _substitute(str(v), env)
               for k, v in compose["services"]["api"]["environment"].items()}
    worker_env = {k: _substitute(str(v), env)
                  for k, v in compose["services"]["worker"]["environment"].items()}
    assert api_env["REDIS_URL"] == worker_env["REDIS_URL"]
    assert api_env["CELERY_BROKER_URL"] == worker_env["CELERY_BROKER_URL"]


def test_api_depends_on_migrate_completion():
    compose = yaml.safe_load((REPO_ROOT / "docker-compose.yml").read_text("utf-8"))
    for service in ("api", "worker"):
        migrate = compose["services"][service]["depends_on"]["migrate"]
        assert migrate["condition"] == "service_completed_successfully"