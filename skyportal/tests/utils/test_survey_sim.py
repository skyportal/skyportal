import asyncio
import json
from datetime import datetime
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from skyportal.handlers.api.observation_plan import observation_simsurvey_plot
from skyportal.models.survey_efficiency import SurveyEfficiencyForObservationPlan
from skyportal.utils.campaign import advance_campaign, next_campaign_survey_sim_action
from skyportal.utils.campaign_rules import (
    CampaignPlanInput,
    CampaignStepInput,
    SurveySimCheckInput,
    effective_survey_sim_config,
)
from skyportal.utils.survey_sim import (
    _KEY_EFF_ID,
    _KEY_EFF_TYPE,
    _KEY_STEP_ID,
    _KEY_STEP_REQUEST_ID,
    _KEY_STEP_STAGE,
    build_survey_sim_parameters,
    extract_survey_sim_summary,
    map_model_to_survey_sim,
    sync_survey_sim_webhook_results,
)


def test_map_model_to_survey_sim():
    kn = map_model_to_survey_sim("kilonova")
    assert kn == {"population": "kilonova", "model": "metzger_kn"}

    ag = map_model_to_survey_sim("afterglow")
    assert ag == {"population": "kilonova", "model": "blastwave"}

    lin = map_model_to_survey_sim("linear", {"mag": -16.5, "dmag": 0.7})
    assert lin["population"] == "kilonova"
    assert lin["model"] == "parametric"
    assert lin["peak_abs_mag"] == -16.5
    assert lin["fade_rate_mag_per_day"] == 0.7

    fixed = map_model_to_survey_sim(
        "fixed_metzger_kn", {"mej": 0.05, "vej": 0.2, "kappa": 1.0}
    )
    assert fixed == {
        "population": "fixed_metzger_kn",
        "model": "auto",
        "mej": 0.05,
        "vej": 0.2,
        "kappa": 1.0,
    }

    with pytest.raises(ValueError):
        map_model_to_survey_sim("not_a_real_model")


def test_build_survey_sim_parameters_plan_and_campaign():
    params = build_survey_sim_parameters(
        model_name="kilonova",
        number_of_injections=25000,
        number_of_detections=2,
        detection_threshold=5.0,
        maximum_phase=3.0,
        observation_plan_request_id=42,
        instrument_name="ZTF",
        skymap_url="/api/localization/2027-01-01T00:00:00/name/bayestar.fits.gz/download",
        survey_efficiency_id=7,
        survey_efficiency_type="SurveyEfficiencyForObservationPlan",
        campaign_step_id=99,
        campaign_stage="planned",
        campaign_request_id=42,
    )
    assert params["mode"] == "gcn_efficiency"
    assert params["population"] == "kilonova"
    assert params["model"] == "metzger_kn"
    assert params["n_transients"] == 25000
    assert params["min_detections"] == 2
    assert params["snr_threshold"] == 5.0
    assert params["max_timespan_days"] == 3.0
    assert params["observation_plan_id"] == 42
    assert params["instrument_name"] == "ZTF"
    assert params[_KEY_EFF_ID] == 7
    assert params[_KEY_EFF_TYPE] == "SurveyEfficiencyForObservationPlan"
    assert params[_KEY_STEP_ID] == 99
    assert params[_KEY_STEP_STAGE] == "planned"
    assert params[_KEY_STEP_REQUEST_ID] == 42


def test_extract_survey_sim_summary_wrapped_and_model_properties():
    webhook_analysis = {
        "results": {
            "format": "json",
            "data": {
                "mode": "gcn_efficiency",
                "n_observations": 38,
                "coverage": {
                    "prob_2d": 0.612,
                    "prob_3d": 0.485,
                    "area_deg2": 210.4,
                    "skymap_area_90_deg2": 180.0,
                },
                "simulation": {
                    "populations": ["kilonova"],
                    "n_simulated": 10000,
                    "n_detected": 2430,
                    "efficiency": 0.243,
                },
            },
        },
        "annotations": [
            {
                "origin": "survey_sim",
                "data": {"survey_sim_efficiency": 0.243},
            }
        ],
    }

    summary = extract_survey_sim_summary(
        webhook_analysis,
        analysis_id=55,
        status="completed",
        message="survey-sim gcn_efficiency (38 obs), prob_2d=0.612, prob_3d=0.485, eff=0.2430",
    )
    assert summary["backend"] == "survey-sim"
    assert summary["analysis_id"] == 55
    assert summary["n_simulated"] == 10000
    assert summary["n_in_covered"] == 6120
    assert summary["n_detected"] == 2430
    assert summary["efficiency"] == pytest.approx(0.243)
    assert summary["prob_2d"] == pytest.approx(0.612)
    assert summary["prob_3d"] == pytest.approx(0.485)
    assert summary["area_deg2"] == pytest.approx(210.4)
    assert summary["n_observations"] == 38

    row = SurveyEfficiencyForObservationPlan(
        payload={"backend": "survey-sim"},
        status="complete",
        lightcurves=json.dumps(summary),
    )
    assert row.number_of_transients == 10000
    assert row.number_in_covered == 6120
    assert row.number_detected == 2430
    assert row.efficiency == pytest.approx(0.243)

    # Zero detections should return 0 / 0.0 (not None) for survey-sim rows.
    zero_summary = {**summary, "n_detected": 0, "efficiency": 0.0}
    zero_row = SurveyEfficiencyForObservationPlan(
        payload={"backend": "survey-sim"},
        status="complete",
        lightcurves=json.dumps(zero_summary),
    )
    assert zero_row.number_detected == 0
    assert zero_row.efficiency == 0.0

    # Summary plot renders cleanly for survey-sim rows (no KeyError on simsurvey keys).
    plot_res = observation_simsurvey_plot(summary, output_format="png")
    assert plot_res["success"] is True
    assert plot_res["name"] == "survey_sim.png"
    assert plot_res["data"].startswith(b"\x89PNG")


def test_sync_survey_sim_webhook_results_updates_eff_and_step():
    eff_row = SimpleNamespace(id=7, lightcurves=None, status="running")
    step_row = SimpleNamespace(
        id=99,
        context={"survey_sim": {"planned": {"status": "pending", "request_id": 42}}},
        campaign=SimpleNamespace(id=3),
    )

    class FakeAsyncSession:
        async def get(self, model_cls, obj_id):
            if (
                model_cls.__name__ == "SurveyEfficiencyForObservationPlan"
                and obj_id == 7
            ):
                return eff_row
            return None

        async def scalar(self, stmt):
            return step_row

    analysis = SimpleNamespace(
        id=55,
        dateobs=datetime(2027, 1, 15, 4, 12, 0),
        status_message="survey-sim gcn_efficiency (38 obs), prob_2d=0.500, eff=0.2000",
        analysis_parameters={
            _KEY_EFF_ID: 7,
            _KEY_EFF_TYPE: "SurveyEfficiencyForObservationPlan",
            _KEY_STEP_ID: 99,
            _KEY_STEP_STAGE: "planned",
            _KEY_STEP_REQUEST_ID: 42,
        },
    )
    webhook_results = {
        "results": {
            "format": "json",
            "data": {
                "n_observations": 38,
                "coverage": {"prob_2d": 0.5, "prob_3d": 0.4, "area_deg2": 150.0},
                "simulation": {
                    "populations": ["kilonova"],
                    "n_simulated": 5000,
                    "n_detected": 1000,
                    "efficiency": 0.2,
                },
            },
        }
    }

    notifs = asyncio.run(
        sync_survey_sim_webhook_results(
            FakeAsyncSession(), analysis, webhook_results, succeeded=True
        )
    )
    assert eff_row.status == "complete"
    parsed = json.loads(eff_row.lightcurves)
    assert parsed["backend"] == "survey-sim"
    assert parsed["efficiency"] == pytest.approx(0.2)
    assert parsed["n_in_covered"] == 2500

    step_sim = step_row.context["survey_sim"]["planned"]
    assert step_sim["status"] == "completed"
    assert step_sim["analysis_id"] == 55
    assert step_sim["request_id"] == 42
    assert step_sim["efficiency"] == pytest.approx(0.2)
    assert step_sim["prob_3d"] == pytest.approx(0.4)
    assert any(
        action == "skyportal/REFRESH_GCNEVENT_SURVEY_EFFICIENCY" for action, _ in notifs
    )


def test_campaign_survey_sim_config_and_auto_actions():
    obs_step = CampaignStepInput(
        key="ztf-search",
        phase="search",
        allocation_id=1,
        request_kind="observation_plan",
        start_minute=60,
        end_minute=1440,
        payload={"filters": "ztfg,ztfr"},
    )
    # GW observation_plan steps default to automatic survey-sim when a service exists.
    gw_cfg = effective_survey_sim_config({"trigger_type": "gw"}, obs_step)
    assert gw_cfg is not None
    assert gw_cfg.on_planned is True
    assert gw_cfg.on_observed is True
    assert gw_cfg.population == "kilonova"

    # Can be explicitly disabled at plan or step level.
    assert (
        effective_survey_sim_config(
            {"trigger_type": "gw", "survey_sim": {"enabled": False}}, obs_step
        )
        is None
    )

    # Non-GW campaigns are opt-in.
    assert effective_survey_sim_config({"trigger_type": "neutrino"}, obs_step) is None
    nu_cfg = effective_survey_sim_config(
        {
            "trigger_type": "neutrino",
            "survey_sim": {"enabled": True, "population": "tde"},
        },
        obs_step,
    )
    assert nu_cfg is not None and nu_cfg.population == "tde"

    # survey_sim on a followup step is rejected by validation.
    with pytest.raises(ValidationError):
        CampaignStepInput(
            key="spec",
            phase="characterization",
            allocation_id=2,
            request_kind="followup",
            counterpart="confirmed",
            start_minute=1440,
            end_minute=2880,
            payload={},
            survey_sim=SurveySimCheckInput(),
        )

    # CampaignPlanInput accepts plan-level survey_sim config.
    plan = CampaignPlanInput.model_validate(
        {
            "group_id": 1,
            "trigger_type": "gw",
            "mode": "production",
            "survey_sim": {"n_transients": 5000, "population": "fixed_metzger_kn"},
            "steps": [obs_step.model_dump()],
        }
    )
    assert plan.survey_sim is not None
    assert plan.survey_sim.n_transients == 5000

    # Verify next_campaign_survey_sim_action triggers planned -> re-planned -> observed.
    fake_service = SimpleNamespace(
        id=88,
        name="SURVEY_SIM_OSG",
        url="http://localhost:7100/analysis/survey_sim_osg",
        enabled=True,
    )

    class ServiceSession:
        def __init__(self, services):
            self._services = services

        def scalars(self, stmt):
            services = self._services

            class _Res:
                def unique(self):
                    return self

                def all(self):
                    return list(services)

            return _Res()

    t0 = datetime(2027, 1, 15, 0, 0, 0)
    plan_req = SimpleNamespace(
        id=101,
        status="complete",
        observation_plans=[
            SimpleNamespace(planned_observations=[SimpleNamespace(id=1)])
        ],
    )
    step_row = SimpleNamespace(
        id=10,
        key="ztf-search",
        state="planned",
        request=plan_req,
        evidence=None,
        context=None,
    )
    campaign = SimpleNamespace(
        id=5,
        stopped_at=None,
        localization_id=77,
        plan=SimpleNamespace(definition=plan.model_dump(mode="json")),
    )

    # 1. No service configured -> no-op.
    assert (
        next_campaign_survey_sim_action(
            ServiceSession([]), campaign, [obs_step], {"ztf-search": step_row}, t0
        )
        is None
    )

    # 2. Service configured -> triggers planned run once for request 101.
    action = next_campaign_survey_sim_action(
        ServiceSession([fake_service]),
        campaign,
        [obs_step],
        {"ztf-search": step_row},
        t0,
    )
    assert action is not None
    assert action[0] == "survey_sim"
    assert action[1] == 10
    assert action[2]["stage"] == "planned"
    assert action[2]["request_id"] == 101
    assert action[2]["service_id"] == 88
    assert step_row.context["survey_sim"]["planned"]["status"] == "queued"

    # 3. Same tick / next tick for same request -> does not duplicate.
    assert (
        next_campaign_survey_sim_action(
            ServiceSession([fake_service]),
            campaign,
            [obs_step],
            {"ztf-search": step_row},
            t0,
        )
        is None
    )

    # 4. Adaptive skymap re-plan creates request 102 -> triggers new planned run.
    step_row.request = SimpleNamespace(
        id=102,
        status="complete",
        observation_plans=[
            SimpleNamespace(planned_observations=[SimpleNamespace(id=2)])
        ],
    )
    action2 = next_campaign_survey_sim_action(
        ServiceSession([fake_service]),
        campaign,
        [obs_step],
        {"ztf-search": step_row},
        t0,
    )
    assert action2 is not None and action2[2]["stage"] == "planned"
    assert action2[2]["request_id"] == 102

    # 5. Rehearsal simulated execution skips observed run.
    step_row.state = "observed"
    step_row.evidence = {"observations": [], "source": "rehearsal"}
    assert (
        next_campaign_survey_sim_action(
            ServiceSession([fake_service]),
            campaign,
            [obs_step],
            {"ztf-search": step_row},
            t0,
        )
        is None
    )

    # 6. Real facility execution triggers observed run once.
    step_row.evidence = {"observations": [{"observation_id": 1}], "source": "facility"}
    action3 = next_campaign_survey_sim_action(
        ServiceSession([fake_service]),
        campaign,
        [obs_step],
        {"ztf-search": step_row},
        t0,
    )
    assert action3 is not None and action3[2]["stage"] == "observed"
    assert (
        next_campaign_survey_sim_action(
            ServiceSession([fake_service]),
            campaign,
            [obs_step],
            {"ztf-search": step_row},
            t0,
        )
        is None
    )
