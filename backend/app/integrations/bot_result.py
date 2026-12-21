"""Reads a call result as the calling system sends it.

The format is described in docs/BOT_RESULT_API.md, version 2 (plan, section 2.10 and D16 to D18).
"""

import json
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Annotated, Any

from pydantic import AfterValidator, BaseModel, BeforeValidator, Field, ValidationError

from app.core import clock
from app.core.clock import GST
from app.core.contact import normalise_mobile
from app.core.errors import RequestRefused
from app.core.masking import mask, redact_text
from app.models import CallOutcome, Disposition

MAX_REASON = 2_000
MAX_NOTE = 2_000
MAX_TRANSCRIPT = 200_000
# The clocks of two systems are never exactly the same.
CLOCK_DIFFERENCE = timedelta(minutes=2)
# The vendor's words (plan, D16), and our own older ones. Compared without case and spaces.
DISPOSITIONS = {
    "VERIFICATION_SUCCESS": Disposition.SUCCESS,
    "VERIFICATION_FAILED": Disposition.FAILED,
    "CALL_BACK": Disposition.CALLBACK,
    "CALL_NOT_SUCCESS": Disposition.NOT_SUCCESSFUL,
    **{str(word): word for word in Disposition},
}


@dataclass(frozen=True)
class BotResult:
    # Our case number without "CPV-" (plan, D23).
    case_id: int
    # Written as +971501234567.
    mobile: str
    # Optional until phase 2 (plan, D18).
    called_at: datetime | None
    # None when it was not sent (plan, D18) or we do not know the word.
    outcome: CallOutcome | None
    disposition: Disposition | None
    sent_outcome: str
    sent_disposition: str
    failure_reason: str
    transcript: str
    duration_seconds: int | None
    callback_at: datetime | None
    callback_note: str

    def for_log(self) -> str:
        shown = {
            "case_id": f"CPV-{self.case_id}",
            "customer_number": mask(self.mobile),
            "called_at": self.called_at.isoformat() if self.called_at else None,
            "call_outcome": redact_text(self.sent_outcome),
            "disposition": redact_text(self.sent_disposition),
            "failure_reason": f"({len(self.failure_reason)} characters)",
            "duration_seconds": self.duration_seconds,
            "transcript": f"({len(self.transcript)} characters)",
            "callback_at": self.callback_at.isoformat() if self.callback_at else None,
            "callback_note": f"({len(self.callback_note)} characters)",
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


def _case_id(value: str) -> int:
    """CPV-10001, as we sent it. 10001 alone is fine too."""
    digits = value.upper().removeprefix("CPV").lstrip("- ")
    if not digits.isdigit() or len(digits) > 15:
        raise ValueError("not a case number")
    return int(digits)


def _with_timezone(value: datetime) -> datetime:
    if not 2020 <= value.year <= 2100:
        raise ValueError("not a likely time")
    return value if value.tzinfo else value.replace(tzinfo=GST)


Text = Annotated[str, BeforeValidator(_text)]


class _Body(BaseModel):
    case_id: Annotated[Text, Field(min_length=1, max_length=30), AfterValidator(_case_id)]
    customer_number: Annotated[Text, AfterValidator(_mobile)]
    called_at: Annotated[datetime, AfterValidator(_with_timezone)] | None = None
    call_outcome: Annotated[Text, Field(max_length=100)] = ""
    disposition: Annotated[Text, Field(min_length=1, max_length=100)]
    failure_reason: Text = ""
    transcript: Text = ""
    duration_seconds: Annotated[int, Field(ge=0, le=86_400)] | None = None
    callback_at: Annotated[datetime, AfterValidator(_with_timezone)] | None = None
    callback_note: Text = ""


def _word(sent: str) -> str:
    return "_".join(sent.upper().replace("-", " ").split())


def _known(words: type, sent: str) -> Any:
    word = _word(sent)
    return words(word) if word in set(words) else None


def _missing(body: _Body, disposition: Disposition | None) -> str | None:
    """What a disposition needs besides itself (plan, section 2.4)."""
    if disposition is Disposition.FAILED and not body.failure_reason:
        return "failure_reason is needed with Verification Failed."
    if disposition is Disposition.CALLBACK:
        if body.callback_at is None:
            return "callback_at is needed with Call Back."
        if body.callback_at < clock.now() - CLOCK_DIFFERENCE:
            return "callback_at must be in the future."
    return None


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
    disposition = DISPOSITIONS.get(_word(body.disposition))
    problem = _missing(body, disposition)
    if problem:
        raise RequestRefused(422, problem)
    return BotResult(
        case_id=body.case_id,
        mobile=body.customer_number,
        called_at=body.called_at,
        outcome=_known(CallOutcome, body.call_outcome),
        disposition=disposition,
        sent_outcome=body.call_outcome,
        sent_disposition=body.disposition,
        failure_reason=body.failure_reason[:MAX_REASON],
        transcript=body.transcript[:MAX_TRANSCRIPT],
        duration_seconds=body.duration_seconds,
        callback_at=body.callback_at if disposition is Disposition.CALLBACK else None,
        callback_note=body.callback_note[:MAX_NOTE],
    )
