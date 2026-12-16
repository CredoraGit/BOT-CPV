import logging

from fastapi import FastAPI

from app.api.public import health
from app.core.settings import get_settings

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


def create_app() -> FastAPI:
    # Interactive API docs are available in development only.
    docs = get_settings().environment == "development"
    app = FastAPI(
        title="Credora CPV Platform",
        docs_url="/api/docs" if docs else None,
        redoc_url=None,
        openapi_url="/api/openapi.json" if docs else None,
    )
    app.include_router(health.router)
    return app


app = create_app()
