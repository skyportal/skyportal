"""Woken by the app when a message is posted, answers it through the MCP endpoint."""

import json
import re
import threading
import time
import uuid
from datetime import datetime

import anthropic
import httpx2
import requests
import sqlalchemy as sa
import tornado.escape
import tornado.web
from tornado.ioloop import IOLoop

from baselayer.app.env import load_env
from baselayer.app.flow import Flow
from baselayer.app.models import ACL, init_db, session_context_id
from baselayer.log import make_log
from skyportal.models import (
    AnalysisService,
    AssistantMessage,
    AssistantQuery,
    AssistantUsage,
    Comment,
    CommentOnGCN,
    DBSession,
    Filter,
    GcnEvent,
    Group,
    GroupClassification,
    GroupSpectrum,
    GroupUser,
    ObjAnalysis,
    Spectrum,
    Stream,
    Token,
    User,
    UserNotification,
)
from skyportal.utils.app import app_worker_urls
from skyportal.utils.assistant import (
    SERVICE_TOKEN_PREFIX,
    SOURCE_NOTEBOOK_TOOLS,
    SOURCE_PROPOSAL_TOOLS,
    anthropic_reply,
    anthropic_request,
    assistant_endpoint_order,
    assistant_fallbacks,
    build_messages,
    chat_payload,
    check_analysis_request,
    check_notebook_cell_request,
    condense,
    decode_json_arguments,
    format_notebook_context,
    is_anthropic,
    lift_active_pipeline,
    merge_deltas,
    offered_notebook_cell,
    offered_run,
    offered_tools,
    page_refusal,
    proposal,
    record_call,
    without_tool_list,
)
from skyportal.utils.assistant_schedule import saved_source, visible_events
from skyportal.utils.assistant_triage import (
    CROSSMATCH_RADIUS_ARCSEC,
    FACTS_PROMPT,
    SKYBOT_USERNAME,
    flare_notifies,
    flare_result,
    triage_facts,
)
from skyportal.utils.photometry import TOO_FEW_DETECTIONS
from skyportal.utils.reasoning_ledger_db import (
    enforce_triage_groups_sync,
    record_artifact_link_sync,
)

_, cfg = load_env()
log = make_log("assistant")
init_db(**cfg["database"])

PROTOCOL_VERSION = "2026-07-28"
META = "io.modelcontextprotocol/"

CONFIG = cfg["app.assistant"] or {}
BASE_URL = CONFIG.get("base_url")
MODEL = CONFIG.get("model") or ""
API_KEY = CONFIG.get("api_key") or ""
MAX_TOOL_CALLS = int(CONFIG.get("max_tool_calls", 8))
# request_timeout bounds one call; a question is many, so bound those too.
ANSWER_TIMEOUT = float(CONFIG.get("answer_timeout", 180))
# A reasoning model spends most of its tokens thinking, which a chat answer
# drawn from tool results does not need.
THINKING = bool(CONFIG.get("thinking", False))
MAX_CONTEXT = int(CONFIG.get("max_context_messages", 40))
# How much of one tool result the model gets to see. Prompt processing is cheap
# next to generation, so this buys breadth for very little time.
RESULT_BUDGET = int(CONFIG.get("result_budget", 20000))
TIMEOUT = float(CONFIG.get("request_timeout", 300))
STALL_TIMEOUT = float(CONFIG.get("stall_timeout", 45))
MAIN = {
    "base_url": BASE_URL,
    "model": MODEL,
    "api_key": API_KEY,
    "temperature": CONFIG.get("temperature", 0),
}
ENDPOINTS = [MAIN, *assistant_fallbacks(CONFIG)]
FALLBACK_PERIOD = float(CONFIG.get("fallback_period", 300))
PRICES = CONFIG.get("prices") or {}
SWITCH_ERRORS = (
    requests.exceptions.Timeout,
    requests.exceptions.ConnectionError,
    requests.exceptions.ChunkedEncodingError,
    anthropic.APIConnectionError,
    httpx2.TransportError,
)
_skipped_until = [0.0] * len(ENDPOINTS)


class RoundOutOfTime(requests.exceptions.Timeout):
    pass


OUT_OF_TIME = (
    "I ran out of time working that out. Please ask again, or narrow the question."
)


def _rpc(token, method, params, timeout, tool_name=None, trace_id=None):
    headers = {
        "Authorization": f"token {token}",
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
        "MCP-Protocol-Version": PROTOCOL_VERSION,
        "Mcp-Method": method,
    }
    if tool_name is not None:
        headers["Mcp-Name"] = tool_name
    meta = {
        f"{META}protocolVersion": PROTOCOL_VERSION,
        f"{META}clientCapabilities": {},
    }
    if trace_id is not None:
        meta["skyportal/traceId"] = str(trace_id)
    body = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": method,
        "params": {
            **params,
            "_meta": meta,
        },
    }
    urls = app_worker_urls("/mcp")
    for url in urls:
        try:
            response = requests.post(url, headers=headers, json=body, timeout=timeout)
            break
        except requests.exceptions.ConnectionError:
            if url == urls[-1]:
                raise
    try:
        payload = response.json()
    except ValueError:
        raise RuntimeError(
            f"MCP call failed with HTTP {response.status_code}"
        ) from None
    if "error" in payload:
        raise RuntimeError(payload["error"].get("message", "MCP call failed"))
    if "result" not in payload:
        raise RuntimeError(payload.get("message") or "MCP call failed")
    return payload["result"]


def list_tools(token, context_type=None, permissions=()):
    """The tools to offer, as the chat API wants them."""
    tools = offered_tools(
        _rpc(token, "tools/list", {}, 60)["tools"], context_type, permissions
    )
    return [
        {
            "type": "function",
            "function": {
                "name": tool["name"],
                "description": tool.get("description", ""),
                "parameters": tool.get("inputSchema", {"type": "object"}),
            },
        }
        for tool in tools
    ]


def call_tool(
    token,
    name,
    arguments,
    offered,
    context_id=None,
    timeout=120,
    schema=None,
    trace_id=None,
):
    """Run one tool, refusing any that was not offered.

    The token carries the user's own permissions, so this is what stops a model
    talked into it by the text of a circular from writing anything.
    """
    if name not in offered:
        raise PermissionError(f"{name} was not offered for this question")
    if refusal := page_refusal(name, arguments, context_id):
        raise PermissionError(refusal)
    if name in SOURCE_PROPOSAL_TOOLS:
        # Checked against what the person may run, then offered; never run here.
        services = json.loads(
            call_tool(
                token,
                "list_analysis_services",
                {},
                offered,
                context_id,
                timeout,
                trace_id=trace_id,
            )
        )
        service = check_analysis_request(arguments, services, schema)
        return offered_run(arguments, service)
    if name in SOURCE_NOTEBOOK_TOOLS:
        # Offered, never run here: the cell runs in the browser once it is inserted.
        checked = check_notebook_cell_request(arguments, schema)
        return offered_notebook_cell(checked)
    result = _rpc(
        token,
        "tools/call",
        {"name": name, "arguments": arguments},
        timeout,
        tool_name=name,
        trace_id=trace_id,
    )
    text = "\n".join(
        block.get("text", "")
        for block in result.get("content", [])
        if block.get("type", "text") == "text"
    )
    if result.get("isError"):
        raise RuntimeError(text)
    return text


class SelectedModelUnavailable(RuntimeError):
    pass


def stream_round(endpoint, messages, tools, budget, answer_only=False):
    """One streamed round from one endpoint, given up on as soon as it falls silent."""
    model = endpoint.get("model") or ""
    if messages and messages[0].get("role") == "system":
        messages = [
            {
                **messages[0],
                "content": f"{messages[0]['content']}\n\nYou run on the model {model}.",
            },
            *messages[1:],
        ]
    if is_anthropic(endpoint):
        return anthropic_round(endpoint, model, messages, tools, budget, answer_only)
    headers = {"Content-Type": "application/json"}
    if endpoint.get("api_key"):
        headers["Authorization"] = f"Bearer {endpoint['api_key']}"
    payload = chat_payload(
        model,
        [{k: v for k, v in m.items() if k != "blocks"} for m in messages],
        [] if answer_only else tools,
        THINKING,
        endpoint.get("temperature", 0),
    )
    payload["stream"] = True
    if model in PRICES:
        payload["stream_options"] = {"include_usage": True}
    deadline = time.monotonic() + budget

    with requests.post(
        f"{endpoint['base_url'].rstrip('/')}/chat/completions",
        headers=headers,
        json=payload,
        stream=True,
        timeout=min(STALL_TIMEOUT, budget),
    ) as response:
        if response.status_code >= 400:
            # The status alone says nothing: a refused request looks identical
            # whether the context was too long, a tool schema was rejected or
            # the model was unavailable, and the answer the user sees is the
            # same sentence either way. The server's own words tell them apart.
            log(
                f"model refused the request: {response.status_code} "
                f"{response.text[:600]} "
                f"(messages={len(messages)}, tools={len(tools)}, "
                f"payload={len(json.dumps(messages)) + len(json.dumps(tools))} chars)"
            )
        response.raise_for_status()
        deltas, usage = [], None
        for line in response.iter_lines():
            if time.monotonic() > deadline:
                raise RoundOutOfTime(f"no full answer within {budget:.0f}s")
            if not line.startswith(b"data:"):
                continue
            data = line[len(b"data:") :].strip()
            if data == b"[DONE]":
                break
            chunk = json.loads(data)
            usage = chunk.get("usage") or usage
            choices = chunk.get("choices") or []
            if choices:
                deltas.append(choices[0].get("delta") or {})
    if usage and model in PRICES:
        record_usage(model, usage)
    return {**merge_deltas(deltas), "model": model}


def anthropic_round(endpoint, model, messages, tools, budget, answer_only):
    deadline = time.monotonic() + budget
    request = anthropic_request(model, messages, tools, answer_only)
    with anthropic.Anthropic(
        api_key=endpoint.get("api_key"),
        timeout=min(STALL_TIMEOUT, budget),
        max_retries=0,
    ) as client:
        try:
            with client.messages.stream(**request) as stream:
                for _ in stream:
                    if time.monotonic() > deadline:
                        raise RoundOutOfTime(f"no full answer within {budget:.0f}s")
                reply = stream.get_final_message()
        except anthropic.APIStatusError as exc:
            log(
                f"model refused the request: {exc.status_code} {exc.message[:600]} "
                f"(messages={len(messages)}, tools={len(tools)})"
            )
            raise
    if model in PRICES:
        usage = reply.usage
        record_usage(
            model,
            {
                "prompt_tokens": usage.input_tokens,
                "completion_tokens": usage.output_tokens,
                "cache_read_tokens": usage.cache_read_input_tokens,
                "cache_write_tokens": usage.cache_creation_input_tokens,
            },
        )
    return {**anthropic_reply(reply), "model": model}


def record_usage(model, usage):
    price = PRICES[model]
    prompt = usage.get("prompt_tokens") or 0
    completion = usage.get("completion_tokens") or 0
    read = usage.get("cache_read_tokens") or 0
    written = usage.get("cache_write_tokens") or 0
    input_price = price.get("input", 0)
    with DBSession() as session:
        session.add(
            AssistantUsage(
                model=model,
                prompt_tokens=prompt + read + written,
                completion_tokens=completion,
                cost=(
                    prompt * input_price
                    + read * price.get("cache_read", input_price * 0.1)
                    + written * price.get("cache_write", input_price * 1.25)
                    + completion * price.get("output", 0)
                )
                / 1e6,
            )
        )
        session.commit()


def chat(messages, tools, timeout=None, *, preferred_model=None, answer_only=False):
    """One chat-completions round, moved to the next endpoint if one fails."""
    deadline = time.monotonic() + (timeout or TIMEOUT)

    last: Exception | None = None
    for index in assistant_endpoint_order(
        ENDPOINTS, _skipped_until, time.monotonic(), preferred_model
    ):
        endpoint = ENDPOINTS[index]
        if (left := remaining(deadline, floor=1.0)) is None:
            break
        try:
            return stream_round(endpoint, messages, tools, left, answer_only)
        except requests.exceptions.HTTPError as exc:
            status = exc.response.status_code
            if (
                status < 500
                and status != 429
                and "credit balance" not in exc.response.text
            ):
                raise
            last = exc
        except anthropic.APIStatusError as exc:
            # An error in the middle of a stream comes on its 200 response.
            if (
                200 < exc.status_code < 500
                and exc.status_code != 429
                and "credit balance" not in exc.message
            ):
                raise
            last = exc
        except SWITCH_ERRORS as exc:
            last = exc
        log(f"model at {endpoint['base_url']} failed: {last}")
        out_of_time = isinstance(last, RoundOutOfTime) or (
            isinstance(last, SWITCH_ERRORS) and left < STALL_TIMEOUT
        )
        if len(ENDPOINTS) > 1 and not out_of_time:
            _skipped_until[index] = time.monotonic() + FALLBACK_PERIOD

    if preferred_model is not None:
        raise SelectedModelUnavailable(preferred_model) from last
    raise last if last is not None else RuntimeError("no attempt was made")


def remaining(deadline, floor=5.0):
    """Seconds left before the answer is due, or None when too few to be useful."""
    left = deadline - time.monotonic()
    return left if left >= floor else None


def answer(
    conversation,
    context_type,
    context_id,
    user,
    token,
    detail=None,
    *,
    evidence_only=False,
    preferred_model=None,
    trace_id=None,
):
    """The answer, the tools it took, what it offers and the model that wrote it."""
    tools = (
        []
        if evidence_only
        else list_tools(token, context_type, (user or {}).get("permissions"))
    )
    offered = {tool["function"]["name"] for tool in tools}
    parameters = {
        tool["function"]["name"]: tool["function"]["parameters"] for tool in tools
    }
    messages = build_messages(
        conversation, MAX_CONTEXT, context_type, context_id, user, detail
    )
    trace, model = [], None

    deadline = time.monotonic() + ANSWER_TIMEOUT
    reserve = min(30.0, ANSWER_TIMEOUT / 4)
    tools_deadline = deadline - reserve
    # One round-trip can ask for several tools at once, so count the calls
    # themselves. Counting round-trips lets a paging model run four times over.
    calls_made = 0
    while calls_made < MAX_TOOL_CALLS:
        if (left := remaining(tools_deadline, floor=reserve)) is None:
            log("out of time before the model finished; answering from what it has")
            break
        try:
            message = chat(
                messages, tools, timeout=left, preferred_model=preferred_model
            )
        except SWITCH_ERRORS:
            if not trace:
                raise
            log("a round ran out of time; answering from what it has")
            break
        model = message.pop("model", None) or model
        calls = message.get("tool_calls") or []
        if not calls:
            text = without_tool_list(message.get("content"))
            return text, trace, proposal(trace), model
        messages.append(message)
        for call in calls:
            name = call["function"]["name"]
            left = remaining(tools_deadline)
            if left is None or calls_made >= MAX_TOOL_CALLS:
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": call["id"],
                        "content": f"tool {name} not run: no time or calls left",
                    }
                )
                continue
            calls_made += 1
            arguments, ok = {}, True
            try:
                arguments = json.loads(call["function"]["arguments"] or "{}")
                arguments = decode_json_arguments(arguments, parameters.get(name))
                result = call_tool(
                    token,
                    name,
                    arguments,
                    offered,
                    context_id,
                    min(120, left),
                    parameters.get(name),
                    trace_id=trace_id,
                )
            except Exception as exc:
                ok = False
                result = f"tool {name} failed: {exc}"
                log(result)
            trace.append(record_call(name, arguments, result, ok))
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": call["id"],
                    "content": condense(
                        lift_active_pipeline(result),
                        RESULT_BUDGET,
                        keep=(
                            "active_pipeline",
                            "fv",
                            "colocated_note",
                            "colocated_records",
                        ),
                    ),
                }
            )

    messages.append(
        {
            "role": "user",
            "content": "Answer now from what you have, and say what is still unknown.",
        }
    )
    if (left := remaining(deadline)) is None:
        return OUT_OF_TIME, trace, proposal(trace), model
    # No tools on the last word, or the model asks for another instead of
    # answering and the reply comes back empty.
    try:
        last = chat(
            messages,
            tools,
            timeout=left,
            preferred_model=preferred_model,
            answer_only=True,
        )
    except SWITCH_ERRORS:
        if not trace:
            raise
        return OUT_OF_TIME, trace, proposal(trace), model
    text = without_tool_list(last.get("content"))
    return text, trace, proposal(trace), last.get("model") or model


def readable_by_groups(join, key, ids, group_ids):
    """Of `ids`, those every member of `group_ids` can read: shared with each of
    these groups, or with the public group."""
    if not ids:
        return set()
    column = getattr(join, key)
    with DBSession() as session:
        public_id = session.scalar(
            sa.select(Group.id).where(Group.name == cfg["misc.public_group_name"])
        )
        rows = session.execute(
            sa.select(column, join.group_id).where(
                column.in_(ids), join.group_id.in_([*group_ids, public_id])
            )
        ).all()
    shared = {}
    for item_id, group_id in rows:
        shared.setdefault(item_id, set()).add(group_id)
    return {
        item_id
        for item_id, groups in shared.items()
        if public_id in groups or set(group_ids) <= groups
    }


def answer_from_facts(
    obj_id, analysis_id, token, group_ids=None, *, preferred_model=None, trace_id=None
):
    """A FLARE triage the model only interprets, or None when the analysis is not one.

    With `group_ids`, the groups its comment goes to, it rests only on data every
    member of those groups can read, whatever the token reading it can see.
    """
    trace = []

    def read(name, **arguments):
        try:
            result = call_tool(token, name, arguments, {name}, trace_id=trace_id)
            value, ok = json.loads(result), True
        except Exception as exc:
            result, value, ok = f"tool {name} failed: {exc}", None, False
        trace.append(record_call(name, arguments, result, ok))
        return value

    flare = flare_result(read("get_analysis", analysis_id=analysis_id))
    if flare is None:
        return None
    source = read("get_sources", obj_id=obj_id, includeSpectrumExists=True) or {}
    if group_ids and source.get("spectrum_exists"):
        with DBSession() as session:
            spectra = session.scalars(
                sa.select(Spectrum.id).where(Spectrum.obj_id == obj_id)
            ).all()
        source["spectrum_exists"] = bool(
            readable_by_groups(GroupSpectrum, "spectr_id", spectra, group_ids)
        )
    catalogs = None
    if source.get("ra") is not None and source.get("dec") is not None:
        brokers = read("list_brokers") or []
        for broker in sorted(brokers, key=lambda b: b.get("name") != "BOOM"):
            if (
                not broker.get("active")
                or broker.get("needs_own_token")
                or "cone_search" not in (broker.get("supports") or [])
            ):
                continue
            found = read(
                "crossmatch_broker_catalogs",
                broker_id=broker["id"],
                ra=source["ra"],
                dec=source["dec"],
                radius=CROSSMATCH_RADIUS_ARCSEC,
                radius_units="arcsec",
            )
            if found and isinstance(found, dict):
                catalogs = found
                break
    visible = {"visible_to_groups": group_ids} if group_ids else {}
    light_curve = read("analyze_light_curve", obj_id=obj_id, **visible)
    if light_curve is None and TOO_FEW_DETECTIONS in trace[-1]["summary"]:
        light_curve = {"bands": {}}
    classifications = read("get_classifications", obj_id=obj_id) or []
    if group_ids:
        readable = readable_by_groups(
            GroupClassification,
            "classification_id",
            [c["id"] for c in classifications],
            group_ids,
        )
        classifications = [c for c in classifications if c["id"] in readable]
    facts = triage_facts(flare, source, light_curve, catalogs, classifications)
    listed = "\n".join(f"- {fact}" for fact in facts)
    prompt = FACTS_PROMPT.format(obj_id=obj_id, facts=listed)
    reading = chat(
        [{"role": "user", "content": prompt}],
        [],
        timeout=ANSWER_TIMEOUT,
        preferred_model=preferred_model,
    )
    notify = "yes" if flare_notifies(flare) else "no"
    text = f"{(reading.get('content') or '').strip()}\n\n{listed}\n\nNOTIFY: {notify}"
    return text.strip(), trace, None, reading.get("model")


def service_token(session, user_id):
    """A short-lived token carrying the user's own access.

    An admin sees things through an ACL rather than through group membership, so
    a token without their ACLs would leave the assistant insisting a filter they
    are looking at does not exist. Writing is refused in `call_tool` instead.
    """
    user = session.scalar(sa.select(User).where(User.id == user_id))
    token = Token(
        created_by_id=user_id, name=f"{SERVICE_TOKEN_PREFIX}{uuid.uuid4().hex}"
    )
    # permissions, not acls: most of a user's ACLs reach them through a role.
    token.acls = session.scalars(
        sa.select(ACL).where(ACL.id.in_(user.permissions))
    ).all()
    session.add(token)
    session.commit()
    return token


def query_id_of(message, user):
    match = re.fullmatch(r"query:(\d+):.+", message.channel or "")
    if match is None or not (user.is_bot and user.username == SKYBOT_USERNAME):
        return None
    return int(match[1])


def requester_of(session, message, user):
    query_id = query_id_of(message, user)
    if query_id is None:
        return message.user_id
    return session.scalar(
        sa.select(AssistantQuery.owner_id).where(AssistantQuery.id == query_id)
    )


def triggering_analysis(session, message, user):
    """The latest completed analysis of the service a query run on a source matches."""
    query_id = query_id_of(message, user)
    if query_id is None or message.context_type != "source":
        return None
    service_match = session.scalar(
        sa.select(AssistantQuery.analysis_service_match).where(
            AssistantQuery.id == query_id
        )
    )
    if not service_match:
        return None
    return session.scalar(
        sa.select(ObjAnalysis.id)
        .join(AnalysisService, AnalysisService.id == ObjAnalysis.analysis_service_id)
        .where(
            ObjAnalysis.obj_id == message.context_id,
            ObjAnalysis.status == "completed",
            sa.func.lower(AnalysisService.name).contains(
                service_match.lower(), autoescape=True
            ),
        )
        .order_by(ObjAnalysis.id.desc())
        .limit(1)
    )


def filter_survey_note(session, context_id):
    """The prompt line naming the survey a filter's alerts and schema come from."""
    _, _, filter_id = (context_id or "").partition("/")
    if not filter_id.isdigit():
        return None
    stream = session.scalar(
        sa.select(Stream)
        .join(Filter, Filter.stream_id == Stream.id)
        .where(Filter.id == int(filter_id))
    )
    collection = (stream.altdata or {}).get("collection") if stream else None
    if not collection:
        return None
    survey = str(collection).split("_")[0].upper()
    return (
        f"The filter runs on the {stream.name} stream, so its alerts and alert "
        f"schema are survey {survey}."
    )


def may_edit_filter(session, user_id, context_id):
    broker_id, _, filter_id = (context_id or "").partition("/")
    if not (broker_id.isdigit() and filter_id.isdigit()):
        return False
    user = session.scalar(sa.select(User).where(User.id == user_id))
    return (
        session.scalars(
            Filter.select(user, mode="update").where(
                Filter.id == int(filter_id), Filter.broker_id == int(broker_id)
            )
        ).first()
        is not None
    )


def clear_service_tokens():
    """Drop the tokens a previous run left behind by dying mid-answer."""
    session_context_id.set(uuid.uuid4().hex)
    try:
        with DBSession() as session:
            cleared = session.execute(
                sa.delete(Token).where(Token.name.like(f"{SERVICE_TOKEN_PREFIX}%"))
            ).rowcount
            session.commit()
    except Exception as exc:
        log(f"could not clear the tokens of a previous run: {exc}")
        return
    finally:
        DBSession.remove()
    if cleared:
        log(f"cleared {cleared} token(s) left by a previous run")


def misconfigured(exc):
    """Whether the endpoint refused the credentials, the model or the URL, which
    asking again will not fix."""
    response = getattr(exc, "response", None)
    return response is not None and response.status_code in (401, 403, 404)


def already_answered(session, message):
    """Whether a reply to this message has already been written."""
    return (
        session.scalar(
            sa.select(AssistantMessage.id)
            .where(
                AssistantMessage.user_id == message.user_id,
                AssistantMessage.channel == message.channel
                if message.channel
                else AssistantMessage.channel.is_(None),
                AssistantMessage.system.is_(True),
                AssistantMessage.id > message.id,
            )
            .limit(1)
        )
        is not None
    )


def conversation_of(session, user_id, channel, up_to_id=None):
    """The conversation up to `up_to_id`, which comes last.

    The answers already written to earlier questions are part of it, even those
    written after `up_to_id` was asked; questions asked after it are not.
    """
    query = sa.select(AssistantMessage).where(
        AssistantMessage.user_id == user_id,
        AssistantMessage.channel == channel
        if channel
        else AssistantMessage.channel.is_(None),
    )
    order = [AssistantMessage.created_at]
    if up_to_id is not None:
        query = query.where(
            sa.or_(AssistantMessage.id <= up_to_id, AssistantMessage.system.is_(True))
        )
        order.insert(0, AssistantMessage.id == up_to_id)
    messages = session.scalars(query.order_by(*order)).unique().all()
    return [
        {
            "text": message.text,
            "system": bool(message.system),
            "tool_calls": message.tool_calls,
            "created_at": message.created_at,
            "context_type": message.context_type,
            "context_id": message.context_id,
        }
        for message in messages
    ]


def _parse_urgency(answer):
    """Pull a trailing ``NOTIFY: yes/no`` marker off a triage answer.

    Returns (is_urgent, text_without_the_marker). A missing marker is treated as
    not urgent, so a model that forgets it never spams notifications.
    """
    text = answer or ""
    match = None
    for m in re.finditer(r"(?im)^[ \t>*_-]*NOTIFY:\s*(yes|no)\b.*$", text):
        match = m
    if match is None:
        return False, text.strip()
    is_urgent = match.group(1).lower() == "yes"
    return is_urgent, (text[: match.start()] + text[match.end() :]).strip()


def post_triage_comment(
    session, author_id, notify, context_type, context_id, answer, trace_id=None
):
    """Post a triage comment with the visibility of the saved query."""
    if not isinstance(notify, dict):
        return
    group_ids = notify.get("comment_groups") or []
    text = (answer or "").strip()
    if not (
        group_ids and context_type in {"source", "gcn_event"} and context_id and text
    ):
        return
    author = session.scalar(sa.select(User).where(User.id == author_id))
    groups = [group for group in author.accessible_groups if group.id in group_ids]
    if not groups:
        return
    fields = {
        "text": text,
        "author_id": author_id,
        "groups": groups,
        "bot": True,
        "origin": "skybot",
    }
    created = None
    artifact_type = None
    if context_type == "source":
        created = Comment(obj_id=context_id, **fields)
        artifact_type = "comment"
        session.add(created)
    else:
        gcn_id = session.scalar(
            sa.select(GcnEvent.id).where(
                GcnEvent.dateobs == datetime.fromisoformat(context_id)
            )
        )
        if gcn_id is not None:
            created = CommentOnGCN(gcn_id=gcn_id, **fields)
            artifact_type = "comment_on_gcn"
            session.add(created)
    if created is not None and trace_id:
        session.flush()
        record_artifact_link_sync(
            session,
            trace_id=trace_id,
            user_id=author_id,
            tool_name="post_triage_comment",
            artifact_type=artifact_type,
            artifact_id=created.id,
            metadata={"context_type": context_type, "context_id": context_id},
            public_group_name=cfg.get("misc.public_group_name"),
        )


def deliver_notifications(session, author_id, notify, context_type, context_id, answer):
    """Notify the recipients a task run named, with its answer.

    Groups expand to their members; a named user must share a group with the
    author, so a run cannot notify people outside the author's groups.
    """
    if not isinstance(notify, dict):
        return
    wanted = {int(u) for u in (notify.get("users") or [])}
    for gid in notify.get("groups") or []:
        wanted.update(
            session.scalars(
                sa.select(GroupUser.user_id).where(GroupUser.group_id == int(gid))
            ).all()
        )
    wanted.discard(author_id)
    if not wanted:
        return
    author = session.scalar(sa.select(User).where(User.id == author_id))
    if author is not None and author.is_bot:
        # A bot's recipients were resolved and authorised by the triggering query
        # (its subscribers, in its group), so deliver to them directly.
        allowed = wanted
    else:
        # A person's run may only notify people they share a group with.
        author_groups = set(
            session.scalars(
                sa.select(GroupUser.group_id).where(GroupUser.user_id == author_id)
            ).all()
        )
        allowed = set(
            session.scalars(
                sa.select(GroupUser.user_id).where(
                    GroupUser.user_id.in_(wanted),
                    GroupUser.group_id.in_(author_groups or {-1}),
                )
            ).all()
        )
    if not allowed:
        return
    snippet = " ".join((answer or "").split())
    if len(snippet) > 300:
        snippet = snippet[:297] + "..."
    where = f" on {context_type} {context_id}" if context_id else ""
    text = (
        f"Assistant triage{where}: {snippet}"
        if snippet
        else f"An assistant run{where} produced no answer."
    )
    resource_paths = {"source": "source", "gcn_event": "gcn_events"}
    path = resource_paths.get(context_type)
    url = f"/{path}/{context_id}" if path and context_id else None
    for uid in allowed:
        session.add(
            UserNotification(
                user_id=uid, text=text, notification_type="assistant", url=url
            )
        )


def permitted_task_query(session, query_id, bot_id, context_type, context_id):
    query = session.get(AssistantQuery, query_id) if query_id is not None else None
    if query is None or query.context_type != context_type:
        return None
    if context_type == "source" and query.source_id != context_id:
        return None
    members = set(
        session.scalars(
            sa.select(GroupUser.user_id).where(
                GroupUser.group_id == query.group_id,
                GroupUser.user_id.in_((query.owner_id, bot_id)),
            )
        )
    )
    if not {query.owner_id, bot_id} <= members:
        return None
    if context_type == "source":
        target = saved_source(query.group_id, context_id)
    else:
        target = visible_events(query.group_id, cfg["misc.public_group_name"]).where(
            GcnEvent.dateobs == datetime.fromisoformat(context_id)
        )
    return query if session.scalar(target.limit(1)) is not None else None


CHANNEL_LOCKS = {}


def respond(message_id, notebook_context=None):
    """Answer a message once the earlier ones of its chat have their answers."""
    with DBSession() as session:
        asked = session.execute(
            sa.select(
                AssistantMessage.user_id,
                AssistantMessage.channel,
                AssistantMessage.run_status,
            ).where(AssistantMessage.id == message_id)
        ).first()
    if asked is None or asked.run_status is not None:
        return answer_message(message_id, notebook_context=notebook_context)
    with CHANNEL_LOCKS.setdefault((asked.user_id, asked.channel), threading.Lock()):
        answer_message(message_id, notebook_context=notebook_context)


def answer_message(message_id, notebook_context=None):
    session_context_id.set(uuid.uuid4().hex)
    try:
        with DBSession() as session:
            message = session.scalar(
                sa.select(AssistantMessage).where(AssistantMessage.id == message_id)
            )
            if message is None or message.system:
                return

            user_id = message.user_id
            channel = message.channel
            context_type, context_id = message.context_type, message.context_id
            notify = message.notify
            preferred_model = message.model
            task = message.run_status is not None
            if task and already_answered(session, message):
                log(f"message {message_id} already has an answer; not answering twice")
                return
            conversation = conversation_of(
                session, user_id, channel, up_to_id=message.id
            )
            user = session.scalar(sa.select(User).where(User.id == user_id))
            query_id = query_id_of(message, user)
            if task and not permitted_task_query(
                session, query_id, user_id, context_type, context_id
            ):
                message.run_status = "failed"
                session.commit()
                return
            if task:
                conversation = [{"text": message.text, "system": False}]
            profile = {
                "username": user.username,
                "first_name": user.first_name,
                "last_name": user.last_name,
                "roles": sorted(role.id for role in user.roles),
                "permissions": sorted(user.permissions),
            }
            requester_id = requester_of(session, message, user)
            if requester_id is None:
                log(f"message {message_id} is for a query that is gone; not answering")
                return
            if context_type == "filter" and not may_edit_filter(
                session, requester_id, context_id
            ):
                context_type = context_id = None
            detail_parts = []
            if context_type == "filter":
                survey_note = filter_survey_note(session, context_id)
                if survey_note:
                    detail_parts.append(survey_note)
            if context_type == "source" and notebook_context:
                nb_note = format_notebook_context(notebook_context)
                if nb_note:
                    detail_parts.append(nb_note)
            detail = "\n\n".join(detail_parts) or None
            token_id = None if task else service_token(session, requester_id).id
            analysis_id = None if task else triggering_analysis(session, message, user)

        # Answering takes minutes, so no connection is held while it runs.
        trace_id = uuid.uuid4().hex
        trace, built, model = [], None, None
        failed = from_facts = False
        try:
            reply = None
            if analysis_id is not None:
                reply = answer_from_facts(
                    context_id,
                    analysis_id,
                    token_id,
                    (notify or {}).get("comment_groups"),
                    preferred_model=preferred_model,
                    trace_id=trace_id,
                )
                from_facts = reply is not None
            if reply is None:
                reply = answer(
                    conversation,
                    context_type,
                    context_id,
                    profile,
                    token_id,
                    detail,
                    evidence_only=task,
                    preferred_model=preferred_model,
                    trace_id=trace_id,
                )
            text, trace, built, model = reply
            failed = not text or text == OUT_OF_TIME
        except Exception as exc:
            failed = True
            log(f"assistant failed on message {message_id}: {exc}")
            if isinstance(exc, SelectedModelUnavailable):
                text = "The selected model is unavailable. Try again or choose a different model."
            elif misconfigured(exc):
                text = "The assistant is not set up correctly; tell an administrator."
            elif isinstance(exc, SWITCH_ERRORS):
                # Distinguishable from a fault in what was asked: a reader who
                # cannot tell them apart reports the wrong one.
                text = (
                    "The model did not answer in time. Nothing is wrong with "
                    "what you asked; try again."
                )
            else:
                text = "Something went wrong while looking that up."

        # A query run ends with a NOTIFY: yes/no marker deciding whether it is
        # worth a notification; the comment is posted either way unless it failed.
        is_urgent, text = _parse_urgency(text)
        text = text.replace("![", "[")

        with DBSession() as session:
            if token_id is not None:
                session.execute(sa.delete(Token).where(Token.id == token_id))
            asked = session.scalar(
                sa.select(AssistantMessage)
                .where(AssistantMessage.id == message_id)
                .with_for_update()
            )
            if asked is not None and not (task and already_answered(session, asked)):
                if task:
                    newer_attempt = session.scalar(
                        sa.select(AssistantMessage.id)
                        .where(
                            AssistantMessage.channel == asked.channel,
                            AssistantMessage.id > asked.id,
                            AssistantMessage.system.is_(False),
                        )
                        .limit(1)
                    )
                    if newer_attempt is not None:
                        asked.run_status = "failed"
                        session.commit()
                        return
                    query = permitted_task_query(
                        session, query_id, user_id, context_type, context_id
                    )
                    if query is None:
                        asked.run_status = "failed"
                        session.commit()
                        return
                    asked.run_status = "failed" if failed else "completed"
                    if query.dry_run:
                        notify = None
                    elif notify:
                        notify = {
                            **notify,
                            "users": list(
                                session.scalars(
                                    sa.select(GroupUser.user_id).where(
                                        GroupUser.group_id == query.group_id,
                                        GroupUser.user_id.in_(notify.get("users", [])),
                                    )
                                )
                            ),
                        }
                reply_msg = AssistantMessage(
                    user_id=user_id,
                    channel=asked.channel,
                    text=text or "I could not find an answer to that.",
                    system=True,
                    tool_calls=trace or None,
                    proposal=built,
                    model=model,
                )
                session.add(reply_msg)
                session.flush()
                record_artifact_link_sync(
                    session,
                    trace_id=trace_id,
                    user_id=user_id,
                    tool_name="assistant_reply",
                    artifact_type="assistant_message",
                    artifact_id=reply_msg.id,
                    metadata={"message_id": message_id, "model": model},
                    public_group_name=cfg.get("misc.public_group_name"),
                )
                comment_groups = (notify or {}).get("comment_groups")
                # answer_from_facts already leaves out what these groups cannot read.
                if comment_groups and not failed and not from_facts:
                    allowed = enforce_triage_groups_sync(
                        session,
                        trace_id,
                        comment_groups,
                        public_group_name=cfg.get("misc.public_group_name"),
                    )
                    notify = {**notify, "comment_groups": allowed} if allowed else None
                    if not allowed:
                        log(
                            f"triage of message {message_id} blocked by its data policy"
                        )
                        blocked = {
                            "user_id": requester_id,
                            "text": f"The assistant triage of {context_id} was not "
                            "posted: it used data its groups may not see.",
                            "viewed": False,
                        }
                        # A scheduled triage is blocked again at every run.
                        if not session.scalar(
                            sa.select(UserNotification.id).filter_by(**blocked).limit(1)
                        ):
                            page = (
                                "source" if context_type == "source" else "gcn_events"
                            )
                            session.add(
                                UserNotification(
                                    **blocked,
                                    notification_type="assistant",
                                    url=f"/{page}/{context_id}",
                                )
                            )
                if notify and not failed:
                    # The bot comment is the durable record; a notification only
                    # fires when the triage flagged itself urgent, to avoid spam.
                    post_triage_comment(
                        session,
                        user_id,
                        notify,
                        context_type,
                        context_id,
                        text,
                        trace_id=trace_id,
                    )
                    if is_urgent:
                        deliver_notifications(
                            session, user_id, notify, context_type, context_id, text
                        )
            session.commit()

        if asked is None:
            log(f"message {message_id} is gone; dropping the answer")
            return

        Flow().push(user_id, "skyportal/REFRESH_ASSISTANT")
        log(f"answered message {message_id} for user {user_id}")
    finally:
        DBSession.remove()


class AssistantHandler(tornado.web.RequestHandler):
    def post(self):
        try:
            data = tornado.escape.json_decode(self.request.body)
        except json.JSONDecodeError:
            self.set_status(400)
            return self.write({"status": "error", "message": "Malformed JSON"})

        if not BASE_URL:
            self.set_status(503)
            return self.write(
                {"status": "error", "message": "app.assistant.base_url is not set"}
            )

        # Answer out of band: the caller is the API, not a user waiting.
        notebook_context = data.get("notebook_context")
        IOLoop.current().run_in_executor(
            None, lambda: respond(data["message_id"], notebook_context=notebook_context)
        )
        return self.write({"status": "success"})


def make_app():
    return tornado.web.Application([(r"/", AssistantHandler)])


if __name__ == "__main__":
    if not BASE_URL:
        log("app.assistant.base_url is not set; the service will refuse requests")
    clear_service_tokens()
    port = int(cfg["ports.assistant"])
    make_app().listen(port)
    log(f"listening on port {port}")
    IOLoop.current().start()
