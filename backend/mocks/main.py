"""Practice DNC, bot and email services. For tests only: nobody is called or emailed.

Requests and answers copy the vendors' samples. The result messages are a draft, because the
vendors have not sent theirs yet.
"""

import logging
import os
import secrets
import threading
import time
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Annotated, Any
from urllib.parse import parse_qs

import httpx
from fastapi import Body, FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse, Response

from mocks import scenarios
from mocks.scenarios import Bot, Dnc, Email

log = logging.getLogger("mocks")

# Not secrets: these work in this practice service only.
DNC_CLIENT_ID = "mock-dnc-client"
DNC_CLIENT_SECRET = "mock-dnc-secret"  # noqa: S105
BOT_KEY = "mock-bot-key"
EMAIL_KEY = "mock-email-key"
# With characters that have a special meaning in an address.
EMAIL_SIG = "mock/sig+1="


@dataclass
class Settings:
    """Where results are sent, and how long things take. Empty address: results are not sent."""

    bot_result_url: str = os.environ.get("BOT_RESULT_URL", "")
    bot_result_key: str = os.environ.get("BOT_RESULT_KEY", "")
    email_result_url: str = os.environ.get("EMAIL_RESULT_URL", "")
    email_result_key: str = os.environ.get("EMAIL_RESULT_KEY", "")
    result_seconds: float = float(os.environ.get("RESULT_SECONDS", "2"))
    late_seconds: float = float(os.environ.get("LATE_SECONDS", "30"))
    timeout_seconds: float = float(os.environ.get("TIMEOUT_SECONDS", "60"))
    # How far ahead a customer asks to be called back.
    callback_minutes: float = float(os.environ.get("CALLBACK_MINUTES", "5"))


@dataclass
class Memory:
    """Everything since the start or the last reset."""

    tokens: set[str] = field(default_factory=set)
    dnc_checks: Counter = field(default_factory=Counter)
    calls: Counter = field(default_factory=Counter)
    record_ids: dict[str, str] = field(default_factory=dict)
    # What tests look at: who was "called" or "emailed", and which results were sent.
    log: list[dict[str, Any]] = field(default_factory=list)


settings = Settings()
memory = Memory()
lock = threading.Lock()
app = FastAPI(title="Practice DNC, bot and email services")


def remember(kind: str, **details: Any) -> None:
    with lock:
        memory.log.append({"kind": kind, "time": time.time()} | details)


# --- For tests -------------------------------------------------------------------------------


@app.get("/")
def overview() -> dict[str, Any]:
    """Which number or address gives which result."""
    return {
        "numbers": {f"05000000{end}": results for end, results in scenarios.NUMBERS.items()},
        "emails": {f"{word}@example.com": result for word, result in scenarios.EMAILS.items()},
    }


@app.get("/log")
def show_log() -> list[dict[str, Any]]:
    return memory.log


@app.post("/reset", status_code=204)
def reset() -> None:
    global memory
    memory = Memory()


# --- Sending results -------------------------------------------------------------------------


def send_result(kind: str, url: str, key: str, result: dict[str, Any], after: float) -> None:
    """Sends one result later, like a real vendor."""
    owner = memory

    def send() -> None:
        # A reset also cancels results that are still waiting.
        if memory is not owner or not url:
            return
        try:
            reply = httpx.post(url, json=result, headers={"X-API-Key": key}, timeout=10)
            remember(kind, sent=result, http_status=reply.status_code)
        except httpx.HTTPError as error:
            remember(kind, sent=result, error=type(error).__name__)

    timer = threading.Timer(after, send)
    timer.daemon = True
    timer.start()


# --- DNC: Etisalat DNCR ----------------------------------------------------------------------


@app.post("/etisalat/serviceapis/confidential/oauth2/token")
async def dnc_token(request: Request) -> dict[str, Any]:
    form = {name: values[0] for name, values in parse_qs((await request.body()).decode()).items()}
    if form != {
        "grant_type": "client_credentials",
        "client_id": DNC_CLIENT_ID,
        "client_secret": DNC_CLIENT_SECRET,
        "scope": "apioauth",
    }:
        raise HTTPException(401, "invalid_client")
    token = secrets.token_urlsafe(16)
    memory.tokens.add(token)
    remember("dnc_token")
    return {"access_token": token, "token_type": "Bearer", "expires_in": 3600}


@app.post("/etisalat/serviceapis/dncr/v0/check")
def dnc_check(
    body: Annotated[dict[str, Any], Body()],
    authorization: Annotated[str, Header()] = "",
    clientid: Annotated[str, Header(convert_underscores=False)] = "",
) -> JSONResponse:
    if authorization.removeprefix("Bearer ") not in memory.tokens or clientid != DNC_CLIENT_ID:
        raise HTTPException(401, "Invalid token")
    numbers = body.get("accountNumber")
    if not isinstance(numbers, list) or not numbers or body.get("count") != len(numbers):
        raise HTTPException(400, "accountNumber and count do not match")
    details = []
    for number in numbers:
        details.append(_dnc_detail(number))
    remember("dnc_check", numbers=numbers)
    status = "FAILURE" if any(d["result"] is Dnc.FAILED for d in details) else "SUCCESS"
    return JSONResponse(
        {
            "transactionId": secrets.token_hex(8),
            "details": [d["detail"] for d in details] if status == "SUCCESS" else [],
            "ackMessage": {"status": status},
        }
    )


def _dnc_detail(number: object) -> dict[str, Any]:
    known = scenarios.test_number(number)
    if known is None or not str(number).startswith("0"):
        raise HTTPException(400, "Only test numbers written as 050000XXXX are accepted")
    result, _ = scenarios.for_number(known)
    with lock:
        memory.dnc_checks[known] += 1
        first = memory.dnc_checks[known] == 1
    if result is Dnc.ERROR:
        raise HTTPException(500, "Internal error")
    if result is Dnc.TOKEN_REFUSED:
        raise HTTPException(401, "Invalid token")
    if result is Dnc.TIMEOUT:
        time.sleep(settings.timeout_seconds)
    listed = result is Dnc.LISTED or (result is Dnc.LISTED_LATER and not first)
    status, message = ("TRUE" if listed else "FALSE"), ""
    if result is Dnc.NO_DATA:
        status, message = None, "Account Number – Not Found"
    if result is Dnc.UNCLEAR:
        status, message = None, "Service temporarily unavailable"
    detail = {"accountNumber": number, "dncrStatus": status, "transactionStatus": message}
    return {"result": result, "detail": detail}


# --- Bot: calling system ---------------------------------------------------------------------

CUSTOMER_FIELDS = {
    "case_id",
    "customer_number",
    "customer_name",
    "card_name",
    "sales_agent_name",
    "agency_name",
    "agent_code",
    "dialed",
}

# Disposition in the vendor's words (docs/BOT_RESULT_API.md, version 2), reason, seconds.
# Like the vendor, no call outcome and no call time (plan, D18).
BOT_RESULTS = {
    Bot.FAILED: ("Verification Failed", "Customer did not confirm the application", 41),
    Bot.NO_ANSWER: ("Call Not Success", "", 0),
    Bot.BUSY: ("Call Not Success", "", 0),
    Bot.UNKNOWN_RESULT: ("Something New", "", 12),
    Bot.CALLBACK: ("Call Back", "", 30),
    Bot.CALLBACK_ALWAYS: ("Call Back", "", 30),
    Bot.CALLBACK_EVENING: ("Call Back", "", 30),
}
VERIFIED = ("Verification Success", "", 95)
DUBAI = timezone(timedelta(hours=4))


def _callback_at(scenario: Bot) -> str:
    now = datetime.now(DUBAI)
    if scenario is Bot.CALLBACK_EVENING:
        evening = now.replace(hour=20, minute=0, second=0, microsecond=0)
        return (evening if evening > now else evening + timedelta(days=1)).isoformat()
    return (now + timedelta(minutes=settings.callback_minutes)).isoformat()


@app.post("/crm/Commonapi/BulkSend")
def bot_call(
    body: Annotated[dict[str, Any], Body()], authorization: Annotated[str, Header()] = ""
) -> JSONResponse:
    if authorization != BOT_KEY:
        raise HTTPException(401, "Unauthorized")
    problem = _bot_problem(body)
    if problem:
        return JSONResponse({"success": False, "message": problem}, status_code=400)
    number = scenarios.test_number(body["data"][0]["customer_number"])
    _, scenario = scenarios.for_number(number)
    if scenario is Bot.ERROR:
        raise HTTPException(500, "Internal error")
    if scenario is Bot.REFUSED:
        return JSONResponse({"success": False, "message": "Invalid campaign"})

    with lock:
        memory.calls[number] += 1
        call_no = memory.calls[number]
        is_new = number not in memory.record_ids
        record_id = memory.record_ids.setdefault(number, str(234 + len(memory.record_ids)))
    remember("bot_call", request=body, record_id=record_id)
    _plan_bot_result(scenario, number, str(body["data"][0]["case_id"]), call_no)
    if scenario is Bot.TIMEOUT:
        time.sleep(settings.timeout_seconds)

    listed = [{"id": record_id, "customer_number": f"0{number}"}]
    none = {"count": "0", "data": []}
    found = {"count": "1", "data": listed}
    if scenario is Bot.NOT_LISTED:
        is_new, found = True, none
    return JSONResponse(
        {
            "success": True,
            "Update Record": none if is_new else found,
            "Inserted Record": found if is_new else none,
            "total_record_found": 1,
        }
    )


def _bot_problem(body: dict[str, Any]) -> str | None:
    data = body.get("data")
    if not isinstance(data, list) or len(data) != 1 or not isinstance(data[0], dict):
        return "data must hold one customer"
    if set(data[0]) != CUSTOMER_FIELDS:
        return "Customer fields do not match"
    if data[0]["dialed"] != "0" or body.get("retain_previous_agnt_mapping") != "true":
        return "Fixed values are wrong"
    if not isinstance(body.get("process_id"), int) or not isinstance(body.get("campaign_id"), int):
        return "process_id and campaign_id must be numbers"
    if not body.get("file_name"):
        return "file_name is missing"
    number = str(data[0]["customer_number"])
    if len(number) != 9 or scenarios.test_number(number) is None:
        return "Only test numbers written as 50000XXXX are accepted"
    return None


def _plan_bot_result(scenario: Bot, number: str, case_id: str, call_no: int) -> None:
    if scenario in {Bot.NO_RESULT, Bot.NOT_LISTED}:
        return
    if scenario is Bot.SECOND_TIME and call_no == 1:
        scenario = Bot.NO_ANSWER
    if scenario in {Bot.CALLBACK, Bot.CALLBACK_EVENING} and call_no > 1:
        scenario = Bot.VERIFIED
    disposition, reason, seconds = BOT_RESULTS.get(scenario, VERIFIED)
    result: dict[str, Any] = {
        "case_id": case_id,
        "customer_number": f"0{number}",
        "disposition": disposition,
        "duration_seconds": seconds,
        "transcript": "Bot: Hello, this is a practice call." if seconds else "",
    }
    if reason:
        result["failure_reason"] = reason
    if disposition == "Call Back":
        result["callback_at"] = _callback_at(scenario)
        result["callback_note"] = "Practice: the customer is busy now"
    after = settings.late_seconds if scenario is Bot.LATE else settings.result_seconds
    for _ in range(2 if scenario is Bot.TWICE else 1):
        send_result("bot_result", settings.bot_result_url, settings.bot_result_key, result, after)


# --- Email CPV -------------------------------------------------------------------------------

EMAIL_RESULTS = {
    Email.FAILED: ["DELIVERED", "FAILED"],
    Email.BOUNCED: ["BOUNCED"],
    Email.NO_RESPONSE: ["DELIVERED", "NO_RESPONSE"],
    Email.NO_RESULT: [],
    Email.TWICE: ["SUCCESS", "SUCCESS"],
}


@app.post("/powerautomate/workflows/test/triggers/manual/paths/invoke", status_code=202)
def send_email(
    body: Annotated[dict[str, Any], Body()],
    sig: str = "",
    x_api_key: Annotated[str, Header()] = "",
) -> Response:
    """Like a Power Automate flow: one key in the address, one in a header, and an empty answer."""
    if sig != EMAIL_SIG or x_api_key != EMAIL_KEY:
        raise HTTPException(401, "Unauthorized")
    address, attempt_id = body.get("customerEmail"), body.get("attemptId")
    if not isinstance(address, str) or not address.endswith("@example.com"):
        raise HTTPException(400, "Only addresses ending in @example.com are accepted")
    scenario = scenarios.for_email(address)
    if scenario is Email.ERROR:
        raise HTTPException(500, "Internal error")
    if scenario is Email.REFUSED:
        raise HTTPException(400, "Invalid request")
    remember("email", request=body)
    first = settings.late_seconds if scenario is Email.LATE else settings.result_seconds
    results = EMAIL_RESULTS.get(scenario, ["DELIVERED", "SUCCESS"]) if attempt_id else []
    for order, result in enumerate(results, start=1):
        message = {"attempt_id": attempt_id, "result": result, "reason": ""}
        url, key = settings.email_result_url, settings.email_result_key
        send_result("email_result", url, key, message, first * order)
    if scenario is Email.TIMEOUT:
        time.sleep(settings.timeout_seconds)
    return Response(status_code=202)
