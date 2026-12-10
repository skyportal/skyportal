import csv
import io

import pytest

from tools import import_observation_log as MODULE


def rows(text):
    return [MODULE.normalize_row(row) for row in csv.DictReader(io.StringIO(text))]


HEADER = (
    'Observing Runs,Date (UT),Instrument,Links,Targets,Use?,Data?,Red?,"2025\nRed?",'
    "STF?,Mod?,N_frames,T_int (min),N_used,Strehl,FWHM,Ast. Error,N_ref,"
    "Source Ast. Error in X (pix),Source Ast. Error in Y (pix),Time Lost Comments,"
    "Time Lost (nights),Time Allocated (nights),reduce.py run?,analysis.py run?,Other notes\n"
)


def test_maps_quality_fields_and_canonical_csv_schema():
    source = HEADER + (
        "19apr21,2019-04-21,OSIRIS,logs,OB190017,,,Y,Y,,,65,32,60,0.217,63.2,0.2,"
        "2031,0.004,0.007,,,0.5,Y,N,good night\n"
    )
    grouped, warnings = MODULE.map_rows(
        rows(source),
        selected_sources={"OB190017"},
        link_map={"logs": "https://example.test/log"},
    )
    assert warnings == []
    observation = grouped["OB190017"][0]
    assert observation["observationDate"] == "2019-04-21"
    assert observation["exposureMinutes"] == 32.0
    assert observation["seeing"] is None
    assert observation["status"] == "Observed"
    assert observation["googleDocUrl"] == "https://example.test/log"
    assert observation["details"]["red2025"] == "Y"
    assert observation["details"]["fwhm"] == "63.2"
    assert observation["details"]["otherNotes"] == "good night"
    flat = MODULE.observation_to_csv_row(observation)
    assert tuple(flat) == MODULE.CSV_HEADERS
    assert flat["Red_2025"] == "Y"
    assert flat["Ast_Err_X(pix)"] == "0.004"


def test_deterministic_id_and_annotated_exposure():
    source = HEADER + (
        "20jul22,2020-07-22,OSIRIS,,KB200101 (tdHband),,,Y,Y,,,33 total,16 total,7,"
        "0.278,61.18,0.55,670,0.032,0.022,TRICK issues,,,Y,N,H-band\n"
    )
    first, _ = MODULE.map_rows(rows(source))
    second, _ = MODULE.map_rows(rows(source))
    observation = first["KB200101"][0]
    assert observation["exposureMinutes"] is None
    assert observation["details"]["tIntMinutes"] == "16 total"
    assert observation["id"] == second["KB200101"][0]["id"]


def test_invalid_date_can_error_or_skip():
    source = HEADER + "18aug16,2108-08-16,NIRC2,,OB150211,,,,,,,,,,,,,,,,,,,,,\n"
    with pytest.raises(MODULE.InputValidationError, match="implausible"):
        MODULE.map_rows(rows(source))
    grouped, warnings = MODULE.map_rows(rows(source), on_invalid="skip")
    assert grouped == {}
    assert "implausible" in warnings[0]


def test_qualifier_source_resolution_and_continuation():
    source = HEADER + (
        "20jul22,2020-07-22,OSIRIS,,KB200101 (tdHband),,,,,,,,,,,,,,,,,,,,,\n"
        ',"""","""",,""" (tdOpen)",,,,,,,,,,,,,,,,,,,,,\n'
    )
    grouped, _ = MODULE.map_rows(rows(source))
    assert len(grouped["KB200101"]) == 2
    assert grouped["KB200101"][1]["observationDate"] == "2020-07-22"


def test_exact_local_duplicate_is_skipped():
    line = "19apr21,2019-04-21,OSIRIS,,OB190017,,,,,,,,32,,,,,,,,,,,,,\n"
    grouped, warnings = MODULE.map_rows(rows(HEADER + line + line))
    assert len(grouped["OB190017"]) == 1
    assert "exact duplicate natural key" in warnings[0]


class FakeClient:
    def __init__(self, existing=None):
        self.existing = existing or []
        self.calls = []

    def get_log(self, source):
        self.calls.append(("GET", source))
        return {
            "observations": self.existing,
            "targetDocumentUrl": "",
            "logStatus": "Inactive",
        }

    def post_observation(self, source, observation):
        self.calls.append(("POST", source, observation["id"]))

    def put_observation(self, source, observation_id, observation):
        self.calls.append(("PUT", source, observation_id))

    def patch_log(self, source, payload):
        self.calls.append(("PATCH", source, payload))


def test_upload_dry_run_is_read_only_and_idempotent():
    source = HEADER + "19apr21,2019-04-21,OSIRIS,,OB190017,,,,,,,,32,,,,,,,,,,,,,\n"
    grouped, _ = MODULE.map_rows(rows(source))
    observation = grouped["OB190017"][0]
    # Simulate a manually entered row with a random ID and server-expanded
    # empty nightMetadata fields. It must still be recognized as identical.
    existing = {
        **observation,
        "id": "manual-random-uuid",
        "createdAt": "2026-01-01T00:00:00+00:00",
        "nightMetadata": {"weather": "", "program": ""},
    }
    client = FakeClient(existing=[existing])
    counts = MODULE.upload_grouped(client, grouped, dry_run=True, update_existing=False)
    assert counts == {"created": 0, "updated": 0, "unchanged": 1, "conflicts": 0}
    assert client.calls == [("GET", "OB190017")]


def test_changed_fields_are_specific_and_ignore_server_metadata():
    source = HEADER + "19apr21,2019-04-21,OSIRIS,,OB190017,,,,,,,,32,,,,,,,,,,,,,\n"
    grouped, _ = MODULE.map_rows(rows(source))
    incoming = grouped["OB190017"][0]
    existing = {
        **incoming,
        "id": "manual-random-uuid",
        "createdAt": "2026-01-01T00:00:00+00:00",
        "observer": "Lu",
        "details": {**incoming["details"], "usable": "Y"},
        "nightMetadata": {"weather": ""},
    }

    assert MODULE.changed_observation_fields(existing, incoming) == [
        "details.usable",
        "observer",
    ]


def test_cli_is_alert_centered_and_keeps_safety_switches():
    args = MODULE.build_parser().parse_args(
        [
            "OB190017",
            "--input",
            "test.csv",
            "--host",
            "https://skyportal.example.org",
            "--dry-run",
            "--update-existing",
        ]
    )

    assert args.alert == "OB190017"
    assert args.input == "test.csv"
    assert args.dry_run is True
    assert args.update_existing is True
    assert not hasattr(args, "sheet_id")
    assert not hasattr(args, "upload")
    assert not hasattr(args, "output")
    assert not hasattr(args, "timeout")
    assert not hasattr(args, "log_level")


def test_upload_waits_one_second_between_posts(monkeypatch):
    source = HEADER + (
        "19apr21,2019-04-21,OSIRIS,,OB190017,,,,,,,,32,,,,,,,,,,,,,\n"
        "19may13,2019-05-13,OSIRIS,,OB190017,,,,,,,,22,,,,,,,,,,,,,\n"
    )
    grouped, _ = MODULE.map_rows(rows(source))
    client = FakeClient()
    sleeps = []
    monkeypatch.setattr(MODULE.time, "sleep", sleeps.append)

    counts = MODULE.upload_grouped(
        client,
        grouped,
        dry_run=False,
        update_existing=False,
    )

    assert counts["created"] == 2
    assert sleeps == [MODULE.POST_INTERVAL_SECONDS]
    assert [call[0] for call in client.calls] == ["GET", "POST", "POST"]
