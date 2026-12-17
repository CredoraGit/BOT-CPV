"""Reads a call result as the calling system sends it.

DRAFT until the vendor's own sample arrives (plan, D14). Only this file should need a change then.
The format is described in docs/BOT_RESULT_API.md.
"""

import json
from dataclasses import dataclass
from datetime import datetime
from typing import Annotated, Any

from pydantic import AfterValidator, BaseModel, BeforeValidator, Field, ValidationError

from app.core.clock import GST
from app.core.contact import normalise_mobile
from app.core.errors import RequestRefused
from app.core.masking import mask, redact_text
from app.models import CallOutcome, Disposition

MAX_REASON = 2_000
MAX_TRANSCRIPT = 200_000


@dataclass(frozen=True)
class BotResult:
    record_id: str
    # Written as +971501234567.
    mobile: str
    called_at: datetime
    # None when we do not know the word that was sent.
    outcome: CallOutcome | None
    disposition: Disposition | None
    sent_outcome: str
    sent_disposition: str
    failure_reason: str
    transcript: str
    duration_seconds: int | None

    def for_log(self) -> str:
        shown = {
            "id": self.record_id,
            "customer_number": mask(self.mobile),
            "called_at": self.called_at.isoformat(),
            "call_outcome": redact_text(self.sent_outcome),
            "disposition": redact_text(self.sent_disposition),
            "failure_reason": f"({len(self.failure_reason)} characters)",
            "duration_seconds": self.duration_seconds,
            "transcript": f"({len(self.transcript)} characters)",
        }
        return json.dumps(shown, ensure_ascii=False)


def _text(value: Any) -> Any:
    """Numbers are fine too: systems differ in whether they put an id in quotes."""
    if value is None:
        return ""
    if isinstance(value, int) and not isinstance(value, bool):
        return str(value)
    # PostgreSQL cannot store this character.
    return value.replace("\0", "").strip() if isinstance(value, str) else value


def _mobile(value: str) -> str:
    mobile = normalise_mobile(value)
    if mobile is None:
        raise ValueError("not a UAE mobile number")
    return mobile


def _with_timezone(value: datetime) -> datetime:
    if not 2020 <= value.year <= 2100:
        raise ValueError("not a likely time")
    return value if value.tzinfo else value.replace(tzinfo=GST)


Text = Annotated[str, BeforeValidator(_text)]


class _Body(BaseModel):
    id: Annotated[Text, Field(min_length=1, max_length=100)]
    customer_number: Annotated[Text, AfterValidator(_mobile)]
    called_at: Annotated[datetime, AfterValidator(_with_timezone)]
    call_outcome: Annotated[Text, Field(min_length=1, max_length=100)]
    disposition: Annotated[Text, Field(min_length=1, max_length=100)]
    failure_reason: Text = ""
    transcript: Text = ""
    duration_seconds: Annotated[int, Field(ge=0, le=86_400)] | None = None


def _known(words: type, sent: str) -> Any:
    word = sent.upper().replace(" ", "_")
    return words(word) if word in set(words) else None


def parse(content: bytes) -> BotResult:
    try:
        body = _Body.model_validate(json.loads(content))
    except ValidationError as error:
        # Names only: the values may be customer data.
        names = sorted({str(e["loc"][0]) for e in error.errors() if e["loc"]})
        wrong = f"Missing or not valid: {', '.join(names)}." if names else "Send one JSON object."
        raise RequestRefused(422, wrong) from None
    except (ValueError, RecursionError):
        raise RequestRefused(422, "The request is not valid JSON.") from None
    return BotResult(
        record_id=body.id,
        mobile=body.customer_number,
        called_at=body.called_at,
        outcome=_known(CallOutcome, body.call_outcome),
        disposition=_known(Disposition, body.disposition),
        sent_outcome=body.call_outcome,
        sent_disposition=body.disposition,
        failure_reason=body.failure_reason[:MAX_REASON],
        transcript=body.transcript[:MAX_TRANSCRIPT],
        duration_seconds=body.duration_seconds,
    )
