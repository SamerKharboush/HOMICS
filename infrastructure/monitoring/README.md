# Monitoring plan (SPEC §8.1 `/health/live` + `/health/ready`; addendum §1.1).

## Health endpoints

Both are required on the API surface and must exist on every long-running
service. They are separate on purpose:

- **`/health/live`** — liveness. Returns 200 as long as the process is up.
  No downstream calls. A failure here lets the orchestrator restart the
  container.
- **`/health/ready`** — readiness. Returns 200 only when the service can serve
  traffic: database reachable, Redis reachable, MLflow tracking reachable. A
  failure here removes the instance from the load-balanced pool without
  restarting it.

Each returns a small JSON body with the checked dependency and its status, and
an overall `status` field (`ok` / `degraded` / `fail`).

## Metrics

- RED metrics per service: request **rate**, **errors**, **duration**.
- Job metrics (addendum §1.3): `state` transitions (queued/running/succeeded/
  failed/cancelled), `progress` monotonicity, queue depth, cancel/resume counts.
- Worker metrics: tasks processed, task failures, active connections.
- Engine metrics are logged to MLflow, not to the metrics backend; the metrics
  plane carries platform health, the experiment plane carries results.

## Storage

Metrics are scrapped from `/metrics` (Prometheus format) once the exporter
lands with the API in M7. Dashboards and alerts are configured there; this
document is the contract, not the implementation.