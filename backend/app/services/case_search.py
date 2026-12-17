"""Searching cases although every value is stored encrypted (plan, R4).

Each case keeps short fingerprints of its values. They cannot be turned back into the values
without FINGERPRINT_KEY. Each one belongs to a field name, so what may be searched follows the
Mask ticks and the rights of the person at that moment.
"""

import re
import unicodedata
from collections import defaultdict
from collections.abc import Iterable

from sqlalchemy import ColumnElement, and_, false, or_

from app.core.contact import normalise_mobile
from app.core.encryption import fingerprint
from app.core.masking import SHORT
from app.models import Case, CpvMaster

# Words are found by their first letters: from 2 letters, up to 12.
SHORTEST, LONGEST = 2, 12
MAX_WORDS = 60
_WORD = re.compile(r"[^\W_]+")
_CASE_NUMBER = re.compile(r"(?:cpv)?[\s-]*([0-9]{1,12})", re.IGNORECASE)


def _words(text: str) -> list[str]:
    return _WORD.findall(unicodedata.normalize("NFKC", text).casefold())


def _token(kind: str, field: str, text: str) -> int:
    """As a number, because PostgreSQL compares numbers much faster than texts."""
    return int(fingerprint(f"search {kind}:{field}", text)[:16], 16) - 2**63


def _whole(text: str) -> set[str]:
    """The complete value. All ways to write a mobile number are the same."""
    return {"".join(_words(value)) for value in (text, normalise_mobile(text)) if value} - {""}


def tokens_for(values: dict[str, str]) -> list[int]:
    tokens = set()
    for field, value in values.items():
        tokens |= {_token("whole", field, whole) for whole in _whole(value)}
        for word in _words(value)[:MAX_WORDS]:
            ends = range(SHORTEST, min(len(word), LONGEST) + 1)
            tokens |= {_token("word", field, word[:end]) for end in ends}
    return sorted(tokens)


def matches(masters: Iterable[tuple[CpvMaster, bool]], text: str) -> ColumnElement[bool]:
    """`masters` are the ones the person may open, each with "may see masked values".

    Hidden values are only found when typed completely. Values that are hidden because they are
    short, such as a salary, are not found at all: they could be guessed by trying.
    """
    words = [word[:LONGEST] for word in _words(text) if len(word) >= SHORTEST][:MAX_WORDS]
    whole = _whole(text)
    long = [value for value in whole if len(value) > SHORT]
    # Most CPV Masters have the same fields and rights, so they are searched together.
    alike = defaultdict(list)
    for master, sees_masked in masters:
        shown = frozenset(f.name for f in master.all_fields if sees_masked or not f.is_masked)
        hidden = frozenset(f.name for f in master.all_fields) - shown
        alike[shown, hidden].append(master.id)
    found = []
    for (shown, hidden), master_ids in alike.items():
        exact = [_token("whole", field, value) for field in shown for value in whole]
        exact += [_token("whole", field, value) for field in hidden for value in long]
        either = [Case.search_tokens.overlap(exact)] if exact else []
        if words and shown:
            # Every word must be found, in whichever field.
            each = [[_token("word", field, word) for field in shown] for word in words]
            either.append(and_(*(Case.search_tokens.overlap(tokens) for tokens in each)))
        if either:
            found.append(and_(Case.cpv_master_id.in_(master_ids), or_(*either)))
    number = _CASE_NUMBER.fullmatch(text.strip())
    if number:
        # The caller also limits the search to masters this person may open.
        found.append(Case.id == int(number[1]))
    return or_(false(), *found)
