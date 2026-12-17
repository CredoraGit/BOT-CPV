"""Etisalat DNCR: first a token, then the check (plan, section 2.1)."""

import json
import threading
import time
from dataclasses import dataclass, field

from app.core.settings import get_settings
from app.integrations.http import Exchange, send
from app.models import Api, DncResult


@dataclass
class DncAnswer:
    # Empty when there is no clear answer. Then nobody may be called.
    result: DncResult | None = None
    problem: str = ""
    exchanges: list[Exchange] = field(default_factory=list)


class _TokenStore:
    """Keeps the token until shortly before it ends. It is never written to the database."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.token = ""
        self.ends = 0.0

    def get(self, exchanges: list[Exchange]) -> str | None:
        with self.lock:
            if self.token and time.monotonic() < self.ends:
                return self.token
            settings = get_settings()
            secret = settings.dnc_client_secret.get_secret_value()
            exchange = send(
                Exchange(Api.DNC_TOKEN, settings.dnc_token_url, {}),
                settings.dnc_timeout_seconds,
                hide=(secret,),
                data={
                    "grant_type": "client_credentials",
                    "client_id": settings.dnc_client_id,
                    "client_secret": secret,
                    "scope": "apioauth",
                },
            )
            exchanges.append(exchange)
            answer = exchange.json()
            # The answer holds the token itself, so it is not kept in the log.
            exchange.response = "" if exchange.status == 200 else exchange.response
            token = answer.get("access_token") if isinstance(answer, dict) else None
            if exchange.status != 200 or not isinstance(token, str) or not token:
                return None
            try:
                seconds = float(answer.get("expires_in", 300))
            except (TypeError, ValueError):
                seconds = 300
            self.token, self.ends = token, time.monotonic() + max(seconds - 60, 0)
            return token

    def forget(self, token: str) -> None:
        with self.lock:
            if self.token == token:
                self.token = ""


tokens = _TokenStore()


def check(mobile: str) -> DncAnswer:
    """`mobile` is written as +971501234567. May take several seconds."""
    answer = DncAnswer()
    number = "0" + mobile.removeprefix("+971")
    for _ in range(2):
        token = tokens.get(answer.exchanges)
        if token is None:
            answer.problem = "DNC_TOKEN_REFUSED"
            return answer
        exchange = _check_once(number, token)
        answer.exchanges.append(exchange)
        if exchange.status != 401:
            break
        # The token may have ended early. Try once more with a new one.
        tokens.forget(token)
    if exchange.status is None:
        answer.problem = "DNC_NO_ANSWER"
    elif exchange.status != 200:
        answer.problem = "DNC_ERROR"
    else:
        answer.result = _read(exchange.json(), number)
        answer.problem = "" if answer.result else "DNC_UNCLEAR"
    return answer


def _check_once(number: str, token: str) -> Exchange:
    settings = get_settings()
    body = {"accountNumber": [number], "count": 1}
    return send(
        Exchange(Api.DNC_CHECK, settings.dnc_check_url, body),
        settings.dnc_timeout_seconds,
        hide=(token,),
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
            "Content-Type": "application/json",
            "clientID": settings.dnc_client_id,
        },
        content=json.dumps(body),
    )


def _read(answer: object, number: str) -> DncResult | None:
    """Only the three answers confirmed in the plan (D11) count. Everything else is unclear."""
    try:
        if answer["ackMessage"]["status"] != "SUCCESS":
            return None
        [detail] = answer["details"]
        if detail["accountNumber"] != number:
            return None
        status, message = detail["dncrStatus"], detail.get("transactionStatus") or ""
    except (KeyError, TypeError, ValueError, AttributeError):
        return None
    if status == "TRUE":
        return DncResult.LISTED
    if status == "FALSE":
        return DncResult.NOT_LISTED
    # "Account Number – Not Found": the operator has no data for this number.
    words = str(message).casefold()
    if status is None and "account number" in words and "not found" in words:
        return DncResult.NO_DATA
    return None
