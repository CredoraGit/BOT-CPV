"""Starts one call in the calling system (plan, section 2.10). Never repeats a request."""

import json
from dataclasses import dataclass
from typing import Any

from app.core.settings import get_settings
from app.integrations.http import Exchange, send
from app.models import Api, AttemptState


@dataclass(frozen=True)
class CallRequest:
    # Our case number, CPV-10001. The vendor sends it back with the result (plan, D23).
    case_id: str
    # Written as +971501234567.
    mobile: str
    customer_name: str
    card_name: str
    sales_agent_name: str
    agent_code: str
    process_id: int
    campaign_id: int
    file_name: str


@dataclass(frozen=True)
class CallAnswer:
    """`state` is WAITING (accepted), NOT_PLACED (certainly no call) or UNCERTAIN."""

    state: AttemptState
    problem: str
    record_id: str | None
    exchange: Exchange


def start_call(call: CallRequest) -> CallAnswer:
    settings = get_settings()
    key = settings.bot_api_key.get_secret_value()
    number = call.mobile.removeprefix("+971")
    body = {
        "data": [
            {
                "case_id": call.case_id,
                "customer_number": number,
                "customer_name": call.customer_name,
                "card_name": call.card_name,
                "sales_agent_name": call.sales_agent_name,
                "agency_name": settings.bot_agency_name,
                "agent_code": call.agent_code,
                "dialed": "0",
            }
        ],
        "process_id": call.process_id,
        "campaign_id": call.campaign_id,
        "file_name": call.file_name,
        "retain_previous_agnt_mapping": "true",
    }
    exchange = send(
        Exchange(Api.BOT_CALL, settings.bot_api_url, body),
        settings.bot_timeout_seconds,
        hide=(key,),
        headers={"Authorization": key, "Content-Type": "application/json"},
        content=json.dumps(body),
    )
    if not exchange.reached:
        return CallAnswer(AttemptState.NOT_PLACED, "BOT_NOT_REACHED", None, exchange)
    if exchange.status is not None and 400 <= exchange.status < 500:
        return CallAnswer(AttemptState.NOT_PLACED, "BOT_REFUSED", None, exchange)
    answer = exchange.json()
    if exchange.status == 200 and isinstance(answer, dict):
        if answer.get("success") is False:
            return CallAnswer(AttemptState.NOT_PLACED, "BOT_REFUSED", None, exchange)
        record_id = _find_record(answer, number)
        if answer.get("success") is True and record_id:
            return CallAnswer(AttemptState.WAITING, "", record_id, exchange)
    # No answer, a server error, or an answer we do not understand: a call may be going on.
    return CallAnswer(AttemptState.UNCERTAIN, "BOT_UNCERTAIN", None, exchange)


def _find_record(answer: dict[str, Any], number: str) -> str | None:
    for part in ("Inserted Record", "Update Record"):
        section = answer.get(part)
        rows = section.get("data") if isinstance(section, dict) else None
        for row in rows if isinstance(rows, list) else []:
            if isinstance(row, dict) and str(row.get("customer_number", ""))[-9:] == number:
                record_id = str(row.get("id") or "")
                return record_id if 0 < len(record_id) <= 100 else None
    return None
