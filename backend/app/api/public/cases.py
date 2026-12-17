"""POST /api/v1/cases, used by Power Automate. Every request is written to the call log."""

import json
import logging
import traceback
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Request
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.api.app.deps import ClientIp, Db
from app.core import clock
from app.core.rate_limit import RateLimiter
from app.models import Api, ApiCall, ApiClient, Scope
from app.services import cases
from app.services.api_clients import find_client, ip_allowed
from app.services.cases import CaseRefused

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1")

MAX_BODY = 256 * 1024
# Power Automate waits and tries again by itself after a 429 answer.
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

    def __init__(self) -> None:
        self.started: datetime = clock.now()
        self.client_id: int | None = None
        self.process_id: int | None = None
        self.case_id: int | None = None
        self.request = ""

    def answer(self, db: Session, status: int, content: dict) -> JSONResponse:
        duration = clock.now() - self.started
        db.add(
            ApiCall(
                occurred_at=self.started,
                api=Api.INBOUND_CASE,
                api_client_id=self.client_id,
                process_id=self.process_id,
                case_id=self.case_id,
                endpoint="/api/v1/cases",
                http_status=status,
                duration_ms=int(duration.total_seconds() * 1000),
                request=self.request,
                response=json.dumps(content, ensure_ascii=False),
            )
        )
        db.commit()
        return JSONResponse(content, status_code=status)


def _checked_client(db: Session, call: CallLog, key: str | None, ip: str | None) -> ApiClient:
    client = find_client(db, key, Scope.CASES)
    if client is None:
        raise CaseRefused(401, "The X-API-Key header is missing or wrong.")
    call.client_id = client.id
    if not ip_allowed(client, ip):
        raise CaseRefused(403, "This key may not be used from this IP address.")
    return client


@router.post("/cases", status_code=201)
def receive_case(
    db: Db,
    ip: ClientIp,
    body: Annotated[bytes | None, Depends(limited_body)],
    x_api_key: Annotated[str | None, Header()] = None,
) -> JSONResponse:
    call = CallLog()
    try:
        client = _checked_client(db, call, x_api_key, ip)
        if not requests.allow(str(client.id)):
            return _too_many()
        if body is None:
            raise CaseRefused(413, "The request is too large.")
        data = cases.parse_body(body)
        call.request = cases.masked_for_log(data)
        received = cases.receive(db, client, data, ip)
    except CaseRefused as problem:
        db.rollback()
        # Wrong keys are limited too, so nobody can fill the call log with them.
        if problem.status == 401 and not wrong_keys.allow(ip or "unknown"):
            return _too_many()
        return call.answer(db, problem.status, {"detail": str(problem)})
    except Exception as error:
        # Nothing is saved, and Power Automate sends it again. The details may hold customer data.
        db.rollback()
        place = traceback.extract_tb(error.__traceback__)[-1]
        log.error(
            "A case could not be saved: %s in %s line %s",
            type(error).__name__,
            place.name,
            place.lineno,
        )
        return call.answer(db, 500, {"detail": "The case could not be saved. Please try again."})

    case = received.case
    call.process_id, call.case_id = case.process_id, case.id
    answer = {
        "case_id": case.number,
        "created": received.created,
        "status": case.status,
        "missing_fields": received.missing,
        "invalid_fields": received.invalid,
    }
    return call.answer(db, 201 if received.created else 200, answer)


def _too_many() -> JSONResponse:
    return JSONResponse(
        {"detail": "Too many requests. Try again in a minute."},
        status_code=429,
        headers={"Retry-After": "60"},
    )
