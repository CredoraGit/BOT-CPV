"""POST /api/v1/callbacks/bot: the calling system sends us the result of a call."""

from typing import Annotated

from fastapi import APIRouter, Depends, Header
from fastapi.responses import JSONResponse

from app.api.app.deps import ClientIp, Db
from app.api.public.inbound import CallLog, handle, limited_body
from app.integrations import bot_result
from app.models import Api, ApiClient, Scope
from app.workflow import results

router = APIRouter(prefix="/api/v1/callbacks")


@router.post("/bot")
def receive_bot_result(
    db: Db,
    ip: ClientIp,
    body: Annotated[bytes | None, Depends(limited_body)],
    x_api_key: Annotated[str | None, Header()] = None,
) -> JSONResponse:
    call = CallLog(Api.BOT_RESULT, "/api/v1/callbacks/bot")

    def work(client: ApiClient, content: bytes) -> tuple[int, dict]:
        result = bot_result.parse(content)
        call.request = result.for_log()
        case = results.receive(db, client, result)
        call.process_id, call.case_id = case.process_id, case.id
        return 200, {"received": True}

    return handle(db, call, Scope.BOT_RESULT, x_api_key, ip, body, work)
