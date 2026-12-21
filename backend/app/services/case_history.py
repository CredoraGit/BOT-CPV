"""Turns what happened to a case into plain words for the history."""

from datetime import datetime

from app.core.clock import GST
from app.models import CaseEvent, CaseStatus, DncResult, ReviewReason
from app.workflow.recovery import REASONS

S = CaseStatus
OUTCOMES = {"CONNECTED": "answered, not verified", "NO_ANSWER": "no answer", "BUSY": "busy"}
DNC = {
    DncResult.LISTED: "on the DNC list",
    DncResult.NOT_LISTED: "not on DNC",
    DncResult.NO_DATA: "no data, call allowed",
}
NEXT_STEPS = {
    S.DNC_CHECK: "DNC check",
    S.BOT_CALL_QUEUED: "queued for bot",
    S.EMAIL_CPV_QUEUED: "Email CPV queued",
}
REVIEW = {
    ReviewReason.INVALID_DATA: "The mobile number is not valid",
    ReviewReason.NO_EMAIL: "There is no valid email address",
}


def notes(event: CaseEvent) -> list[str]:
    """Names of fields, never their values."""
    details = event.details or {}
    names = {"missing_fields": "Empty", "invalid_fields": "Not valid"}
    return [f"{text}: {', '.join(details[key])}" for key, text in names.items() if key in details]


def describe(event: CaseEvent) -> tuple[str, str]:
    """One line of the history, and its colour."""
    details = event.details or {}
    to = CaseStatus(event.to_status)
    call = f"Bot call attempt {details.get('attempt', '')}".strip()
    # Without the dialer's outcome (plan, D18) the vendor only says the call was not successful.
    outcome = OUTCOMES.get(event.reason, "not successful")
    dnc = f"DNC check — {DNC[DncResult(details['dnc'])]}" if "dnc" in details else None

    if event.reason == "LATE_RESULT":
        return f"{call} — result arrived late: {_late_result(details)}", "neutral"
    if event.reason == "REINITIATED":
        corrected = event.from_status == S.MANUAL_REVIEW
        what = "Call re-initiated" if corrected else "Re-initiated after the tech error"
        return f"{what} — {NEXT_STEPS[to]}", "brand"

    match to:
        case S.RECEIVED:
            return "Case received", "neutral"
        case S.DNC_CHECK:
            return "DNC check started", "neutral"
        case S.BOT_CALL_QUEUED:
            if event.from_status == S.CPV_CALL_FAILED:
                return "Retry is due — queued for bot", "info"
            if event.from_status == S.CALLBACK_SCHEDULED:
                return "Callback time reached — queued for bot", "info"
            return (dnc, "success") if dnc else ("Queued for bot", "info")
        case S.BOT_CALL_IN_PROGRESS:
            if details.get("callback"):
                hours = ", outside calling hours" if details.get("outside_hours") else ""
                return f"{call} — calling back at the customer's request{hours}", "info"
            return f"{call} — calling", "info"
        case S.CALLBACK_SCHEDULED:
            return f"{call} — Call Back requested. {callback_line(details)}", "brand"
        case S.CPV_CALL_FAILED:
            return f"{call} — {outcome}", "warning"
        case S.EMAIL_CPV_QUEUED:
            if event.reason == "CALLBACK_LIMIT":
                why = f"{call} — customer asked for another callback after the extra call"
            else:
                why = dnc or (
                    f"{call} — {outcome}" if "attempt" in details else "Call limit reached"
                )
            return f"{why}, Email CPV queued", "warning"
        case S.EMAIL_CPV_SENT:
            return "Email CPV sent", "info"
        case S.MANUAL_REVIEW:
            if event.reason == ReviewReason.CPV_FAILED:
                return f"{call} — verification failed, moved to manual review", "danger"
            return f"{REVIEW[ReviewReason(event.reason)]}, moved to manual review", "warning"
        case S.TECH_ERROR:
            return f"Tech error — {REASONS.get(event.reason, event.reason)}", "danger"
        case S.CPV_SUCCESS:
            return f"{call} — customer verified", "success"
        case S.EMAIL_CPV_SUCCESS:
            return "Email CPV — customer verified", "success"


def when(value: str) -> str:
    """Such as "22 Dec, 16:00", in Dubai time."""
    at = datetime.fromisoformat(value).astimezone(GST)
    return f"{at.day} {at:%b, %H:%M}"


def callback_line(details: dict) -> str:
    """Plan, section 2.11."""
    retry, of = details.get("retry", 0), details.get("of", 0)
    count = f"retry {retry} of {of}" if retry <= of else "one extra call, asked on the last call"
    at = when(details["callback_at"])
    return f"Callback scheduled for {at} at the customer's request ({count})"


def _late_result(details: dict) -> str:
    match details.get("disposition"):
        case "SUCCESS":
            return "customer verified"
        case "FAILED":
            return "verification failed"
        case "CALLBACK":
            return "customer asked for a callback"
        case "NOT_SUCCESSFUL":
            return OUTCOMES.get(details.get("call_outcome"), "not successful")
        case _:
            return "not understood"
