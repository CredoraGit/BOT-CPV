"""Reads, checks and fills in the raw request of an Email CPV API.

The Admin pastes a complete request: method, URL, headers, an empty line and the body.
{{Customer Email}} is filled from the case, {{case_id}} and {{attempt_id}} by the system, and
{{secret:NAME}} from .env. The body is read as data first and filled in afterwards, so a
customer's name can never change the structure of the request.
"""

import json
import re
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import parse_qsl, quote, urlencode, urlsplit

from app.core.errors import Refused
from app.core.settings import get_settings

SYSTEM_PLACEHOLDERS = {"case_id", "attempt_id"}
SECRET_PREFIX = "secret:"  # noqa: S105
MAX_LENGTH = 20_000

_PLACEHOLDER = re.compile(r"\{\{\s*([^{}]+?)\s*\}\}")
_HEADER_NAME = re.compile(r"[A-Za-z0-9!#$%&'*+.^_`|~-]+")
# Set by the sending program itself. They are often part of a copied request.
_AUTOMATIC_HEADERS = {
    "host",
    "content-length",
    "connection",
    "transfer-encoding",
    "accept-encoding",
}
_KEY_NAME = re.compile(
    r"api[-_ ]?key|token|secret|passw|pwd|credential|authorization|cookie|signature|^sig$",
    re.IGNORECASE,
)
_UUID = re.compile(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}", re.IGNORECASE)
_LONG_CODE = re.compile(r"(?=\S*[0-9])(?=\S*[A-Za-z])[A-Za-z0-9_\-.+/=]{32,}")


class RequestProblem(Refused):
    """The pasted request cannot be used."""


@dataclass(frozen=True)
class Request:
    method: str
    url: str
    headers: dict[str, str]
    content: bytes


@dataclass(frozen=True)
class Template:
    method: str
    url: str
    headers: dict[str, str]
    # JSON data, a list of form pairs, or None when there is no body.
    body: Any
    is_form: bool
    names: frozenset[str]

    @property
    def fields(self) -> set[str]:
        """CPV Master fields this request needs."""
        return {
            name
            for name in self.names
            if name not in SYSTEM_PLACEHOLDERS and not name.startswith(SECRET_PREFIX)
        }

    @property
    def secrets(self) -> set[str]:
        return {n.removeprefix(SECRET_PREFIX) for n in self.names if n.startswith(SECRET_PREFIX)}

    @property
    def origin(self) -> str:
        parts = urlsplit(self.url)
        origin = f"{parts.scheme}://{parts.netloc}".lower()
        # 443 is what https uses anyway.
        return origin.removesuffix(":443") if parts.scheme == "https" else origin

    @property
    def address(self) -> str:
        """Address without the part after "?", safe for the audit log."""
        return f"{self.origin}{urlsplit(self.url).path}"

    def check_environment(self) -> None:
        """The server must be approved, and every key must exist, in .env."""
        settings = get_settings()
        host = self.origin.removeprefix("https://")
        if host not in settings.approved_email_hosts:
            raise RequestProblem(
                f"The server {host} is not approved. IT must add it to EMAIL_API_HOSTS in .env."
            )
        missing = sorted(self.secrets - settings.vendor_secrets.keys())
        if missing:
            raise RequestProblem(
                f"There is no key named {missing[0]}. IT must add it to EMAIL_API_SECRETS in .env."
            )

    def fill(self, values: Mapping[str, str]) -> Request:
        """`values` holds the case fields plus case_id and attempt_id."""
        self.check_environment()
        secrets = get_settings().vendor_secrets
        known = dict(values) | {SECRET_PREFIX + name: secret for name, secret in secrets.items()}

        def replace(text: str, change: Callable[[str], str] = str) -> str:
            return _PLACEHOLDER.sub(lambda match: change(known[match[1]]), text)

        def walk(value: Any) -> Any:
            if isinstance(value, str):
                return replace(value)
            if isinstance(value, dict):
                return {name: walk(item) for name, item in value.items()}
            if isinstance(value, list):
                return [walk(item) for item in value]
            return value

        content = b""
        if self.is_form:
            content = urlencode([(name, replace(value)) for name, value in self.body]).encode()
        elif self.body is not None:
            content = json.dumps(walk(self.body)).encode()
        return Request(
            self.method,
            replace(self.url, lambda value: quote(value, safe="")),
            {name: replace(value) for name, value in self.headers.items()},
            content,
        )


def parse(raw: str) -> Template:
    if len(raw) > MAX_LENGTH:
        raise RequestProblem("The request is too long.")
    head, _, body_text = raw.replace("\r\n", "\n").strip().partition("\n\n")
    first, *header_lines = head.split("\n")
    method, url = _read_first_line(first)
    headers = _read_headers(header_lines)
    content_type = next((v for n, v in headers.items() if n.lower() == "content-type"), "")
    body, is_form = _read_body(body_text.strip(), content_type.partition(";")[0].strip().lower())

    names: set[str] = set()
    for text in [url, *headers.values(), *_texts(body, is_form)]:
        names.update(_PLACEHOLDER.findall(text))
        if "{{" in _PLACEHOLDER.sub("", text):
            raise RequestProblem("A placeholder is not complete. Write it like {{Customer Email}}.")
    for name in names:
        is_secret = name.lower().startswith("secret")
        if is_secret and not re.fullmatch(r"secret:[A-Z][A-Z0-9_]*", name):
            raise RequestProblem("Write keys like {{secret:EIB_EMAIL_KEY}}, in capital letters.")
    return Template(method, url, headers, body, is_form, frozenset(names))


def _read_first_line(line: str) -> tuple[str, str]:
    method, _, url = line.strip().partition(" ")
    url = re.sub(r"\s+HTTP/[\d.]+$", "", url.strip())
    if method.upper() not in {"POST", "PUT", "PATCH"}:
        raise RequestProblem("The first line must look like: POST https://server.com/address")
    plain = _PLACEHOLDER.sub("x", url)
    try:
        parts = urlsplit(plain)
        # Reading the port fails when it is not a number.
        host = parts.hostname if parts.port is None or parts.port > 0 else None
    except ValueError:
        host = None
    if not host or re.search(r"[^\x21-\x7e]|\\", plain):
        raise RequestProblem("The first line must contain a complete address, such as https://...")
    http_allowed = get_settings().environment != "production"
    if parts.scheme != "https" and not (parts.scheme == "http" and http_allowed):
        raise RequestProblem("The address must start with https://")
    if parts.username is not None or parts.fragment:
        raise RequestProblem("The address must not contain a password or a # part.")
    if "{{" in urlsplit(url).netloc:
        raise RequestProblem("The server name cannot contain a placeholder.")
    for used in set(_PLACEHOLDER.findall(url)) - SYSTEM_PLACEHOLDERS:
        # Power Automate needs a key in the address. We leave it out of our own logs.
        if not used.lower().startswith("secret"):
            raise RequestProblem("Customer data cannot be part of the address. Use the body.")
    for name, value in parse_qsl(urlsplit(url).query):
        _refuse_key(name, value, unless="{{")
    return method.upper(), url


def _read_headers(lines: list[str]) -> dict[str, str]:
    headers: dict[str, str] = {}
    for line in lines:
        name, colon, value = line.partition(":")
        name, value = name.strip(), value.strip()
        if not colon or not _HEADER_NAME.fullmatch(name):
            raise RequestProblem(
                "Each line under the address must look like Name: value. "
                "Leave one empty line before the body."
            )
        if name.lower() in _AUTOMATIC_HEADERS:
            continue
        if name.lower() in {existing.lower() for existing in headers}:
            raise RequestProblem(f"The header {name} appears twice.")
        for used in _PLACEHOLDER.findall(value):
            if used not in SYSTEM_PLACEHOLDERS and not used.lower().startswith("secret"):
                raise RequestProblem("Customer data can only be used in the body, not in headers.")
        if not re.fullmatch(r"[\x20-\x7e]*", value):
            raise RequestProblem(f"The header {name} contains a character that is not allowed.")
        _refuse_key(name, value, unless="{{")
        headers[name] = value
    return headers


def _read_body(text: str, content_type: str) -> tuple[Any, bool]:
    if not text:
        return None, False
    if content_type == "application/x-www-form-urlencoded":
        pairs = parse_qsl(text, keep_blank_values=True)
        for name, value in pairs:
            _check_body_text(name, value)
        return pairs, True
    if content_type != "application/json" and not content_type.endswith("+json"):
        raise RequestProblem("Add the header Content-Type: application/json for the body.")
    try:
        body = json.loads(text)
    except ValueError as error:
        line = getattr(error, "lineno", 1)
        raise RequestProblem(
            f"The body is not valid JSON (line {line} of the body). "
            'Placeholders must be inside quotes, like "{{Customer Email}}".'
        ) from None
    except RecursionError:
        raise RequestProblem("The body has too many levels.") from None
    for name, value in _named_texts(body):
        _check_body_text(name, value)
    return body, False


def _check_body_text(name: str, value: str) -> None:
    if "{{" in name:
        raise RequestProblem("Placeholders can be used as values in the body, not as names.")
    _refuse_key(name, value, unless="{{")


def _refuse_key(name: str, value: str, unless: str) -> None:
    """Refuse a key typed into the request. Keys belong in .env (D5, D7)."""
    named_like_key = bool(_KEY_NAME.search(name)) and bool(value) and unless not in value
    rest = _UUID.sub("", _PLACEHOLDER.sub(" ", value))
    if named_like_key or any(_LONG_CODE.fullmatch(word) for word in rest.split()):
        raise RequestProblem(
            f'"{name}" seems to contain a real key. IT must store the key in .env, '
            "and you write {{secret:NAME}} here instead."
        )


def _named_texts(value: Any, name: str = "") -> Iterator[tuple[str, str]]:
    """Every text in JSON data with its name. Each name also appears once with an empty text."""
    if isinstance(value, str):
        yield name, value
    elif isinstance(value, dict):
        for key, item in value.items():
            yield key, ""
            yield from _named_texts(item, key)
    elif isinstance(value, list):
        for item in value:
            yield from _named_texts(item, name)


def _texts(body: Any, is_form: bool) -> list[str]:
    return [value for _, value in (body if is_form else _named_texts(body))]
