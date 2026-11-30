from datetime import timedelta

from skyportal.facility_apis.trt import (
    _compute_retrieve_result,
    _parse_submit_uid,
    _summarize_getfilepath,
)
from skyportal.utils.naive_datetime import utcnow_naive


def _getfilepath_payload(*, calibrated=0, raw=0, file_exits="0/0"):
    file_path = []
    for i in range(calibrated):
        file_path.append(
            {f"exp{i}": {"raw": "r.fits", "calibrated": f"https://data/cal_{i}.fits"}}
        )
    for i in range(raw):
        file_path.append({f"expR{i}": {"raw": f"https://data/raw_{i}.fits"}})
    return {
        "id": "2611232QLJ_1",
        "station": "PROMPT8",
        "file_exits": file_exits,
        "file_path": file_path,
    }


def _end_date_iso(days_from_now):
    return (utcnow_naive() + timedelta(days=days_from_now)).strftime("%Y-%m-%d")


def test_submit_response_uid_parsing():
    assert _parse_submit_uid('["2611232QLJ_1"]') == "2611232QLJ_1"
    assert _parse_submit_uid("token expired") is None


def test_retrieve_zero_files_before_expiry_is_pending():
    summary = _summarize_getfilepath(_getfilepath_payload(file_exits="0/18"))
    status, _, ntype = _compute_retrieve_result(
        summary, _end_date_iso(+2), utcnow_naive()
    )
    assert status.startswith("pending") and "0/18" in status
    assert ntype == "warning"


def test_retrieve_zero_files_after_expiry_is_expired():
    summary = _summarize_getfilepath(_getfilepath_payload(file_exits="0/18"))
    status, _, ntype = _compute_retrieve_result(
        summary, _end_date_iso(-3), utcnow_naive()
    )
    assert status.startswith("expired: not observed")
    assert ntype == "error"


def test_retrieve_raw_only_is_pending_with_counts():
    summary = _summarize_getfilepath(_getfilepath_payload(raw=6, file_exits="6/18"))
    status, _, ntype = _compute_retrieve_result(
        summary, _end_date_iso(+2), utcnow_naive()
    )
    assert "6 raw, 0 calibrated" in status
    assert ntype == "warning"


def test_retrieve_calibrated_present_is_complete():
    summary = _summarize_getfilepath(
        _getfilepath_payload(calibrated=18, file_exits="18/18")
    )
    status, _, ntype = _compute_retrieve_result(
        summary, _end_date_iso(+2), utcnow_naive()
    )
    assert status == "complete: 18 images"
    assert ntype == "info"
