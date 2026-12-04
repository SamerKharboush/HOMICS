# Worker service image (SPEC v1.2 addendum §2, §4.2). python 3.11 slim + uv.
FROM python:3.11-slim

COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv

WORKDIR /app

# Install dependencies first for layer caching.
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev

# Application code.
COPY packages/ ./packages/
COPY apps/ ./apps/
COPY configs/ ./configs/

ENV PATH="/app/.venv/bin:$PATH"

CMD ["celery", "-A", "apps.workers.celery_app", "worker", "--loglevel=INFO"]