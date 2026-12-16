import pytest

from app.core.masking import HIDDEN, mask, mask_for_audit, redact_text


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("+971501234821", f"{HIDDEN} 4821"),
        ("784-1990-1234721-5", f"{HIDDEN} 7215"),
        ("APP-558210", f"{HIDDEN} 8210"),
        ("customer@example.com", f"c{HIDDEN}@example.com"),
        ("c@example.com", f"{HIDDEN}@example.com"),
        # Short values would be mostly visible, so they are hidden completely.
        ("18,500", HIDDEN),
        ("18,500.00", HIDDEN),
        ("AED 18,500", HIDDEN),
        ("12/04/1988", HIDDEN),
        ("12345678", HIDDEN),
        ("123456789", f"{HIDDEN} 6789"),
        # Missing data stays visible as missing.
        ("", ""),
        ("  ", "  "),
        (None, None),
    ],
)
def test_mask(value, expected):
    assert mask(value) == expected


def test_length_of_a_hidden_value_is_not_revealed():
    assert mask("1") == mask("12345678")


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("+971501234821", f"{HIDDEN} 4821"),
        ("Priya Narayanan", HIDDEN),
        ("أحمد عبد الرحمن", HIDDEN),
        ("customer@example.com", f"c{HIDDEN}@example.com"),
        ("", ""),
        (None, None),
    ],
)
def test_audit_masking_never_keeps_part_of_a_name(value, expected):
    assert mask_for_audit(value) == expected


@pytest.mark.parametrize(
    ("text", "values", "expected"),
    [
        ("My number is 050 123 4821.", [], f"My number is {HIDDEN}."),
        ("Born 12/04/1988, yes", [], f"Born {HIDDEN}, yes"),
        ("رقمي ٠٥٠١٢٣٤٨٢١ شكرا", [], f"رقمي {HIDDEN} شكرا"),
        ("Write to a.b@example.com.", [], f"Write to {HIDDEN}."),
        ("I earn 18 500 dirhams", ["18,500"], f"I earn {HIDDEN} dirhams"),
        ("Is this OMAR HASSAN?", ["Omar", "Omar Hassan"], f"Is this {HIDDEN}?"),
        # Parts of other words, and short numbers, are left alone.
        ("Marketing at 10:15, retry 2", ["Mark"], "Marketing at 10:15, retry 2"),
        ("Bot: 123\nCustomer: 456", [], "Bot: 123\nCustomer: 456"),
        ("Nothing here", [None, "", "a"], "Nothing here"),
        (None, ["x"], None),
    ],
)
def test_redact_text(text, values, expected):
    assert redact_text(text, values) == expected


def test_redacting_a_long_transcript_is_fast():
    text = "1 - " * 20_000 + "a b c " * 20_000 + "x" * 20_000 + " " * 20_000
    assert redact_text(text, ["784-1990-1234567-1", "Omar Hassan", "abcabcabd"])
