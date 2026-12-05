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

describe("dashboard API proxy path traversal", () => {
  function stubFetch() {
    const fn = vi.fn(
      async (_url: string, _init?: RequestInit) =>
        new Response(JSON.stringify({ ok: true }), {
          status: 200,
          headers: { "content-type": "application/json" },
        }),
    );
    vi.stubGlobal("fetch", fn);
    return fn;
  }

  // Each hostile segment set must 404 without calling fetch, OR (if forwarded)
  // the upstream URL pathname must stay under /api/v1/ or /health/.
  const hostile: Array<[string, string[]]> = [
    ["dot-dot segments", ["api", "v1", "..", "..", "openapi.json"]],
    ["encoded dot-dot", ["api", "v1", "%2e%2e", "%2e%2e", "openapi.json"]],
    ["encoded slash", ["api", "v1", "jobs%2F..%2F..%2Fopenapi.json"]],
    ["encoded backslash", ["api", "v1", "..%5C..%5Copenapi.json"]],
    ["plain traversal", ["api", "v1", "j..", "..", "openapi.json"]],
  ];

  for (const [label, path] of hostile) {
    it(`blocks ${label} from escaping the allow-list`, async () => {
      const fn = stubFetch();
      const res = await GET(req("/api/proxy/" + path.join("/")), {
        params: Promise.resolve({ path }),
      });
      if (fn.mock.calls.length > 0) {
        const upstream = new URL(fn.mock.calls[0][0] as string);
        expect(
          upstream.pathname.startsWith("/api/v1/") ||
            upstream.pathname.startsWith("/health/"),
        ).toBe(true);
      } else {
        expect(res.status).toBe(404);
      }
    });
  }

  it("never forwards the client Authorization header upstream", async () => {
    const fn = stubFetch();
    const r = new NextRequest("http://localhost/api/proxy/api/v1/jobs", {
      headers: { authorization: "Bearer client-secret-token" },
    });
    await GET(r, { params: Promise.resolve({ path: ["api", "v1", "jobs"] }) });
    const sent = new Headers(fn.mock.calls[0][1]?.headers);
    expect(sent.get("authorization")).not.toBe("Bearer client-secret-token");
  });
});