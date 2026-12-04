import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError, api, isEngineNotAvailable } from "./api";

afterEach(() => {
  vi.unstubAllGlobals();
});

function mockFetch(status: number, body: unknown) {
  const fn = vi.fn(
    async (_url: RequestInfo, _init?: RequestInit) =>
      new Response(JSON.stringify(body), {
        status,
        headers: { "content-type": "application/json" },
      }),
  );
  vi.stubGlobal("fetch", fn);
  return fn;
}

describe("api client error-envelope parsing", () => {
  it("parses the structured error envelope into ApiError", async () => {
    mockFetch(404, {
      error: { code: "not_found", message: "job x not found", details: { id: "x" } },
    });
    await expect(api.job("x")).rejects.toMatchObject({
      status: 404,
      code: "not_found",
      message: "job x not found",
    });
  });

  it("detects a 501 engine_not_available envelope", async () => {
    mockFetch(501, {
      error: { code: "engine_not_available", message: "nope", details: {} },
    });
    const err = await api.pgxAlleles().catch((e) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect(isEngineNotAvailable(err)).toBe(true);
  });

  it("falls back to a synthetic envelope on a non-JSON error body", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => new Response("boom", { status: 500 })),
    );
    await expect(api.job("x")).rejects.toMatchObject({ status: 500, code: "http_error" });
  });

  it("returns parsed JSON on success", async () => {
    mockFetch(200, { id: "job_1", state: "queued", progress: 0, stage: "queued" });
    await expect(api.job("job_1")).resolves.toMatchObject({ id: "job_1" });
  });

  it("routes through the same-origin proxy with no client token", async () => {
    const fn = vi.fn(async (_url: RequestInfo, _init?: RequestInit) =>
      new Response(JSON.stringify({ items: [], next_cursor: null }), {
        status: 200,
        headers: { "content-type": "application/json" },
      }),
    );
    vi.stubGlobal("fetch", fn);
    await api.jobs();
    const call = fn.mock.calls[0][0] as string;
    const init = fn.mock.calls[0][1] as RequestInit;
    const headers = new Headers(init.headers);
    // Same-origin proxy path; the bearer token is injected server-side, never here.
    expect(call).toContain("/api/proxy/api/v1/jobs");
    expect(headers.get("authorization")).toBeNull();
    expect(headers.get("content-type")).toBeNull(); // GET has no body
  });

  it("defaults a fresh Idempotency-Key UUID on createJob", async () => {
    const fn = mockFetch(201, { id: "job_1", state: "queued" });
    await api.createJob({ project_id: "p1", kind: "p4.rank.run" });
    const init = fn.mock.calls[0][1] as RequestInit;
    const headers = new Headers(init.headers);
    const key = headers.get("idempotency-key");
    expect(key).toMatch(/^[0-9a-f-]{36}$/);
  });
});