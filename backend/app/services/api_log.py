"""Keeps a record of calls to other systems, without keys and without full customer data."""

import json
from collections.abc import Iterable

from sqlalchemy.orm import Session

from app.core.masking import redact_text
from app.integrations.http import Exchange
from app.models import ApiCall, Case


def log_exchanges(
    db: Session, case: Case, exchanges: Iterable[Exchange], customer_values: Iterable[str]
) -> None:
    values = list(customer_values)
    for exchange in exchanges:
        db.add(
            ApiCall(
                occurred_at=exchange.started,
                api=exchange.api,
                process_id=case.process_id,
                case_id=case.id,
                endpoint=exchange.url,
                http_status=exchange.status,
                duration_ms=exchange.duration_ms,
                request=redact_text(json.dumps(exchange.request, ensure_ascii=False), values),
                response=redact_text(exchange.response or exchange.problem, values),
            )
        )
