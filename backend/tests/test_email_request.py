import json

import pytest
from pydantic import SecretStr

from app.core.errors import Refused
from app.services.email_request import parse

GOOD = """POST https://api.vendor.com/v1/verify HTTP/1.1
Host: api.vendor.com
Authorization: Bearer {{secret:EIB_KEY}}
Content-Type: application/json

{"case_id": "{{case_id}}", "to": [{"name": "{{Customer Name}}", "email": "{{Customer Email}}"}],
 "template": "9b2f6c1e-8d47-4a55-b0c3-1f2e3d4c5b6a", "count": 2}
"""
VALUES = {
    "Customer Name": 'Omar "Al" \\ {{secret:EIB_KEY}}\n","admin":"yes',
    "Customer Email": "omar@example.com",
    "case_id": "CPV-1 /?",
    "attempt_id": "a1",
}


def request(first="POST https://api.vendor.com/v1", headers="", body='{"a": "b"}'):
    return f"{first}\nContent-Type: application/json\n{headers}\n\n{body}".replace("\n\n\n", "\n\n")


def test_reads_a_complete_request(vendor):
    template = parse(GOOD.replace("\n", "\r\n"))
    assert template.fields == {"Customer Name", "Customer Email"}
    assert template.secrets == {"EIB_KEY"}
    assert template.address == "https://api.vendor.com/v1/verify"
    assert "Host" not in template.headers


def test_customer_data_cannot_change_the_request(vendor):
    filled = parse(GOOD).fill(VALUES)
    body = json.loads(filled.content)
    assert body["to"] == [{"name": VALUES["Customer Name"], "email": "omar@example.com"}]
    assert body.keys() == {"case_id", "to", "template", "count"}
    assert filled.headers["Authorization"] == "Bearer real-key-1"
    # A placeholder typed by a customer is sent as plain text and never filled in.
    assert b"real-key-1" not in filled.content


def test_form_body_and_address_are_escaped(vendor):
    raw = (
        "PUT https://api.vendor.com/cases/{{ case_id }}?try={{attempt_id}}\n"
        "Content-Type: application/x-www-form-urlencoded; charset=utf-8\n\n"
        "email={{Customer Email}}&name={{Customer Name}}"
    )
    filled = parse(raw).fill(VALUES | {"Customer Name": "A&admin=1"})
    assert filled.url == "https://api.vendor.com/cases/CPV-1%20%2F%3F?try=a1"
    assert filled.content == b"email=omar%40example.com&name=A%26admin%3D1"


@pytest.mark.parametrize(
    ("raw", "message"),
    [
        (request("GET https://api.vendor.com/v1"), "first line"),
        (request("POST /v1/verify"), "complete address"),
        (request("POST https://api.vendor.com:port/"), "complete address"),
        (request("POST https://api.vendor.com\\@evil.com/"), "complete address"),
        (request("POST ftp://api.vendor.com/"), "https"),
        (request("POST https://user:pw@api.vendor.com/"), "password"),
        (request("POST https://{{case_id}}.vendor.com/"), "server name"),
        (request("POST https://api.vendor.com/{{Customer Email}}"), "part of the address"),
        (request("POST https://api.vendor.com/?sig=abc"), "real key"),
        (request("POST https://api.vendor.com/?k={{secret:eib}}"), "capital letters"),
        (request("POST https://{{secret:EIB_KEY}}.vendor.com/"), "server name"),
        (request("POST https://api.vendor.com/?api_key=xyz"), "real key"),
        (request(headers="Not a header"), "Name: value"),
        (request(headers="content-type: text/plain"), "twice"),
        (request(headers="X-Name: {{Customer Name}}"), "only be used in the body"),
        (request(headers="Authorization: Bearer abc"), "real key"),
        (request(headers="X-Custom: abcdefghijklmnopqrstuvwxyz0123456789"), "real key"),
        (request(headers="X-API-Key: {{secret:eib}}"), "capital letters"),
        (request(body='{"password": "hunter2"}'), "real key"),
        (request(body='{"id": {{case_id}}}'), "inside quotes"),
        (request(body='{"{{case_id}}": "x"}'), "not as names"),
        (request(body='{"a": "{{Customer Email"}'), "not complete"),
        ("POST https://api.vendor.com/\n\nhello", "Content-Type"),
    ],
)
def test_unusable_request_is_explained(vendor, raw, message):
    with pytest.raises(Refused, match=message) as error:
        parse(raw)
    assert "hunter2" not in str(error.value)


def test_http_is_refused_in_production(vendor):
    raw = request("POST http://api.vendor.com/")
    parse(raw)
    vendor(environment="production")
    with pytest.raises(Refused, match="https"):
        parse(raw)


def test_server_and_key_must_be_set_up_by_it(vendor):
    parse(GOOD).check_environment()
    for url in (
        "https://evil.com",
        "https://api.vendor.com.evil.com",
        "https://api.vendor.com:8443",
    ):
        with pytest.raises(Refused, match="not approved"):
            parse(request(f"POST {url}/")).check_environment()
    with pytest.raises(Refused, match="no key named OTHER"):
        parse(request(body='{"a": "{{secret:OTHER}}"}')).check_environment()


def test_approval_is_checked_again_when_sending(vendor):
    template = parse(GOOD)
    vendor(email_api_hosts="")
    with pytest.raises(Refused, match="not approved"):
        template.fill(VALUES)


def test_power_automate_request(vendor):
    """Its address holds a key and port 443."""
    vendor(
        email_api_hosts="flow.example.com:443",
        email_api_secrets=SecretStr("FLOW_SIG=a/b+c=;FLOW_KEY=k1"),
    )
    raw = (
        "POST https://flow.example.com:443/workflows/1/paths/invoke"
        "?api-version=1&sp=%2Ftriggers%2Fmanual%2Frun&sv=1.0&sig={{secret:FLOW_SIG}}\n"
        "Content-Type: application/json\nx-api-key: {{secret:FLOW_KEY}}\n\n"
        '{\n  "customerEmail"     : "{{Customer Email}}"\n}'
    )
    template = parse(raw)
    assert template.address == "https://flow.example.com/workflows/1/paths/invoke"
    filled = template.fill(VALUES)
    assert filled.url.endswith(
        "?api-version=1&sp=%2Ftriggers%2Fmanual%2Frun&sv=1.0&sig=a%2Fb%2Bc%3D"
    )
    assert filled.headers["x-api-key"] == "k1"
