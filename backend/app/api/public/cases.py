"""POST /api/v1/cases, used by Power Automate. Every request is written to the call log."""

from typing import Annotated

from fastapi import APIRouter, Depends, Header
from fastapi.responses import JSONResponse

from app.api.app.deps import ClientIp, Db
from app.api.public.inbound import CallLog, handle, limited_body
from app.models import Api, ApiClient, Scope
from app.services import cases

router = APIRouter(prefix="/api/v1")


@router.post("/cases", status_code=201)
def receive_case(
    db: Db,
    ip: ClientIp,
    body: Annotated[bytes | None, Depends(limited_body)],
    x_api_key: Annotated[str | None, Header()] = None,
) -> JSONResponse:
    call = CallLog(Api.INBOUND_CASE, "/api/v1/cases")

    def work(client: ApiClient, content: bytes) -> tuple[int, dict]:
        data = cases.parse_body(content)
        call.request = cases.masked_for_log(data)
        received = cases.receive(db, client, data, ip)
        case = received.case
        call.process_id, call.case_id = case.process_id, case.id
        return 201 if received.created else 200, {
            "case_id": case.number,
            "created": received.created,
            "status": case.status,
            "missing_fields": received.missing,
            "invalid_fields": received.invalid,
        }

    return handle(db, call, Scope.CASES, x_api_key, ip, body, work)
