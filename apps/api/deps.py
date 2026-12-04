"""Shared request dependencies: store, executor, registry, pagination params."""
from __future__ import annotations

from dataclasses import dataclass

from fastapi import Request

from apps.api.db import JobStore
from apps.api.settings import Settings
from apps.workers.executors import Executor
from apps.workers.registry import HandlerRegistry


@dataclass
class AppState:
    settings: Settings
    store: JobStore
    executor: Executor
    registry: HandlerRegistry


def get_state(request: Request) -> AppState:
    return request.app.state.appstate


def get_store(request: Request) -> JobStore:
    return request.app.state.appstate.store


def get_executor(request: Request) -> Executor:
    return request.app.state.appstate.executor


def get_registry(request: Request) -> HandlerRegistry:
    return request.app.state.appstate.registry


def clamp_limit(limit: int | None, default: int, maximum: int) -> int:
    if limit is None:
        return default
    return max(1, min(limit, maximum))