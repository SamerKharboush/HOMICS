"""Stress tests (Part C): concurrency, idempotency, cancel races, log paging,
cross-project isolation, hostile input, throughput.

In-process TestClient over a FILE SQLite DB with the threaded (synchronous)
executor. Marked ``stress`` (excluded by default).
"""
from __future__ import annotations

import statistics
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest

from tests.stress.conftest import ADMIN, OUTSIDER, RESEARCHER

pytestmark = pytest.mark.stress


def _post(stress, token, kind, params=None, key=None, project="p1"):
    key = key or uuid.uuid4().hex
    return stress.client.post(
        "/api/v1/jobs",
        json={"project_id": project, "kind": kind, "params": params or {}},
        headers={**stress.h(token), "Idempotency-Key": key},
    )


def test_200_concurrent_posts_50_keys(stress):
    """200 POSTs across 20 threads, 50 keys each repeated 4x -> 50 jobs, no 500s."""
    keys = [f"key-{i}" for i in range(50)]
    assignments = keys * 4  # 200 submissions
    assert len(assignments) == 200

    results: list[tuple[str, int, str]] = []
    lock = threading.Lock()

    def worker(key: str):
        r = _post(stress, RESEARCHER, "stress.instant", key=key)
        with lock:
            results.append((key, r.status_code, r.json().get("id", "")))

    with ThreadPoolExecutor(max_workers=20) as ex:
        list(ex.map(worker, assignments))

    # No 500s.
    assert all(code != 500 for _, code, _ in results), [r for r in results if r[1] == 500]
    assert all(code == 201 for _, code, _ in results), set(c for _, c, _ in results)
    # Each key maps to exactly one job id; 50 distinct jobs.
    by_key: dict[str, set[str]] = {}
    for key, _, jid in results:
        by_key.setdefault(key, set()).add(jid)
    assert len(by_key) == 50
    assert all(len(ids) == 1 for ids in by_key.values()), by_key


def test_cancel_race_single_cancelled(stress):
    """10 threads cancel the same running job -> one cancelled, all 200/409, monotonic."""
    r = _post(stress, ADMIN, "stress.slow", key="cancel-race")
    assert r.status_code == 201, r.text
    job_id = r.json()["id"]
    assert stress.slow_started.wait(timeout=10), "handler never started"

    barrier = threading.Barrier(10)
    codes: list[int] = []
    lock = threading.Lock()

    def cancel(_):
        barrier.wait()
        resp = stress.client.post(f"/api/v1/jobs/{job_id}/cancel",
                                  headers=stress.h(ADMIN))
        with lock:
            codes.append(resp.status_code)

    with ThreadPoolExecutor(max_workers=10) as ex:
        list(ex.map(cancel, range(10)))

    assert all(c in (200, 409) for c in codes), codes
    # Release the handler so it observes the cancel and lands cancelled.
    stress.slow_release.set()
    deadline = time.time() + 10
    while time.time() < deadline:
        job = stress.client.get(f"/api/v1/jobs/{job_id}",
                                headers=stress.h(ADMIN)).json()
        if job["state"] in ("cancelled", "succeeded", "failed"):
            break
        time.sleep(0.05)
    assert job["state"] == "cancelled", job
    # J2: progress monotonic (50 -> never decreases).
    assert job["progress"] >= 50


def test_10k_logs_paged_in_order(stress):
    """10k log lines paged at limit=max; each line once, in order; timed."""
    store = stress.client.app.state.appstate.store
    r = _post(stress, ADMIN, "stress.instant", key="logs-10k")
    job_id = r.json()["id"]
    for i in range(10000):
        store.append_log(job_id, f"line-{i}")

    start = time.time()
    seen: list[int] = []
    cursor = None
    while True:
        url = f"/api/v1/jobs/{job_id}/logs?limit=1000"
        if cursor:
            url += f"&cursor={cursor}"
        page = stress.client.get(url, headers=stress.h(ADMIN)).json()
        for item in page["items"]:
            seen.append(item["seq"])
        cursor = page["next_cursor"]
        if not cursor:
            break
    elapsed = time.time() - start

    assert seen == list(range(10000)), (len(seen), seen[:5], seen[-5:])
    print(f"10k logs paged in {elapsed:.2f}s")


def test_cross_project_isolation_fuzz(stress):
    """A p2-only token gets 404 on every p1 job route (J7)."""
    r = _post(stress, RESEARCHER, "stress.instant", key="iso", project="p1")
    job_id = r.json()["id"]
    routes = [
        ("GET", f"/api/v1/jobs/{job_id}"),
        ("GET", f"/api/v1/jobs/{job_id}/logs"),
        ("GET", f"/api/v1/jobs/{job_id}/error"),
        ("POST", f"/api/v1/jobs/{job_id}/cancel"),
        ("POST", f"/api/v1/jobs/{job_id}/resume"),
    ]
    for method, path in routes:
        resp = stress.client.request(method, path, headers=stress.h(OUTSIDER))
        assert resp.status_code == 404, (method, path, resp.status_code, resp.text)
        body = resp.json()
        assert "error" in body, body


def test_hostile_input_never_500(stress):
    """Hostile params/pagination -> structured 4xx or success, never 500."""
    # 1MB params.
    big = "x" * (1024 * 1024)
    r = _post(stress, RESEARCHER, "stress.instant", params={"blob": big})
    assert r.status_code != 500, r.text
    assert r.status_code in (201, 400, 413, 422), r.status_code

    # Deep JSON beyond the param-depth guard -> structured 422, never 500.
    deep = cur = {}
    for _ in range(200):
        cur["n"] = {}
        cur = cur["n"]
    r = _post(stress, RESEARCHER, "stress.instant", params=deep)
    assert r.status_code != 500, ("deep", r.status_code, r.text[:200])
    assert r.status_code == 422, (r.status_code, r.text[:200])
    assert "error" in r.json()

    # Unicode / NUL / SQL-ish strings.
    weird = {"s": "héllo\u0000world'; DROP TABLE jobs;--", "emoji": "🔬"}
    r = _post(stress, RESEARCHER, "stress.instant", params=weird)
    assert r.status_code != 500, r.text
    assert r.status_code in (201, 400, 422), r.status_code

    # Negative / huge limit -> clamped, never 500.
    for lim in (-5, 0, 10**9):
        resp = stress.client.get(f"/api/v1/jobs?limit={lim}",
                                 headers=stress.h(ADMIN))
        assert resp.status_code == 200, (lim, resp.status_code)
        assert len(resp.json()["items"]) <= 1000

    # Garbage cursor -> structured 409 (Conflict), never 500.
    resp = stress.client.get("/api/v1/jobs?cursor=@@notbase64@@",
                             headers=stress.h(ADMIN))
    assert resp.status_code == 409, resp.text
    assert "error" in resp.json()


def test_throughput_500_gets(stress):
    """500 sequential GET job -> report p50/p95 latency."""
    r = _post(stress, ADMIN, "stress.instant", key="tp")
    job_id = r.json()["id"]
    # Wait terminal.
    deadline = time.time() + 10
    while time.time() < deadline:
        if stress.client.get(f"/api/v1/jobs/{job_id}",
                             headers=stress.h(ADMIN)).json()["state"] == "succeeded":
            break
        time.sleep(0.02)

    lat = []
    for _ in range(500):
        t = time.time()
        resp = stress.client.get(f"/api/v1/jobs/{job_id}", headers=stress.h(ADMIN))
        lat.append((time.time() - t) * 1000)
        assert resp.status_code == 200
    lat.sort()
    p50 = statistics.median(lat)
    p95 = lat[int(len(lat) * 0.95)]
    print(f"500 GET job: p50={p50:.2f}ms p95={p95:.2f}ms")
    assert p95 < 2000  # generous ceiling; catches gross regressions