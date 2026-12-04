# MLflow tracking server (SPEC v1.2 addendum §2, §8; SPEC §8 "mandatory for
# every number").
#
# Runs as the `mlflow` service in docker-compose.yml: backend store is PostgreSQL,
# artifact root is the MinIO bucket. Every metric reported in a comparison or a
# model card must trace to a run logged here (model card `mlflow_run_id`).
#
# Local (no docker): `mlflow server --backend-store-uri sqlite:///mlflow.db
# --default-artifact-root ./mlruns`. The CLI defaults to `./mlruns`
# (see omicsops.cli._mlflow_kwargs).
#
# The local `./mlruns` file store needs `MLFLOW_ALLOW_FILE_STORE=true` (MLflow's
# file store is in maintenance mode); library code never sets this — callers/tests do.
#
# The bucket must exist before first use; create it once:
#   mc alias set local http://localhost:9000 <MINIO_ROOT_USER> <MINIO_ROOT_PASSWORD>
#   mc mb local/${MLFLOW_BUCKET}