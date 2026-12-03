# FlowOps backend image: one image for the API, the worker and the one-shot migrate/seed job.
# Build from the repository root:  docker build -f backend/Dockerfile .
# (It needs pyproject.toml/uv.lock plus config/ and benchmark/ data, which live outside backend/.)

FROM python:3.15-slim AS builder
COPY --from=ghcr.io/astral-sh/uv:0.13.7 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/app/.venv
WORKDIR /app
COPY pyproject.toml uv.lock README.md ./
# Dependencies only, exactly as locked; the app itself runs from source via PYTHONPATH.
RUN uv sync --frozen --no-dev --all-extras --no-install-project

FROM python:3.15-slim AS runtime
RUN useradd --create-home --uid 10001 flowops
WORKDIR /app
COPY --from=builder /app/.venv /app/.venv
COPY alembic.ini ./
COPY config ./config
COPY benchmark/datasets ./benchmark/datasets
COPY benchmark/scenarios ./benchmark/scenarios
COPY benchmark/reports ./benchmark/reports
COPY backend/app ./backend/app
COPY backend/migrations ./backend/migrations
ENV PATH=/app/.venv/bin:$PATH PYTHONPATH=/app/backend \
    PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
USER flowops
WORKDIR /app/backend
EXPOSE 8000
CMD ["uvicorn", "app.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
