"""What all addresses for other systems share: key check, limits and the call log."""

import json
import logging
import traceback
from collections.abc import Callable
from datetime import datetime

from fastapi import Request
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.core import clock
from app.core.errors import RequestRefused
from app.core.rate_limit import RateLimiter
from app.models import Api, ApiCall, ApiClient, Scope
from app.services.api_clients import find_client, ip_allowed

log = logging.getLogger(__name__)

# A call result may hold a long transcript.
MAX_BODY = 512 * 1024
requests = RateLimiter(limit=600, seconds=60)
wrong_keys = RateLimiter(limit=30, seconds=60)


async def limited_body(request: Request) -> bytes | None:
    """None when the body is too large. Reading stops there."""
    body = b""
    async for part in request.stream():
        body += part
        if len(body) > MAX_BODY:
            return None
    return body


class CallLog:
    """Collects what is known about one request, and saves it when the answer is known."""

    def __init__(self, api: Api, endpoint: str) -> None:
        self.api, self.endpoint = api, endpoint
        self.started: datetime = clock.now()
        self.client_id: int | None = None
        self.process_id: int | None = None
        self.case_id: int | None = None
        # Must not hold readable customer data.
        self.request = ""

    def answer(self, db: Session, status: int, content: dict) -> JSONResponse:
        duration = clock.now() - self.started
        db.add(
            ApiCall(
                occurred_at=self.started,
                api=self.api,
                api_client_id=self.client_id,
                process_id=self.process_id,
                case_id=self.case_id,
                endpoint=self.endpoint,
                http_status=status,
                duration_ms=int(duration.total_seconds() * 1000),
                request=self.request,
                response=json.dumps(content, ensure_ascii=False),
            )
        )
        db.commit()
        return JSONResponse(content, status_code=status)


def handle(
    db: Session,
    call: CallLog,
    scope: Scope,
    key: str | None,
    ip: str | None,
    body: bytes | None,
    work: Callable[[ApiClient, bytes], tuple[int, dict]],
) -> JSONResponse:
    """Runs `work` for a request with a valid key, and logs the answer."""
    try:
        client = find_client(db, key, scope)
        if client is None:
            raise RequestRefused(401, "The X-API-Key header is missing or wrong.")
        call.client_id = client.id
        if not ip_allowed(client, ip):
            raise RequestRefused(403, "This key may not be used from this IP address.")
        if not requests.allow(str(client.id)):
            return _too_many()
        if body is None:
            raise RequestRefused(413, "The request is too large.")
        status, content = work(client, body)
    except RequestRefused as problem:
        db.rollback()
        # Wrong keys are limited too, so nobody can fill the call log with them.
        if problem.status == 401 and not wrong_keys.allow(ip or "unknown"):
            return _too_many()
        return call.answer(db, problem.status, {"detail": str(problem)})
    except Exception as error:
        # Nothing is saved, so it can be sent again. The error's text may hold customer data.
        db.rollback()
        place = traceback.extract_tb(error.__traceback__)[-1]
        log.error(
            "%s could not be saved: %s in %s line %s",
            call.endpoint,
            type(error).__name__,
            place.name,
            place.lineno,
        )
        return call.answer(db, 500, {"detail": "This could not be saved. Please try again."})
    return call.answer(db, status, content)


def _too_many() -> JSONResponse:
    return JSONResponse(
        {"detail": "Too many requests. Try again in a minute."},
        status_code=429,
        headers={"Retry-After": "60"},
    )
