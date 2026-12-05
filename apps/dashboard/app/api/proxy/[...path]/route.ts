// Same-origin proxy to the FastAPI (addendum §5.4).
//
// The browser only ever talks to this route; the API bearer token lives on the
// server as API_TOKEN and is injected here, so it never reaches the client
// bundle. Only /api/v1/ and /health/ are forwarded — anything else is 404.
import { NextRequest, NextResponse } from "next/server";

const API_BASE = (process.env.API_BASE ?? "http://localhost:8000").replace(/\/$/, "");
const API_TOKEN = process.env.API_TOKEN ?? "";

const FORWARDED = ["/api/v1/", "/health/"];

function notFound() {
  return new NextResponse(
    JSON.stringify({
      error: { code: "not_found", message: "path not proxied", details: {} },
    }),
    { status: 404, headers: { "content-type": "application/json" } },
  );
}

async function proxy(
  req: NextRequest,
  { params }: { params: Promise<{ path: string[] }> },
): Promise<NextResponse> {
  const { path } = await params;
  // Reject path traversal and encoded separators in any segment (after Next
  // decodes the catch-all). A segment that decodes to "."/".." or contains a
  // slash/backslash could escape the allow-listed prefix once the upstream URL
  // is resolved.
  for (const seg of path) {
    let decoded: string;
    try {
      decoded = decodeURIComponent(seg);
    } catch {
      return notFound();
    }
    if (
      decoded === "." ||
      decoded === ".." ||
      decoded.includes("/") ||
      decoded.includes("\\")
    ) {
      return notFound();
    }
  }
  const target = "/" + path.join("/");
  if (!FORWARDED.some((p) => target.startsWith(p))) return notFound();

  const headers = new Headers();
  if (API_TOKEN) headers.set("authorization", `Bearer ${API_TOKEN}`);
  const hasBody = req.method !== "GET" && req.method !== "HEAD";
  if (hasBody) headers.set("content-type", "application/json");

  // Resolve against the API base and re-check the final pathname, so even a
  // traversal that slipped past the segment guard cannot leave the allow-list.
  const url = new URL(`${target}${new URL(req.url).search}`, API_BASE);
  if (!FORWARDED.some((p) => url.pathname.startsWith(p))) return notFound();

  const upstream = await fetch(url.toString(), {
    method: req.method,
    headers,
    body: hasBody ? await req.text() : undefined,
  });

  const out = new NextResponse(upstream.body, { status: upstream.status });
  const research = upstream.headers.get("x-research-use-only");
  if (research) out.headers.set("x-research-use-only", research);
  const ct = upstream.headers.get("content-type");
  if (ct) out.headers.set("content-type", ct);
  return out;
}

export { proxy as GET, proxy as POST, proxy as PUT, proxy as PATCH, proxy as DELETE };