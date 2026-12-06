"""The default summary card of an analysis whose service sent none."""

from skyportal.utils.summary_card import (
    MAX_CARD_BYTES,
    MAX_CURVE_POINTS,
    analysis_summary_card,
    default_summary_card,
    served_card,
)


def blocks_by_type(card):
    return {b["type"]: b for b in card["blocks"]}


def test_card_sent_by_the_service_wins():
    sent = {"version": 1, "title": "Mine", "prediction": {"label": "Ia"}}
    data = {"summary_card": sent, "annotations": {"a": 1}}
    assert analysis_summary_card(data, "svc") is sent


def test_unusable_card_falls_back_to_the_default():
    big = {"type": "text", "text": "x" * MAX_CARD_BYTES}
    for sent in (
        {"title": "No version", "blocks": []},
        {"version": 1, "blocks": [{"type": "scores", "scores": {"Ia": 1}}]},
        {"version": 1, "title": "Empty", "blocks": []},
        {"version": 1, "blocks": [{"text": "no type"}]},
        {"version": 1, "blocks": "scores"},
        {"version": 1, "blocks": [{"type": "meter", "value": float("nan")}]},
        {"version": 1, "blocks": [big]},
    ):
        card = analysis_summary_card(
            {"summary_card": sent, "annotations": {"a": 1}}, "svc"
        )
        assert card["default"] is True


def test_nothing_to_show():
    assert default_summary_card(None, "svc") is None
    assert (
        default_summary_card({"results": {"format": "joblib", "data": "eF7"}}, "svc")
        is None
    )


def test_classification_and_annotations():
    data = {
        "classifications": [{"classification": "Ia", "probability": 0.8}],
        "annotations": [
            {"origin": "snid", "data": {"type": "Ia", "z": 0.031234, "ok": True}},
            {"data": {"nested": {"a": 1}, "nan": float("nan")}},
        ],
        "model_name": "templates-2.0",
        "n_detections": 12,
    }
    card = default_summary_card(data, "SNID")
    assert card["title"] == "SNID"
    assert card["default"] is True
    assert card["subtitle"] == "templates-2.0 · 12 detections"
    assert card["prediction"] == {
        "label": "Ia",
        "classification": "Ia",
        "probability": 0.8,
    }
    assert blocks_by_type(card)["table"]["rows"] == [
        ["type", "Ia"],
        ["z", "0.03123"],
        ["ok", "True"],
    ]
    flat = default_summary_card({"annotations": {"period": 0.5}}, "periodfind")
    assert blocks_by_type(flat)["table"]["rows"] == [["period", "0.5"]]
    assert "prediction" not in flat
    named = default_summary_card({"annotations": {"ngsf_classification": "Ibn"}}, "s")
    assert named["prediction"] == {"label": "Ibn"}


def test_table_leaves_out_what_the_card_shows():
    data = {
        "results": {
            "format": "json",
            "data": {"predicted": "SN-II", "probabilities": {"SN-II": 0.93, "II": 0.5}},
        },
        "annotations": {
            "oracle_p_SN-II": 0.9301,
            "oracle_p_II": 0.5,
            "oracle_class": "SN-II",
            "oracle_verdict": "insufficient_data",
            "oracle_n_det": 8,
            "chi2_II": 0.93,
        },
    }
    card = default_summary_card(data, "ORACLE (OSG)")
    assert blocks_by_type(card)["table"]["rows"] == [
        ["verdict", "insufficient_data"],
        ["n_det", "8"],
        ["chi2_II", "0.93"],
    ]
    named = default_summary_card(
        {"annotations": {"ngsf_classification": "Ibn", "ngsf_redshift": 0.01}}, "NGSF"
    )
    assert named["prediction"] == {"label": "Ibn"}
    assert blocks_by_type(named)["table"]["rows"] == [["redshift", "0.01"]]


def test_posterior_medians_and_intervals():
    samples = {"mej": [float(i) for i in range(101)], "label": ["a", "b"], "one": [1.0]}
    card = default_summary_card(
        {"posterior_samples": samples, "model_name": "Bu2026"}, "fiesta"
    )
    table = blocks_by_type(card)["table"]
    assert table["title"] == "Posterior Bu2026"
    assert table["rows"] == [["mej", "50", "16 to 84"]]


def test_model_light_curve_and_plots():
    data = {
        "model_lightcurve": {
            "ztfg": [[60000.0, 19.0, 19.2, 18.8], [60001.0, 19.5, 19.8, 19.2]],
            "ztfr": [[60000.0, 19.1], [60001.0, None]],
            "bad": "x",
        },
        "model_lightcurves": {"KN": {"ztfg": [[60000.0, 20.0, 19.5, 20.5]]}},
    }
    card = default_summary_card(data, "fit", num_plots=6)
    curves = blocks_by_type(card)["curves"]
    assert [s["name"] for s in curves["series"]] == ["ztfg", "ztfr", "KN ztfg"]
    g, r, _ = curves["series"]
    assert g["lower"] == [18.8, 19.2] and g["upper"] == [19.2, 19.8]
    assert r["x"] == [60000.0] and "lower" not in r
    assert curves["overlay"] == "photometry" and g["filter"] == "ztfg"
    assert [b["index"] for b in card["blocks"] if b["type"] == "plot"] == [0, 1, 2, 3]


def test_model_spectrum():
    data = {
        "model_spectrum": [[4000.0 + i, 1.0] for i in range(3000)] + [[None, 1.0]],
        "model_spectrum_source": {
            "index": 0,
            "observed_at": "2026-11-28 11:48:37",
            "instrument_name": "",
        },
    }
    curves = blocks_by_type(default_summary_card(data, "fit"))["curves"]
    assert curves["overlay"] == "spectrum"
    assert curves["spectrum"]["observed_at"] == "2026-11-28 11:48:37"
    assert len(curves["series"][0]["x"]) == 600


def test_class_probabilities_in_json_results():
    results = {
        "model": "v2",
        "predicted": "SN-II",
        "probabilities": {"SN-Ia": 0.3, "SN-II": 0.69, "AGN": 0.01, "bad": None},
        "n_detections": 3,
    }
    card = default_summary_card({"results": {"format": "json", "data": results}}, "clf")
    assert card["subtitle"] == "v2 · 3 detections"
    assert card["prediction"] == {"label": "SN-II", "probability": 0.69}
    tiles = blocks_by_type(card)["scores"]["scores"]
    assert tiles[0] == {"name": "SN-II", "score": 0.69}
    assert "bars" not in blocks_by_type(card)
    assert blocks_by_type(card)["table"]["title"] == "Results"

    many = {"probabilities": {f"c{i}": (i + 1) / 100 for i in range(10)}}
    card = default_summary_card({"results": {"format": "json", "data": many}}, "clf")
    assert len(blocks_by_type(card)["scores"]["scores"]) == 8
    bars = blocks_by_type(card)["bars"]["items"]
    assert len(bars) == 10
    assert (bars[0]["name"], bars[0]["highlight"]) == ("c9", True)

    nested = {
        "classification": {
            "predicted": None,
            "probabilities": {"SN_Ia": 0.6, "CV": 0.4},
            "prediction_set": ["SN_Ia", "CV"],
        }
    }
    card = default_summary_card({"results": {"format": "json", "data": nested}}, "clf")
    assert card["prediction"] == {"label": None, "set": ["SN_Ia", "CV"]}


def test_status_when_no_class_is_given():
    results = {
        "predicted": None,
        "probabilities": {"AGN": 0.99, "SN-Ia": 0.01},
        "triage": {"verdict": "insufficient_data", "priority": 0},
        "forecast": {"status": "skipped", "reason": "span over 90 d"},
    }
    data = {"results": {"format": "json", "data": results}}
    status = default_summary_card(data, "clf")["blocks"][1]
    assert status["title"] == "Status"
    assert status["rows"] == [
        ["triage verdict", "insufficient_data"],
        ["forecast status", "skipped"],
        ["forecast reason", "span over 90 d"],
    ]

    results["predicted"] = "AGN"
    titles = [b.get("title") for b in default_summary_card(data, "clf")["blocks"]]
    assert "Status" not in titles


def test_served_card():
    card = {
        "version": 1,
        "title": "Mine",
        "subtitle": "3 detections",
        "prediction": {"label": "Ia"},
        "blocks": [
            {"type": "scores", "scores": {"Ia": 0.9}},
            {"type": "meter", "value": 0.1},
            {"type": "curves", "series": []},
            {"type": "plot", "index": 0},
        ],
    }
    types = lambda c: [b["type"] for b in c["blocks"]]  # noqa: E731
    assert served_card(card) == card
    assert types(served_card(card, show_plots=False)) == ["scores", "meter", "curves"]
    older = served_card(card, full=False)
    assert types(older) == ["scores", "meter"]
    assert "subtitle" not in older and older["prediction"] == {"label": "Ia"}
    assert served_card(None) is None


def test_model_light_curve_is_thinned():
    points = [[i, 18.0, 17.9, 18.1] for i in range(5 * MAX_CURVE_POINTS)]
    card = default_summary_card({"model_lightcurve": {"ztfg": points}}, "svc")
    (series,) = blocks_by_type(card)["curves"]["series"]
    assert len(series["x"]) == MAX_CURVE_POINTS
