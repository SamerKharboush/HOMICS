# Deployment notes (SPEC v1.2 addendum §5.4).

Research and decision support only. Never diagnosis, prescribing or treatment
selection.

## TLS termination

The platform does **not** terminate TLS itself. The API, dashboard and MLflow
services speak plain HTTP inside the compose network. A TLS-terminating reverse
proxy (e.g. Caddy, Nginx, Traefik, or a cloud load balancer) MUST sit in front
of the dashboard (and any directly exposed API/MLflow port) and is the only
component that holds a certificate. Requirements:

- Terminate TLS at the proxy; forward plain HTTP to the service upstreams.
- Redirect all `http://` to `https://`.
- Set `HSTS`, `X-Content-Type-Options: nosniff`, and a restrictive
  `Content-Security-Policy` at the proxy.
- Do not publish `API_PORT`/`MLFLOW_PORT` to the public internet; expose only
  the proxy. The dashboard's same-origin proxy (`apps/dashboard/app/api/proxy`)
  keeps the API bearer token server-side, so only the dashboard origin needs to
  be reachable.

## No identity provider (IdP)

There is **no external IdP / OIDC / SSO** in this release. Authentication is a
static bearer-token map in `AUTH_TOKENS` (token → `{sub, role, projects}`),
enforced by the API. This is acceptable for a single-tenant research deployment
behind the TLS proxy. A real IdP, per-user accounts, token rotation and RBAC
administration are out of scope here and must be added before any multi-user or
internet-facing use.

## Production baseline

Set `HEPATO_ENV=production`. The API then refuses to start unless:

- `AUTH_TOKENS` is non-empty (no anonymous access),
- `ALLOWED_ORIGINS` is an explicit comma-separated allow-list (not `*`),
- `DATABASE_URL` is a non-sqlite database.

Secrets live in environment variables only; never commit a real `.env`.