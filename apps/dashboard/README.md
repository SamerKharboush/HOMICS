# HepatoOmics Research Dashboard

Next.js (App Router, TypeScript strict) dashboard over the FastAPI app in
`apps/api`. Six workspaces (Atlas, Targets, PGx, Adverse Events, HCC Risk,
Evidence) plus shared Jobs and Model Cards.

Research and decision support only. Never for diagnosis, prescribing or
treatment selection.

## Run against the API

1. Start the API from the repo root:

   ```bash
   uv run uvicorn apps.api.main:app --reload --port 8000
   ```

   The API reads `AUTH_TOKENS` (JSON object mapping a bearer token to
   `{sub, role, projects}`) and optional `ALLOWED_ORIGINS` (comma-separated
   CORS allow-list; defaults to `*` for local dev).

2. Configure and run the dashboard:

   ```bash
   cd apps/dashboard
   npm install
   NEXT_PUBLIC_API_BASE=http://localhost:8000 \
   NEXT_PUBLIC_API_TOKEN=<your-token> \
   npm run dev
   ```

   Open http://localhost:3000.

   `NEXT_PUBLIC_API_BASE` defaults to `http://localhost:8000`.
   `NEXT_PUBLIC_API_TOKEN` is sent as the bearer token; if unset, requests are
   unauthenticated (the API will answer 401).

## Scripts

- `npm run dev` — dev server
- `npm run build` — production build
- `npm run lint` — Next lint
- `npm test` — Vitest (add `-- --run` for a single non-watch pass)

## Notes

- Workspaces whose engine endpoint returns `501 engine_not_available` render an
  "Engine not available yet" state instead of crashing.
- A persistent banner on every page carries the research-only disclaimer.