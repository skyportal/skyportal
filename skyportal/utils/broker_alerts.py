# The fields a light curve or an alert cut is judged on. A ZTF alert carries
# its whole previous-detection history and three cutouts, which is far more
# than a caller reading alerts needs and more than a model can hold.
_ALERT_SUMMARY_FIELDS = (
    "jd",
    "fid",
    "band",
    "magpsf",
    "sigmapsf",
    "psfFlux",
    "psfFluxErr",
    "diffmaglim",
    "ra",
    "dec",
    "rb",
    "drb",
    "reliability",
    "isdiffpos",
    "ndethist",
    "jdstarthist",
    "sgscore1",
    "distpsnr1",
    "ssdistnr",
    "ssmagnr",
    "programid",
)


def summarize_alert(record):
    """One alert trimmed to its identifiers and the candidate fields above."""
    if not isinstance(record, dict):
        return record
    candidate = record.get("candidate") or {}
    candid = record.get("candid") or candidate.get("candid") or record.get("_id")
    summary = {
        "objectId": record.get("objectId"),
        "candid": None if candid is None else str(candid),
    }
    summary.update({k: candidate[k] for k in _ALERT_SUMMARY_FIELDS if k in candidate})
    history = record.get("prv_candidates")
    if isinstance(history, list):
        summary["n_prv_candidates"] = len(history)
    return summary


def _alert_sort_key(record):
    if not isinstance(record, dict):
        return (1, float("inf"), "")
    cand = record.get("candidate") if isinstance(record.get("candidate"), dict) else {}
    raw_jd = record.get("jd") if "jd" in record else cand.get("jd")
    try:
        jd_val = float(raw_jd)
        has_jd = 0
    except (TypeError, ValueError):
        jd_val = float("inf")
        has_jd = 1
    candid = str(record.get("candid") or cand.get("candid") or record.get("_id") or "")
    return (has_jd, jd_val, candid)


def summarize_alerts(data, full=False):
    if isinstance(data, list):
        ordered = sorted(data, key=_alert_sort_key)
        if full:
            return ordered
        return [summarize_alert(record) for record in ordered]
    if full:
        return data
    return summarize_alert(data)
