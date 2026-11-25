"""Tests for ticket 02 — download, resume, checksum idempotency, verify.

Uses a local http.server (no external network) so it runs by default.
"""
from __future__ import annotations

import hashlib
import http.server
import threading

import pandas as pd
import pytest
from omicsops.ingestion import download as dl


@pytest.fixture
def http_server(tmp_path):
    """Serve a directory of files over localhost; monkeypatch file_url to it."""
    served = tmp_path / "served"
    served.mkdir()
    (served / "a.txt").write_bytes(b"hello world" * 1000)
    (served / "b.bin").write_bytes(bytes(range(256)) * 500)

    handler = lambda *a, **k: http.server.SimpleHTTPRequestHandler(  # noqa: E731
        *a, directory=str(served), **k
    )
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    port = srv.server_address[1]
    yield f"http://127.0.0.1:{port}"
    srv.shutdown()


def test_file_url_builds_geo_path():
    url = dl.file_url("GSE151530", "GSE151530_matrix.mtx.gz")
    assert url.endswith("/GSE151nnn/GSE151530/suppl/GSE151530_matrix.mtx.gz")


def test_file_url_unknown_accession_raises():
    with pytest.raises(ValueError):
        dl.file_url("GSE000000", "x.gz")


def test_fetch_downloads_and_records_checksum(http_server, tmp_path, monkeypatch):
    monkeypatch.setattr(dl, "file_url", lambda acc, fn: f"{http_server}/{fn}")
    raw = tmp_path / "raw"
    res = dl.fetch_file("TEST", "a.txt", raw_dir=raw)
    assert res.downloaded is True
    assert res.sha256 == hashlib.sha256((raw / "TEST" / "a.txt").read_bytes()).hexdigest()
    assert res.bytes == (raw / "TEST" / "a.txt").stat().st_size


def test_fetch_is_idempotent(http_server, tmp_path, monkeypatch):
    monkeypatch.setattr(dl, "file_url", lambda acc, fn: f"{http_server}/{fn}")
    raw = tmp_path / "raw"
    r1 = dl.fetch_file("TEST", "a.txt", raw_dir=raw)
    r2 = dl.fetch_file("TEST", "a.txt", raw_dir=raw)
    assert r1.downloaded is True
    assert r2.downloaded is False  # skipped on re-run
    assert r1.sha256 == r2.sha256


def test_checksums_csv_upsert_and_verify(http_server, tmp_path, monkeypatch):
    monkeypatch.setattr(dl, "file_url", lambda acc, fn: f"{http_server}/{fn}")
    raw = tmp_path / "raw"
    csv = tmp_path / "checksums.csv"
    r = dl.fetch_file("TEST", "a.txt", raw_dir=raw)
    dl.update_checksums([r], csv_path=csv)
    df = pd.read_csv(csv)
    assert list(df.columns) == dl.CHECKSUM_COLUMNS
    assert len(df) == 1
    # verify passes
    dl.verify_checksums(raw_dir=raw, csv_path=csv)
    # tamper -> verify raises
    (raw / "TEST" / "a.txt").write_bytes(b"corrupted")
    with pytest.raises(ValueError, match="mismatch"):
        dl.verify_checksums(raw_dir=raw, csv_path=csv)


def test_checksum_mismatch_on_expected(http_server, tmp_path, monkeypatch):
    monkeypatch.setattr(dl, "file_url", lambda acc, fn: f"{http_server}/{fn}")
    raw = tmp_path / "raw"
    with pytest.raises(ValueError, match="checksum mismatch"):
        dl.fetch_file("TEST", "a.txt", raw_dir=raw, expected_sha256="deadbeef")