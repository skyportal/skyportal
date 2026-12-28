import json
import re
from urllib.parse import unquote

from baselayer.app.env import load_env

_, cfg = load_env()

REDACTED = "REDACTED"

# Compared with names lowercased and stripped of punctuation, so that
# `X-Api-Key`, `api_key` and `apiKey` are all `apikey`.
SENSITIVE_NAME_PARTS = (
    "accesskey",
    "apikey",
    "authorization",
    "cookie",
    "hashuser",
    "jwt",
    "passphrase",
    "passwd",
    "password",
    "privatekey",
    "secret",
    "signature",
    "token",
    "userpass",
)
# Too short to look for inside other names. TRT sends its token in a `TRT` header.
SENSITIVE_NAMES = {"auth", "pass", "pwd", "trt"}

# A Slack webhook URL carries its secret in the last part of the path.
SLACK_WEBHOOK = re.compile(
    r"((?:https://hooks\.slack\.com|"
    + re.escape(cfg["slack.expected_url_preamble"].rstrip("/"))
    + r")/services/[^/\s\"'<>]+/[^/\s\"'<>]+/)[^/\s\"'<>?&]+"
)
URL_USERINFO = re.compile(r"(://)[^/\s@\"'<>?#]+@")
AUTH_SCHEME = re.compile(
    r"\b(bearer|basic|token)(\s+)(?=[\w+/.~=-]*\d)[\w+/.~=-]{16,}", re.IGNORECASE
)
HEADER_LINE = re.compile(r"^([ \t]*([\w-]+):[ \t]*)(\S.*)$", re.MULTILINE)
QUOTED_KEY = re.compile(
    r"""((["'])([\w.-]+)\2\s*:\s*)(["'])(?:\\.|(?!\4)[^\\\n])*\4""",
)
# The lookbehinds keep the scan linear on long runs such as base64 data.
QUOTED_VALUE = re.compile(
    r"""((?<![\w.:-])([\w.:-]+)\s*=\s*)("[^"]*"|'[^']*')""",
)
BARE_VALUE = re.compile(r"((?<![\w.%\[\]-])([\w.%\[\]-]+)=)([^&\s\"<>]+)")
XML_ELEMENT = re.compile(
    r"(<([\w.:-]+)(?:\s[^<>]*)?>)(?:<!\[CDATA\[.*?\]\]>|[^<]+)(?=</)", re.DOTALL
)
HTML_INPUT = re.compile(r"<input\b[^>]*>", re.IGNORECASE)
INPUT_NAME = re.compile(r"""\b(?:name|type)\s*=\s*["']?([\w.\[\]-]+)""", re.IGNORECASE)
INPUT_VALUE = re.compile(
    r"""(\bvalue\s*=\s*)("[^"]*"|'[^']*'|[^\s"'>]+)""", re.IGNORECASE
)


def is_sensitive(name):
    """Whether a header, parameter or field of this name holds a credential."""
    name = re.sub(r"[^a-z0-9]", "", unquote(str(name)).lower())
    return name in SENSITIVE_NAMES or any(part in name for part in SENSITIVE_NAME_PARTS)


def _redact_named(replacement):
    """A substitution for matches of (prefix, name, value) with a sensitive name."""
    return lambda m: m[1] + replacement if is_sensitive(m[2]) else m[0]


def _redact_input(match):
    if any(is_sensitive(name) for name in INPUT_NAME.findall(match[0])):
        return INPUT_VALUE.sub(rf'\1"{REDACTED}"', match[0])
    return match[0]


def _redact_query(text):
    """Redact a URL or form body, whose values run up to the next `&`."""
    head, mark, query = text.partition("?")
    if not mark:
        head, query = "", text
    pairs = []
    for pair in query.split("&"):
        name, equals, value = pair.partition("=")
        if equals and value and is_sensitive(name):
            pair = f"{name}={REDACTED}"
        pairs.append(pair)
    return head + mark + "&".join(pairs)


def redact_text(text):
    """Replace the credentials in a URL or a JSON, form, XML or plain text body.

    Text without credentials is returned as is."""
    if text.lstrip()[:1] in ("{", "["):
        try:
            data = json.loads(text)
        except (ValueError, RecursionError):
            pass
        else:
            redacted = redact(data)
            return text if redacted == data else json.dumps(redacted)

    text = URL_USERINFO.sub(rf"\1{REDACTED}@", text)
    text = SLACK_WEBHOOK.sub(rf"\1{REDACTED}", text)
    if "=" in text and not re.search(r"[\s\"<>]", text):
        return _redact_query(text)
    text = HTML_INPUT.sub(_redact_input, text)
    text = XML_ELEMENT.sub(_redact_named(REDACTED), text)
    text = QUOTED_KEY.sub(
        lambda m: f"{m[1]}{m[4]}{REDACTED}{m[4]}" if is_sensitive(m[3]) else m[0], text
    )
    text = QUOTED_VALUE.sub(_redact_named(f'"{REDACTED}"'), text)
    text = BARE_VALUE.sub(_redact_named(REDACTED), text)
    text = HEADER_LINE.sub(_redact_named(REDACTED), text)
    return AUTH_SCHEME.sub(rf"\1\2{REDACTED}", text)


def redact(value):
    """A copy of a serialized request or response without its credentials."""
    if isinstance(value, dict):
        return {k: _redact_item(k, v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [redact(item) for item in value]
    if isinstance(value, str):
        return redact_text(value)
    return value


def _redact_item(name, value):
    if name == "cookies" and isinstance(value, dict):
        return dict.fromkeys(value, REDACTED)
    if is_sensitive(name):
        if isinstance(value, list | tuple):
            return [_redact_item(name, item) for item in value]
        # Flags and nested objects, such as {"token": {"verified": true}}, stay readable.
        if value and not isinstance(value, bool | dict):
            return REDACTED
    return redact(value)


def serialize_requests_request_xml(payload):
    return redact({"payload": payload})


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
    return redact({"response": response})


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
