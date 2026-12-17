"""Mobile numbers and email addresses, as typed by people."""

import re
import unicodedata

from pydantic import EmailStr, TypeAdapter, ValidationError

_EMAIL = TypeAdapter(EmailStr)
# 050 123 4567, 971501234567, +971 (0)50 123 4567 and 00971501234567 are the same number.
_UAE_MOBILE = re.compile(r"(?:(?:\+|00)?9710?|0)?(5\d{8})")


def normalise_mobile(value: str) -> str | None:
    """`050 123 4567` becomes `+971501234567`. None if it is not a UAE mobile number."""
    # Also understands Arabic digits. Invisible characters are often copied along with a number.
    text = "".join(
        str(unicodedata.digit(char, char))
        for char in value
        if unicodedata.category(char) not in {"Cf", "Zs", "Cc"} and char not in "-().–"
    )
    match = _UAE_MOBILE.fullmatch(text)
    return f"+971{match[1]}" if match else None


def normalise_email(value: str) -> str | None:
    try:
        return _EMAIL.validate_python(value.strip())
    except ValidationError:
        return None
