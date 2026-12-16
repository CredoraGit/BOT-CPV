"""How customer data is hidden on screens, in exports and in the audit log (plan, section 2.7)."""

import re
from collections.abc import Iterable

HIDDEN = "••••••"
VISIBLE = 4
# Values with this many letters and digits or fewer are hidden completely.
SHORT = 8
# In free text, a run of this many digits is treated as customer data.
LONG_NUMBER = 6

_EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")
_EMAIL_IN_TEXT = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_LONG_NUMBER = re.compile(rf"\d(?:[ \t\-./,()]*\d){{{LONG_NUMBER - 1},}}")


def _letters_and_digits(value: str) -> str:
    return "".join(char for char in value if char.isalnum())


def mask(value: str | None) -> str | None:
    """`0501234821` becomes `•••••• 4821`. Empty values stay empty, so missing data is visible."""
    if value is None or not value.strip():
        return value
    value = value.strip()
    if _EMAIL.fullmatch(value):
        name, _, domain = value.rpartition("@")
        return f"{name[0] if len(name) > 1 else ''}{HIDDEN}@{domain}"
    characters = _letters_and_digits(value)
    if len(characters) <= SHORT:
        return HIDDEN
    return f"{HIDDEN} {characters[-VISIBLE:]}"


def mask_for_audit(value: str | None) -> str | None:
    """Stricter, because audit entries are kept forever: the end of a name or address is hidden."""
    masked = mask(value)
    if masked is None or not masked.strip() or "@" in masked:
        return masked
    return masked if masked[-VISIBLE:].isdigit() else HIDDEN


def redact_text(text: str | None, sensitive_values: Iterable[str | None] = ()) -> str | None:
    """Hide known values, email addresses and long numbers inside a transcript or failure reason.

    Values written differently from the stored one, such as numbers spoken as words, are not found.
    """
    if not text:
        return text
    text = _EMAIL_IN_TEXT.sub(HIDDEN, text)
    values = {_letters_and_digits(value) for value in sensitive_values if value}
    # Longest first, so a full name is hidden before the first name inside it.
    for value in sorted(values, key=len, reverse=True):
        if len(value) < 3:
            continue
        spaced = r"[\W_]*".join(map(re.escape, value))
        text = re.sub(rf"(?<![^\W_]){spaced}(?![^\W_])", HIDDEN, text, flags=re.IGNORECASE)
    return _LONG_NUMBER.sub(HIDDEN, text)
