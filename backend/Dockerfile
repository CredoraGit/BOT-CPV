FROM python:3.12-slim AS base
COPY --from=ghcr.io/astral-sh/uv:0.13 /uv /bin/uv
WORKDIR /srv
ENV UV_LINK_MODE=copy UV_PROJECT_ENVIRONMENT=/opt/venv PATH="/opt/venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-cache

# The same PostgreSQL version as the database server, and GnuPG to encrypt the files.
# Over https: some networks change files that are downloaded over http.
FROM base AS database-tools
RUN sed -i 's|http://|https://|' /etc/apt/sources.list.d/debian.sources \
    && printf 'Acquire::Retries "5";\nAcquire::https::Timeout "15";\nAcquire::https::Pipeline-Depth "0";\n' \
        > /etc/apt/apt.conf.d/80-slow-network \
    && apt-get update && apt-get install -y --no-install-recommends postgresql-client-17 gnupg \
    && rm -rf /var/lib/apt/lists/*

# Used only to run the automated tests.
FROM database-tools AS test
RUN uv sync --frozen --no-cache
COPY . .
CMD ["sh", "-c", "ruff check . && ruff format --check . && pytest -q -p no:cacheprovider"]

# Practice DNC, bot and email services. Never part of the app image.
FROM base AS mocks
COPY mocks ./mocks
RUN useradd --system --no-create-home cpv
USER cpv
CMD ["uvicorn", "mocks.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]

# Makes the backups. It writes to a folder of the server, so it runs as root. Nothing can reach it.
FROM database-tools AS backup
COPY app ./app
COPY alembic ./alembic
CMD ["python", "-m", "app.backup"]

FROM base AS app
COPY app ./app
COPY alembic ./alembic
RUN useradd --system --no-create-home cpv
USER cpv
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
