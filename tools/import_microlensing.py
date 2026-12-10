#!/usr/bin/env python3

import argparse
import base64
import json
import os
import re
import time
from pathlib import Path
from urllib.parse import quote, urlsplit

import numpy as np
import pandas as pd
import requests
from astropy.coordinates import SkyCoord

from skyportal.utils import microlensing_footprints as footprints
from skyportal.utils import microlensing_surveys as surveys
from skyportal.utils.paper_corner import (
    ADSClient,
    ProviderRequestLimit,
    collect_papers,
    microlensing_designations,
)

ALERTS = {
    "OGLE": surveys.get_ogle_alerts,
    "MOA": surveys.get_moa_alerts2,
    "KMTNET": surveys.get_kmtnet_alerts,
    "PRIME": surveys.get_prime_alerts,
}

LIGHT_CURVES = {
    "OGLE": surveys.get_ogle_lightcurve,
    "MOA": surveys.get_moa_lightcurve,
    "KMTNET": surveys.get_kmtnet_lightcurve,
    "PRIME": surveys.get_prime_lightcurve,
}

PREFIXES = {
    "OGLE": {"OB", "OD", "OG", "OL", "OS"},
    "MOA": {"MB", "ML"},
    "KMTNET": {"KB"},
    "PRIME": {"PB"},
}


class SkyPortalAPI:
    def __init__(self, host, token):
        self.host = host.rstrip("/")
        self.session = requests.Session()
        self.session.headers["Authorization"] = f"token {token}"

    def request(self, method, path, **kwargs):
        for attempt in range(5):
            with self.session.request(
                method,
                f"{self.host}/api/{path}",
                timeout=60,
                allow_redirects=False,
                **kwargs,
            ) as response:
                if response.status_code == 429 and attempt < 4:
                    delay = response.headers.get("Retry-After", "")
                    time.sleep(min(int(delay), 60) if delay.isdecimal() else 2**attempt)
                    continue
                response.raise_for_status()
                body = response.json()
                if body.get("status") != "success":
                    raise RuntimeError(
                        body.get("message") or "SkyPortal request failed."
                    )
                return body["data"]


def alert_payloads(survey, year, group_ids):
    rows = ALERTS[survey](year)
    if rows is None:
        raise ValueError(f"No {survey} alert listing for {year}.")
    for row in rows.to_dict("records"):
        coordinates = SkyCoord(row["RA"], row["Dec"], unit=("hourangle", "deg"))
        yield {
            "id": row["alert_name"],
            "ra": float(coordinates.ra.deg),
            "dec": float(coordinates.dec.deg),
            "origin": survey,
            "group_ids": group_ids,
        }


def upload_alerts(api, args):
    for payload in alert_payloads(args.survey, args.year, args.group):
        if args.dry_run:
            print(json.dumps(payload))
            continue
        source = quote(payload["id"], safe="")
        if not api.request("GET", f"source_exists/{source}")["source_exists"]:
            api.request("POST", "sources", json=payload)
            continue
        existing = api.request("GET", f"sources/{source}")
        saved_groups = {group["id"] for group in existing["groups"] if group["active"]}
        missing = sorted(set(args.group) - saved_groups)
        if missing:
            api.request(
                "POST",
                "source_groups",
                json={
                    "objId": payload["id"],
                    "inviteGroupIds": missing,
                    "saveOnly": True,
                },
            )


def light_curve_payloads(frame, source, args, position):
    frame = frame.rename(columns={"mag_err": "magerr"}).copy()
    fields = ["mjd", "mag", "magerr"]
    frame[fields] = frame[fields].apply(pd.to_numeric, errors="coerce")
    frame = frame[np.isfinite(frame[fields]).all(axis=1) & (frame.magerr > 0)]
    if frame.empty:
        raise ValueError(f"No valid photometry for {source}.")
    frame["site"] = frame.get("telescope_site", args.survey)
    frame["filter"] = frame.get("filter_band", args.filter)
    frame["filter"] = frame["filter"].fillna(args.filter)
    sites = dict(args.site_instrument)
    filters = dict(args.filter_map)
    for (site, band), observations in frame.groupby(["site", "filter"]):
        instrument = sites.get(site, args.instrument)
        bandpass = filters.get(band, band)
        name = f"microlensing-{args.survey.lower()}-{site.lower()}-{bandpass}"
        if instrument is None:
            raise ValueError(f"Specify an instrument for {site}.")
        ordered = observations.sort_values("mjd", kind="stable")[fields]
        for offset in range(0, len(ordered), 10_000):
            yield {
                "obj_id": source,
                "series_obj_id": source,
                "series_name": f"{name}-{offset // 10_000 + 1}",
                "instrument_id": instrument,
                "group_ids": args.group,
                "ra": position["ra"],
                "dec": position["dec"],
                "filter": bandpass,
                "origin": args.survey,
                "exp_time": args.exposure,
                "data": ordered.iloc[offset : offset + 10_000].to_dict("list"),
            }


def upload_light_curve(api, args):
    frame = LIGHT_CURVES[args.survey](args.source)
    if frame is None or frame.empty:
        raise ValueError(f"No survey photometry for {args.source}.")
    position = api.request("GET", f"sources/{quote(args.source, safe='')}")
    payloads = list(light_curve_payloads(frame, args.source, args, position))
    for payload in payloads:
        result = api.request(
            "GET",
            "photometric_series",
            params={
                "seriesObjID": args.source,
                "seriesName": payload["series_name"],
                "instrumentID": payload["instrument_id"],
            },
        )
        matches = [row for row in result["series"] if row["obj_id"] == args.source]
        if len(matches) > 1:
            raise ValueError(f"Ambiguous existing series {payload['series_name']}.")
        if args.dry_run:
            action = (
                "update"
                if matches and args.update_existing
                else "skip"
                if matches
                else "create"
            )
            print(
                f"{action}: {payload['series_name']} ({len(payload['data']['mjd'])} points)"
            )
        elif not matches:
            api.request("POST", "photometric_series", json=payload)
        elif args.update_existing:
            api.request(
                "PATCH",
                f"photometric_series/{matches[0]['id']}",
                json={"data": payload["data"]},
            )


def annotation_data(survey, source):
    year = 2000 + int(source[2:4])
    if survey == "OGLE":
        frame = surveys.get_ogle_params(source)
    elif survey == "KMTNET":
        frame = surveys.get_kmtnet_params(source)
    else:
        field = "LMC" if source.startswith("ML") else "BLG"
        official = f"{year}-{field}-{source[4:]}"
        if survey == "MOA":
            frame = surveys.get_moa_params(official)
            source_mag, baseline = "Isrc", "Ibase"
        else:
            values = surveys.get_prime_params(f"PRIME-{official}")
            frame = pd.DataFrame(
                [values[:10]],
                columns=[
                    "alert_name",
                    "alert_url",
                    "t0",
                    "t0_err",
                    "tE",
                    "tE_err",
                    "u0",
                    "u0_err",
                    "Hbase",
                    "Hbase_err",
                ],
            )
            source_mag, baseline = "Hsrc", "Hbase"
        if not isinstance(frame, pd.DataFrame) or frame["t0"].isna().all():
            raise ValueError(f"No survey fit parameters for {source}.")
        if year >= 2025:
            summary = (
                surveys.get_moa_params_summary(year)
                if survey == "MOA"
                else surveys.get_prime_params_summary(year)
            )
            entry = summary[summary["obj_id"] == source].drop(columns="obj_id")
            if not entry.empty:
                frame = pd.concat(
                    [frame.reset_index(drop=True), entry.reset_index(drop=True)], axis=1
                )
                frame["srcfrac"] = surveys.calculate_srcfrac(
                    frame[source_mag], frame[baseline]
                )
    if frame is None or frame.empty:
        raise ValueError(f"No survey fit parameters for {source}.")
    columns = frame.drop(columns=["obj_id", "RA", "Dec"], errors="ignore")
    return json.loads(columns.iloc[0].to_json())


def save_annotation(api, args, origin, data, *, merge=False):
    if args.dry_run and not merge:
        print(json.dumps(data))
        return
    path = f"sources/{quote(args.source, safe='')}/annotations"
    annotations = api.request("GET", path)
    match = next((row for row in annotations if row["origin"] == origin), None)
    if match and merge:
        data = {**match["data"], **data}
    if args.dry_run:
        print(json.dumps(data))
    elif match is None:
        api.request(
            "POST", path, json={"origin": origin, "group_ids": args.group, "data": data}
        )
    elif args.update_existing and match["data"] != data:
        api.request("PUT", f"{path}/{match['id']}", json={"data": data})


def upload_annotation(api, args):
    save_annotation(api, args, args.survey, annotation_data(args.survey, args.source))


def upload_footprints(api, args):
    position = api.request("GET", f"sources/{quote(args.source, safe='')}")
    ra, dec = position["ra"], position["dec"]
    roman = {}
    if "gbtds" in args.coverage:
        try:
            import pysiaf
        except ImportError as error:
            raise RuntimeError("GBTDS calculations require pysiaf.") from error
        roman.update(
            {
                name: bool(value)
                for name, value in footprints.roman_gbtds_membership(ra, dec).items()
            }
        )
        roman["Roman_GBTDS_definition"] = footprints.ROMAN_GBTDS_DEFINITION
        roman["Roman_GBTDS_pysiaf"] = pysiaf.__version__
    if "gps" in args.coverage:
        roman.update(
            {
                name: bool(value)
                for name, value in footprints.roman_gps_membership(ra, dec).items()
            }
        )
    if roman:
        save_annotation(api, args, "Roman", roman, merge=True)
    if "euclid" in args.coverage:
        euclid = bool(footprints.euclid_gbs_membership(ra, dec))
        save_annotation(api, args, "Euclid", {"Euclid_GBS": euclid}, merge=True)


def literature(api, args):
    token = os.getenv("ADS_API_KEY")
    if not token:
        raise ValueError("Set ADS_API_KEY before looking up literature.")
    path = f"sources/{quote(args.source, safe='')}"
    position = api.request("GET", path)
    aliases = position.get("alias") or []
    if isinstance(aliases, str):
        aliases = [aliases]
    designations = list(
        dict.fromkeys([args.source, *microlensing_designations(args.source), *aliases])
    )[:20]
    matches = ADSClient(token, max_requests=5, refereed=True).search(designations)
    papers = collect_papers(
        ((args.source, paper) for rows in matches.values() for paper in rows), 30
    )
    lines = [f"### Refereed ADS papers for {args.source}", ""]
    for paper in papers:
        if paper.get("bibcode"):
            lines.append(
                f"- [{paper['title']}](https://ui.adsabs.harvard.edu/abs/{quote(paper['bibcode'], safe='')})"
            )
    if len(lines) == 2:
        lines.append("No papers matched the source designations.")
    summary = "\n".join(lines)
    print(summary)
    if args.post_comment and not args.dry_run:
        api.request(
            "POST", f"{path}/comments", json={"text": summary, "group_ids": args.group}
        )


def upload_bagle(api, args):
    results = json.loads(args.results.read_text()) if args.results else {}
    if not isinstance(results, dict):
        raise ValueError(
            "BAGLE results must be a JSON object of parameter names and values."
        )
    plots = []
    if args.plot_list:
        for line in args.plot_list.read_text().splitlines():
            if not line.strip():
                continue
            path = args.plot_list.parent / line.strip()
            image = path.read_bytes()
            if not image.startswith(b"\x89PNG\r\n\x1a\n"):
                raise ValueError(f"Expected a PNG plot: {path}")
            plots.append(
                {"format": "png", "data": base64.b64encode(image).decode("ascii")}
            )
    if not results and not plots:
        raise ValueError("Supply at least one plot or fit result.")
    payload = {
        "message": f"BAGLE analysis for model: {args.model}",
        "show_parameters": bool(results),
        "show_plots": bool(plots),
        "analysis": {
            "plots": plots,
            "results": {
                "format": "json",
                "data": {"parameters": list(results), "values": list(results.values())},
            },
        },
        "group_ids": args.group,
    }
    size = len(json.dumps(payload, allow_nan=False).encode("utf-8"))
    if args.dry_run:
        print(
            f"{args.source}: {len(plots)} plots, {len(results)} parameters, {size} bytes"
        )
        return
    path = f"obj/{quote(args.source, safe='')}/analysis_upload/{args.service}"
    result = api.request("POST", path, json=payload)
    print(result["id"])


def mapping(value):
    key, sep, item = value.partition("=")
    if not sep or not key or not item:
        raise argparse.ArgumentTypeError("Expected NAME=VALUE.")
    return key, item


def instrument_mapping(value):
    name, identifier = mapping(value)
    if not identifier.isdecimal() or int(identifier) < 1:
        raise argparse.ArgumentTypeError("Expected SITE=positive integer.")
    return name, int(identifier)


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Import public microlensing survey data."
    )
    parser.add_argument(
        "--host", help="SkyPortal base URL. Reads the token from SKYPORTAL_TOKEN."
    )
    parser.add_argument("--survey", choices=ALERTS)
    parser.add_argument("--group", type=int, action="append", required=True)
    parser.add_argument("--dry-run", action="store_true")
    commands = parser.add_subparsers(dest="command", required=True)
    alerts = commands.add_parser("alerts")
    alerts.add_argument("year", type=int)
    alerts.set_defaults(run=upload_alerts)
    photometry = commands.add_parser("photometry")
    photometry.add_argument("source")
    photometry.add_argument("--instrument", type=int)
    photometry.add_argument(
        "--site-instrument", type=instrument_mapping, action="append", default=[]
    )
    photometry.add_argument(
        "--filter", required=True, help="Default bandpass when a survey row lacks one."
    )
    photometry.add_argument("--filter-map", type=mapping, action="append", default=[])
    photometry.add_argument("--exposure", type=float, required=True)
    photometry.add_argument("--update-existing", action="store_true")
    photometry.set_defaults(run=upload_light_curve)
    annotations = commands.add_parser("annotation")
    annotations.add_argument("source")
    annotations.add_argument("--update-existing", action="store_true")
    annotations.set_defaults(run=upload_annotation)
    coverage = commands.add_parser("footprint")
    coverage.add_argument("source")
    coverage.add_argument(
        "--coverage", choices=["gbtds", "gps", "euclid"], nargs="+", required=True
    )
    coverage.add_argument("--update-existing", action="store_true")
    coverage.set_defaults(run=upload_footprints)
    papers = commands.add_parser("literature")
    papers.add_argument("source")
    papers.add_argument("--post-comment", action="store_true")
    papers.set_defaults(run=literature)
    bagle = commands.add_parser("bagle")
    bagle.add_argument("source")
    bagle.add_argument("--service", type=int, required=True)
    bagle.add_argument("--model", required=True)
    bagle.add_argument("--plot-list", type=Path)
    bagle.add_argument(
        "--results", type=Path, help="JSON object of best-fit parameters."
    )
    bagle.set_defaults(run=upload_bagle)
    args = parser.parse_args(argv)
    if args.command in {"alerts", "photometry", "annotation"} and not args.survey:
        parser.error("--survey is required for this command.")
    if any(group < 1 for group in args.group):
        parser.error("Group IDs must be positive integers.")
    if args.command != "alerts":
        if args.survey:
            args.source = args.source.upper()
        if not re.fullmatch(r"[0-9A-Za-z_.+-]+", args.source):
            parser.error("Invalid source ID.")
        if args.survey and (
            not re.fullmatch(r"[A-Z]{2}[0-9]{5,6}", args.source)
            or args.source[:2] not in PREFIXES[args.survey]
        ):
            parser.error("Source ID must match the selected survey.")
    if args.command == "bagle" and args.service < 1:
        parser.error("Analysis service ID must be positive.")
    if args.command == "photometry" and (
        args.exposure <= 0
        or not np.isfinite(args.exposure)
        or args.instrument is not None
        and args.instrument < 1
    ):
        parser.error("Exposure and instrument ID must be positive.")
    api = None
    if not args.dry_run or args.command in {"photometry", "footprint", "literature"}:
        token = os.getenv("SKYPORTAL_TOKEN")
        host = urlsplit(args.host or "")
        if not token or host.scheme not in {"http", "https"} or not host.hostname:
            parser.error("Provide --host and set SKYPORTAL_TOKEN.")
        api = SkyPortalAPI(args.host, token)
    try:
        args.run(api, args)
    except (OSError, ProviderRequestLimit, RuntimeError, ValueError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
