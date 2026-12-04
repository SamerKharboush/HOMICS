# Worker service image (SPEC v1.2 addendum §2, §4.2). python 3.11 slim + uv.
FROM python:3.11-slim

# Pin uv to a version tag (never :latest) for reproducible builds.
COPY --from=ghcr.io/astral-sh/uv:0.13.10 /uv /usr/local/bin/uv

WORKDIR /app

# Install dependencies first for layer caching (project not yet installed).
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

# Application code.
COPY packages/ ./packages/
COPY apps/ ./apps/
COPY configs/ ./configs/

# Install the project itself into the venv.
RUN uv sync --frozen --no-dev

# Run as a non-root user.
RUN useradd --create-home --uid 10001 appuser \
    && chown -R appuser:appuser /app
USER appuser

ENV PATH="/app/.venv/bin:$PATH"

# Same broker/backend the API enqueues to; DATABASE_URL is the API's (compose).
CMD ["celery", "-A", "apps.workers.celery_app", "worker", "--loglevel=INFO"]