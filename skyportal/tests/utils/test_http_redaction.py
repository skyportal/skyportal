import asyncio
import json
import time
from http.cookies import SimpleCookie
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest
import requests
from aiohttp import web

from skyportal.facility_apis import atlas, ztf
from skyportal.models import (
    Allocation,
    FacilityTransaction,
    FacilityTransactionRequest,
    FollowupRequest,
    Obj,
)
from skyportal.utils import http

SECRET = "dummy-s3cret-value-0123456789"


@pytest.mark.parametrize(
    "header",
    [
        "Authorization",
        "authorization",
        "Proxy-Authorization",
        "Cookie",
        "X-Api-Key",
        "X-Redmine-API-Key",
        "X-Browser-Password",
        "TRT",
    ],
)
def test_credential_headers_are_redacted(header):
    recorded = http.serialize_aiohttp_request(
        "get", "https://x.test/a", {header: SECRET, "Accept": "application/json"}
    )
    assert recorded == {
        "headers": {header: "REDACTED", "Accept": "application/json"},
        "body": "",
        "url": "https://x.test/a",
        "method": "GET",
    }


@pytest.mark.parametrize(
    "text",
    [
        f"https://x.test/a?ra=1.5&userpass={SECRET}&dec=2",
        f"https://x.test/a?ra=1.5&password={SECRET}'tail&dec=2",
        f"https://user:{SECRET}@x.test/a?ra=1.5",
        f"ra=1.5&user%5Bpassword%5D={SECRET}",
        json.dumps({"ra": 1.5, "nested": [{"apiKey": SECRET}]}),
        json.dumps({"ra": 1.5, "url": f"https://x.test/?token={SECRET}"}),
        json.dumps(
            {"ra": 1.5, "url": f"https://hooks.slack.com/services/T0/B0/{SECRET}"}
        ),
        f'<ra>1.5</ra><t:Password type="x">{SECRET}</t:Password>',
        f"<ra>1.5</ra><Password><![CDATA[{SECRET}]]></Password>",
        f"<a ra='1.5' password='{SECRET}'>",
        f'<input type="hidden" name="hashuser" value="{SECRET}"> 1.5',
        f'<a href="b.php?ra=1.5&amp;hashuser={SECRET}&amp;c=1">go</a>',
        f"ra 1.5: {{'token': '{SECRET}', 'a': 1}}",
        f"ra 1.5 rejected, sent Authorization: Token {SECRET}",
        f"ra: 1.5\nX-Api-Key: {SECRET}",
    ],
)
def test_credentials_in_text_are_redacted(text):
    redacted = http.redact_text(text)
    assert SECRET not in redacted
    assert "tail" not in redacted
    assert "1.5" in redacted
    assert "REDACTED" in redacted
    assert http.redact_text(redacted) == redacted


@pytest.mark.parametrize(
    "text",
    [
        "",
        '{"id":  7, "requests": [{"passband": "r", "state": "PENDING"}]}',
        "{'not': json",
        '{"authenticationToken": {"verified": true}, "id": "C1"}',
        "https://x.test/newobservation?ra=1&filter=r",
        '<RTML uid="abc" mode="confirm"><Contact>PI</Contact></RTML>',
        "insert_id = 1234<br>insert_id = 5678",
        "Error: invalid token",
    ],
)
def test_text_without_credentials_is_unchanged(text):
    assert http.redact_text(text) == text


def test_large_bodies_are_scanned_quickly():
    text = "x " + "QUJD" * 500_000
    start = time.monotonic()
    assert http.redact_text(text) == text
    assert time.monotonic() - start < 5


def test_responses_hide_cookies():
    response = SimpleNamespace(
        headers={"Set-Cookie": f"session={SECRET}", "Server": "nginx"},
        cookies=SimpleCookie({"session": SECRET}),
        status=201,
    )
    recorded = asyncio.run(http.serialize_aiohttp_response(response, '{"id": 3}'))
    assert recorded["headers"] == {"Set-Cookie": "REDACTED", "Server": "nginx"}
    assert recorded["cookies"] == {"session": "REDACTED"}
    assert recorded["content"] == '{"id": 3}'

    response = requests.Response()
    response.status_code = 200
    response._content = f'{{"id": 3, "access_token": "{SECRET}"}}'.encode()
    response.cookies.set("session", SECRET)
    recorded = http.serialize_requests_response(response)
    assert recorded["cookies"] == {"session": "REDACTED"}
    assert json.loads(recorded["content"]) == {"id": 3, "access_token": "REDACTED"}


def test_inbound_requests_hide_the_senders_token():
    request = SimpleNamespace(
        headers={"Authorization": f"token {SECRET}", "Host": "x.test"},
        body=b'{"new_status": "complete"}',
        uri=f"/api/facility?token={SECRET}",
        method="POST",
    )
    recorded = http.serialize_tornado_request(SimpleNamespace(request=request))
    assert SECRET not in json.dumps(recorded)
    assert recorded["headers"]["Host"] == "x.test"
    assert recorded["body"] == '{"new_status": "complete"}'


def test_xml_payloads_are_redacted():
    xml = f"<RTML><Username>pi</Username><Password>{SECRET}</Password></RTML>"
    expected = xml.replace(SECRET, "REDACTED")
    assert http.serialize_requests_request_xml(xml) == {"payload": expected}
    assert http.serialize_requests_response_xml(xml) == {"response": expected}


def test_redaction_leaves_the_payload_being_sent_alone():
    payload = {"token": SECRET, "targets": [{"password": SECRET}]}
    http.serialize_aiohttp_request("POST", "https://x.test", None, payload)
    assert payload == {"token": SECRET, "targets": [{"password": SECRET}]}


def test_stored_records_are_redacted_when_serialized():
    transaction = FacilityTransaction(
        request={"headers": {"Authorization": SECRET}, "url": "https://x.test"},
        response={"content": "ok", "cookies": {"a": SECRET}},
    )
    queued = FacilityTransactionRequest(
        method="GET",
        endpoint=f"https://x.test/jobs?email=a&userpass={SECRET}",
        data={"ra": 1.5, "userpass": SECRET},
        headers={"Authorization": SECRET, "Accept": "application/json"},
    )
    for record in (transaction.to_dict(), queued.to_dict()):
        assert SECRET not in str(record)
    assert transaction.to_dict()["request"]["url"] == "https://x.test"
    assert queued.to_dict()["data"]["ra"] == 1.5
    assert queued.headers["Authorization"] == SECRET


@pytest.mark.parametrize(
    "headers", [None, {"Authorization": "Token stale", "Accept": "application/json"}]
)
def test_atlas_queue_takes_the_token_from_the_allocation(headers):
    req = FacilityTransactionRequest(
        method="GET", endpoint="https://atlas.test/queue/1/", headers=headers
    )
    sent = requests.Request(
        **atlas.queue_request_args(req, {"api_token": SECRET})
    ).prepare()
    assert sent.url == "https://atlas.test/queue/1/"
    assert sent.headers["Authorization"] == f"Token {SECRET}"
    assert sent.headers["Accept"] == "application/json"


@pytest.mark.parametrize(
    "query",
    ["", "?email=a&userpass=stale&option=All+recent+jobs&action=Query+Database"],
)
def test_ztf_queue_takes_the_login_from_the_allocation(query):
    req = FacilityTransactionRequest(
        method="GET", endpoint=f"https://ztf.test/jobs.cgi{query}", data={"ra": 1.5}
    )
    altdata = {
        "ipac_email": "pi@x.test",
        "ipac_userpass": SECRET,
        "ipac_http_user": "user",
        "ipac_http_password": "dummy",
    }
    sent = requests.Request(**ztf.queue_request_args(req, altdata)).prepare()
    assert parse_qs(urlsplit(sent.url).query) == {
        "email": ["pi@x.test"],
        "userpass": [SECRET],
        "option": ["All recent jobs"],
        "action": ["Query Database"],
    }
    assert sent.headers["Authorization"].startswith("Basic ")


@pytest.mark.parametrize(
    "module, endpoint, api_class",
    [
        (atlas, "ATLAS_URL", atlas.ATLASAPI),
        (ztf, "ZTF_FORCED_URL", ztf.ZTFAPI),
    ],
)
def test_submitted_requests_store_no_credentials(
    monkeypatch, module, endpoint, api_class
):
    altdata = {
        "api_token": SECRET,
        "ipac_email": "pi@x.test",
        "ipac_userpass": SECRET,
        "ipac_http_user": "user",
        "ipac_http_password": SECRET,
    }
    request = FollowupRequest(
        id=1,
        payload={
            "request_type": "forced_photometry",
            "start_date": "2026-11-01",
            "end_date": "2026-11-02",
        },
        obj=Obj(id="credentials_test", ra=1.5, dec=2.5),
        allocation=Allocation(_altdata=json.dumps(altdata)),
    )
    stored, received = [], []

    class Session:
        add = staticmethod(stored.append)

        async def scalar(self, _):
            return request

        async def commit(self):
            pass

    async def handler(http_request):
        received.append(str(http_request.url) + str(http_request.headers))
        return web.json_response(
            {"url": "https://atlas.test/queue/1/"},
            status=201 if module is atlas else 200,
        )

    async def run():
        app = web.Application()
        app.router.add_route("*", "/{path:.*}", handler)
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        port = site._server.sockets[0].getsockname()[1]
        monkeypatch.setattr(module, endpoint, f"http://127.0.0.1:{port}")
        try:
            await api_class.submit(request, Session())
        finally:
            await runner.cleanup()

    asyncio.run(run())

    assert SECRET in received[0]
    assert request.status == "submitted"
    queued, transaction = stored
    assert isinstance(queued, FacilityTransactionRequest)
    for value in (
        queued.endpoint,
        queued.data,
        queued.params,
        queued.headers,
        transaction.request,
        transaction.response,
    ):
        assert SECRET not in str(value)
    sent = requests.Request(**module.queue_request_args(queued, altdata)).prepare()
    assert SECRET in sent.url + str(sent.headers)
