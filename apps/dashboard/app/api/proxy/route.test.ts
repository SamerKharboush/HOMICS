import { afterEach, describe, expect, it, vi } from "vitest";
import { NextRequest } from "next/server";
import { GET } from "./[...path]/route";

afterEach(() => {
  vi.unstubAllGlobals();
});

function req(path: string) {
  return new NextRequest(`http://localhost${path}`);
}

describe("dashboard API proxy allow-list", () => {
  it("forwards /api/v1/ paths to the API and passes the research header", async () => {
    const fn = vi.fn(
      async (_url: string, _init?: RequestInit) =>
        new Response(JSON.stringify({ ok: true }), {
          status: 200,
          headers: { "content-type": "application/json", "x-research-use-only": "true" },
        }),
    );
    vi.stubGlobal("fetch", fn);
    const res = await GET(req("/api/proxy/api/v1/jobs"), {
      params: Promise.resolve({ path: ["api", "v1", "jobs"] }),
    });
    expect(res.status).toBe(200);
    expect(fn).toHaveBeenCalledOnce();
    expect(fn.mock.calls[0][0] as string).toContain("/api/v1/jobs");
    expect(res.headers.get("x-research-use-only")).toBe("true");
  });

  it("forwards /health/ paths", async () => {
    const fn = vi.fn(async (_url: string, _init?: RequestInit) => new Response("{}", { status: 200 }));
    vi.stubGlobal("fetch", fn);
    const res = await GET(req("/api/proxy/health/live"), {
      params: Promise.resolve({ path: ["health", "live"] }),
    });
    expect(res.status).toBe(200);
    expect(fn.mock.calls[0][0] as string).toContain("/health/live");
  });

  it("404s paths outside the allow-list without calling the API", async () => {
    const fn = vi.fn(async (_url: string, _init?: RequestInit) => new Response("nope", { status: 200 }));
    vi.stubGlobal("fetch", fn);
    const res = await GET(req("/api/proxy/admin/secret"), {
      params: Promise.resolve({ path: ["admin", "secret"] }),
    });
    expect(res.status).toBe(404);
    expect(fn).not.toHaveBeenCalled();
  });
});