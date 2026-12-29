import json
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from skyportal.utils import campaign as campaign_workflow
from skyportal.utils.campaign_rules import (
    CampaignDataProductInput,
    CampaignDecision,
    CampaignPlanInput,
    GwTriggerCriteria,
    matches_trigger,
    normalize_doi,
)
from skyportal.utils.campaign_trigger import (
    gw_notice_properties,
    production_notice_properties,
)


def step(key, start=60, end=120, **kwargs):
    return {
        "key": key,
        "phase": "search",
        "allocation_id": 1,
        "payload": {},
        "start_minute": start,
        "end_minute": end,
        **kwargs,
    }


def test_matches_trigger_requires_measured_values_and_confirmed_coincidence():
    criteria = GwTriggerCriteria(require_grb=True)
    assert matches_trigger(criteria, 250, 200, 0.9, True)
    assert not matches_trigger(criteria, 250, 200, 0.9, False)
    assert not matches_trigger(criteria, 250, None, 0.9, True)
    assert not matches_trigger(criteria, 250, 200, float("nan"), True)
    assert not matches_trigger(criteria, 301, 200, 0.9, True)
    assert matches_trigger(
        GwTriggerCriteria(max_distance_mpc=None), 250, None, 0.9, False
    )


@pytest.mark.parametrize(
    "superevent,significant,expected",
    [
        ("S270101a", True, {"HasNS": 0.9}),
        ("M270101a", True, None),
        ("S270101a", False, None),
    ],
)
def test_only_production_gw_notices(superevent, significant, expected):
    content = json.dumps(
        {
            "superevent_id": superevent,
            "event": {"significant": significant, "properties": {"HasNS": 0.9}},
        }
    )
    assert production_notice_properties("LVC_INITIAL", "json", content) == expected
    assert production_notice_properties("LVC_RETRACTION", "json", content) is None


def test_invalid_dependencies_and_windows_cannot_be_saved():
    with pytest.raises(ValidationError, match="earlier step"):
        CampaignPlanInput(group_id=1, steps=[step("a", start_after="b"), step("b")])
    with pytest.raises(ValidationError, match="windows"):
        CampaignPlanInput(group_id=1, steps=[step("a", start=0)])
    with pytest.raises(ValidationError, match="reserved"):
        CampaignPlanInput(group_id=1, steps=[{**step("a"), "payload": {"default": 8}}])


def test_campaign_plan_declares_supported_trigger_type():
    plan = CampaignPlanInput(group_id=1, trigger_type="gw", steps=[step("search")])
    assert plan.model_dump()["trigger_type"] == "gw"
    with pytest.raises(ValidationError, match="trigger_type"):
        CampaignPlanInput(
            group_id=1, trigger_type="unregistered", steps=[step("search")]
        )


def campaign(
    rows,
    definitions,
    *,
    state="active",
    retracted=False,
    mode="production",
    dry_run=None,
):
    if dry_run is None:
        dry_run = mode == "rehearsal"
    return SimpleNamespace(
        state=state,
        id=1,
        mode=mode,
        localization_id=2,
        stopped_at=None,
        stop_reason=None,
        event=SimpleNamespace(dateobs=datetime(2027, 1, 1), retracted=retracted),
        plan=SimpleNamespace(
            definition={
                "group_id": 1,
                "mode": mode,
                "dry_run": dry_run,
                "steps": definitions,
            }
        ),
        steps=rows,
    )


def row(
    key,
    request=None,
    state="waiting",
    *,
    followup_request=None,
    quality_state=None,
    quality_report=None,
    approved_at=None,
    approval_requested_at=None,
):
    return SimpleNamespace(
        id=1,
        key=key,
        state=state,
        message=None,
        request=request,
        followup_request=followup_request,
        quality_state=quality_state,
        quality_report=quality_report,
        approved_at=approved_at,
        approval_requested_at=approval_requested_at,
        evidence=None,
        context=None,
    )


def queued_request():
    api = SimpleNamespace(implements=lambda: {"remove": True})
    instrument = SimpleNamespace(api_class_obsplan=api, api_classname_obsplan="someAPI")
    return SimpleNamespace(
        id=3, status="submitted to telescope queue", instrument=instrument
    )


def test_pending_campaign_never_creates_requests(monkeypatch):
    run = campaign([row("primary")], [step("primary")], state="pending")
    monkeypatch.setattr(campaign_workflow, "approved_operator", pytest.fail)
    assert (
        campaign_workflow.advance_campaign(
            None, run, run.event.dateobs + timedelta(minutes=90)
        )
        is None
    )
    assert run.steps[0].state == "waiting"


def test_queued_primary_cancels_backup_only_after_execution(monkeypatch):
    run = campaign(
        [
            row("primary", queued_request(), "queued"),
            row("backup", queued_request(), "queued"),
        ],
        [step("primary"), step("backup", cancel_if_observed="primary")],
    )
    monkeypatch.setattr(campaign_workflow, "approved_operator", lambda *_: object())
    monkeypatch.setattr(campaign_workflow, "observation_evidence", lambda *_: [])
    now = run.event.dateobs + timedelta(minutes=90)
    assert campaign_workflow.advance_campaign(None, run, now) is None
    assert [item.state for item in run.steps] == ["queued", "queued"]

    evidence = [{"observation_id": 5, "field_id": 2}]
    monkeypatch.setattr(
        campaign_workflow,
        "observation_evidence",
        lambda _, request: evidence if request is run.steps[0].request else [],
    )
    assert campaign_workflow.advance_campaign(None, run, now) == ("cancel", 1, 3)
    assert [item.state for item in run.steps] == ["observed", "canceling"]
    assert run.steps[0].evidence["observations"] == evidence


def test_retraction_cancels_a_queued_step(monkeypatch):
    run = campaign(
        [row("primary", queued_request(), "queued")], [step("primary")], retracted=True
    )
    monkeypatch.setattr(campaign_workflow, "observation_evidence", lambda *_: [])
    assert campaign_workflow.advance_campaign(
        None, run, run.event.dateobs + timedelta(minutes=90)
    ) == ("cancel", 1, 3)
    assert run.stop_reason == "GCN retraction"


def test_fallback_releases_when_primary_window_closes(monkeypatch):
    run = campaign(
        [row("primary", queued_request(), "queued"), row("backup")],
        [step("primary"), step("backup", start=110, end=180, fallback_for="primary")],
    )
    monkeypatch.setattr(campaign_workflow, "approved_operator", lambda *_: object())
    monkeypatch.setattr(campaign_workflow, "observation_evidence", lambda *_: [])
    monkeypatch.setattr(
        campaign_workflow,
        "create_step_request",
        lambda _, campaign, step_row, *args: setattr(step_row, "state", "planning"),
    )
    from contextlib import nullcontext

    session = SimpleNamespace(begin_nested=nullcontext)
    campaign_workflow.advance_campaign(
        session, run, run.event.dateobs + timedelta(minutes=119)
    )
    assert run.steps[1].state == "waiting"
    campaign_workflow.advance_campaign(
        session, run, run.event.dateobs + timedelta(minutes=120)
    )
    assert [item.state for item in run.steps] == ["expired", "planning"]


def test_broker_and_observability_require_explicit_target_configuration():
    target = step(
        "target",
        counterpart="confirmed",
        check_observability=True,
    )
    target["payload"] = {"schedule_strategy": "tiling"}
    with pytest.raises(ValidationError, match="broker_filter_ids"):
        CampaignPlanInput(group_id=1, steps=[target])
    plan = CampaignPlanInput(group_id=1, broker_filter_ids=[7], steps=[target])
    assert plan.steps[0].check_observability
    with pytest.raises(ValidationError, match="require a counterpart"):
        CampaignPlanInput(group_id=1, steps=[step("wide", check_observability=True)])


def test_counterpart_step_waits_for_broker_then_checks_visibility(monkeypatch):
    target = step("target", counterpart="confirmed", check_observability=True)
    target["payload"] = {"schedule_strategy": "tiling", "exposure_time": 180}
    run = campaign([row("target")], [target])
    run.group_id = 3
    run.plan.definition["broker_filter_ids"] = [7]
    allocation = SimpleNamespace(
        group_id=3,
        instrument_id=8,
        instrument=SimpleNamespace(across_id="across-inst"),
    )
    session = SimpleNamespace(get=lambda *_: allocation)
    monkeypatch.setattr(campaign_workflow, "approved_operator", lambda *_: object())
    monkeypatch.setattr(campaign_workflow, "broker_counterpart", lambda *_, **__: None)
    now = run.event.dateobs + timedelta(minutes=70)
    assert campaign_workflow.advance_campaign(session, run, now) is None
    assert run.steps[0].message == "Waiting for a broker counterpart match"

    counterpart = {"obj_id": "source", "ra": 40.0, "dec": 10.0, "healpix": 123}
    monkeypatch.setattr(
        campaign_workflow, "broker_counterpart", lambda *_, **__: counterpart
    )
    monkeypatch.setattr(
        campaign_workflow, "fields_covering_counterpart", lambda *_: [9]
    )
    action, row_id, params = campaign_workflow.advance_campaign(session, run, now)
    assert action == "visibility"
    assert row_id == run.steps[0].id
    assert params["ra"] == counterpart["ra"]
    assert run.steps[0].context["field_ids"] == [9]
    assert campaign_workflow.advance_campaign(session, run, now) is None

    session.get = lambda *_: run.steps[0]
    campaign_workflow.finish_visibility_check(session, row_id, params, None, True)
    assert run.steps[0].state == "waiting"
    campaign_workflow.finish_visibility_check(session, row_id, params, None, False)
    assert run.steps[0].state == "failed"


def test_previous_campaign_inputs_are_still_accepted():
    plan = CampaignPlanInput.model_validate(
        {
            "group_id": 1,
            "boom_filter_ids": [7],
            "criteria": {"require_boom_match": True},
            "steps": [
                step("target", counterpart="confirmed", across_visibility=True)
                | {"payload": {"schedule_strategy": "tiling"}}
            ],
        }
    )
    assert plan.broker_filter_ids == [7]
    assert plan.criteria.require_broker_match
    assert plan.steps[0].check_observability


def test_rehearsal_mode_and_dry_run_plan_validation():
    prod = CampaignPlanInput(group_id=1, steps=[step("search")])
    assert prod.mode == "production"
    assert prod.dry_run is False

    with pytest.raises(ValidationError, match="dry_run"):
        CampaignPlanInput(
            group_id=1, mode="production", dry_run=True, steps=[step("search")]
        )

    rehearsal = CampaignPlanInput(group_id=1, mode="rehearsal", steps=[step("search")])
    assert rehearsal.mode == "rehearsal"
    assert rehearsal.dry_run is True

    live_rehearsal = CampaignPlanInput(
        group_id=1, mode="rehearsal", dry_run=False, steps=[step("search")]
    )
    assert live_rehearsal.dry_run is False

    decision = CampaignDecision(
        action="simulate_execution", step="search", outcome="failed"
    )
    assert decision.outcome == "failed"


@pytest.mark.parametrize(
    "superevent,significant,mode,expected",
    [
        ("MS270101a", True, "rehearsal", {"HasNS": 0.9}),
        ("M270101a", True, "rehearsal", {"HasNS": 0.9}),
        ("S270101a", True, "rehearsal", None),
        ("MS270101a", False, "rehearsal", None),
        ("MS270101a", True, "production", None),
    ],
)
def test_rehearsal_json_notice_matching(superevent, significant, mode, expected):
    content = json.dumps(
        {
            "superevent_id": superevent,
            "event": {"significant": significant, "properties": {"HasNS": 0.9}},
        }
    )
    assert gw_notice_properties("LVC_INITIAL", "json", content, mode=mode) == expected


@pytest.mark.parametrize(
    "role,grace_id,significant,mode,expected",
    [
        ("test", "MS270101a", "1", "rehearsal", {"HasNS": 0.8}),
        ("test", "S270101a", "1", "rehearsal", {"HasNS": 0.8}),
        ("observation", "MS270101a", "1", "rehearsal", {"HasNS": 0.8}),
        ("observation", "S270101a", "1", "rehearsal", None),
        ("test", "MS270101a", "0", "rehearsal", None),
        ("test", "MS270101a", "1", "production", None),
        ("observation", "S270101a", "1", "production", {"HasNS": 0.8}),
    ],
)
def test_rehearsal_voevent_notice_matching(role, grace_id, significant, mode, expected):
    content = (
        f'<voe:VOEvent xmlns:voe="http://www.ivoa.net/xml/VOEvent/v2.0" role="{role}">'
        "<What>"
        f'<Param name="GraceID" value="{grace_id}"/>'
        f'<Param name="Significant" value="{significant}"/>'
        '<Param name="HasNS" value="0.8"/>'
        "</What></voe:VOEvent>"
    ).encode()
    assert (
        gw_notice_properties("LVC_INITIAL", "voevent", content, mode=mode) == expected
    )


def test_dry_run_rehearsal_simulates_send_and_cancel_without_facility_calls(
    monkeypatch,
):
    complete_req = SimpleNamespace(
        id=10,
        status="complete",
        observation_plans=[SimpleNamespace(planned_observations=[object()])],
    )
    run = campaign(
        [row("primary", complete_req, "planning")],
        [step("primary", auto_send=True)],
        mode="rehearsal",
        dry_run=True,
    )
    monkeypatch.setattr(campaign_workflow, "approved_operator", lambda *_: object())
    monkeypatch.setattr(campaign_workflow, "observation_evidence", lambda *_: [])
    now = run.event.dateobs + timedelta(minutes=90)

    # Auto-send in dry-run transitions directly to queued without external send.
    assert campaign_workflow.advance_campaign(None, run, now) is None
    assert run.steps[0].state == "queued"
    assert complete_req.status == campaign_workflow.DRY_RUN_SUBMITTED
    assert "simulated_send_at" in run.steps[0].context["rehearsal"]

    # Retraction in dry-run transitions directly to canceled without external remove.
    run.event.retracted = True
    assert campaign_workflow.advance_campaign(None, run, now) is None
    assert run.steps[0].state == "canceled"
    assert complete_req.status == campaign_workflow.DRY_RUN_REMOVED
    assert "simulated_cancel_at" in run.steps[0].context["rehearsal"]
    assert run.state == "stopped"


def test_live_rehearsal_still_dispatches_to_facility(monkeypatch):
    complete_req = SimpleNamespace(
        id=11,
        status="complete",
        observation_plans=[SimpleNamespace(planned_observations=[object()])],
    )
    run = campaign(
        [row("primary", complete_req, "planning")],
        [step("primary", auto_send=True)],
        mode="rehearsal",
        dry_run=False,
    )
    monkeypatch.setattr(campaign_workflow, "approved_operator", lambda *_: object())
    now = run.event.dateobs + timedelta(minutes=90)

    assert campaign_workflow.advance_campaign(None, run, now) == ("send", 1, 11)
    assert run.steps[0].state == "sending"


def test_followup_step_and_approval_rule_validation():
    with pytest.raises(ValidationError, match="counterpart"):
        CampaignPlanInput(
            group_id=1,
            broker_filter_ids=[7],
            steps=[step("swift", request_kind="followup")],
        )
    with pytest.raises(ValidationError, match="min_observed_fraction"):
        CampaignPlanInput(
            group_id=1,
            broker_filter_ids=[7],
            steps=[
                step(
                    "swift",
                    request_kind="followup",
                    counterpart="confirmed",
                    min_observed_fraction=0.5,
                )
            ],
        )
    with pytest.raises(ValidationError, match="require_approval"):
        CampaignPlanInput(
            group_id=1,
            steps=[
                step(
                    "prompt",
                    phase="prompt",
                    start=0,
                    end=60,
                    approval_timeout_minutes=15,
                )
            ],
        )
    with pytest.raises(ValidationError, match="accepted_quality"):
        CampaignPlanInput(
            group_id=1,
            steps=[
                step(
                    "search",
                    require_quality_check=True,
                    accepted_quality=[],
                )
            ],
        )

    # Point-target follow-up steps do not require gwemopt tiling.
    plan = CampaignPlanInput(
        group_id=1,
        broker_filter_ids=[7],
        steps=[
            step(
                "swift",
                request_kind="followup",
                counterpart="confirmed",
                check_observability=True,
                require_approval=True,
                approval_timeout_minutes=20,
                require_quality_check=True,
            )
        ],
    )
    assert plan.steps[0].request_kind == "followup"
    assert plan.steps[0].require_approval
    assert plan.steps[0].require_quality_check


def test_quality_gate_holds_dependent_and_cancel_until_quality_passes(monkeypatch):
    primary_req = queued_request()
    backup_req = queued_request()
    run = campaign(
        [
            row("primary", primary_req, "queued"),
            row("redundant", backup_req, "queued"),
            row("followup"),
        ],
        [
            step("primary", require_quality_check=True),
            step("redundant", cancel_if_observed="primary"),
            step("followup", start=60, end=180, start_after="primary"),
        ],
    )
    monkeypatch.setattr(campaign_workflow, "approved_operator", lambda *_: object())
    monkeypatch.setattr(
        campaign_workflow,
        "observation_evidence",
        lambda _, req: (
            [{"observation_id": 5, "field_id": 2}] if req is primary_req else []
        ),
    )
    from contextlib import nullcontext

    session = SimpleNamespace(begin_nested=nullcontext)
    monkeypatch.setattr(
        campaign_workflow,
        "create_step_request",
        lambda _, camp, step_row, *args: setattr(step_row, "state", "planning"),
    )
    now = run.event.dateobs + timedelta(minutes=90)

    # Execution confirmed, but quality is still pending -> do not cancel or start dependent.
    assert campaign_workflow.advance_campaign(None, run, now) is None
    assert run.steps[0].state == "observed"
    assert run.steps[0].quality_state == "pending"
    assert run.steps[1].state == "queued"
    assert run.steps[2].state == "waiting"

    # Once quick-look quality passes, cancel redundant and start dependent step.
    run.steps[0].quality_state = "pass"
    run.steps[0].quality_report = {"source": "operator", "status": "pass"}
    assert campaign_workflow.advance_campaign(session, run, now) == ("cancel", 1, 3)
    assert run.steps[1].state == "canceling"
    assert run.steps[2].state == "planning"


def test_quality_failure_releases_fallback_and_skips_dependent(monkeypatch):
    run = campaign(
        [
            row(
                "primary",
                queued_request(),
                "observed",
                quality_state="fail",
                quality_report={"source": "operator", "status": "fail"},
            ),
            row("dependent"),
            row("backup"),
        ],
        [
            step("primary", require_quality_check=True),
            step("dependent", start_after="primary"),
            step("backup", fallback_for="primary"),
        ],
    )
    monkeypatch.setattr(campaign_workflow, "approved_operator", lambda *_: object())
    monkeypatch.setattr(
        campaign_workflow,
        "create_step_request",
        lambda _, camp, step_row, *args: setattr(step_row, "state", "planning"),
    )
    from contextlib import nullcontext

    session = SimpleNamespace(begin_nested=nullcontext)
    now = run.event.dateobs + timedelta(minutes=90)

    campaign_workflow.advance_campaign(session, run, now)
    assert run.steps[1].state == "skipped"
    assert run.steps[2].state == "planning"


def test_per_step_approval_pauses_and_times_out_to_fallback(monkeypatch):
    run = campaign(
        [row("interrupt"), row("backup")],
        [
            step(
                "interrupt",
                phase="prompt",
                start=0,
                end=60,
                require_approval=True,
                approval_timeout_minutes=10,
            ),
            step("backup", phase="prompt", start=0, end=60, fallback_for="interrupt"),
        ],
    )
    monkeypatch.setattr(campaign_workflow, "approved_operator", lambda *_: object())
    monkeypatch.setattr(
        campaign_workflow,
        "create_step_request",
        lambda _, camp, step_row, *args: setattr(step_row, "state", "planning"),
    )
    from contextlib import nullcontext

    session = SimpleNamespace(begin_nested=nullcontext)
    t0 = run.event.dateobs + timedelta(minutes=5)

    # First tick moves interruptive step to awaiting_approval; backup waits.
    campaign_workflow.advance_campaign(session, run, t0)
    assert run.steps[0].state == "awaiting_approval"
    assert run.steps[0].approval_requested_at == t0
    assert run.steps[1].state == "waiting"

    # Before timeout, still awaiting approval.
    campaign_workflow.advance_campaign(session, run, t0 + timedelta(minutes=9))
    assert run.steps[0].state == "awaiting_approval"
    assert run.steps[1].state == "waiting"

    # At timeout, interrupt expires and backup releases on the same pass.
    campaign_workflow.advance_campaign(session, run, t0 + timedelta(minutes=10))
    assert run.steps[0].state == "expired"
    assert "timed out" in run.steps[0].message.lower()
    assert run.steps[1].state == "planning"


def test_followup_step_lifecycle_and_cancellation(monkeypatch):
    api = SimpleNamespace(implements=lambda: {"submit": True, "delete": True})
    inst = SimpleNamespace(api_class=api, api_classname="SWIFTAPI")
    followup_req = SimpleNamespace(
        id=42,
        status="submitted",
        allocation=SimpleNamespace(instrument=inst),
    )
    run = campaign(
        [
            row("primary", queued_request(), "queued"),
            row("swift", followup_request=followup_req, state="queued"),
        ],
        [
            step("primary"),
            step(
                "swift",
                request_kind="followup",
                counterpart="confirmed",
                cancel_if_observed="primary",
            ),
        ],
    )
    run.plan.definition["broker_filter_ids"] = [7]
    monkeypatch.setattr(campaign_workflow, "approved_operator", lambda *_: object())
    monkeypatch.setattr(
        campaign_workflow,
        "observation_evidence",
        lambda _, req: [{"observation_id": 9, "field_id": 1}],
    )
    now = run.event.dateobs + timedelta(minutes=90)

    assert campaign_workflow.advance_campaign(None, run, now) == (
        "cancel_followup",
        1,
        42,
    )
    assert run.steps[1].state == "canceling"

    # When a follow-up request completes, it marks the step observed and awaits quality.
    followup_req2 = SimpleNamespace(
        id=43,
        status="Result posted as comment",
        allocation=SimpleNamespace(instrument=inst),
    )
    run2 = campaign(
        [row("swift", followup_request=followup_req2, state="queued")],
        [
            step(
                "swift",
                request_kind="followup",
                counterpart="confirmed",
                require_quality_check=True,
            )
        ],
    )
    run2.plan.definition["broker_filter_ids"] = [7]
    campaign_workflow.advance_campaign(None, run2, now)
    assert run2.steps[0].state == "observed"
    assert run2.steps[0].quality_state == "pending"
    assert run2.steps[0].evidence["followup_request_id"] == 43
    assert run2.state == "active"

    # Once quality passes, campaign closes.
    run2.steps[0].quality_state = "pass"
    run2.steps[0].quality_report = {"source": "operator", "status": "pass"}
    campaign_workflow.advance_campaign(None, run2, now)
    assert run2.state == "closed"


def test_auto_publish_and_publish_decisions():
    with pytest.raises(ValidationError, match="auto_publish"):
        CampaignPlanInput(
            group_id=1,
            mode="rehearsal",
            auto_publish=True,
            steps=[step("search")],
        )

    plan = CampaignPlanInput(
        group_id=1,
        mode="production",
        auto_publish=True,
        steps=[step("search")],
    )
    assert plan.auto_publish is True
    assert CampaignDecision(action="publish").action == "publish"
    assert CampaignDecision(action="unpublish").action == "unpublish"


def test_campaign_data_product_validation_and_doi_normalization():
    assert (
        normalize_doi("https://doi.org/10.5281/zenodo.123456")
        == "10.5281/zenodo.123456"
    )
    assert (
        normalize_doi("http://dx.doi.org/10.17909/T9-ABCD-EF12")
        == "10.17909/T9-ABCD-EF12"
    )
    assert normalize_doi("doi:10.26131/IRSA539") == "10.26131/IRSA539"
    assert normalize_doi("   ") is None
    with pytest.raises(ValueError, match="DOI"):
        normalize_doi("not-a-doi")

    prod = CampaignDataProductInput(
        title="MAST HLSP cutout mosaic",
        product_type="archive_link",
        url="https://archive.stsci.edu/hlsp/example",
        doi="https://doi.org/10.17909/example-1",
        archive_name="MAST",
    )
    assert prod.doi == "10.17909/example-1"

    with pytest.raises(ValidationError, match="http"):
        CampaignDataProductInput(
            title="Bad URL",
            url="ftp://archive.example.org/file.fits",
        )
    with pytest.raises(ValidationError, match="url or doi"):
        CampaignDataProductInput(title="Empty link", product_type="archive_link")
    with pytest.raises(ValidationError, match="attachment"):
        CampaignDataProductInput(
            title="Missing quicklook bytes",
            product_type="quicklook_hosted",
        )
    ql = CampaignDataProductInput(
        title="Quick-look spectrum PNG",
        product_type="quicklook_hosted",
        attachment_name="spec.png",
        attachment_base64="iVBORw0KGgo=",
    )
    assert ql.attachment_name == "spec.png"


def test_render_campaign_flow_svg_edges_states_escaping_and_privacy():
    from skyportal.utils.campaign_flow_svg import render_campaign_flow_svg

    assert render_campaign_flow_svg([]) == ""

    svg = render_campaign_flow_svg(
        [
            {
                "key": "ztf-search",
                "phase": "search",
                "request_kind": "observation_plan",
                "allocation_id": 101,
                "instrument": "ZTF <Main>",
                "start_minute": 60,
                "end_minute": 360,
                "state": "observed",
                "quality_state": "pass",
                "require_quality_check": True,
                "n_executed_observations": 4,
                "message": "PRIVATE_FACILITY_ERROR",
                "counterpart": "ZTF27secret",
            },
            {
                "key": "winter-backup",
                "phase": "search",
                "request_kind": "observation_plan",
                "allocation_id": 102,
                "instrument": "WINTER",
                "start_minute": 60,
                "end_minute": 720,
                "state": "skipped",
                "quality_state": None,
                "fallback_for": "ztf-search",
            },
            {
                "key": "sedm-class",
                "phase": "characterization",
                "request_kind": "followup",
                "allocation_id": 103,
                "instrument": "SEDM",
                "start_minute": 1440,
                "end_minute": 4320,
                "state": "awaiting_approval",
                "quality_state": None,
                "start_after": "ztf-search",
            },
            {
                "key": "lco-redundant",
                "phase": "characterization",
                "request_kind": "followup",
                "allocation_id": 104,
                "instrument": "SINISTRO",
                "start_minute": 1440,
                "end_minute": 4320,
                "state": "canceled",
                "quality_state": None,
                "cancel_if_observed": "sedm-class",
            },
        ],
        svg_id="camp-7",
    )
    assert svg.startswith("<svg ") and svg.endswith("</svg>")
    assert "ZTF &lt;Main&gt;" in svg
    assert "ZTF <Main>" not in svg
    assert "PRIVATE_FACILITY_ERROR" not in svg
    assert "ZTF27secret" not in svg
    assert "camp_7_arr_after" in svg
    assert "camp_7_arr_fallback" in svg
    assert "camp_7_arr_cancel" in svg
    assert 'stroke="#16a34a"' in svg  # observed/pass green
    assert 'stroke="#7c3aed"' in svg  # awaiting_approval purple


def test_replay_real_icecube_events_fail_and_pass():
    from skyportal.utils.campaign_rules import (
        NeutrinoTriggerCriteria,
        evaluate_neutrino_trigger,
    )

    standard = NeutrinoTriggerCriteria(
        min_p_astro=0.4,
        p_astro_metric="p_astro",
        min_observable_probability=0.9,
        min_galactic_latitude_deg=10.0,
        max_airmass=2.0,
        min_observable_duration_minutes=20.0,
        alert_streams=["ICECUBE_Astrotrack_GOLD"],
    )
    ehe = NeutrinoTriggerCriteria(
        min_p_astro=0.5,
        p_astro_metric="p_astro",
        min_energy_tev=1000.0,
        min_observable_probability=0.9,
        min_galactic_latitude_deg=10.0,
        max_airmass=2.0,
        min_observable_duration_minutes=20.0,
        alert_streams=["ICECUBE_Astrotrack_GOLD"],
    )

    # Real Nov 13-14, 2026 event IC-143479_9218586 (IceCube-261113A):
    # 8 PeV downgoing, signalness=0.4018 vs p_astro=0.38 -> MUST FAIL both EHE and standard
    ic_143479 = {
        "retracted": False,
        "has_data_quality_issues": False,
        "alert_stream": "ICECUBE_Astrotrack_GOLD",
        "p_astro": 0.38,
        "signalness": 0.4018,
        "energy_tev": 7906.7863,
        "observable_probability": 1.0,
        "galactic_latitude_deg": 40.2,
        "min_airmass": 1.59,
        "observable_duration_minutes": 45.0,
    }
    ok_ehe, fail_ehe = evaluate_neutrino_trigger(ehe, ic_143479)
    assert not ok_ehe
    assert any(
        "min_p_astro[p_astro]" in r and "signalness=0.4018 ignored" in r
        for r in fail_ehe
    )
    ok_std, fail_std = evaluate_neutrino_trigger(standard, ic_143479)
    assert not ok_std
    assert any(
        "min_p_astro[p_astro]" in r
        and "0.38 < 0.4" in r
        and "signalness=0.4018 ignored" in r
        for r in fail_std
    )

    # Real Dec 23, 2026 event IC-143692_14408804:
    # Gold southern alert, never below airmass 2.4 -> MUST FAIL max_airmass & duration
    ic_143692 = {
        "retracted": False,
        "has_data_quality_issues": False,
        "alert_stream": "ICECUBE_Astrotrack_GOLD",
        "p_astro": 0.4394,
        "signalness": 0.4395,
        "energy_tev": 33044.562,
        "observable_probability": 0.0,
        "galactic_latitude_deg": 30.6,
        "min_airmass": 2.49,
        "observable_duration_minutes": 0.0,
    }
    ok_am, fail_am = evaluate_neutrino_trigger(standard, ic_143692)
    assert not ok_am
    assert any("max_airmass" in r and "2.49 >= 2" in r for r in fail_am)
    assert any("min_observable_duration_minutes" in r for r in fail_am)

    # Real Jul 8, 2026 positive control IceCube-260708A (GCN 45120/45134) -> PASSES standard
    ic_260708a = {
        "retracted": False,
        "has_data_quality_issues": False,
        "alert_stream": "ICECUBE_Astrotrack_GOLD",
        "signalness": 0.8251,
        "energy_tev": 2292.9786,
        "observable_probability": 1.0,
        "galactic_latitude_deg": -15.5,
        "min_airmass": 1.04,
        "observable_duration_minutes": 505.0,
    }
    ok_pos, fail_pos = evaluate_neutrino_trigger(standard, ic_260708a)
    assert ok_pos and fail_pos == []


def test_evaluate_gw_trigger_and_pass_fail_both_notifications():
    from types import SimpleNamespace

    from skyportal.utils.campaign_rules import (
        CampaignPlanSubscriptionInput,
        GwTriggerCriteria,
        evaluate_gw_trigger,
    )
    from skyportal.utils.campaign_trigger import (
        record_and_notify_campaign_evaluation,
    )
    from skyportal.utils.notifications import (
        campaign_evaluation_notification_content,
        campaign_evaluation_notification_text,
        escape_markdown,
        escape_slack,
    )

    assert CampaignPlanSubscriptionInput(notify_on="both").notify_on == "both"
    with pytest.raises(ValidationError):
        CampaignPlanSubscriptionInput(notify_on="invalid")

    criteria = GwTriggerCriteria(
        max_area_deg2=300, max_distance_mpc=250, min_has_ns=0.5
    )
    passed, reasons = evaluate_gw_trigger(criteria, 850.0, 420.0, 0.2, False)
    assert not passed
    assert len(reasons) == 3

    class FakeSession:
        def __init__(self):
            self.evals = []

        def scalar(self, query):
            text = str(query)
            if "campaignevaluations" in text:
                return getattr(self, "_seen_outcome", None)
            return None

        def add(self, obj):
            self.evals.append(obj)
            self._seen_outcome = obj.outcome

    plan = SimpleNamespace(
        id=7,
        group_id=5,
        group=SimpleNamespace(name="ZTF-GW"),
        plan_key="rubin-gw-bns-ir1-gold",
        trigger_type="gw",
        mode="production",
        version=1,
    )
    event = SimpleNamespace(
        id=99,
        aliases=["IGWN#S270115a"],
        dateobs=datetime(2027, 1, 15, 4, 12, 0),
    )

    # Failure records a CampaignEvaluation row (after-insert dispatches to notification_queue)
    sess = FakeSession()
    ev_fail = record_and_notify_campaign_evaluation(
        sess,
        plan,
        event,
        passed=False,
        failed_reasons=["max_area_deg2: area=850.0 > 300.0"],
        notice_id=12,
    )
    assert ev_fail is not None
    assert ev_fail.outcome == "fail"
    assert ev_fail.failed_gates == ["max_area_deg2: area=850.0 > 300.0"]

    ev_fail.plan = plan
    ev_fail.event = event
    fail_content = campaign_evaluation_notification_content(ev_fail)
    fail_md = campaign_evaluation_notification_text(fail_content, escape_markdown)
    fail_slack = campaign_evaluation_notification_text(fail_content, escape_slack)
    assert "FAILED" in fail_md and "ZTF\\-GW" in fail_md
    assert "rubin-gw-bns-ir1-gold" in fail_slack
    assert "area=850.0 &gt; 300.0" in fail_slack

    # Second identical evaluation is deduplicated (returns None)
    dup = record_and_notify_campaign_evaluation(
        sess,
        plan,
        event,
        passed=False,
        failed_reasons=["max_area_deg2: area=850.0 > 300.0"],
        notice_id=12,
    )
    assert dup is None

    # Pass records a pass evaluation with clean text formatting
    sess_pass = FakeSession()
    ev_pass = record_and_notify_campaign_evaluation(
        sess_pass,
        plan,
        event,
        passed=True,
        notice_id=13,
    )
    assert ev_pass is not None and ev_pass.outcome == "pass"
    ev_pass.plan = plan
    ev_pass.event = event
    pass_text = campaign_evaluation_notification_text(
        campaign_evaluation_notification_content(ev_pass), str, bold=""
    )
    assert "PASSED" in pass_text and "IGWN#S270115a" in pass_text


def test_bbh_max_has_ns_and_non_overlapping_gold_silver_bronze_tiers():
    from skyportal.utils.campaign_rules import (
        CampaignPlanInput,
        ChirpMassRange,
        GwTriggerCriteria,
        evaluate_gw_trigger,
    )

    # 1. BBH plan with max_has_ns=0.1 and min_has_ns=None triggers on BBH (HasNS=0) and rejects BNS (HasNS=1)
    bbh_criteria = GwTriggerCriteria(
        max_area_deg2=150,
        max_distance_mpc=1500,
        min_has_ns=None,
        max_has_ns=0.1,
    )
    ok_bbh, fail_bbh = evaluate_gw_trigger(bbh_criteria, 60.0, 500.0, 0.0, False)
    assert ok_bbh and fail_bbh == []
    ok_bns, fail_bns = evaluate_gw_trigger(bbh_criteria, 60.0, 200.0, 0.99, False)
    assert not ok_bns
    assert any("max_has_ns" in r for r in fail_bns)

    # 2. Gold (<=100), Silver (100..500], Bronze (500..1500] tiers are strictly mutually exclusive
    gold = GwTriggerCriteria(
        max_area_deg2=100,
        max_distance_mpc=None,
        min_has_ns=0.5,
        max_far_hz=1.6e-8,
        min_bns_nsbh_prob=0.9,
        min_has_remnant=0.1,
        min_galactic_latitude_deg=10.0,
        chirp_mass_solar=ChirpMassRange(max=2.3, min_probability=0.9),
    )
    silver = gold.model_copy(update={"min_area_deg2": 100, "max_area_deg2": 500})
    bronze = gold.model_copy(update={"min_area_deg2": 500, "max_area_deg2": 1500})

    kw = {
        "far_hz": 1e-9,
        "bns_nsbh_prob": 0.98,
        "has_remnant": 0.85,
        "galactic_latitude_deg": -32.0,
        "chirp_mass_prob": 0.95,
    }
    # 45 deg^2 event triggers ONLY gold
    assert evaluate_gw_trigger(gold, 45.0, 180.0, 0.99, False, **kw)[0] is True
    assert evaluate_gw_trigger(silver, 45.0, 180.0, 0.99, False, **kw)[0] is False
    assert evaluate_gw_trigger(bronze, 45.0, 180.0, 0.99, False, **kw)[0] is False
    # 250 deg^2 event triggers ONLY silver
    assert evaluate_gw_trigger(gold, 250.0, 180.0, 0.99, False, **kw)[0] is False
    assert evaluate_gw_trigger(silver, 250.0, 180.0, 0.99, False, **kw)[0] is True
    assert evaluate_gw_trigger(bronze, 250.0, 180.0, 0.99, False, **kw)[0] is False
    # 900 deg^2 event triggers ONLY bronze
    assert evaluate_gw_trigger(gold, 900.0, 180.0, 0.99, False, **kw)[0] is False
    assert evaluate_gw_trigger(silver, 900.0, 180.0, 0.99, False, **kw)[0] is False
    assert evaluate_gw_trigger(bronze, 900.0, 180.0, 0.99, False, **kw)[0] is True

    # 3. Rubin FAR / BNS+NSBH / HasRemnant / Galactic latitude / chirp mass cuts are all enforced
    ok_bad, reasons_bad = evaluate_gw_trigger(
        gold,
        45.0,
        180.0,
        0.99,
        False,
        far_hz=1e-6,
        bns_nsbh_prob=0.4,
        has_remnant=0.02,
        galactic_latitude_deg=3.5,
        chirp_mass_prob=0.5,
    )
    assert not ok_bad
    joined = " | ".join(reasons_bad)
    for key in (
        "max_far_hz",
        "min_bns_nsbh_prob",
        "min_has_remnant",
        "min_galactic_latitude_deg",
        "chirp_mass_solar",
    ):
        assert key in joined

    # 4. Multiple distinct plan_key values are accepted in CampaignPlanInput for the same group
    for key in ("rubin-gw-bns-ir1-gold", "rubin-gw-bns-ir1-silver", "gw-bbh-agn-flare"):
        parsed = CampaignPlanInput(
            group_id=5,
            plan_key=key,
            enabled=False,
            criteria=gold if "rubin" in key else bbh_criteria,
        )
        assert parsed.plan_key == key


def test_stage1_astroplan_ephemeris_replay_on_real_icecube_events():
    from skyportal.utils.campaign_rules import (
        NeutrinoTriggerCriteria,
        evaluate_neutrino_trigger,
    )
    from skyportal.utils.target_visibility import assess_skymap_observability

    cerro_pachon = {"lat": -30.2446, "lon": -70.7494, "elevation": 2647.0}
    standard = NeutrinoTriggerCriteria(
        min_p_astro=0.4,
        p_astro_metric="p_astro",
        min_observable_probability=0.9,
        min_galactic_latitude_deg=10.0,
        max_airmass=2.0,
        min_observable_duration_minutes=20.0,
        alert_streams=["ICECUBE_Astrotrack_GOLD"],
    )

    # 1. Real Dec 23, 2026 event IC-143692_14408804 (RA=225.02, Dec=-23.52) — NO hardcoded airmass!
    ok_143692, fail_143692 = evaluate_neutrino_trigger(
        standard,
        {
            "ra_deg": 225.02,
            "dec_deg": -23.52,
            "event_time_utc": "2026-12-23T06:45:32Z",
            "alert_stream": "ICECUBE_Astrotrack_GOLD",
            "p_astro": 0.4394,
            "signalness": 0.4395,
        },
        site=cerro_pachon,
        twilight="nautical",
    )
    assert not ok_143692
    assert any("max_airmass" in r for r in fail_143692)
    assert any("min_observable_duration_minutes" in r for r in fail_143692)

    # 2. Real Nov 13, 2026 event IC-143479_9218586 / IceCube-261113A (RA=165.45, Dec=-14.94)
    # Passes Stage 1 astroplan observability from Cerro Pachon; fails ONLY on p_astro=0.38 < 0.40
    ok_143479, fail_143479 = evaluate_neutrino_trigger(
        standard,
        {
            "ra_deg": 165.45,
            "dec_deg": -14.94,
            "event_time_utc": "2026-11-13T16:48:28.48Z",
            "alert_stream": "ICECUBE_Astrotrack_GOLD",
            "p_astro": 0.38,
            "signalness": 0.4018,
        },
        site=cerro_pachon,
        twilight="nautical",
    )
    assert not ok_143479
    assert len(fail_143479) == 1
    assert "min_p_astro[p_astro]" in fail_143479[0]
    assert "signalness=0.4018 ignored" in fail_143479[0]

    # 3. Real Jul 8, 2026 positive control IceCube-260708A (RA=292.81, Dec=-15.17) -> PASSES
    ok_260708a, fail_260708a = evaluate_neutrino_trigger(
        standard,
        {
            "ra_deg": 292.81,
            "dec_deg": -15.17,
            "event_time_utc": "2026-07-08T17:17:42.55Z",
            "alert_stream": "ICECUBE_Astrotrack_GOLD",
            "signalness": 0.8251,
        },
        site=cerro_pachon,
        twilight="nautical",
    )
    assert ok_260708a and fail_260708a == []

    # 4. Stage 1 vectorized skymap observability (Omega_obs / P_obs) separates observable vs unobservable lobes
    skymap_vis = assess_skymap_observability(
        cerro_pachon,
        ra_deg=[292.81, 225.02],
        dec_deg=[-15.17, -23.52],
        prob=[0.7, 0.3],
        pixel_area_deg2=[10.0, 10.0],
        start="2026-07-08T17:17:42.55Z",
        max_airmass=2.0,
        min_galactic_latitude_deg=10.0,
    )
    assert skymap_vis["observable_probability"] >= 0.7
    assert skymap_vis["observable_area_90_deg2"] >= 10.0


def test_neutrino_plan_input_and_icecube_notice_parsing():
    import json

    from skyportal.utils.campaign_rules import (
        CampaignPlanInput,
        NeutrinoTriggerCriteria,
        evaluate_neutrino_trigger,
    )
    from skyportal.utils.campaign_trigger import neutrino_notice_properties

    # 1. CampaignPlanInput accepts trigger_type="neutrino" with NeutrinoTriggerCriteria & multi-day windows
    plan = CampaignPlanInput.model_validate(
        {
            "group_id": 5,
            "plan_key": "rubin-neutrino-standard",
            "trigger_type": "neutrino",
            "mode": "production",
            "enabled": True,
            "criteria": {
                "min_p_astro": 0.4,
                "p_astro_metric": "p_astro",
                "max_airmass": 2.0,
                "min_observable_duration_minutes": 20.0,
                "alert_streams": ["ICECUBE_Astrotrack_GOLD"],
            },
            "steps": [
                {
                    "key": "rubin_day1",
                    "phase": "prompt",
                    "allocation_id": 1,
                    "start_minute": 0,
                    "end_minute": 1440,
                    "payload": {"filters": "g,r,i"},
                },
                {
                    "key": "rubin_day10",
                    "phase": "characterization",
                    "allocation_id": 1,
                    "start_minute": 14400,
                    "end_minute": 20160,
                    "payload": {"filters": "g,r,i"},
                    "start_after": "rubin_day1",
                },
            ],
        }
    )
    assert plan.trigger_type == "neutrino"
    assert isinstance(plan.criteria, NeutrinoTriggerCriteria)

    # 2. Classic GCN VOEvent parsing (ICECUBE_ASTROTRACK_GOLD) for production vs test role
    voevent_260708a = b"""<?xml version="1.0" encoding="UTF-8"?>
<voe:VOEvent xmlns:voe="http://www.ivoa.net/xml/VOEvent/v2.0" role="observation">
  <What>
    <Param name="Stream" value="24" />
    <Param name="Rev" value="1" />
    <Param name="signalness" value="0.8251" />
    <Param name="energy" value="2292.9786" unit="TeV" />
    <Group name="Trigger_ID">
      <Param name="Retraction" value="false" />
    </Group>
  </What>
  <WhereWhen>
    <ObsDataLocation>
      <ObservationLocation>
        <AstroCoords>
          <Position2D>
            <Value2><C1>292.8100</C1><C2>-15.1699</C2></Value2>
            <Error2Radius>0.4699</Error2Radius>
          </Position2D>
        </AstroCoords>
      </ObservationLocation>
    </ObsDataLocation>
  </WhereWhen>
</voe:VOEvent>"""

    props = neutrino_notice_properties(
        "ICECUBE_ASTROTRACK_GOLD", "voevent", voevent_260708a, mode="production"
    )
    assert props is not None
    assert props["alert_stream"] == "ICECUBE_Astrotrack_GOLD"
    assert props["ra_deg"] == pytest.approx(292.81)
    assert props["dec_deg"] == pytest.approx(-15.1699)
    assert props["signalness"] == pytest.approx(0.8251)
    assert "p_astro" not in props
    assert props["energy_tev"] == pytest.approx(2292.9786)
    assert props["retracted"] is False
    retraction = voevent_260708a.replace(
        b'"Retraction" value="false"', b'"Retraction" value="true"'
    )
    assert neutrino_notice_properties("ICECUBE_ASTROTRACK_GOLD", "voevent", retraction)[
        "retracted"
    ]
    # Test mode skips observation VOEvent
    assert (
        neutrino_notice_properties(
            "ICECUBE_ASTROTRACK_GOLD", "voevent", voevent_260708a, mode="rehearsal"
        )
        is None
    )

    # End-to-end VOEvent -> evaluate_neutrino_trigger with Cerro Pachon site (no hardcoded P_obs/airmass)
    cerro_pachon = {"lat": -30.2446, "lon": -70.7494, "elevation": 2647.0}
    props["event_time_utc"] = "2026-07-08T17:17:42.55Z"
    ok, failed = evaluate_neutrino_trigger(
        plan.criteria, props, site=cerro_pachon, twilight="nautical"
    )
    assert ok and failed == []

    # 3. JSON IceCube notice of IceCube-261223A
    notice_261223a = {
        "mission": "IceCube",
        "pipeline": "Gold Track Alert",
        "record_number": 0,
        "alert_type": "initial",
        "alert_tense": "current",
        "ra": 225.02,
        "dec": -23.53,
        "ra_dec_error": 0.71,
        "containment_probability": 0.9,
        "trigger_time": "2026-12-23T06:45:32.2Z",
        "nu_energy": 33051.36,
        "p_astro": 0.4394,
        "far": 4.6684e-09,
    }
    jprops = neutrino_notice_properties(
        "ICECUBE_ASTROTRACK_GOLD", "json", json.dumps(notice_261223a)
    )
    assert jprops["p_astro"] == pytest.approx(0.4394)
    assert jprops["energy_tev"] == pytest.approx(33051.36)
    assert jprops["retracted"] is False
    jprops["event_time_utc"] = notice_261223a["trigger_time"]
    ok_j, failed_j = evaluate_neutrino_trigger(
        plan.criteria, jprops, site=cerro_pachon, twilight="nautical"
    )
    assert not ok_j
    assert not any("p_astro" in reason for reason in failed_j)
    assert any("max_airmass" in reason for reason in failed_j)
    assert neutrino_notice_properties(
        "ICECUBE_ASTROTRACK_GOLD",
        "json",
        json.dumps({**notice_261223a, "alert_type": "retraction"}),
    )["retracted"]


def test_default_observation_plan_copy_and_adopt_request_rules():
    from types import SimpleNamespace

    from skyportal.utils.campaign import _parse_naive_iso
    from skyportal.utils.campaign_rules import (
        CampaignDecision,
        CampaignPlanFromDefaultInput,
        CampaignPlanInput,
        default_observation_plan_to_campaign_plan_payload,
        slugify_campaign_key,
    )

    assert slugify_campaign_key("ZTF IR1 BNS/NSBH Search!") == "ztf-ir1-bns-nsbh-search"
    assert slugify_campaign_key("!!!") == "default"

    default_gw = SimpleNamespace(
        id=42,
        allocation_id=7,
        default_plan_name="ZTF IR1 BNS Partnership",
        auto_send=True,
        payload={
            "filters": "ztfg,ztfr",
            "exposure_time": 300,
            "schedule_type": "greedy_slew",
            "schedule_strategy": "tiling",
            "filter_strategy": "block",
            "queue_name": "stale-queue",
            "start_date": "2026-01-01 00:00:00",
            "end_date": "2026-01-02 00:00:00",
            "default": 42,
        },
        filters={
            "gcn_tags": ["GW", "GRB"],
            "excluded_notice_types": ["FERMI_GBM_FLT_POS", "LVC_EARLY_WARNING"],
            "gcn_properties": ["HasNS:0.5:ge", "HasRemnant:0.1:ge", "FAR:3.858e-7:le"],
            "localization_properties": ["area_90:1000:le", "distmean:400:le"],
        },
    )

    raw_gw = default_observation_plan_to_campaign_plan_payload(default_gw, group_id=3)
    plan_gw = CampaignPlanInput.model_validate(raw_gw)
    assert plan_gw.group_id == 3
    assert plan_gw.plan_key == "ztf-ir1-bns-partnership"
    assert plan_gw.trigger_type == "gw"
    assert plan_gw.mode == "rehearsal"
    assert plan_gw.dry_run is True
    assert plan_gw.criteria.min_has_ns == pytest.approx(0.5)
    assert plan_gw.criteria.min_has_remnant == pytest.approx(0.1)
    assert plan_gw.criteria.max_far_hz == pytest.approx(3.858e-7)
    assert plan_gw.criteria.max_area_deg2 == pytest.approx(1000.0)
    assert plan_gw.criteria.max_distance_mpc == pytest.approx(400.0)
    assert plan_gw.criteria.notice_stage == ["preliminary", "initial", "update"]
    assert len(plan_gw.steps) == 1
    step = plan_gw.steps[0]
    assert step.allocation_id == 7
    assert step.auto_send is True
    assert "queue_name" not in step.payload
    assert "start_date" not in step.payload
    assert "end_date" not in step.payload
    assert "default" not in step.payload
    assert step.payload["filters"] == "ztfg,ztfr"

    # IceCube default filters auto-infer neutrino trigger type
    default_nu = SimpleNamespace(
        id=43,
        allocation_id=9,
        default_plan_name="ZTF IceCube Gold",
        auto_send=False,
        payload={"filters": "ztfg,ztfr", "exposure_time": 300},
        filters={"notice_types": ["ICECUBE_ASTROTRACK_GOLD"]},
    )
    plan_nu = CampaignPlanInput.model_validate(
        default_observation_plan_to_campaign_plan_payload(default_nu, group_id=3)
    )
    assert plan_nu.trigger_type == "neutrino"
    assert plan_nu.criteria.alert_streams == ["ICECUBE_ASTROTRACK_GOLD"]
    assert plan_nu.steps[0].start_minute == 0

    default_gw.filters = {
        "gcn_tags": ["BNS"],
        "localization_tags": ["< 1000 sq. deg."],
        "gcn_properties": ["HasNS:0.5:eq", "FAR:3.858e-7:le"],
    }
    with pytest.raises(ValueError) as refused:
        default_observation_plan_to_campaign_plan_payload(default_gw, group_id=3)
    assert str(refused.value).endswith(
        "GCN tags BNS; localization tags < 1000 sq. deg.; HasNS:0.5:eq"
    )

    # Input validation for API payloads
    from_default_in = CampaignPlanFromDefaultInput(
        default_observation_plan_id=42, mode="rehearsal"
    )
    assert from_default_in.default_observation_plan_id == 42

    adopt_obs = CampaignDecision(action="adopt_request", step="ztf_n0", request_id=99)
    assert adopt_obs.request_id == 99
    adopt_fup = CampaignDecision(
        action="adopt_request", step="soar_spec", followup_request_id=101
    )
    assert adopt_fup.followup_request_id == 101
    detach = CampaignDecision(action="detach_request", step="soar_spec")
    assert detach.action == "detach_request"

    # Naive ISO parsing handles trailing Z and offsets cleanly for adopted plans
    assert _parse_naive_iso("2026-07-08T17:17:42Z") == datetime(2026, 7, 8, 17, 17, 42)
    assert _parse_naive_iso("2026-07-08 17:17:42") == datetime(2026, 7, 8, 17, 17, 42)
    assert _parse_naive_iso(None) is None


def test_multi_candidate_triage_and_confirmed_counterpart_pivot(monkeypatch):
    from contextlib import nullcontext
    from types import SimpleNamespace

    from skyportal.utils import campaign as campaign_utils
    from skyportal.utils.campaign_rules import CampaignPlanInput

    # 1. Schema validation: layered ZTF search, multi-candidate triage, and standalone characterization
    search_plan = CampaignPlanInput.model_validate(
        {
            "group_id": 5,
            "plan_key": "ztf-gw-bns-nsbh-search",
            "mode": "rehearsal",
            "criteria": {
                "max_area_deg2": 2000,
                "max_distance_mpc": None,
                "min_has_ns": 0.01,
            },
            "steps": [
                {
                    "key": "ztf_search",
                    "phase": "search",
                    "allocation_id": 1,
                    "start_minute": 60,
                    "end_minute": 1440,
                    "payload": {"filters": "g,r"},
                    "auto_send": True,
                    "cancel_on_confirmed_counterpart": True,
                }
            ],
        }
    )
    assert search_plan.steps[0].cancel_on_confirmed_counterpart is True

    triage_plan = CampaignPlanInput.model_validate(
        {
            "group_id": 5,
            "plan_key": "gw-candidate-triage",
            "mode": "rehearsal",
            "criteria": {
                "max_area_deg2": 2000,
                "min_has_ns": 0.01,
                "require_broker_match": True,
            },
            "broker_filter_ids": [10],
            "steps": [
                {
                    "key": "lco_triage",
                    "phase": "search",
                    "request_kind": "followup",
                    "allocation_id": 2,
                    "start_minute": 60,
                    "end_minute": 1440,
                    "payload": {"observation_choices": ["gp", "rp"]},
                    "counterpart": "candidate",
                    "max_candidates": 3,
                    "candidate_ranking": "skymap_probability",
                    "cancel_on_confirmed_counterpart": True,
                    "auto_send": True,
                }
            ],
        }
    )
    assert triage_plan.steps[0].max_candidates == 3
    assert triage_plan.steps[0].candidate_ranking == "skymap_probability"

    # Confirmed-only characterization plan needs NO broker_filter_ids
    char_plan = CampaignPlanInput.model_validate(
        {
            "group_id": 5,
            "plan_key": "gw-counterpart-characterization",
            "criteria": {
                "max_area_deg2": 10000,
                "max_distance_mpc": None,
                "min_has_ns": 0.01,
                "require_confirmed_counterpart": True,
            },
            "steps": [
                {
                    "key": "soar_char",
                    "phase": "characterization",
                    "request_kind": "followup",
                    "allocation_id": 3,
                    "start_minute": 1440,
                    "end_minute": 7200,
                    "payload": {"exposure_time": 900},
                    "counterpart": "confirmed",
                }
            ],
        }
    )
    assert char_plan.criteria.require_confirmed_counterpart is True
    assert char_plan.broker_filter_ids == []

    # max_candidates > 1 rejected on non-candidate or observation_plan steps
    with pytest.raises(ValidationError):
        CampaignPlanInput.model_validate(
            {
                "group_id": 5,
                "criteria": {"max_area_deg2": 2000},
                "steps": [
                    {
                        "key": "bad_triage",
                        "phase": "search",
                        "request_kind": "observation_plan",
                        "allocation_id": 1,
                        "start_minute": 60,
                        "end_minute": 1440,
                        "payload": {"filters": "g,r"},
                        "max_candidates": 5,
                    }
                ],
            }
        )

    # 2. Multi-candidate fan-out (max_candidates=3) + confirmed-counterpart pivot
    class DummySession:
        def __init__(self):
            self.added = []

        def begin_nested(self):
            return nullcontext()

        def add(self, obj):
            self.added.append(obj)

        def flush(self):
            pass

        def execute(self, stmt):
            confirmed = (confirmed_state["value"] or {}).get("obj_id")
            rows = [
                (c["obj_id"], "confirmed" if c["obj_id"] == confirmed else "pending")
                for c in cand_pool
            ]
            return SimpleNamespace(all=lambda: rows)

    cand_pool = [
        {"obj_id": f"ZTF27cand{i}", "ra": 150.0 + i, "dec": -10.0, "healpix": i}
        for i in range(1, 6)
    ]
    next_req_id = iter(range(101, 200))

    def fake_broker_counterparts(
        session,
        filter_ids,
        group_id,
        dateobs,
        localization_id,
        *,
        confirmed=False,
        limit=1,
        exclude_obj_ids=None,
        ranking="most_recent",
    ):
        excluded = set(exclude_obj_ids or ())
        return [c for c in cand_pool if c["obj_id"] not in excluded][:limit]

    def fake_create_followup(session, campaign, row, step, operator, now, obj_id):
        return SimpleNamespace(id=next(next_req_id), obj_id=obj_id, status="pending")

    confirmed_state = {"value": None}
    monkeypatch.setattr(campaign_utils, "broker_counterparts", fake_broker_counterparts)
    monkeypatch.setattr(
        campaign_utils, "_create_followup_for_obj", fake_create_followup
    )
    monkeypatch.setattr(
        campaign_utils,
        "confirmed_counterpart_for_event",
        lambda session, dateobs, group_id=None: confirmed_state["value"],
    )
    monkeypatch.setattr(
        campaign_utils,
        "approved_operator",
        lambda session, campaign: SimpleNamespace(id=1),
    )
    monkeypatch.setattr(
        campaign_utils,
        "observation_evidence",
        lambda *args, **kwargs: [],
    )

    event_time = datetime(2027, 1, 15, 4, 0, 0)
    t0_plus_2h = event_time + timedelta(hours=2)

    triage_step_row = SimpleNamespace(
        id=10,
        key="lco_triage",
        state="waiting",
        message=None,
        request=None,
        followup_request=None,
        followup_request_id=None,
        followups=[],
        quality_state=None,
        context=None,
        approved_at=None,
        approval_requested_at=None,
        modified=t0_plus_2h,
    )
    triage_campaign = SimpleNamespace(
        id=50,
        group_id=5,
        mode="rehearsal",
        state="active",
        stopped_at=None,
        stop_reason=None,
        localization_id=9,
        event=SimpleNamespace(dateobs=event_time, retracted=False),
        plan=SimpleNamespace(definition=triage_plan.model_dump(mode="json")),
        steps=[triage_step_row],
    )

    sess = DummySession()
    campaign_utils.advance_campaign(sess, triage_campaign, t0_plus_2h)
    # Only up to max_candidates=3 dispatched (not all 5), all queued in rehearsal dry-run
    dispatched = [obj for obj in sess.added if hasattr(obj, "obj_id")]
    assert len(dispatched) == 3
    assert [c.obj_id for c in dispatched] == ["ZTF27cand1", "ZTF27cand2", "ZTF27cand3"]
    assert all(c.state == "queued" for c in dispatched)
    assert triage_step_row.state == "queued"
    triage_step_row.followups = dispatched

    # Now ZTF27cand2 is confirmed! Triage cancels unconfirmed cand1 & cand3 while keeping cand2 alive
    confirmed_state["value"] = {"obj_id": "ZTF27cand2", "status": "confirmed"}
    campaign_utils.advance_campaign(
        sess, triage_campaign, t0_plus_2h + timedelta(minutes=10)
    )
    by_obj = {c.obj_id: c for c in triage_step_row.followups}
    assert by_obj["ZTF27cand1"].state == "canceled"
    assert by_obj["ZTF27cand3"].state == "canceled"
    assert by_obj["ZTF27cand2"].state == "queued"
    assert "ZTF27cand2" in (triage_step_row.message or "")

    # Wide-field ZTF search step with cancel_on_confirmed_counterpart=True also halts immediately
    search_step_row = SimpleNamespace(
        id=20,
        key="ztf_search",
        state="queued",
        message=None,
        request=SimpleNamespace(id=301, status=campaign_utils.DRY_RUN_SUBMITTED),
        followup_request=None,
        followup_request_id=None,
        followups=[],
        quality_state=None,
        context=None,
        approved_at=None,
        approval_requested_at=None,
        modified=t0_plus_2h,
    )
    search_campaign = SimpleNamespace(
        id=51,
        group_id=5,
        mode="rehearsal",
        state="active",
        stopped_at=None,
        stop_reason=None,
        localization_id=9,
        event=SimpleNamespace(dateobs=event_time, retracted=False),
        plan=SimpleNamespace(definition=search_plan.model_dump(mode="json")),
        steps=[search_step_row],
    )
    campaign_utils.advance_campaign(
        sess, search_campaign, t0_plus_2h + timedelta(minutes=10)
    )
    assert search_step_row.state == "canceled"
    assert search_step_row.request.status == campaign_utils.DRY_RUN_REMOVED


def test_saved_counterpart_tier_credible_level_ranking_and_mcp_tools():
    from skyportal.utils.campaign_counterpart import (
        _annotation_credible_level,
        _rank_by_credible_level,
    )
    from skyportal.utils.campaign_rules import CampaignPlanInput

    # 1. Saved-source triage plan needs NO broker_filter_ids and supports max_candidates > 1
    saved_plan = CampaignPlanInput.model_validate(
        {
            "group_id": 5,
            "plan_key": "soar-vetted-triage",
            "criteria": {"max_area_deg2": 2000, "min_has_ns": 0.01},
            "steps": [
                {
                    "key": "soar_saved",
                    "phase": "search",
                    "request_kind": "followup",
                    "allocation_id": 3,
                    "start_minute": 60,
                    "end_minute": 1440,
                    "payload": {"exposure_time": 600},
                    "counterpart": "saved",
                    "max_candidates": 5,
                    "candidate_ranking": "skymap_probability",
                    "cancel_on_confirmed_counterpart": True,
                }
            ],
        }
    )
    assert saved_plan.broker_filter_ids == []
    assert saved_plan.steps[0].counterpart == "saved"

    # 2. GCN-crossmatch credible_level annotation ranking picks tightest contour first
    dateobs = datetime(2027, 1, 15, 4, 12, 0)
    assert (
        _annotation_credible_level(
            {"S270115a": {"dateobs": "2027-01-15T04:12:00", "credible_level": 12.5}},
            dateobs,
        )
        == 12.5
    )

    class FakeAnnotSession:
        def execute(self, stmt):
            class _Res:
                def all(self):
                    return [
                        (
                            "ZTF27outer",
                            {
                                "S270115a": {
                                    "dateobs": "2027-01-15T04:12:00",
                                    "credible_level": 88.0,
                                }
                            },
                        ),
                        (
                            "ZTF27tight",
                            {
                                "S270115a": {
                                    "dateobs": "2027-01-15T04:12:00",
                                    "credible_level": 12.0,
                                }
                            },
                        ),
                        (
                            "ZTF27mid",
                            {
                                "S270115a": {
                                    "dateobs": "2027-01-15T04:12:00",
                                    "credible_level": 45.0,
                                }
                            },
                        ),
                    ]

            return _Res()

    matches = [
        {"obj_id": "ZTF27outer", "status": "pending"},
        {"obj_id": "ZTF27mid", "status": "pending"},
        {"obj_id": "ZTF27tight", "status": "pending"},
        {"obj_id": "ZTF27none", "status": "pending"},
    ]
    ranked = _rank_by_credible_level(FakeAnnotSession(), matches, dateobs, limit=3)
    assert [m["obj_id"] for m in ranked] == ["ZTF27tight", "ZTF27mid", "ZTF27outer"]
    assert ranked[0]["credible_level"] == 12.0

    # 3. MCP counterpart confirmation tools are registered
    from skyportal.handlers.mcp import TOOLS

    assert "get_gcn_counterparts" in TOOLS
    assert "set_gcn_counterpart_status" in TOOLS


def test_adaptive_skymap_retiling_and_rubin_gw_grb_snews_criteria(monkeypatch):
    from types import SimpleNamespace

    from skyportal.utils import campaign as campaign_utils
    from skyportal.utils.campaign_rules import (
        CampaignPlanInput,
        GalacticSnTriggerCriteria,
        GrbTriggerCriteria,
        GwTriggerCriteria,
        evaluate_galactic_sn_trigger,
        evaluate_grb_trigger,
        evaluate_gw_trigger,
    )

    # 1. ZTF adaptive skymap re-tiling: does not re-submit on same localization,
    # cancels and re-plans when a newer localization arrives (skipping observed fields)
    event_time = datetime(2027, 2, 1, 2, 0, 0)
    plan_def = CampaignPlanInput.model_validate(
        {
            "group_id": 1,
            "plan_key": "ztf-ir1-search",
            "mode": "rehearsal",
            "dry_run": True,
            "criteria": {
                "max_area_deg2": 2000,
                "max_distance_mpc": None,
                "max_far_hz": 3.858e-7,
                "min_has_ns": 0.01,
            },
            "steps": [
                {
                    "key": "ztf_search",
                    "phase": "search",
                    "request_kind": "observation_plan",
                    "allocation_id": 1,
                    "start_minute": 60,
                    "end_minute": 1440,
                    "payload": {
                        "program_id": "Partnership",
                        "subprogram_name": "GW",
                        "filters": "ztfg,ztfr",
                        "exposure_time": 300,
                    },
                    "auto_send": True,
                    "adapt_on_skymap_update": True,
                }
            ],
        }
    )
    old_req = SimpleNamespace(
        id=101,
        localization_id=10,
        status=campaign_utils.DRY_RUN_SUBMITTED,
        payload={},
        observation_plans=[],
    )
    step_row = SimpleNamespace(
        id=1,
        key="ztf_search",
        state="queued",
        request=old_req,
        request_id=101,
        followup_request=None,
        followup_request_id=None,
        followups=[],
        context={},
        message=None,
        evidence=None,
        quality_state=None,
        approval_requested_at=None,
        approved_at=None,
        approved_by_id=None,
        modified=event_time + timedelta(minutes=70),
    )
    campaign = SimpleNamespace(
        id=99,
        group_id=1,
        event_id=50,
        state="active",
        mode="rehearsal",
        localization_id=10,
        stopped_at=None,
        stop_reason=None,
        approved_by_id=1,
        event=SimpleNamespace(dateobs=event_time, retracted=False),
        plan=SimpleNamespace(definition=plan_def.model_dump(mode="json")),
        steps=[step_row],
    )
    monkeypatch.setattr(
        campaign_utils, "approved_operator", lambda s, c: SimpleNamespace(id=1)
    )
    monkeypatch.setattr(campaign_utils, "_sync_step_execution", lambda s, sd, r: None)

    # Same localization -> stays queued, never double-submits
    campaign_utils.advance_campaign(None, campaign, event_time + timedelta(minutes=80))
    assert step_row.state == "queued"
    assert step_row.request is old_req

    # Updated localization -> dry-run cancels old request and marks exclude_observed_since_t0
    campaign.localization_id = 11
    campaign_utils.advance_campaign(None, campaign, event_time + timedelta(minutes=90))
    assert old_req.status == campaign_utils.DRY_RUN_REMOVED
    assert step_row.state == "waiting"
    assert step_row.request is None
    assert step_row.context["exclude_observed_since_t0"] is True
    assert step_row.context["adapted_localization_id"] == 11
    assert step_row.context["previous_request_ids"] == [101]

    # unobserved_field_ids_for_step subtracts ExecutedObservation fields
    class FakeObsSession:
        def __init__(self):
            self.calls = 0

        def scalars(self, stmt):
            self.calls += 1
            vals = [699, 700] if self.calls == 1 else [699, 700, 701, 702]
            return SimpleNamespace(all=lambda: vals)

    rem, n_obs = campaign_utils.unobserved_field_ids_for_step(
        FakeObsSession(),
        campaign,
        SimpleNamespace(instrument_id=5),
        plan_def.steps[0],
    )
    assert n_obs == 2
    assert rem == [701, 702]

    # 2. Rubin GW criteria: SSM, Lensed BNS, Initial-only stage, BBH monitoring phase
    ssm_crit = GwTriggerCriteria(
        max_area_deg2=500,
        max_distance_mpc=None,
        min_has_ns=None,
        max_far_hz=1.1e-8,
        min_has_ssm=0.5,
        notice_stage=["initial"],
    )
    ok_prelim, reasons_prelim = evaluate_gw_trigger(
        ssm_crit,
        200,
        None,
        0.0,
        False,
        far_hz=5e-9,
        has_ssm=0.8,
        notice_stage="preliminary",
    )
    assert not ok_prelim and any("notice_stage" in r for r in reasons_prelim)
    ok_init, reasons_init = evaluate_gw_trigger(
        ssm_crit,
        200,
        None,
        0.0,
        False,
        far_hz=5e-9,
        has_ssm=0.8,
        notice_stage="initial",
    )
    assert ok_init and not reasons_init

    lensed_crit = GwTriggerCriteria(
        max_area_deg2=1800,
        max_distance_mpc=None,
        min_has_ns=None,
        min_has_mass_gap=0.9,
        max_nsbh_prob=0.1,
    )
    assert evaluate_gw_trigger(
        lensed_crit, 150, None, 0.0, False, has_mass_gap=0.95, nsbh_prob=0.02
    )[0]
    assert not evaluate_gw_trigger(
        lensed_crit, 150, None, 0.0, False, has_mass_gap=0.95, nsbh_prob=0.4
    )[0]

    # 3. Rubin GRB & Galactic SN criteria
    sgrb_crit = GrbTriggerCriteria(
        min_area_deg2=1.0,
        max_area_deg2=360.0,
        min_observable_probability=0.5,
        min_galactic_latitude_deg=10.0,
        max_airmass=2.0,
        duration_t90_sec={"max": 2.0},
    )
    assert evaluate_grb_trigger(
        sgrb_crit,
        {
            "area_deg2": 45.0,
            "observable_probability": 0.9,
            "galactic_latitude_deg": -35.0,
            "min_airmass": 1.3,
            "duration_t90_sec": 0.8,
        },
    )[0]
    assert not evaluate_grb_trigger(
        sgrb_crit,
        {
            "area_deg2": 45.0,
            "observable_probability": 0.9,
            "galactic_latitude_deg": -35.0,
            "min_airmass": 1.3,
            "duration_t90_sec": 12.0,
        },
    )[0]

    snews_crit = GalacticSnTriggerCriteria(
        max_galactic_latitude_deg=20.0, max_airmass=2.5
    )
    assert evaluate_galactic_sn_trigger(
        snews_crit, {"galactic_latitude_deg": 4.0, "min_airmass": 1.4}
    )[0]
    assert not evaluate_galactic_sn_trigger(
        snews_crit, {"galactic_latitude_deg": 65.0, "min_airmass": 1.4}
    )[0]


def test_advisory_and_notify_only_campaign_decision_modes():
    from types import SimpleNamespace

    from skyportal.utils.campaign_rules import (
        CampaignPlanInput,
        CampaignPlanSubscriptionInput,
    )
    from skyportal.utils.campaign_trigger import (
        _passed_outcome_for_definition,
        _plan_max_minutes,
    )
    from skyportal.utils.notifications import (
        campaign_evaluation_notification_content,
        campaign_evaluation_notification_text,
    )

    # notify_only plans may omit steps and still validate
    notify_plan = CampaignPlanInput(
        group_id=1,
        plan_key="rubin-advisory-notify",
        enabled=True,
        trigger_type="gw",
        mode="production",
        decision_mode="notify_only",
        steps=[],
    )
    assert _plan_max_minutes(notify_plan) == 1440
    assert _passed_outcome_for_definition(notify_plan) == "notify"

    # Non-notify_only enabled plans still require at least one step
    with pytest.raises(ValidationError, match="requires at least one step"):
        CampaignPlanInput(
            group_id=1,
            plan_key="rubin-advisory-empty",
            enabled=True,
            trigger_type="gw",
            mode="production",
            decision_mode="advisory",
            steps=[],
        )

    # Advisory plan with steps also emits outcome='notify'
    advisory_plan = CampaignPlanInput(
        group_id=1,
        plan_key="rubin-burst-advisory",
        enabled=True,
        trigger_type="gw",
        mode="production",
        decision_mode="advisory",
        steps=[
            {
                "key": "rubin_n0",
                "phase": "search",
                "allocation_id": 1,
                "start_minute": 60,
                "end_minute": 720,
                "payload": {},
            }
        ],
    )
    assert _plan_max_minutes(advisory_plan) == 720
    assert _passed_outcome_for_definition(advisory_plan) == "notify"

    # Subscription input accepts notify_on='notify'
    sub_in = CampaignPlanSubscriptionInput(notify_on="notify")
    assert sub_in.notify_on == "notify"

    # Notification text clearly distinguishes NOTIFY (decision requested) from PASSED/FAILED
    fake_eval = SimpleNamespace(
        outcome="notify",
        failed_gates=[],
        plan=SimpleNamespace(
            group_id=1,
            group=SimpleNamespace(name="Rubin ToO Board"),
            plan_key="rubin-advisory-notify",
            trigger_type="gw",
            mode="production",
            version=1,
            definition={"decision_mode": "notify_only"},
        ),
        event=SimpleNamespace(aliases=["S260701burst"], dateobs=datetime(2026, 7, 1)),
    )
    content = campaign_evaluation_notification_content(fake_eval)
    assert content["outcome"] == "notify"
    assert content["decision_mode"] == "notify_only"
    text = campaign_evaluation_notification_text(content, str, bold="")
    assert "NOTIFY (decision requested)" in text
    assert "S260701burst" in text


def test_gw_burst_alert_group_search_and_min_instruments():
    import json

    from skyportal.utils.campaign_rules import GwTriggerCriteria, evaluate_gw_trigger
    from skyportal.utils.campaign_trigger import gw_notice_properties

    # Burst-only plans auto-default min_has_ns and max_distance_mpc to None
    # because LVK Burst notices are 2D-only and omit CBC properties.
    burst_crit = GwTriggerCriteria(
        max_area_deg2=100,
        max_far_hz=3.2e-9,
        alert_group=["Burst"],
        alert_search=["AllSky"],
        min_instruments=2,
    )
    assert burst_crit.min_has_ns is None
    assert burst_crit.max_distance_mpc is None

    # Multi-detector AllSky Burst alert (no HasNS, no distance) passes
    burst_json = json.dumps(
        {
            "superevent_id": "S260901a",
            "alert_type": "INITIAL",
            "event": {
                "significant": True,
                "far": 1.0e-9,
                "group": "Burst",
                "search": "AllSky",
                "instruments": ["H1", "L1"],
            },
        }
    )
    props = gw_notice_properties("LVC_INITIAL", "json", burst_json)
    assert props["Group"] == "Burst"
    assert props["Search"] == "AllSky"
    assert props["Instruments"] == ["H1", "L1"]

    ok, reasons = evaluate_gw_trigger(
        burst_crit,
        45.0,
        None,
        None,
        False,
        far_hz=props["FAR"],
        alert_group=props["Group"],
        alert_search=props["Search"],
        n_instruments=len(props["Instruments"]),
    )
    assert ok and reasons == []

    # High-significance CBC alert must NOT trigger a Burst-only plan
    cbc_json = json.dumps(
        {
            "superevent_id": "S260901b",
            "alert_type": "INITIAL",
            "event": {
                "significant": True,
                "far": 1.0e-12,
                "group": "CBC",
                "search": "AllSky",
                "instruments": ["H1", "L1", "V1"],
                "properties": {"HasNS": 0.99},
            },
        }
    )
    cbc_props = gw_notice_properties("LVC_INITIAL", "json", cbc_json)
    ok_cbc, reasons_cbc = evaluate_gw_trigger(
        burst_crit,
        20.0,
        120.0,
        cbc_props["HasNS"],
        False,
        far_hz=cbc_props["FAR"],
        alert_group=cbc_props["Group"],
        alert_search=cbc_props["Search"],
        n_instruments=len(cbc_props["Instruments"]),
    )
    assert not ok_cbc
    assert any("alert_group" in r for r in reasons_cbc)

    # Burst cWB-BBH search and single-detector Burst alerts both fail
    ok_bbh_search, reasons_bbh_search = evaluate_gw_trigger(
        burst_crit,
        30.0,
        None,
        None,
        False,
        far_hz=1.0e-9,
        alert_group="Burst",
        alert_search="BBH",
        n_instruments=1,
    )
    assert not ok_bbh_search
    assert any("alert_search" in r for r in reasons_bbh_search)
    assert any("min_instruments" in r for r in reasons_bbh_search)

    # VOEvent XML extraction of Group, Search, Instruments
    burst_xml = b"""
    <voe:VOEvent xmlns:voe="http://www.ivoa.net/xml/VOEvent/v2.0" role="observation">
      <What>
        <Param name="GraceID" value="S260901c"/>
        <Param name="Significant" value="1"/>
        <Param name="Group" value="Burst"/>
        <Param name="Search" value="AllSky"/>
        <Param name="Instruments" value="H1,L1,V1"/>
        <Param name="FAR" value="1e-10"/>
      </What>
    </voe:VOEvent>
    """
    xml_props = gw_notice_properties("LVC_INITIAL", "voevent", burst_xml)
    assert xml_props["Group"] == "Burst"
    assert xml_props["Search"] == "AllSky"
    assert xml_props["Instruments"] == ["H1", "L1", "V1"]
