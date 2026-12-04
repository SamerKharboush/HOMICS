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
   CORS allow-list; unset fails closed to no cross-origin access, the literal
   `*` enables any origin). Set `HEPATO_ENV=production` to enforce the §5.4
   security baseline (auth tokens, explicit CORS allow-list, non-sqlite DB).

2. Configure and run the dashboard:

   ```bash
   cd apps/dashboard
   npm install
   API_BASE=http://localhost:8000 \
   API_TOKEN=<your-token> \
   npm run dev
   ```

   Open http://localhost:3000.

   The browser never holds the token. All requests go through the same-origin
   proxy `app/api/proxy/[...path]`, which injects `API_TOKEN` as the bearer
   token server-side and only forwards `/api/v1/` and `/health/` (anything
   else is 404). `API_BASE` defaults to `http://localhost:8000`; if `API_TOKEN`
   is unset the proxied requests are unauthenticated (the API answers 401).

## Scripts

- `npm run dev` — dev server
- `npm run build` — production build
- `npm run lint` — Next lint
- `npm test` — Vitest (add `-- --run` for a single non-watch pass)

## Notes

- Workspaces whose engine endpoint returns `501 engine_not_available` render an
  "Engine not available yet" state instead of crashing.
- A persistent banner on every page carries the research-only disclaimer.