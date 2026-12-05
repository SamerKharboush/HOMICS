"""Unit tests for DATABASE_URL normalisation and the psycopg (v3) dialect."""
from __future__ import annotations

from sqlalchemy import create_engine

from apps.api.db import normalise_database_url


def test_postgresql_scheme_is_rewritten_to_psycopg():
    url = "postgresql://u:p@localhost:5432/hepato"
    assert normalise_database_url(url) == "postgresql+psycopg://u:p@localhost:5432/hepato"


def test_already_qualified_url_is_unchanged():
    url = "postgresql+psycopg://u:p@localhost/hepato"
    assert normalise_database_url(url) == url


def test_sqlite_url_is_unchanged():
    assert normalise_database_url("sqlite://") == "sqlite://"
    assert normalise_database_url("sqlite:///./x.db") == "sqlite:///./x.db"


def test_psycopg_dialect_imports_without_connecting():
    # create_engine with a postgresql+psycopg URL must resolve the v3 dialect
    # (proves psycopg[binary] is installed); no connection is opened.
    engine = create_engine(normalise_database_url("postgresql://u:p@localhost/hepato"))
    assert engine.dialect.name == "postgresql"
    assert engine.dialect.driver == "psycopg"