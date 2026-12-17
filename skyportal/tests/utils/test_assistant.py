"""What the assistant is asked, and how a tool result is cut down to fit."""

import json

from skyportal.utils.assistant import (
    build_messages,
    condense,
    describe_context,
    describe_user,
    describe_user_permissions,
    is_enabled,
    system_prompt,
)


def _message(text, system=False):
    return {"text": text, "system": system}


def test_conversation_becomes_alternating_roles():
    messages = build_messages(
        [
            _message("what is this?"),
            _message("An X-ray Flash.", system=True),
            _message("how bright?"),
        ],
        40,
    )
    assert [m["role"] for m in messages] == ["system", "user", "assistant", "user"]
    assert messages[1]["content"] == "what is this?"


def test_long_conversations_keep_the_newest():
    messages = build_messages([_message(f"m{i}") for i in range(10)], 3)
    assert len(messages) == 4
    assert messages[-1]["content"] == "m9"


def test_prompt_names_the_page_the_question_came_from():
    assert "GCN event 7" in system_prompt("gcn_event", 7)
    assert "source ZTF21abc" in system_prompt("source", "ZTF21abc")
    assert describe_context("comet", 3) == "comet 3"


def test_prompt_names_the_person_asking():
    prompt = system_prompt(
        user={"username": "ann", "first_name": "Ann", "last_name": "Smith"}
    )
    assert "Ann Smith (@ann)" in prompt
    assert describe_user({"username": "ann"}) == "ann"
    assert describe_user({"username": "ann", "first_name": "Ann"}) == "Ann (@ann)"


def test_prompt_says_nothing_when_the_person_is_unknown():
    assert "The person asking is" not in system_prompt()
    assert describe_user(None) is None
    assert describe_user({"username": None, "first_name": None}) is None


def test_prompt_says_nothing_when_there_is_no_page():
    assert "looking at" not in system_prompt()
    assert describe_context("source", None) is None
    assert describe_context(None, "ZTF21abc") is None


def test_disabled_until_a_base_url_is_configured():
    assert not is_enabled({"app.assistant": {}})
    assert not is_enabled({"app.assistant": None})
    assert is_enabled({"app.assistant": {"base_url": "http://host/v1"}})


def test_short_results_are_left_alone():
    assert condense('{"a": 1}') == '{"a": 1}'


def test_the_bulky_field_is_dropped_and_named():
    payload = json.dumps(
        {
            "dateobs": "2023-03-07T15:44:07",
            "tags": ["GRB"],
            "localizations": "x" * 20000,
        }
    )
    result = json.loads(condense(payload, budget=2000))
    assert result["dateobs"] == "2023-03-07T15:44:07"
    assert result["tags"] == ["GRB"]
    assert "localizations" not in result
    assert "localizations" in result["_dropped"]


def test_long_lists_keep_whole_items():
    payload = json.dumps([{"id": i, "text": "y" * 200} for i in range(50)])
    result = json.loads(condense(payload, budget=2000))
    assert all(set(item) == {"id", "text"} for item in result["items"])
    assert "of 50 not shown" in result["note"]


def test_a_long_run_of_numbers_becomes_its_range():
    """An answer can use the range a spectrum covers, never its fluxes."""
    payload = json.dumps(
        {"obj_id": "ZTF26abpanks", "wavelengths": list(range(3000, 9000))}
    )
    result = json.loads(condense(payload, budget=2000))
    assert result["wavelengths"] == {"n": 6000, "min": 3000, "max": 8999}
    assert "_dropped" not in result


def test_a_bulky_field_is_cut_down_before_it_is_dropped():
    payload = json.dumps(
        {
            "obj_id": "ZTF26abpanks",
            "spectra": [{"id": i, "flux": "y" * 4000} for i in range(6)],
        }
    )
    result = json.loads(condense(payload, budget=2000))
    assert result["obj_id"] == "ZTF26abpanks"
    assert "spectra" in result, "the one field asked about must not be dropped whole"


def test_every_item_is_shown_when_none_of_them_fit_whole():
    payload = json.dumps([{"id": i, "text": "y" * 4000} for i in range(6)])
    result = json.loads(condense(payload, budget=2000))
    assert [item["id"] for item in result["items"]] == [0, 1, 2, 3, 4, 5]
    assert "cut down to fit" in result["note"]
    assert "will not add to it" in result["note"], "the model must not page for more"


def test_a_list_shows_whichever_form_names_more_items():
    """Two events kept whole answer less than every event cut to its date."""
    payload = json.dumps([{"id": i, "text": "y" * 2000} for i in range(37)])
    result = json.loads(condense(payload, budget=20000))
    assert len(result["items"]) == 37


def test_a_trimmed_list_is_still_valid_json():
    payload = json.dumps([{"id": i, "text": "y" * 9000} for i in range(3)])
    json.loads(condense(payload, budget=500))


def test_non_json_is_truncated_with_its_length():
    result = condense("z" * 9000, budget=100)
    assert result.startswith("z" * 100)
    assert "9000 characters in total" in result


def test_the_last_turn_sent_is_a_question():
    """An OpenAI-compatible server refuses a list ending in assistant turns, so a
    previous failure's apology must not be the last thing the model sees."""
    conversation = [
        {"text": "what is this source?", "system": False},
        {"text": "Something went wrong while looking that up.", "system": True},
        {"text": "Something went wrong while looking that up.", "system": True},
    ]
    messages = build_messages(conversation, 40)
    assert messages[-1]["role"] == "user"
    assert messages[-1]["content"] == "what is this source?"


def test_an_answered_exchange_still_ends_on_the_new_question():
    conversation = [
        {"text": "first question", "system": False},
        {"text": "first answer", "system": True},
        {"text": "second question", "system": False},
    ]
    messages = build_messages(conversation, 40)
    assert [m["role"] for m in messages] == ["system", "user", "assistant", "user"]


def test_the_prompt_says_what_time_it_is():
    # The prompt tells the model it has no clock, which is right about
    # ephemerides and wrong about Julian Dates: a broker preview is bounded by
    # one, and a model reaching into its training data for a JD sent a window
    # in October 2024 and spent its whole tool budget on windows the broker
    # rejected.
    from astropy.time import Time

    from skyportal.utils.assistant import now_line, system_prompt

    line = now_line()
    jd = float(
        line.split("JD")[1].split(".")[0] + "." + line.split("JD")[1].split(".")[1][:4]
    )
    assert abs(jd - Time.now().jd) < 1.0
    assert "UTC" in line
    assert now_line() in system_prompt()


def test_an_empty_tool_list_is_left_out_of_the_request():
    # The last round asks for an answer with no tools left to call. Sent as
    # `"tools": []` the server refuses the whole request, and the user reads
    # the refusal as "something went wrong while looking that up".
    from skyportal.utils.assistant import chat_payload

    assert "tools" not in chat_payload("m", [{"role": "user", "content": "hi"}], [])
    assert "tools" not in chat_payload("m", [], None)
    with_tools = chat_payload("m", [], [{"type": "function"}])
    assert with_tools["tools"] == [{"type": "function"}]


def test_thinking_is_disabled_unless_asked_for():
    from skyportal.utils.assistant import chat_payload

    assert chat_payload("m", [], [], thinking=False)["chat_template_kwargs"] == {
        "enable_thinking": False
    }
    assert "chat_template_kwargs" not in chat_payload("m", [], [], thinking=True)


def test_streamed_tool_calls_are_put_back_together():
    from skyportal.utils.assistant import merge_deltas

    message = merge_deltas(
        [
            {"role": "assistant", "content": ""},
            {"tool_calls": [{"index": 0, "id": "a", "function": {"name": "f"}}]},
            {"tool_calls": [{"index": 0, "function": {"arguments": '{"x"'}}]},
            {"tool_calls": [{"index": 1, "id": "b", "function": {"name": "g"}}]},
            {"tool_calls": [{"index": 0, "function": {"arguments": ": 1}"}}]},
        ]
    )
    assert message["content"] is None
    assert [call["id"] for call in message["tool_calls"]] == ["a", "b"]
    assert message["tool_calls"][0]["function"] == {
        "name": "f",
        "arguments": '{"x": 1}',
    }
    assert merge_deltas([{"content": "Hel"}, {"content": "lo"}]) == {
        "role": "assistant",
        "content": "Hello",
    }


def test_selected_fallback_excludes_the_primary_and_other_models():
    from skyportal.utils.assistant import assistant_endpoint_order

    endpoints = [
        {"model": "primary"},
        {"model": "chosen"},
        {"model": "other"},
        {"model": "chosen"},
        {"model": "primary"},
    ]
    cooldowns = [0, 60, 0, 0, 0]
    assert assistant_endpoint_order(endpoints, cooldowns, 30) == [0, 2, 3, 4, 1]
    assert assistant_endpoint_order(endpoints, cooldowns, 30, "chosen") == [3, 1]
    assert assistant_endpoint_order(endpoints, cooldowns, 30, "unknown") == []
    assert assistant_endpoint_order(endpoints, cooldowns, 30, "primary") == []
    assert assistant_endpoint_order(endpoints[:1], cooldowns[:1], 30) == [0, 0]
    assert assistant_endpoint_order(endpoints[:1], cooldowns[:1], 30, "chosen") == []


def _answered(text, calls):
    return {"text": text, "system": True, "tool_calls": calls}


GROUPS_CALL = {
    "name": "get_groups",
    "arguments": {"name": "GRANDMA"},
    "ok": True,
    "summary": '[{"id": 3, "name": "GRANDMA"}]',
}


def test_an_earlier_answers_tools_are_replayed_as_tool_calls():
    """Earlier tool calls go back as tool-call turns, never as text in the answer."""
    messages = build_messages(
        [
            _message("which groups am I in?"),
            _answered("You are in GRANDMA.", [GROUPS_CALL]),
            _message("and its sources?"),
        ],
        40,
    )
    assert [m["role"] for m in messages] == [
        "system",
        "user",
        "assistant",
        "tool",
        "assistant",
        "user",
    ]
    requested, result, answer = messages[2:5]
    (call,) = requested["tool_calls"]
    assert call["function"]["name"] == "get_groups"
    assert json.loads(call["function"]["arguments"]) == {"name": "GRANDMA"}
    assert result["tool_call_id"] == call["id"]
    assert result["content"].endswith(GROUPS_CALL["summary"])
    assert "read it in full" in result["content"]
    assert answer["content"] == "You are in GRANDMA."
    assert not any("Tools run" in (m["content"] or "") for m in messages[1:])


def test_a_replayed_result_does_not_read_as_too_large_to_read():
    call = {
        **GROUPS_CALL,
        "summary": '{"id": 1241, "_dropped": "fields too large to show: fv, altdata"}',
    }
    messages = build_messages(
        [_message("q"), _answered("a", [call]), _message("q2")], 40
    )
    content = messages[3]["content"]
    assert "too large" not in content
    assert "fields left out of this copy: fv, altdata" in content


def test_replayed_tool_call_ids_suit_every_chat_template():
    calls = [GROUPS_CALL] * 3
    messages = build_messages(
        [_message("q"), _answered("a", calls), _message("q2")] * 2, 40
    )
    ids = [
        call["id"] for m in messages if m.get("tool_calls") for call in m["tool_calls"]
    ]
    assert len(ids) == len(set(ids)) == 6
    assert all(len(i) == 9 and i.isalnum() for i in ids)


def test_a_long_replayed_argument_is_shortened_and_still_json():
    call = {**GROUPS_CALL, "arguments": {"name": "x" * 900, "broker_id": 1}}
    messages = build_messages(
        [_message("q"), _answered("a", [call]), _message("q2")], 40
    )
    arguments = json.loads(messages[2]["tool_calls"][0]["function"]["arguments"])
    assert arguments["broker_id"] == 1
    assert len(arguments["name"]) < 400


def test_only_the_newest_filters_are_replayed_whole():
    pipeline = [{"$match": {f"candidate.f{i}": i}} for i in range(250)]
    call = {**GROUPS_CALL, "arguments": {"pipeline": pipeline}}
    messages = build_messages(
        [_message("q"), _answered("a", [call]), _message("q2")] * 3, 40
    )
    replayed = [
        json.loads(call["function"]["arguments"])["pipeline"]
        for m in messages
        if m.get("tool_calls")
        for call in m["tool_calls"]
    ]
    assert len(replayed[0]) < 400
    assert replayed[1:] == [pipeline, pipeline]


def test_a_trailing_answer_and_its_tools_are_not_sent():
    messages = build_messages([_message("q"), _answered("a", [GROUPS_CALL])], 40)
    assert [m["role"] for m in messages] == ["system", "user"]


def test_only_earlier_questions_say_when_they_were_asked():
    asked = {"created_at": "2026-12-03 07:00:00", "context_type": "source"}
    messages = build_messages(
        [
            {**_message("first"), **asked, "context_id": "ZTF21abc"},
            _message("answer", system=True),
            {**_message("second"), **asked, "context_id": "ZTF21abc"},
        ],
        40,
    )
    assert messages[1]["content"].startswith("(Earlier question, asked 2026-12-03")
    assert messages[-1]["content"] == "second"


def test_a_tool_list_written_into_an_answer_is_dropped():
    from skyportal.utils.assistant import without_tool_list

    written = (
        "Tools run for this answer:\n"
        '- get_groups {"name": "GRANDMA"} (all ok)\n'
        "- get_filter_targets {} (ok)\n"
        '- find_objects_at_position {"ra": 35.546, "dec": -0.629} (ok)\n'
        "\n"
        "EP261126a has no counterpart in your groups yet."
    )
    assert without_tool_list(written) == (
        "EP261126a has no counterpart in your groups yet."
    )
    assert without_tool_list("**Tools run for this answer:**\n1. get_groups\n") == ""
    assert without_tool_list("Tools run for this answer:\n\n- get_groups\n\nYes.") == (
        "Yes."
    )


def test_an_answer_without_a_tool_list_is_unchanged():
    from skyportal.utils.assistant import without_tool_list

    text = "No tools run for this answer matched.\n- one\n- two"
    assert without_tool_list(f"  {text}\n") == text
    assert without_tool_list(None) == ""


def test_the_prompt_sends_circular_questions_to_the_circulars_tool():
    assert "get_gcn_circulars" in system_prompt()


def test_the_prompt_sends_tns_questions_to_the_tns_tools():
    prompt = system_prompt()
    assert "get_tns_submissions" in prompt
    assert "get_tns_classification_reports" in prompt


def test_prompt_describes_user_roles_and_acls():
    assert describe_user_permissions(None) is None
    assert describe_user_permissions({"username": "ann"}) is None

    full_user = {
        "username": "ann",
        "first_name": "Ann",
        "roles": ["Full user"],
        "permissions": ["Upload data", "Comment"],
    }
    prompt = system_prompt(user=full_user)
    assert "Their roles are Full user." in prompt
    assert "Their effective ACLs are: Comment, Upload data." in prompt
    assert "get_permissions" in prompt
    assert "/user_management" in prompt

    assert (
        describe_user_permissions({"roles": ["View only"], "permissions": []})
        == "Their roles are View only. They have no ACLs."
    )
    assert (
        describe_user_permissions({"roles": [], "permissions": ["Comment"]})
        == "They have no roles. Their effective ACLs are: Comment."
    )
    assert (
        describe_user_permissions(
            {"roles": ["Super admin"], "permissions": ["System admin", "Comment"]}
        )
        == "Their roles are Super admin; they have the System admin ACL "
        "(which satisfies all ACL checks)."
    )
