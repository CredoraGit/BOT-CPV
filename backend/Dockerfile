FROM python:3.12-slim AS base
COPY --from=ghcr.io/astral-sh/uv:0.13 /uv /bin/uv
WORKDIR /srv
ENV UV_LINK_MODE=copy UV_PROJECT_ENVIRONMENT=/opt/venv PATH="/opt/venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-cache

# Used only to run the automated tests.
FROM base AS test
RUN uv sync --frozen --no-cache
COPY . .
CMD ["sh", "-c", "ruff check . && ruff format --check . && pytest -q -p no:cacheprovider"]

# Practice DNC, bot and email services. Never part of the app image.
FROM base AS mocks
COPY mocks ./mocks
RUN useradd --system --no-create-home cpv
USER cpv
CMD ["uvicorn", "mocks.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]

FROM base AS app
COPY app ./app
COPY alembic ./alembic
RUN useradd --system --no-create-home cpv
USER cpv
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
