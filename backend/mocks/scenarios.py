"""Which test number or email address gives which result."""

import re
from enum import StrEnum


class Dnc(StrEnum):
    NOT_LISTED = "Not on DNC"
    LISTED = "On DNC"
    NO_DATA = "Operator has no data"
    UNCLEAR = "Empty status with another message"
    ERROR = "Error 500"
    TIMEOUT = "No answer"
    TOKEN_REFUSED = "Token refused"  # noqa: S105
    FAILED = "Answer says the check failed"
    LISTED_LATER = "Not on DNC at the first check, on DNC afterwards"


class Bot(StrEnum):
    VERIFIED = "Customer verified"
    FAILED = "Verification failed"
    NO_ANSWER = "Customer does not answer"
    BUSY = "Customer is busy"
    SECOND_TIME = "No answer at the first call, verified at the second"
    NO_RESULT = "Call accepted, result never arrives"
    TWICE = "Result arrives twice"
    LATE = "Result arrives late"
    ERROR = "Error 500, no call"
    TIMEOUT = "No answer to the request, but the customer is called"
    NOT_LISTED = "Success, but our number is missing from the answer"
    UNKNOWN_RESULT = "Result with an unknown disposition"
    REFUSED = "Request refused, no call"
    CALLBACK = "Customer asks for a callback, verified at the callback"
    CALLBACK_ALWAYS = "Customer asks for a callback at every call"
    CALLBACK_EVENING = "Customer asks for a callback at 20:00, verified at the callback"


class Email(StrEnum):
    VERIFIED = "Delivered, then verified"
    FAILED = "Delivered, then verification failed"
    BOUNCED = "Bounced"
    NO_RESPONSE = "Delivered, then the vendor reports no response"
    NO_RESULT = "Email accepted, result never arrives"
    TWICE = "Result arrives twice"
    LATE = "Result arrives late"
    ERROR = "Error 500, no email"
    REFUSED = "Request refused, no email"
    TIMEOUT = "No answer to the request, but the email is sent"


# Last two digits of the number. Every other ending: not on DNC, customer verified.
NUMBERS: dict[str, tuple[Dnc, Bot]] = {
    "01": (Dnc.LISTED, Bot.VERIFIED),
    "02": (Dnc.NO_DATA, Bot.VERIFIED),
    "03": (Dnc.UNCLEAR, Bot.VERIFIED),
    "04": (Dnc.ERROR, Bot.VERIFIED),
    "05": (Dnc.TIMEOUT, Bot.VERIFIED),
    "06": (Dnc.TOKEN_REFUSED, Bot.VERIFIED),
    "07": (Dnc.FAILED, Bot.VERIFIED),
    "08": (Dnc.LISTED_LATER, Bot.NO_ANSWER),
    "10": (Dnc.NOT_LISTED, Bot.VERIFIED),
    "11": (Dnc.NOT_LISTED, Bot.FAILED),
    "12": (Dnc.NOT_LISTED, Bot.NO_ANSWER),
    "13": (Dnc.NOT_LISTED, Bot.BUSY),
    "14": (Dnc.NOT_LISTED, Bot.SECOND_TIME),
    "15": (Dnc.NOT_LISTED, Bot.NO_RESULT),
    "16": (Dnc.NOT_LISTED, Bot.TWICE),
    "17": (Dnc.NOT_LISTED, Bot.LATE),
    "18": (Dnc.NOT_LISTED, Bot.ERROR),
    "19": (Dnc.NOT_LISTED, Bot.TIMEOUT),
    "20": (Dnc.NOT_LISTED, Bot.NOT_LISTED),
    "21": (Dnc.NOT_LISTED, Bot.UNKNOWN_RESULT),
    "22": (Dnc.NOT_LISTED, Bot.REFUSED),
    "23": (Dnc.NOT_LISTED, Bot.CALLBACK),
    "24": (Dnc.NOT_LISTED, Bot.CALLBACK_ALWAYS),
    "25": (Dnc.NOT_LISTED, Bot.CALLBACK_EVENING),
}

# Word before the @, e.g. bounced@example.com. Every other address: verified.
EMAILS: dict[str, Email] = {
    "failed": Email.FAILED,
    "bounced": Email.BOUNCED,
    "noresponse": Email.NO_RESPONSE,
    "noresult": Email.NO_RESULT,
    "twice": Email.TWICE,
    "late": Email.LATE,
    "error": Email.ERROR,
    "refused": Email.REFUSED,
    "timeout": Email.TIMEOUT,
}

# Made-up numbers only: 0500000000 to 0500099999.
_TEST_NUMBER = re.compile(r"0?(50000\d{4})")


def test_number(value: object) -> str | None:
    """The number without its first 0, or None if it is not one of our test numbers."""
    match = _TEST_NUMBER.fullmatch(str(value))
    return match[1] if match else None


def for_number(number: str) -> tuple[Dnc, Bot]:
    return NUMBERS.get(number[-2:], (Dnc.NOT_LISTED, Bot.VERIFIED))


def for_email(address: str) -> Email:
    return EMAILS.get(address.partition("@")[0].lower(), Email.VERIFIED)
