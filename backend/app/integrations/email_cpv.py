"""Sends the filled-in request of an Email CPV API, e.g. a Power Automate flow."""

from urllib.parse import quote

from app.core.settings import get_settings
from app.integrations.http import Exchange, send
from app.models import Api
from app.services.email_request import Request

MAX_KEPT = 2_000


def send_request(api: Api, request: Request, address: str, shown: dict) -> Exchange:
    """`address` and `shown` are what the log keeps: without keys or customer data."""
    settings = get_settings()
    secrets = [s for value in settings.vendor_secrets.values() for s in (value, quote(value, ""))]
    exchange = send(
        Exchange(api, address[:2000], shown),
        settings.email_api_timeout_seconds,
        hide=tuple(secrets),
        method=request.method,
        to=request.url,
        headers=request.headers,
        content=request.content,
    )
    exchange.response = exchange.response[:MAX_KEPT]
    return exchange
