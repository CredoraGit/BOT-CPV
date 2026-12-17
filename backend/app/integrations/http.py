"""Sends one request to another company's server and remembers what happened, for the log."""

import json
import logging
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

import httpx

from app.core import clock
from app.models import Api

MAX_ANSWER = 64 * 1024
# It writes complete addresses to the log, and these can hold a key.
logging.getLogger("httpx").setLevel(logging.WARNING)


@dataclass
class Exchange:
    api: Api
    url: str
    # Without keys. Customer data is hidden when it is written to the log.
    request: dict[str, Any]
    started: datetime = field(default_factory=lambda: clock.now())
    duration_ms: int = 0
    # Empty when there was no answer.
    status: int | None = None
    response: str = ""
    problem: str = ""
    # False only when it is certain that the request never reached the other server.
    reached: bool = True

    def json(self) -> Any:
        """None when the answer is not JSON."""
        try:
            return json.loads(self.response)
        except (ValueError, RecursionError):
            return None


def send(
    exchange: Exchange,
    timeout: float,
    *,
    hide: tuple[str, ...] = (),
    method: str = "POST",
    to: str = "",
    **request: Any,
) -> Exchange:
    """Never raises for network problems. `hide` lists keys that must not end up in the log.

    `to` is the real address when `exchange.url` leaves out a part that must not be logged.
    """
    try:
        # Redirects are not followed, and the certificate is always checked.
        with (
            httpx.Client(timeout=timeout, follow_redirects=False, trust_env=False) as client,
            client.stream(method, to or exchange.url, **request) as answer,
        ):
            exchange.status = answer.status_code
            body = b""
            for part in answer.iter_bytes():
                body += part
                if len(body) > MAX_ANSWER:
                    break
            exchange.response = body[:MAX_ANSWER].decode(errors="replace").replace("\0", "")
    except httpx.HTTPError as error:
        exchange.problem = type(error).__name__
        exchange.reached = not isinstance(error, httpx.ConnectError | httpx.ConnectTimeout)
    for secret in hide:
        exchange.response = exchange.response.replace(secret, "••••••")
    exchange.duration_ms = int((clock.now() - exchange.started).total_seconds() * 1000)
    return exchange
