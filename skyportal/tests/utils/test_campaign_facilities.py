"""Tests for campaign integration with existing SkyPortal facility APIs."""

from datetime import datetime, timedelta
from types import SimpleNamespace

import jsonschema
import pytest
from astropy.time import Time

from skyportal.facility_apis import (
    SEDMAPI,
    SINISTROAPI,
    SPHEREXAPI,
    WINTERAPI,
)
from skyportal.utils import campaign as campaign_workflow
from skyportal.utils.campaign_rules import CampaignStepInput


def _step(key, **kwargs):
    return CampaignStepInput.model_validate(
        {
            "key": key,
            "phase": "search",
            "request_kind": "followup",
            "allocation_id": 1,
            "counterpart": "confirmed",
            "start_minute": 60,
            "end_minute": 240,
            "payload": {},
            **kwargs,
        }
    )


@pytest.mark.parametrize(
    "status,expected",
    [
        ("pending", "pending"),
        ("pending: waiting for schedule", "queued"),
        ("submitted", "queued"),
        ("submitted: not all templates were submitted successfully", "queued"),
        ("approved", "queued"),
        ("Number of observations: 2", "queued"),
        (campaign_workflow.DRY_RUN_SUBMITTED, "queued"),
        ("complete", "observed"),
        ("completed", "observed"),
        ("complete: 2 spectra saved", "observed"),
        ("Result posted as comment", "observed"),
        ("Photometry committed to database", "observed"),
        ("deleted", "canceled"),
        ("canceled", "canceled"),
        ("cancelled", "canceled"),
        (campaign_workflow.DRY_RUN_REMOVED, "canceled"),
        ("rejected: invalid credentials", "failed"),
        ("failed to submit", "failed"),
        ("not observed", "failed"),
        ("expired", "failed"),
        ("window_expired", "failed"),
        ("unschedulable", "failed"),
        ("failure_limit_reached", "failed"),
        ("No photometry to commit to database", "failed"),
        ("", "unknown"),
        (None, "unknown"),
    ],
)
def test_classify_followup_status_covers_existing_skyportal_apis(status, expected):
    assert campaign_workflow.classify_followup_status(status) == expected


def test_followup_payload_formats_and_prepares_for_real_facility_schemas():
    start = datetime(2027, 1, 20, 12, 0, 0)
    end = datetime(2027, 1, 20, 16, 0, 0)

    # WINTER requires astropy iso (space separator) and prepare_payload defaults.
    winter_step = _step("winter", payload={"filter": "J"})
    winter_prepared = campaign_workflow.followup_payload(
        winter_step, start, end, WINTERAPI, WINTERAPI.form_json_schema
    )
    jsonschema.validate(winter_prepared, WINTERAPI.form_json_schema)
    assert winter_prepared["camera"] == "winter"
    assert winter_prepared["n_dither"] == 8
    assert (
        Time(winter_prepared["start_date"], format="iso").mjd
        < Time(winter_prepared["end_date"], format="iso").mjd
    )

    # SEDM uses JSON Schema format="date" (YYYY-MM-DD) and prepare_payload.
    sedm_step = _step(
        "sedm",
        payload={"observation_type": "IFU", "priority": 2.0},
    )
    sedm_prepared = campaign_workflow.followup_payload(
        sedm_step, start, end, SEDMAPI, SEDMAPI.form_json_schema
    )
    jsonschema.validate(sedm_prepared, SEDMAPI.form_json_schema)
    assert sedm_prepared["start_date"] == "2027-01-20"
    assert sedm_prepared["end_date"] == "2027-01-21"
    assert sedm_prepared["exposure_time"] == -1
    assert sedm_prepared["maximum_airmass"] == 2.8

    # SPHEREx uses format="date" on its forced photometry schema.
    spherex_step = _step("spherex", payload={})
    spherex_raw = campaign_workflow.followup_payload(
        spherex_step,
        start,
        end,
        SPHEREXAPI,
        SPHEREXAPI.form_json_schema_forced_photometry,
    )
    assert spherex_raw["start_date"] == "2027-01-20"
    assert spherex_raw["end_date"] == "2027-01-21"

    # LCO SINISTRO uses format="date" in its form schema (parsed by arrow.get()).
    lco_step = _step(
        "lco",
        payload={
            "observation_choices": ["gp"],
            "exposure_time": 120,
            "exposure_counts": 1,
            "maximum_airmass": 2.0,
            "minimum_lunar_distance": 30.0,
            "priority": 1.0,
            "observation_mode": "NORMAL",
        },
    )
    lco_raw = campaign_workflow.followup_payload(
        lco_step, start, end, SINISTROAPI, SINISTROAPI.form_json_schema
    )
    jsonschema.validate(lco_raw, SINISTROAPI.form_json_schema)
    assert lco_raw["start_date"] == "2027-01-20"
    assert lco_raw["end_date"] == "2027-01-21"


def test_advance_campaign_polls_queued_followup_and_releases_fallback_on_window_expired(
    monkeypatch,
):
    t0 = datetime(2027, 1, 20, 12, 0, 0)
    api = SimpleNamespace(
        implements=lambda: {"submit": True, "delete": True, "get": True}
    )
    inst = SimpleNamespace(api_class=api, api_classname="SINISTROAPI")
    freq = SimpleNamespace(
        id=77,
        status="submitted",
        allocation=SimpleNamespace(instrument=inst),
    )
    primary = SimpleNamespace(
        id=1,
        key="lco-primary",
        state="queued",
        request=None,
        followup_request=freq,
        quality_state=None,
        quality_report=None,
        approved_at=t0,
        approval_requested_at=None,
        evidence=None,
        context={},
        message=None,
        modified=t0 + timedelta(minutes=65),
    )
    backup = SimpleNamespace(
        id=2,
        key="sedm-backup",
        state="waiting",
        request=None,
        followup_request=None,
        quality_state=None,
        quality_report=None,
        approved_at=None,
        approval_requested_at=None,
        evidence=None,
        context={},
        message=None,
        modified=t0 + timedelta(minutes=65),
    )
    run = SimpleNamespace(
        id=10,
        group_id=1,
        event_id=1,
        localization_id=1,
        mode="production",
        state="active",
        stopped_at=None,
        stop_reason=None,
        event=SimpleNamespace(dateobs=t0, retracted=False),
        plan=SimpleNamespace(
            definition={
                "group_id": 1,
                "broker_filter_ids": [7],
                "steps": [
                    {
                        "key": "lco-primary",
                        "phase": "search",
                        "request_kind": "followup",
                        "allocation_id": 1,
                        "counterpart": "confirmed",
                        "start_minute": 60,
                        "end_minute": 240,
                        "payload": {},
                    },
                    {
                        "key": "sedm-backup",
                        "phase": "search",
                        "request_kind": "followup",
                        "allocation_id": 2,
                        "counterpart": "confirmed",
                        "fallback_for": "lco-primary",
                        "start_minute": 60,
                        "end_minute": 240,
                        "payload": {},
                    },
                ],
            }
        ),
        steps=[primary, backup],
    )
    monkeypatch.setattr(campaign_workflow, "approved_operator", lambda *_: object())

    # 1. First pass schedules a follow-up status poll.
    now = t0 + timedelta(minutes=70)
    assert campaign_workflow.advance_campaign(None, run, now) == (
        "poll_followup",
        1,
        77,
    )

    # 2. Within poll interval, no duplicate poll is emitted.
    primary.context["last_polled_at"] = now.isoformat()
    assert (
        campaign_workflow.advance_campaign(None, run, now + timedelta(minutes=2))
        is None
    )

    # 3. After poll interval elapses, another poll is scheduled.
    assert campaign_workflow.advance_campaign(
        None, run, now + timedelta(minutes=6)
    ) == ("poll_followup", 1, 77)

    # 4. When LCO reports window_expired, primary fails and backup is released.
    freq.status = "window_expired"
    monkeypatch.setattr(
        campaign_workflow,
        "prepare_counterpart",
        lambda *a, **kw: (False, None),
    )
    campaign_workflow.advance_campaign(None, run, now + timedelta(minutes=7))
    assert primary.state == "failed"
    assert primary.message == "window_expired"
    assert backup.state == "waiting"  # ready -> prepare_counterpart checked
