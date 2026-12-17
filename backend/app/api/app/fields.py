"""Text types shared by the request bodies."""

from typing import Annotated

from pydantic import AfterValidator, Field, StringConstraints


def _one_line(value: str) -> str:
    if not value.isprintable():
        raise ValueError("must be a single line without special characters")
    return value


def _field_name(value: str) -> str:
    # These have a meaning in placeholders such as {{Customer Email}} and {{secret:NAME}}.
    if "{" in value or "}" in value or value.lower().startswith("secret:"):
        raise ValueError("must not contain { or }, or start with secret:")
    return value


Name = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=100),
    AfterValidator(_one_line),
]
# An ID in the calling system.
BotId = Annotated[int, Field(ge=1, le=2_147_483_647)]
FieldName = Annotated[Name, AfterValidator(_field_name)]
Description = Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)]
