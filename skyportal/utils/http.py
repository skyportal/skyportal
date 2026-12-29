import json
import re

from baselayer.app.env import load_env

_, cfg = load_env()

REDACTED = "REDACTED"
SENSITIVE_NAME = re.compile(
    r"authorization|cookie|passw|userpass|secret|token|api.?key|hashuser|^(pass|trt)$",
    re.IGNORECASE,
)
QUERY_VALUE = re.compile(r"(?<![\w.%-])([\w.%-]+)=([^&\s\"<>]+)")
SLACK_WEBHOOK = re.compile(
    rf"({re.escape(cfg['slack.expected_url_preamble'].rstrip('/'))}"
    r"/services/[^/\s\"]+/[^/\s\"]+/)[^/\s\"]+"
)


def redact_text(text):
    """Replace the credentials in a URL, a JSON body or any text with name=value pairs."""
    if text[:1] in ("{", "["):
        try:
            data = json.loads(text)
        except ValueError:
            pass
        else:
            redacted = redact(data)
            return text if redacted == data else json.dumps(redacted)
    text = SLACK_WEBHOOK.sub(rf"\1{REDACTED}", text)
    return QUERY_VALUE.sub(
        lambda m: f"{m[1]}={REDACTED}" if SENSITIVE_NAME.search(m[1]) else m[0], text
    )


def redact(value, name=""):
    """A copy of a serialized request or response without its credentials."""
    sensitive = SENSITIVE_NAME.search(name)
    if isinstance(value, dict):
        return {k: redact(v, name if sensitive else k) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [redact(item, name) for item in value]
    if not isinstance(value, str) or not value:
        return value
    return REDACTED if sensitive else redact_text(value)


def serialize_requests_request_xml(payload):
    return {"payload": payload}


def serialize_requests_response(response):
    return redact(
        {
            "headers": dict(response.headers),
            "content": response.text,
            "cookies": response.cookies.get_dict(),
            "elapsed": response.elapsed.total_seconds(),
            "status_code": response.status_code,
            "ok": response.ok,
        }
    )


def serialize_requests_response_xml(response):
    return {"response": response}


def serialize_tornado_request(handler):
    return redact(
        {
            "headers": dict(handler.request.headers),
            "body": handler.request.body.decode(),
            "url": handler.request.uri,
            "method": handler.request.method,
        }
    )


def serialize_aiohttp_request(method, url, headers=None, body=None):
    """Serialize an outgoing aiohttp request from its call arguments."""
    if isinstance(body, bytes):
        body = body.decode()
    elif body is not None and not isinstance(body, str):
        body = json.dumps(body)
    return redact(
        {
            "headers": dict(headers or {}),
            "body": body if body is not None else "",
            "url": str(url),
            "method": str(method).upper(),
        }
    )


async def serialize_aiohttp_response(response, content=None):
    """Serialize an aiohttp ClientResponse to the FacilityTransaction shape.

    Pass ``content`` if the body has already been read (e.g. ``await
    response.text()``) to avoid reading the stream twice."""
    if content is None:
        content = await response.text()
    return redact(
        {
            "headers": dict(response.headers),
            "content": content,
            "cookies": {key: morsel.value for key, morsel in response.cookies.items()},
            "elapsed": None,  # aiohttp does not expose request elapsed time
            "status_code": response.status,
            "ok": response.status < 400,
        }
    )
