# The fields a light curve or an alert cut is judged on. A ZTF alert carries
# its whole previous-detection history and three cutouts, which is far more
# than a caller reading alerts needs and more than a model can hold.
_ALERT_SUMMARY_FIELDS = (
    "jd",
    "fid",
    "band",
    "magpsf",
    "sigmapsf",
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


def summarize_alerts(data, full=False):
    if full:
        return data
    if isinstance(data, list):
        return [summarize_alert(record) for record in data]
    return summarize_alert(data)
