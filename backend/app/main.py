import logging

from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.api.app import auth, users
from app.api.app.deps import require_app_header
from app.api.public import health
from app.core.settings import get_settings
from app.services.auth import AuthError
from app.services.users import UserError

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


async def invalid_request(request: Request, exc: RequestValidationError) -> JSONResponse:
    """Says which field is wrong, without repeating what was typed (it could be a password)."""
    fields = [{"field": str(e["loc"][-1]), "message": e["msg"]} for e in exc.errors()]
    return JSONResponse({"detail": "Please check the form.", "fields": fields}, status_code=422)


async def refused(request: Request, exc: AuthError | UserError) -> JSONResponse:
    return JSONResponse({"detail": str(exc)}, status_code=400)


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
    for module in (auth, users):
        app.include_router(
            module.router, prefix="/api/app", dependencies=[Depends(require_app_header)]
        )
    app.add_exception_handler(RequestValidationError, invalid_request)
    app.add_exception_handler(AuthError, refused)
    app.add_exception_handler(UserError, refused)
    return app


app = create_app()
