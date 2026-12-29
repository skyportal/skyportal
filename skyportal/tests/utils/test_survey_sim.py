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
    dispatch_survey_sim_analysis,
    extract_survey_sim_summary,
    map_model_to_survey_sim,
    normalize_inline_observations,
    serialize_inline_skymap,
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


def test_normalize_inline_observations_and_skymap():
    import numpy as np
    from astropy.table import Table

    inst = SimpleNamespace(
        sensitivity_data={
            "ztfg": {
                "exposure_time": 30.0,
                "limiting_magnitude": 20.8,
                "zeropoint": 26.0,
            }
        }
    )
    obs_obj = SimpleNamespace(
        field=SimpleNamespace(ra=120.5, dec=-25.25),
        obstime=datetime(2027, 1, 15, 4, 12, 0),
        filt="ztfg",
        limmag=None,
        exposure_time=300.0,
        seeing=1.3,
        airmass=1.15,
        sky_brightness=20.9,
    )
    obs_dict = {
        "ra": 121.0,
        "dec": -24.0,
        "obstime": "2027-01-15T05:00:00",
        "filt": "lsstr",
        "limmag": 24.4,
        "exposure_time": 30.0,
    }
    rows = normalize_inline_observations([obs_obj, obs_dict], instrument=inst)
    assert len(rows) == 2
    assert rows[0]["band"] == "g"
    assert rows[0]["ra"] == 120.5
    # 300s vs 30s -> +1.25 mag deeper than 20.8 = 22.05
    assert rows[0]["five_sigma_depth"] == pytest.approx(22.05, abs=0.01)
    assert rows[1]["band"] == "r"
    assert rows[1]["five_sigma_depth"] == pytest.approx(24.4)

    # Synthetic 3D UNIQ skymap with an inf/nan distance entry -> strict JSON safe.
    nside = 4
    npix = 12 * nside * nside
    base = 4 * nside * nside
    uniq = np.arange(base, base + npix, dtype=np.int64)
    prob_density = np.full(npix, 1.0 / (4.0 * np.pi), dtype=np.float64)
    distmu = np.full(npix, 120.0, dtype=np.float64)
    distmu[0] = np.inf
    distsigma = np.full(npix, 25.0, dtype=np.float64)
    distsigma[1] = np.nan
    distnorm = np.full(npix, 1e-4, dtype=np.float64)
    loc = SimpleNamespace(
        table=Table(
            [uniq, prob_density, distmu, distsigma, distnorm],
            names=["UNIQ", "PROBDENSITY", "DISTMU", "DISTSIGMA", "DISTNORM"],
        )
    )
    skymap = serialize_inline_skymap(loc, nside=4)
    assert skymap is not None
    assert skymap["nside"] == 4
    assert len(skymap["prob"]) == npix
    assert skymap["distmu"][0] == 0.0
    assert skymap["distsigma"][1] == 0.0
    # Must serialize as strict RFC 8259 JSON (no NaN/Infinity tokens).
    encoded = json.dumps(skymap, allow_nan=False)
    assert "Infinity" not in encoded and "NaN" not in encoded


def test_dispatch_survey_sim_inlines_without_persisting_arrays(monkeypatch):
    from skyportal.handlers.api import analysis as analysis_mod

    captured = {}

    def fake_call_external(
        url, callback_url, *, inputs, authentication_type, authinfo, **kwargs
    ):
        captured["url"] = url
        captured["inputs"] = inputs
        return SimpleNamespace(status_code=200, text="ok")

    monkeypatch.setattr(
        analysis_mod, "call_external_analysis_service", fake_call_external
    )

    added = []

    class FakeAsyncSession:
        def add(self, obj):
            obj.id = 777
            obj.token = "tok-777"
            added.append(obj)

        async def commit(self):
            return None

        async def get(self, model_cls, obj_id):
            return added[0] if added else None

    from skyportal.models import AnalysisService, User

    service = AnalysisService(
        id=9,
        name="SURVEY_SIM_OSG",
        url="http://localhost:7100/analysis/survey_sim_osg",
        timeout=3600,
        authentication_type="header_token",
    )
    service._authinfo = json.dumps({"header_token": {"Authorization": "Bearer secret"}})
    author = User(id=1, username="tester")
    event = SimpleNamespace(dateobs=datetime(2027, 1, 15, 4, 12, 0))
    loc = SimpleNamespace(
        dateobs=event.dateobs,
        localization_name="bayestar.multiorder.fits",
        center={"ra": 120.0, "dec": -25.0},
    )
    skymap = {"nside": 4, "prob": [0.1, 0.9]}
    obs = [
        {
            "ra": 120.0,
            "dec": -25.0,
            "mjd": 61420.2,
            "band": "r",
            "five_sigma_depth": 21.0,
        }
    ]

    aid = asyncio.run(
        dispatch_survey_sim_analysis(
            FakeAsyncSession(),
            analysis_service=service,
            event=event,
            localization=loc,
            author=author,
            groups=[],
            analysis_parameters={"mode": "gcn_efficiency", "instrument_name": "ZTF"},
            inline_skymap=skymap,
            inline_observations=obs,
            background=False,
        )
    )
    assert aid == 777
    # Persisted DB row stays lean (no huge skymap or observation arrays).
    assert "skymap" not in added[0].analysis_parameters
    assert "observations" not in added[0].analysis_parameters
    # Outbound HTTP payload carries both inline and disables SkyPortal callback staging.
    out_params = captured["inputs"]["analysis_parameters"]
    assert out_params["skymap"] == skymap
    assert out_params["observations"] == obs
    assert out_params["stage_from_skyportal"] is False
    assert "skymap_url" not in captured["inputs"]["gcn_event"]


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
