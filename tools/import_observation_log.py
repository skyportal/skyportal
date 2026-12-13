#!/usr/bin/env python3
"""Convert a Microlens ``Quality Details`` CSV to SkyPortal observations.

The command writes an SkyPortal-compatible CSV and uploads it to SkyPortal.
Uploads are idempotent because every row receives a stable UUID derived from
its source, date, run, instrument, and target. Existing identical rows are
skipped; changed rows require ``--update-existing`` before replacement.

Input is a local ``Quality Details`` CSV. Running the command with an alert
name writes an alert-specific review CSV and uploads its rows to SkyPortal.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import io
import json
import logging
import os
import re
import sys
import time
import uuid
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlsplit

import requests

LOG = logging.getLogger("import_observation_log")

SOURCE_RE = re.compile(r"\b([A-Za-z]{2}\d{5,6}|Gaia\d+[A-Za-z]+)\b", re.I)
NATURAL_ID_NAMESPACE = uuid.UUID("09a3fc29-45d8-51e7-bcd2-b68de68d3780")
VALID_STATUSES = {"Observed", "Not Observed", "Cancelled", "Planned"}
POST_INTERVAL_SECONDS = 1.0

# This order exactly matches SkyPortal ObservationLogPanel.downloadCSV().
DETAIL_FIELDS: tuple[tuple[str, str, str], ...] = (
    ("target", "Target", "Targets"),
    ("usable", "Usable", "Use?"),
    ("data", "Data", "Data?"),
    ("red2025", "Red_2025", "2025 Red?"),
    ("red", "Red", "Red?"),
    ("stf", "STF?", "STF?"),
    ("mod", "Mod?", "Mod?"),
    ("nFrames", "N_frames", "N_frames"),
    ("tIntMinutes", "T_int(min)", "T_int (min)"),
    ("nUsed", "N_used", "N_used"),
    ("strehl", "Strehl", "Strehl"),
    ("fwhm", "FWHM", "FWHM"),
    ("astError", "Ast_Err", "Ast. Error"),
    ("nRef", "N_ref", "N_ref"),
    ("sourceAstErrorX", "Ast_Err_X(pix)", "Source Ast. Error in X (pix)"),
    ("sourceAstErrorY", "Ast_Err_Y(pix)", "Source Ast. Error in Y (pix)"),
    ("timeLostComments", "T_Lost_Notes", "Time Lost Comments"),
    ("timeLostNights", "T_Lost(nights)", "Time Lost (nights)"),
    ("timeAllocatedNights", "T_Allocated(nights)", "Time Allocated (nights)"),
    ("reducePyRun", "reduce.py_run", "reduce.py run?"),
    ("analysisPyRun", "analysis.py run", "analysis.py run?"),
    ("otherNotes", "Other_notes", "Other notes"),
)

CSV_HEADERS = (
    "Observation Date",
    "Observing Run",
    "Instrument",
    "Observer",
    "Exposure Minutes",
    "Seeing",
    "Status",
    "Notes",
    "Links",
    *(label for _, label, _ in DETAIL_FIELDS),
)

REQUIRED_INPUT_HEADERS = {
    "Observing Runs",
    "Date (UT)",
    "Instrument",
    "Targets",
}


class ImportErrorBase(RuntimeError):
    """Base class for actionable importer errors."""


class InputValidationError(ImportErrorBase):
    """Raised when source data cannot be mapped safely."""


class ApiError(ImportErrorBase):
    """Raised when SkyPortal returns an unsuccessful response."""


def clean(value: Any) -> str:
    """Return a trimmed string, treating null-like values as empty."""

    if value is None:
        return ""
    return str(value).strip()


def normalize_header(value: Any) -> str:
    """Normalize whitespace in a spreadsheet header."""

    return " ".join(clean(value).split())


def normalize_row(row: Mapping[str, Any]) -> dict[str, str]:
    """Normalize source header whitespace and trim all cell values."""

    normalized = {
        normalize_header(key): clean(value) for key, value in row.items() if key
    }
    # The historical sheet uses a literal `"` in a continuation row to mean
    # "same as above". A CSV parser decodes that cell to one quote.
    for key in ("Observing Runs", "Date (UT)", "Instrument"):
        if normalized.get(key) == '"':
            normalized[key] = ""
    if normalized.get("Targets", "").startswith('"'):
        normalized["Targets"] = normalized["Targets"].lstrip('"').strip()
    return normalized


def strict_float(value: str) -> float | None:
    """Parse a finite, plain numeric cell; return ``None`` for annotations."""

    value = clean(value)
    if not value or not re.fullmatch(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)", value):
        return None
    number = float(value)
    return number if number == number and abs(number) != float("inf") else None


def parse_date(value: str) -> str:
    """Validate an ISO date and reject likely spreadsheet typos."""

    value = clean(value)
    try:
        parsed = dt.date.fromisoformat(value)
    except ValueError as error:
        raise InputValidationError(
            f"invalid Date (UT) {value!r}; expected YYYY-MM-DD"
        ) from error
    if not 1900 <= parsed.year <= dt.date.today().year + 10:
        raise InputValidationError(f"implausible Date (UT) {value!r}")
    return parsed.isoformat()


def canonical_source(target: str, previous_source: str = "") -> str:
    """Extract an API source ID from a target label.

    Qualifiers such as ``OB140613 - Kp`` or ``MB19284: SPECTROSCOPY`` are
    intentionally removed.  A qualifier-only continuation row inherits the
    preceding source.
    """

    target = clean(target)
    match = SOURCE_RE.search(target)
    if match:
        return (
            match.group(1).upper()
            if not match.group(1).lower().startswith("gaia")
            else match.group(1)
        )
    if target and previous_source and re.search(r"[()]|open|band", target, re.I):
        return previous_source
    return ""


def stable_observation_id(source: str, row: Mapping[str, Any]) -> str:
    """Return a deterministic UUID for one natural observation key."""

    components = (
        source,
        clean(row.get("observationDate")),
        clean(row.get("observingRun")),
        clean(row.get("instrument")),
        clean((row.get("details") or {}).get("target")),
    )
    return str(uuid.uuid5(NATURAL_ID_NAMESPACE, "\x1f".join(components)))


def resolve_link(raw: str, run: str, link_map: Mapping[str, str]) -> str:
    """Return an HTTP(S) link accepted by the Observation Log API."""

    raw = clean(raw)
    mapped = clean(link_map.get(raw) or link_map.get(run))
    candidate = mapped or raw
    if candidate.lower().startswith(("http://", "https://")):
        return candidate
    if raw:
        LOG.warning("Ignoring non-URL Links value %r for run %s", raw, run)
    return ""


def read_input_csv(
    input_path: str,
) -> tuple[list[dict[str, str]], str]:
    """Read a local Quality Details CSV."""

    try:
        path = Path(input_path).expanduser().resolve()
        text = path.read_text(encoding="utf-8-sig")
    except OSError as error:
        raise InputValidationError(
            f"cannot read input CSV {input_path!r}: {error}"
        ) from error
    source_description = str(path)

    reader = csv.DictReader(io.StringIO(text, newline=""))
    if reader.fieldnames is None:
        raise InputValidationError("input has no CSV header")
    normalized_headers = {
        normalize_header(header) for header in reader.fieldnames if header
    }
    missing = REQUIRED_INPUT_HEADERS - normalized_headers
    if missing:
        raise InputValidationError(
            f"input is missing required columns: {', '.join(sorted(missing))}"
        )
    return [normalize_row(row) for row in reader], source_description


def map_rows(
    rows: Iterable[Mapping[str, str]],
    *,
    selected_sources: set[str] | None = None,
    aliases: Mapping[str, str] | None = None,
    link_map: Mapping[str, str] | None = None,
    observer: str = "",
    default_status: str = "Observed",
    on_invalid: str = "error",
) -> tuple[dict[str, list[dict[str, Any]]], list[str]]:
    """Map normalized Quality Details rows into API observations grouped by source."""

    if default_status not in VALID_STATUSES:
        raise InputValidationError(f"invalid default status {default_status!r}")
    aliases = aliases or {}
    link_map = link_map or {}
    selected = (
        {item.casefold() for item in selected_sources} if selected_sources else None
    )
    output: dict[str, list[dict[str, Any]]] = {}
    seen_local: dict[tuple[str, str], dict[str, Any]] = {}
    warnings: list[str] = []
    carried = {"Observing Runs": "", "Date (UT)": "", "Instrument": ""}
    previous_source = ""

    for row_number, original in enumerate(rows, start=2):
        row = dict(original)
        target = clean(row.get("Targets"))
        if not target or target.casefold() in {"none", "n/a", "na", "-"}:
            continue

        for field in carried:
            if clean(row.get(field)):
                carried[field] = clean(row[field])
            else:
                row[field] = carried[field]

        extracted = canonical_source(target, previous_source)
        if not extracted:
            message = f"row {row_number}: cannot resolve source from target {target!r}"
            if on_invalid == "skip":
                warnings.append(message)
                continue
            raise InputValidationError(message)
        previous_source = extracted
        resolved_source = clean(
            aliases.get(target) or aliases.get(extracted) or extracted
        )
        if (
            selected
            and resolved_source.casefold() not in selected
            and extracted.casefold() not in selected
        ):
            continue

        try:
            observation_date = parse_date(row.get("Date (UT)", ""))
            observing_run = clean(row.get("Observing Runs"))
            instrument = clean(row.get("Instrument"))
            if not observing_run or not instrument:
                raise InputValidationError("missing observing run or instrument")
        except InputValidationError as error:
            message = f"row {row_number} ({target}): {error}"
            if on_invalid == "skip":
                warnings.append(message)
                continue
            raise InputValidationError(message) from error

        details = {
            api_key: clean(row.get(source_header))
            for api_key, _, source_header in DETAIL_FIELDS
        }
        exposure = strict_float(row.get("T_int (min)", ""))
        observation: dict[str, Any] = {
            "observationDate": observation_date,
            "observingRun": observing_run,
            "instrument": instrument,
            "observer": clean(observer),
            "exposureMinutes": exposure,
            "seeing": None,
            "status": default_status,
            "notes": "",
            "googleDocUrl": resolve_link(row.get("Links", ""), observing_run, link_map),
            "commentUrl": "",
            "details": details,
            "nightMetadata": {},
        }
        observation["id"] = stable_observation_id(resolved_source, observation)
        local_key = (resolved_source.casefold(), observation["id"])
        prior = seen_local.get(local_key)
        if prior is not None:
            if comparable_observation(prior) == comparable_observation(observation):
                warnings.append(
                    f"row {row_number} ({target}): exact duplicate natural key; skipped"
                )
                continue
            message = f"row {row_number} ({target}): conflicting duplicate natural key"
            if on_invalid == "skip":
                warnings.append(message)
                continue
            raise InputValidationError(message)
        seen_local[local_key] = observation
        output.setdefault(resolved_source, []).append(observation)

    for observations in output.values():
        # Match the frontend exporter: newest observations first.
        observations.sort(
            key=lambda item: (
                item["observationDate"],
                item["observingRun"],
                item["id"],
            ),
            reverse=True,
        )
    return output, warnings


def observation_to_csv_row(observation: Mapping[str, Any]) -> dict[str, Any]:
    """Flatten an API observation using the frontend export schema."""

    details = observation.get("details") or {}
    exposure = observation.get("exposureMinutes")
    if isinstance(exposure, float) and exposure.is_integer():
        exposure = int(exposure)
    row = {
        "Observation Date": observation.get("observationDate", ""),
        "Observing Run": observation.get("observingRun", ""),
        "Instrument": observation.get("instrument", ""),
        "Observer": observation.get("observer", ""),
        "Exposure Minutes": exposure,
        "Seeing": observation.get("seeing"),
        "Status": observation.get("status", ""),
        "Notes": observation.get("notes", ""),
        "Links": observation.get("googleDocUrl", ""),
    }
    row.update({label: details.get(api_key, "") for api_key, label, _ in DETAIL_FIELDS})
    return row


def write_csv_files(
    grouped: Mapping[str, Sequence[Mapping[str, Any]]], output: str
) -> list[Path]:
    """Write one canonical export CSV per source."""

    output_path = Path(output)
    if len(grouped) == 1 and output_path.suffix.casefold() == ".csv":
        targets = {next(iter(grouped)): output_path}
    else:
        if output_path.suffix:
            raise InputValidationError(
                "output must be a directory when exporting multiple sources"
            )
        targets = {
            source: output_path / f"{source}_observation_log.csv" for source in grouped
        }

    written: list[Path] = []
    for source, observations in targets.items():
        path = targets[source]
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(
                handle, fieldnames=CSV_HEADERS, quoting=csv.QUOTE_ALL
            )
            writer.writeheader()
            writer.writerows(observation_to_csv_row(row) for row in grouped[source])
        written.append(path.resolve())
        LOG.info("Wrote %d rows to %s", len(grouped[source]), path)
    return written


def comparable_observation(observation: Mapping[str, Any]) -> dict[str, Any]:
    """Normalize fields used to decide whether an API row is unchanged."""

    # ID is intentionally ignored here. Manual entries use random UUIDs, while
    # imported entries use deterministic UUIDs; otherwise an identical manual
    # row would be uploaded a second time.
    ignored = {"id", "createdAt", "modifiedAt"}
    value = {key: item for key, item in observation.items() if key not in ignored}
    value.setdefault("commentUrl", "")
    # The server expands an empty nightMetadata object into all supported keys
    # with empty-string values.  Collapse those empty keys so a second run is
    # correctly recognized as unchanged.
    value["nightMetadata"] = {
        key: item
        for key, item in (value.get("nightMetadata") or {}).items()
        if clean(item)
    }
    return value


def changed_observation_fields(
    existing: Mapping[str, Any], incoming: Mapping[str, Any]
) -> list[str]:
    """Return dotted field names whose normalized values differ.

    Conflict reports intentionally omit values: the field list is enough to
    guide a review without copying free-text notes or URLs into terminal logs.
    """

    left = comparable_observation(existing)
    right = comparable_observation(incoming)
    changed: list[str] = []

    def walk(left_value: Any, right_value: Any, prefix: str) -> None:
        if isinstance(left_value, Mapping) and isinstance(right_value, Mapping):
            for key in sorted(set(left_value) | set(right_value)):
                path = f"{prefix}.{key}" if prefix else str(key)
                walk(left_value.get(key), right_value.get(key), path)
            return
        if left_value != right_value:
            changed.append(prefix)

    walk(left, right, "")
    return changed


def observation_natural_key(
    source: str, observation: Mapping[str, Any]
) -> tuple[str, ...]:
    """Return the fields that identify one observation independently of UUID."""

    details = observation.get("details") or {}
    target = clean(details.get("target")) or source
    return (
        source.casefold(),
        clean(observation.get("observationDate")).casefold(),
        clean(observation.get("observingRun")).casefold(),
        clean(observation.get("instrument")).casefold(),
        target.casefold(),
    )


def observation_digest(observation: Mapping[str, Any]) -> str:
    """Return a concise digest useful in logs and tests."""

    payload = json.dumps(
        comparable_observation(observation), sort_keys=True, separators=(",", ":")
    )
    return hashlib.sha256(payload.encode()).hexdigest()[:12]


class ObservationLogClient:
    """Minimal token-authenticated client for the SkyPortal Observation Log API."""

    def __init__(
        self,
        host: str,
        token: str,
        timeout: float = 30.0,
        group_id: int | None = None,
    ) -> None:
        self.host = host.rstrip("/")
        self.timeout = timeout
        self.params = None if group_id is None else {"groupID": group_id}
        self.session = requests.Session()
        self.session.headers.update(
            {"Authorization": f"token {token}", "Content-Type": "application/json"}
        )

    def request(
        self, method: str, endpoint: str, payload: Mapping[str, Any] | None = None
    ) -> Any:
        url = f"{self.host}/api/{endpoint.lstrip('/')}"
        try:
            response = self.session.request(
                method, url, json=payload, params=self.params, timeout=self.timeout
            )
        except requests.RequestException as error:
            raise ApiError(f"{method} {url} failed: {error}") from error
        try:
            body = response.json()
        except requests.JSONDecodeError as error:
            raise ApiError(
                f"{method} {url} returned HTTP {response.status_code} with non-JSON data"
            ) from error
        if not response.ok or body.get("status") == "error":
            message = body.get("message") or body.get("data") or response.text
            raise ApiError(
                f"{method} {url} returned HTTP {response.status_code}: {message}"
            )
        return body.get("data")

    def get_log(self, source: str) -> dict[str, Any]:
        return self.request("GET", f"sources/{quote(source, safe='')}/observation_log")

    def post_observation(
        self, source: str, observation: Mapping[str, Any]
    ) -> dict[str, Any]:
        return self.request(
            "POST", f"sources/{quote(source, safe='')}/observation_log", observation
        )

    def put_observation(
        self, source: str, observation_id: str, observation: Mapping[str, Any]
    ) -> dict[str, Any]:
        endpoint = f"sources/{quote(source, safe='')}/observation_log/{quote(observation_id, safe='')}"
        return self.request("PUT", endpoint, observation)

    def patch_log(self, source: str, payload: Mapping[str, Any]) -> dict[str, Any]:
        return self.request(
            "PATCH", f"sources/{quote(source, safe='')}/observation_log", payload
        )


def upload_grouped(
    client: ObservationLogClient,
    grouped: Mapping[str, Sequence[Mapping[str, Any]]],
    *,
    dry_run: bool,
    update_existing: bool,
    target_document_url: str = "",
    log_status: str | None = None,
) -> dict[str, int]:
    """Create, skip, or update mapped observations without duplicating rows."""

    counts = {"created": 0, "updated": 0, "unchanged": 0, "conflicts": 0}
    has_posted = False
    for source, observations in grouped.items():
        remote = client.get_log(source)
        existing_by_id = {
            clean(row.get("id")): row for row in remote.get("observations", [])
        }
        existing_by_key: dict[tuple[str, ...], list[Mapping[str, Any]]] = {}
        for row in remote.get("observations", []):
            existing_by_key.setdefault(observation_natural_key(source, row), []).append(
                row
            )
        LOG.info(
            "Source %s: %d local rows, %d existing API rows",
            source,
            len(observations),
            len(existing_by_id),
        )

        metadata_patch: dict[str, str] = {}
        if (
            target_document_url
            and clean(remote.get("targetDocumentUrl")) != target_document_url
        ):
            metadata_patch["targetDocumentUrl"] = target_document_url
        if log_status and clean(remote.get("logStatus")) != log_status:
            metadata_patch["logStatus"] = log_status
        if metadata_patch:
            LOG.info(
                "%s source metadata for %s: %s",
                "Would update" if dry_run else "Updating",
                source,
                metadata_patch,
            )
            if not dry_run:
                client.patch_log(source, metadata_patch)

        for observation in observations:
            observation_id = clean(observation.get("id"))
            existing = existing_by_id.get(observation_id)
            natural_matches = existing_by_key.get(
                observation_natural_key(source, observation), []
            )
            if existing is None and len(natural_matches) == 1:
                existing = natural_matches[0]
            elif existing is None and len(natural_matches) > 1:
                counts["conflicts"] += 1
                LOG.warning(
                    "Multiple existing rows match %s %s; refusing an ambiguous upload",
                    source,
                    observation["observationDate"],
                )
                continue
            if existing is None:
                LOG.info(
                    "%s %s %s (%s)",
                    "Would create" if dry_run else "Creating",
                    source,
                    observation["observationDate"],
                    observation_digest(observation),
                )
                if not dry_run:
                    if has_posted:
                        time.sleep(POST_INTERVAL_SECONDS)
                    client.post_observation(source, observation)
                    has_posted = True
                counts["created"] += 1
                continue
            if comparable_observation(existing) == comparable_observation(observation):
                counts["unchanged"] += 1
                LOG.debug("Unchanged %s %s", source, observation["observationDate"])
                continue
            if not update_existing:
                counts["conflicts"] += 1
                fields = ", ".join(changed_observation_fields(existing, observation))
                LOG.warning(
                    "Changed row already exists for %s %s (fields: %s); "
                    "use --update-existing after review",
                    source,
                    observation["observationDate"],
                    fields or "unknown",
                )
                continue
            LOG.info(
                "%s %s %s",
                "Would update" if dry_run else "Updating",
                source,
                observation["observationDate"],
            )
            if not dry_run:
                client.put_observation(source, clean(existing.get("id")), observation)
            counts["updated"] += 1
    return counts


def build_parser() -> argparse.ArgumentParser:
    """Build the command-line interface."""

    parser = argparse.ArgumentParser(
        description="Upload one alert from a Quality Details CSV to SkyPortal.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument(
        "alert", help="SkyPortal alert/source name, for example OB190017"
    )
    parser.add_argument("--input", required=True, help="Quality Details CSV")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="GET and compare, but do not POST or PUT observations",
    )
    parser.add_argument(
        "--update-existing",
        action="store_true",
        help="PUT changed rows matched by deterministic ID or natural observation key",
    )
    parser.add_argument("--host", required=True, help="SkyPortal base URL")
    parser.add_argument(
        "--group-id",
        type=int,
        help="Group whose log to write (default: the first group with a log, else the first group that saves the source)",
    )
    return parser


def host_and_token(args: argparse.Namespace) -> tuple[str, str]:
    url = urlsplit(args.host)
    if url.scheme not in {"http", "https"} or not url.hostname:
        raise InputValidationError("--host must be an HTTP or HTTPS URL")
    token = clean(os.getenv("SKYPORTAL_TOKEN"))
    if not token:
        raise InputValidationError("Set SKYPORTAL_TOKEN to a SkyPortal API token")
    return args.host, token


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point.  Return a process exit status rather than calling exit."""

    args = build_parser().parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    try:
        alert = clean(args.alert)
        if not re.fullmatch(r"[0-9A-Za-z_.+-]+", alert):
            raise InputValidationError(
                "alert must contain only letters, numbers, '.', '_', '+', or '-'"
            )
        rows, source_description = read_input_csv(args.input)
        grouped, warnings = map_rows(
            rows,
            selected_sources={alert},
        )
        if not grouped:
            raise InputValidationError(f"no observation rows matched alert {alert!r}")
        for warning in warnings:
            LOG.warning(warning)
        LOG.info(
            "Mapped %d rows for %d sources from %s",
            sum(map(len, grouped.values())),
            len(grouped),
            source_description,
        )

        output_path = (
            Path(args.input)
            .expanduser()
            .resolve()
            .with_name(f"{alert}_observation_log.csv")
        )
        write_csv_files(grouped, str(output_path))
        host, token = host_and_token(args)
        client = ObservationLogClient(host, token, group_id=args.group_id)
        counts = upload_grouped(
            client,
            grouped,
            dry_run=args.dry_run,
            update_existing=args.update_existing,
        )
        LOG.info(
            "Upload summary: %s",
            ", ".join(f"{key}={value}" for key, value in counts.items()),
        )
        if counts["conflicts"]:
            return 2
        return 0
    except ImportErrorBase as error:
        LOG.error("%s", error)
        return 2


if __name__ == "__main__":
    sys.exit(main())
