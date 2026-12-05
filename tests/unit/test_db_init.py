"""Unit tests for the explicit schema init (hepato db init / migrate)."""
from __future__ import annotations

from sqlalchemy import create_engine, inspect

from apps.api.db import init_database


def test_db_init_creates_all_tables(tmp_path):
    url = f"sqlite:///{(tmp_path / 'hepato.db').as_posix()}"
    init_database(url)
    tables = set(inspect(create_engine(url)).get_table_names())
    assert {"jobs", "job_logs", "audits"} <= tables
    assert {"entities", "edges", "provenance"} <= tables


def test_db_init_is_idempotent(tmp_path):
    url = f"sqlite:///{(tmp_path / 'hepato.db').as_posix()}"
    init_database(url)
    init_database(url)  # second run must not raise
    tables = set(inspect(create_engine(url)).get_table_names())
    assert {"jobs", "entities"} <= tables