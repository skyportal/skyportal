"""The `summary_card` of an analysis (doc/analysis.md): the one its service sent,
or a default one built from what the service returned."""

import json
import math
import re

from baselayer.log import make_log

log = make_log("summary_card")

# Cards go to every API and MCP client of a source; a FLARE card is about 50 kB.
MAX_CARD_BYTES = 256_000
MAX_ROWS = 12
MAX_TILES = 8
MAX_SPECTRUM_POINTS = 600
MAX_CURVE_POINTS = 300
MAX_PLOTS = 4


def _number(value):
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
    )


def _cell(value):
    if isinstance(value, (bool, str)):
        return str(value)
    return f"{value:.4g}" if _number(value) else None


def _annotation_rows(annotations):
    """Scalar annotations as [name, value]; takes [{origin, data}] or a flat dict."""
    if isinstance(annotations, dict):
        annotations = [{"data": annotations}]
    rows = []
    for entry in annotations if isinstance(annotations, list) else []:
        data = entry.get("data") if isinstance(entry, dict) else None
        for key, value in (data if isinstance(data, dict) else {}).items():
            cell = _cell(value)
            if cell is not None:
                rows.append([str(key), cell])
    return rows


def _status_rows(results):
    """What the parts of JSON results say about themselves: the `verdict`, `status`
    and `reason` one level down, e.g. `forecast: {status: skipped, reason: ...}`."""
    rows = []
    for part, value in results.items():
        for key in ("verdict", "status", "reason"):
            if isinstance(value, dict) and isinstance(value.get(key), str):
                rows.append([f"{part} {key}", value[key]])
    return rows[:MAX_ROWS]


def _table_rows(rows, service_name, scores, shown):
    """Rows for the table of a card: without those the card already shows (a class
    probability, the class) and without the name of the service in front
    (`ngsf_redshift` of "NGSF (OSG)")."""
    word = re.match(r"\w*", service_name or "").group().lower()
    prefix = f"{word}_" if word else None
    kept = []
    for key, cell in rows:
        if key.endswith(("classification", "class")) and cell in shown:
            continue
        try:
            if any(
                key.endswith(name) and abs(float(cell) - score) < 1e-3
                for name, score in scores.items()
            ):
                continue
        except ValueError:
            pass
        if prefix and key.lower().startswith(prefix) and len(key) > len(prefix):
            key = key[len(prefix) :]
        kept.append([key, cell])
    return kept[:MAX_ROWS]


def _percentile(ordered, q):
    position = q * (len(ordered) - 1)
    low = math.floor(position)
    high = min(low + 1, len(ordered) - 1)
    return ordered[low] + (ordered[high] - ordered[low]) * (position - low)


def _posterior_rows(samples):
    """Median and 68% interval of each parameter of {parameter: [samples]}."""
    rows = []
    for name, values in (samples if isinstance(samples, dict) else {}).items():
        if not isinstance(values, list):
            continue
        ordered = sorted(v for v in values if _number(v))
        if len(ordered) < 2:
            continue
        low, median, high = (_percentile(ordered, q) for q in (0.16, 0.5, 0.84))
        rows.append([str(name), f"{median:.4g}", f"{low:.4g} to {high:.4g}"])
    return rows[:MAX_ROWS]


def _curve_series(model_lightcurve, label=None):
    """Lines with their bands from {filter: [[mjd, mag, lower, upper], ...]}."""
    series = []
    for band, points in (
        model_lightcurve if isinstance(model_lightcurve, dict) else {}
    ).items():
        rows = [
            p
            for p in (points if isinstance(points, list) else [])
            if isinstance(p, (list, tuple)) and len(p) >= 2 and all(map(_number, p[:4]))
        ]
        if not rows:
            continue
        # The list endpoint also returns `model_lightcurve` itself, so keep this copy small.
        rows = rows[:: max(1, -(-len(rows) // MAX_CURVE_POINTS))]
        one = {
            "name": f"{label} {band}" if label else str(band),
            "filter": str(band),
            "mode": "line",
            "x": [p[0] for p in rows],
            "y": [p[1] for p in rows],
        }
        if all(len(p) >= 4 for p in rows):
            # Magnitudes: the brighter edge of the band is the smaller number.
            one["lower"] = [min(p[2], p[3]) for p in rows]
            one["upper"] = [max(p[2], p[3]) for p in rows]
        series.append(one)
    return series


def _json_results(data):
    results = data.get("results")
    if isinstance(results, dict) and results.get("format") == "json":
        return results["data"] if isinstance(results.get("data"), dict) else {}
    return {}


def _class_scores(results):
    """(predicted, {class: probability}, prediction set) of JSON results that carry
    class probabilities, at the top level or under `classification`."""
    nested = results.get("classification")
    for source in (nested if isinstance(nested, dict) else {}, results):
        scores = source.get("probabilities")
        if isinstance(scores, dict):
            scores = {str(k): v for k, v in scores.items() if _number(v)}
            if scores:
                predicted = source.get("predicted")
                members = source.get("prediction_set")
                return (
                    predicted if isinstance(predicted, str) else None,
                    scores,
                    [str(m) for m in members] if isinstance(members, list) else None,
                )
    return None, {}, None


def default_summary_card(data, service_name, num_plots=0):
    """Card of a service that sent none: its class, annotations, posterior, model
    light curve and spectrum, class probabilities and plots, whichever it returned. None when there is nothing to show."""
    if not isinstance(data, dict):
        return None
    blocks = []
    results = _json_results(data)
    predicted, scores, members = _class_scores(results)
    if scores:
        top = max(scores, key=scores.get)
        ranked = sorted(scores.items(), key=lambda kv: -kv[1])
        blocks.append(
            {
                "type": "scores",
                "title": "Class probabilities",
                "scores": [{"name": n, "score": v} for n, v in ranked[:MAX_TILES]],
            }
        )
        if len(ranked) > MAX_TILES:
            # More classes than tiles: the full list goes in the report.
            blocks.append(
                {
                    "type": "bars",
                    "title": "Class probability",
                    "max": 1,
                    "items": [
                        {"name": name, "value": value, "highlight": name == top}
                        for name, value in ranked
                    ][:MAX_ROWS],
                }
            )

    prediction = None
    entries = data.get("classifications")
    for entry in entries if isinstance(entries, list) else []:
        if isinstance(entry, dict) and isinstance(entry.get("classification"), str):
            prediction = {
                "label": entry["classification"],
                "classification": entry["classification"],
            }
            if _number(entry.get("probability")):
                prediction["probability"] = entry["probability"]
            break
    if prediction is None:
        # A service that annotates its class, e.g. `ngsf_classification`.
        for key, value in _annotation_rows(data.get("annotations")):
            if key.endswith("classification"):
                prediction = {"label": value}
                break
    if prediction is None and scores:
        prediction = {"label": predicted}
        if predicted in scores:
            prediction["probability"] = scores[predicted]
    if prediction and members:
        prediction["set"] = members
    if scores and not prediction["label"] and _status_rows(results):
        # Probabilities without a class: show why the service gave none.
        blocks.append(
            {"type": "table", "title": "Status", "rows": _status_rows(results)}
        )

    if isinstance(data.get("model_spectrum_summary"), str):
        blocks.append({"type": "text", "text": data["model_spectrum_summary"]})

    # The class and its probabilities are on the card already.
    shown = {predicted, (prediction or {}).get("label")}
    rows = _annotation_rows(data.get("annotations"))
    title = "Annotations" if rows else "Results"
    rows = _table_rows(rows or _annotation_rows(results), service_name, scores, shown)
    if rows:
        blocks.append({"type": "table", "title": title, "rows": rows})

    posteriors = data.get("posteriors")
    fits = dict(posteriors) if isinstance(posteriors, dict) else {}
    if data.get("posterior_samples"):
        fits = {data.get("model_name") or "": data["posterior_samples"], **fits}
    for model, samples in list(fits.items())[:3]:
        rows = _posterior_rows(samples)
        if rows:
            blocks.append(
                {
                    "type": "table",
                    "title": f"Posterior {model}".strip(),
                    "columns": ["Parameter", "Median", "68% interval"],
                    "rows": rows,
                }
            )

    series = _curve_series(data.get("model_lightcurve"))
    grouped = data.get("model_lightcurves")
    for model, curves in (grouped if isinstance(grouped, dict) else {}).items():
        series += _curve_series(curves, label=model)
    if series:
        blocks.append(
            {
                "type": "curves",
                "title": "Model light curve (68% band)",
                "x_label": "MJD",
                "y_label": "magnitude",
                "y_reversed": True,
                "series": series,
                "overlay": "photometry",
            }
        )

    points = [
        p
        for p in data.get("model_spectrum") or []
        if isinstance(p, (list, tuple)) and len(p) >= 2 and all(map(_number, p[:2]))
    ]
    # The list endpoint also returns `model_spectrum` itself, so keep this copy small.
    points = points[:: max(1, -(-len(points) // MAX_SPECTRUM_POINTS))]
    if points:
        block = {
            "type": "curves",
            "title": "Spectrum and best-fit model",
            "x_label": "wavelength (Å)",
            "y_label": "flux / median",
            "series": [
                {
                    "name": "model",
                    "mode": "line",
                    "color": "#e63946",
                    "x": [p[0] for p in points],
                    "y": [p[1] for p in points],
                }
            ],
            "overlay": "spectrum",
        }
        fitted = data.get("model_spectrum_source")
        if isinstance(fitted, dict):
            block["spectrum"] = {
                k: fitted[k]
                for k in ("observed_at", "instrument_name")
                if isinstance(fitted.get(k), str)
            }
        blocks.append(block)

    blocks += [{"type": "plot", "index": i} for i in range(min(num_plots, MAX_PLOTS))]

    if not blocks and prediction is None:
        return None
    model = data.get("model_name") or results.get("model")
    n_detections = data.get("n_detections", results.get("n_detections"))
    details = [
        model if isinstance(model, str) else None,
        f"{n_detections} detections" if _number(n_detections) else None,
    ]
    card = {
        "version": 1,
        "title": service_name or "Analysis",
        "default": True,
        "blocks": blocks,
    }
    if any(details):
        card["subtitle"] = " · ".join(d for d in details if d)
    if prediction:
        card["prediction"] = prediction
    return card


def card_problem(card):
    """Why a card a service sent cannot be served as is, or None."""
    if card.get("version") != 1:
        return f"unsupported version {card.get('version')!r}"
    if not isinstance(card.get("title"), str) or not card["title"].strip():
        return "no title"
    blocks = card.get("blocks", [])
    if not isinstance(blocks, list) or not all(
        isinstance(b, dict) and isinstance(b.get("type"), str) for b in blocks
    ):
        return "blocks must be a list of objects with a type"
    if not blocks and not isinstance(card.get("prediction"), dict):
        return "no blocks and no prediction"
    try:
        size = len(json.dumps(card, allow_nan=False))
    except (TypeError, ValueError) as e:
        return f"not JSON serializable ({e})"
    if size > MAX_CARD_BYTES:
        return f"{size} bytes, above the {MAX_CARD_BYTES} byte limit"
    return None


def analysis_summary_card(data, service_name, num_plots=0):
    """The card a service sent, else the default one."""
    if isinstance(data, dict) and isinstance(data.get("summary_card"), dict):
        problem = card_problem(data["summary_card"])
        if problem is None:
            return data["summary_card"]
        log(f"summary_card of {service_name} replaced by the default card: {problem}")
    return default_summary_card(data, service_name, num_plots)


HISTORY_BLOCKS = ("scores", "bars", "meter")


def served_card(card, show_plots=True, full=True):
    """The card as the API returns it: without figures when the analysis hides its
    plots, and for an older run only what the run history reads."""
    if not card:
        return card
    blocks = [b for b in card.get("blocks", []) if show_plots or b["type"] != "plot"]
    if not full:
        blocks = [b for b in blocks if b["type"] in HISTORY_BLOCKS]
        card = {
            k: card[k]
            for k in ("version", "title", "default", "prediction")
            if k in card
        }
    return {**card, "blocks": blocks}
