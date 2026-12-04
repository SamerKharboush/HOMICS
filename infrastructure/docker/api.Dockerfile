# API service image (SPEC v1.2 addendum §2, §4.2). python 3.11 slim + uv.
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
COPY experiments/ ./experiments/

# Install the project itself into the venv.
RUN uv sync --frozen --no-dev

# Run as a non-root user.
RUN useradd --create-home --uid 10001 appuser \
    && chown -R appuser:appuser /app
USER appuser

ENV PATH="/app/.venv/bin:$PATH"
EXPOSE 8000

HEALTHCHECK --interval=10s --timeout=5s --retries=5 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://localhost:8000/health/live').status==200 else 1)"

CMD ["uvicorn", "apps.api.main:app", "--host", "0.0.0.0", "--port", "8000"]