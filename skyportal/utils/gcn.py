# Inspired by https://github.com/growth-astro/growth-too-marshal/blob/main/growth/too/gcn.py

import base64
import datetime
import hashlib
import os
import re
import tempfile
import urllib
from urllib.parse import urlparse

import astropy.units as u
import gcn
import healpy as hp
import ligo.skymap.bayestar as ligo_bayestar
import ligo.skymap.distance
import ligo.skymap.io
import ligo.skymap.moc
import ligo.skymap.postprocess
import numpy as np
import requests
import scipy
from astropy.coordinates import ICRS, Angle, Latitude, Longitude, SkyCoord
from astropy.io import fits
from astropy.table import Table
from astropy.time import Time
from astropy_healpix import HEALPix, nside_to_level, pixel_resolution_to_nside
from mocpy import MOC

from skyportal.utils.calculations import gaussian_sigmas_for

SKYMAP_MIN = 1e-300


# Designations that carry their own UTC date as YYMMDD. The trailing letter
# (GRB 260604C, S260604a) orders bursts within a day and is not part of the date.
CIRCULAR_DESIGNATION_RE = re.compile(
    r"\b(?:GRB|GW|EP|SVOM|IC)[\s_-]?(\d{6})[A-Z]{0,2}\b"
    r"|\bS(\d{6})[a-z]{1,2}\b",  # LVK superevent
    re.IGNORECASE,
)

# The GCN circular archive starts in 1997, so a two-digit year of 90+ is 19xx.
DESIGNATION_YEAR_PIVOT = 90


def get_designation_date(event_id):
    """UTC date encoded in a GCN designation like "GRB 260604C", or None.

    GRB/GW/EP/SVOM/IC names and LVK superevent names all embed the trigger's UTC
    date as YYMMDD, which is enough to find the event without parsing the body.
    """
    if not isinstance(event_id, str):
        return None
    match = CIRCULAR_DESIGNATION_RE.search(event_id)
    if match is None:
        return None
    digits = match.group(1) or match.group(2)
    year, month, day = int(digits[:2]), int(digits[2:4]), int(digits[4:6])
    year += 1900 if year >= DESIGNATION_YEAR_PIVOT else 2000
    try:
        return datetime.date(year, month, day)
    except ValueError:
        return None


def get_trigger(root):
    """Get the trigger ID from a GCN notice."""

    elem = None
    property_names = ["TrigID", "Burst_Id"]
    for property_name in property_names:
        path = f".//Param[@name='{property_name}']"
        elem_path = root.find(path)
        if elem_path is not None:
            elem = elem_path
            break

    if elem is None:
        return None

    value = elem.attrib.get("value", None)
    if value is not None:
        value = str(value)

    return value


def get_dateobs(root):
    """Get the UTC event time from a GCN notice, rounded to the nearest second,
    as a datetime.datetime object."""

    t0 = root.find(
        "./WhereWhen/{*}ObsDataLocation"
        "/{*}ObservationLocation"
        "/{*}AstroCoords"
        "[@coord_system_id='UTC-FK5-GEO']"
        "/Time/TimeInstant/ISOTime"
    )
    if t0 is None:
        t0 = root.find(
            "./WhereWhen/{*}ObsDataLocation"
            "/{*}ObservationLocation"
            "/{*}AstroCoords"
            "[@coord_system_id='UTC-ICRS-GEO']"
            "/Time/TimeInstant/ISOTime"
        )
    if t0 is None:
        return None

    try:
        dateobs = Time(
            t0.text,
            precision=0,
        )
        # FIXME: https://github.com/astropy/astropy/issues/7179
        dateobs = Time(dateobs.iso)

        return dateobs.datetime
    except ValueError:
        return None


# IGWN/LVK gwalert `alert_type` -> the LVC_* notice types SkyPortal already uses
# for GCN Classic VOEvent LVC notices (which ceased in 2026). Reusing them keeps
# downstream tag/retraction handling consistent between the two sources.
IGWN_ALERT_TYPE_TO_NOTICE_TYPE = {
    "EARLYWARNING": "LVC_EARLY_WARNING",
    "PRELIMINARY": "LVC_PRELIMINARY",
    "INITIAL": "LVC_INITIAL",
    "UPDATE": "LVC_UPDATE",
    "RETRACTION": "LVC_RETRACTION",
}

ICECUBE_PIPELINE_TO_NOTICE_TYPE = {
    "Gold Track Alert": "ICECUBE_ASTROTRACK_GOLD",
    "Bronze Track Alert": "ICECUBE_ASTROTRACK_BRONZE",
}


GW_STATE_TAGS = {
    "BNS",
    "NSBH",
    "BBH",
    "MassGap",
    "Terrestrial",
    "Significant",
    "Subthreshold",
    "< 1 per year",
    "< 1 per 100 years",
}


def get_far_tags(far):
    """Tags for the false alarm rate of a GW event, in Hz."""
    per_year = far * 365 * 86400
    tags = []
    if per_year <= 1:
        tags.append("< 1 per year")
    if per_year <= 1 / 100:
        tags.append("< 1 per 100 years")
    return tags


def get_igwn_gwalert_tags(payload):
    """Tags for an IGWN/LVK gwalert JSON alert, matching the vocabulary the
    VOEvent LVC path (get_tags) produced."""
    tags = ["LVC", "GW"]
    if str(payload.get("alert_type", "")).upper() == "RETRACTION":
        tags.append("retracted")
        return tags
    event = payload.get("event") or {}
    classification = event.get("classification") or {}
    if classification:
        # dominant class: BNS / NSBH / BBH / Terrestrial
        tags.append(max(classification, key=classification.get))
    if event.get("search"):
        tags.append(event["search"])
    instruments = event.get("instruments") or []
    tags.extend(instruments)
    if len(instruments) > 1:
        tags.append("MultiInstrument")
    if event.get("pipeline"):
        tags.append(event["pipeline"])
    if "significant" in event:
        tags.append("Significant" if event["significant"] else "Subthreshold")
    if event.get("far") is not None:
        tags += get_far_tags(event["far"])
    return tags


# GCN publishes one FRB notice topic per facility (gcn.notices.<mission>.frb),
# all sharing the core Alert/Localization/DispersionMeasure vocabulary. The
# notices carry no mission field of their own, so the topic names it.
FRB_NOTICE_MISSIONS = {
    "chime.frb": "CHIME",
    "dsa110.frb": "DSA-110",
}


def get_frb_mission(payload):
    """Mission of a GCN FRB notice, or None if this is not one."""
    return FRB_NOTICE_MISSIONS.get(payload.get("notice_type"))


def get_json_tags(payload):
    tags = []
    if "instrument" in payload:
        if payload["instrument"] == "WXT":
            tags = ["Einstein Probe", "X-ray"]
        elif payload["instrument"] == "BAT-GUANO":
            tags = ["GUANO"]

    # IGWN/LVK gravitational-wave alerts are keyed by superevent_id.
    if payload.get("superevent_id") is not None:
        tags += get_igwn_gwalert_tags(payload)

    mission = get_frb_mission(payload)
    if mission is not None:
        tags += ["FRB", "Radio", mission]
        if is_retraction(payload):
            tags.append("retracted")

    if payload.get("mission") == "SNEWS":
        tags += ["SNEWS", "Supernova"]

    if payload.get("pipeline") in ICECUBE_PIPELINE_TO_NOTICE_TYPE:
        tags += ["Neutrino", "IceCube", payload["pipeline"].split()[0]]
        if is_retraction(payload):
            tags.append("retracted")

    return tags


def get_json_trigger_id(payload):
    """Instrument trigger id of a GCN JSON notice, when the stream carries one."""
    if (
        payload.get("instrument") == "WXT"
        or payload.get("pipeline") in ICECUBE_PIPELINE_TO_NOTICE_TYPE
    ):
        ids = payload.get("id") or []
        if not isinstance(ids, list | tuple):
            ids = [ids]
        if ids:
            return str(ids[0])
    if get_frb_mission(payload) is not None and payload.get("id") is not None:
        return str(payload["id"])
    return None


def get_json_aliases(payload):
    """Aliases of a GCN JSON notice, using the INSTRUMENT#ID convention that
    get_notice_aliases applies to VOEvent notices."""
    if payload.get("pipeline") in ICECUBE_PIPELINE_TO_NOTICE_TYPE:
        names = payload.get("event_name") or []
        return [names] if isinstance(names, str) else names
    trigger_id = get_json_trigger_id(payload)
    if not trigger_id:
        return []
    prefix = get_frb_mission(payload) or "EP"
    return [f"{prefix}#{trigger_id}"]


def get_json_dateobs(payload):
    """UTC event time of a GCN JSON notice, rounded to the nearest second."""
    if not payload.get("trigger_time"):
        return None
    dateobs = Time(payload["trigger_time"], format="isot", precision=0)
    return Time(dateobs.iso).datetime


FRB_PROPERTY_FIELDS = ("dm", "dm_error", "snr", "importance", "event_duration")


def get_json_properties(payload):
    """Numeric properties of a GCN JSON notice, stored as a GcnProperty so the
    event can be filtered on them."""
    if payload.get("properties"):
        return payload["properties"]
    if get_frb_mission(payload) is None:
        return None
    properties = {
        field: payload[field]
        for field in FRB_PROPERTY_FIELDS
        if isinstance(payload.get(field), int | float)
    }
    return properties or None


def from_igwn_gwalert(payload):
    """Normalize a raw IGWN/LVK gwalert JSON alert (GCN Kafka topic
    `igwn.gwalert`) into the canonical GCN JSON-notice shape consumed by
    post_gcnevent_from_json / get_json_tags / get_skymap.

    LVK stopped feeding GCN Classic (text/socket/VOEvent) in 2026, so this JSON
    stream replaces the old LVC_* VOEvent notices.
    """
    if not isinstance(payload, dict):
        raise ValueError("IGWN gwalert payload must be a dict")

    alert_type = str(payload.get("alert_type", "")).upper()
    superevent_id = payload.get("superevent_id")
    event = payload.get("event") or {}

    out = dict(payload)
    out["notice_type"] = IGWN_ALERT_TYPE_TO_NOTICE_TYPE.get(
        alert_type, f"LVC_{alert_type}"
    )
    # used by post_gcnevent_from_json as the GcnNotice stream/ivorn label
    out["type"] = "LVC"

    if superevent_id is not None:
        out["aliases"] = [f"IGWN#{superevent_id}"]
        out["ref_ID"] = superevent_id

    # Notice datetime = when this alert was issued, so successive alerts for the
    # same event get distinct notices/ivorns (rather than all keyed on dateobs).
    if payload.get("time_created"):
        out["alert_datetime"] = payload["time_created"].replace("Z", "")

    # event is null for retractions
    if event.get("time"):
        out["trigger_time"] = event["time"].replace("Z", "")
    if event.get("skymap"):
        # from_bytes expects a "name=<file>;base64,<data>" envelope. LVK sends
        # several alerts of one type, each with the current skymap; naming by
        # the map's content keeps changed maps apart and skips repeated ones.
        digest = hashlib.sha256(event["skymap"].encode()).hexdigest()[:8]
        out["healpix_file"] = (
            f"name={superevent_id}-{alert_type}-{digest}.multiorder.fits"
            f";base64,{event['skymap']}"
        )
    if alert_type == "RETRACTION":
        out["retraction"] = True  # is_retraction(dict) checks this key

    properties = {}
    if event.get("far") is not None:
        properties["FAR"] = event["far"]
    properties.update(event.get("classification") or {})
    properties.update(event.get("properties") or {})
    if properties:
        out["properties"] = properties

    return out


def from_icecube_track_alert(payload):
    """Give a `gcn.notices.icecube.gold_bronze_track_alerts` alert the notice
    type of its GCN Classic VOEvent."""
    fields = {"p_astro": "p_astro", "nu_energy": "nu_energy", "far": "FAR"}
    return {
        **payload,
        "notice_type": ICECUBE_PIPELINE_TO_NOTICE_TYPE[payload["pipeline"]],
        "properties": {
            name: payload[field]
            for field, name in fields.items()
            if payload.get(field) is not None
        },
    }


def get_tags(root, notice_type):
    """Get source classification tag strings from GCN notice."""
    # Get event stream.
    mission = urlparse(root.attrib["ivorn"]).path.lstrip("/")
    if str(mission).lower().strip() == "fsc":
        mission = "SVOM"
    yield mission

    # What type of burst is this: GRB or GW?
    try:
        value = root.find("./Why/Inference/Concept").text
    except AttributeError:
        pass
    else:
        if value == "process.variation.burst;em.gamma":
            # Is this a GRB at all?
            try:
                value = root.find(".//Param[@name='GRB_Identified']").attrib["value"]
            except AttributeError:
                yield "GRB"
            else:
                if value == "false":
                    yield "Not GRB"
                else:
                    yield "GRB"
        elif value == "process.variation.trans;em.gamma":
            yield "transient"

    # LIGO/Virgo alerts don't provide the Why/Inference/Concept tag,
    # so let's just identify it as a GW event based on the notice type.
    if notice_type in {
        "LVC_PRELIMINARY",
        "LVC_INITIAL",
        "LVC_UPDATE",
        "LVC_RETRACTION",
    }:
        yield "GW"
    elif notice_type in {"ICECUBE_ASTROTRACK_GOLD", "ICECUBE_ASTROTRACK_BRONZE"}:
        yield "Neutrino"
        yield "IceCube"
    elif notice_type == "SNEWS":
        # Deliberately not tagged "Neutrino": the default observation plans gate
        # on that tag, so adding it here would silently start triggering ZTF on
        # an all-sky localization. Whether to follow one up is a separate call.
        yield "Supernova"

    if notice_type == "ICECUBE_ASTROTRACK_GOLD":
        yield "Gold"
    elif notice_type == "ICECUBE_ASTROTRACK_BRONZE":
        yield "Bronze"

    if notice_type == "LVC_RETRACTION" or is_retraction(root):
        yield "retracted"

    # Is this a short GRB, or a long GRB?
    try:
        value = root.find(".//Param[@name='Long_short']").attrib["value"]
    except AttributeError:
        pass
    else:
        if value != "unknown":
            yield value.lower()

    # Gaaaaaah! Alerts of type FERMI_GBM_SUBTHRESH store the
    # classification in a different property!
    try:
        value = root.find(".//Param[@name='Duration_class']").attrib["value"].title()
    except AttributeError:
        pass
    else:
        if value != "unknown":
            yield value.lower()

    # Get LIGO/Virgo source classification, if present.
    classifications = [
        (float(elem.attrib["value"]), elem.attrib["name"])
        for elem in root.iterfind("./What/Group[@type='Classification']/Param")
    ]
    if classifications:
        _, classification = max(classifications)
        yield classification

    search = root.find("./What/Param[@name='Search']")
    if search is not None:
        yield search.attrib["value"]

    # Get instruments if present.
    try:
        value = root.find(".//Param[@name='Instruments']").attrib["value"]
    except AttributeError:
        pass
    else:
        instruments = value.split(",")
        yield from instruments
        if len(instruments) > 1:
            yield "MultiInstrument"

    # Get instrument if present
    try:
        value = root.find(".//Param[@name='Instrument']").attrib["value"]
    except AttributeError:
        pass
    else:
        yield value

    # Get pipeline if present.
    try:
        value = root.find(".//Param[@name='Pipeline']").attrib["value"]
    except AttributeError:
        pass
    else:
        yield value

    # Get significant tag if present
    try:
        value = int(root.find(".//Param[@name='Significant']").attrib["value"])
    except AttributeError:
        pass
    else:
        if value == 1:
            yield "Significant"
        else:
            yield "Subthreshold"

    # Check for Swift losing tracking
    try:
        lost_lock = root.find(
            "./What/Group[@name='Solution_Status']/Param[@name='StarTrack_Lost_Lock']"
        ).attrib["value"]
    except AttributeError:
        pass
    else:
        if lost_lock is not None:
            if lost_lock == "true":
                yield "StarTrack_Lost_Lock"

    # Check for SVOM ECLAIRs
    ivorn = str(root.attrib.get("ivorn", ""))
    if ivorn.startswith("ivo://org.svom/fsc"):
        if "_eclairs-catalog" in ivorn:
            yield "ECLAIRs-Catalog"
        else:
            yield "GRB"
        if "_slewing" in ivorn:
            yield "ECLAIRs-Slewing"
        if "_not-slewing" in ivorn:
            yield "ECLAIRs-Not-Slewing"


def get_notice_aliases(root, notice_type):
    aliases = []
    try:
        # we try to find aliases in the notice itself, which the user can update on the frontend by fetching data from TACH
        if notice_type in [
            "FERMI_GBM_FLT_POS",
            "FERMI_GBM_GND_POS",
            "FERMI_GBM_FIN_POS",
        ]:
            url = root.find("./What/Param[@name='LightCurve_URL']").attrib["value"]
            alias = url.split("/triggers/")[1].split("/")[1].split("/")[0]
            aliases.append(f"FERMI#{alias}")

        # we try the IGWN convention
        graceid = root.find("./What/Param[@name='GraceID']")
        if graceid is not None:
            aliases.append(f"IGWN#{graceid.attrib['value']}")

        # we try the svom convention
        burst_id = root.find(
            "./What/Group[@name='Svom_Identifiers']/Param[@name='Burst_Id']"
        )
        if burst_id is not None:
            aliases.append(f"SVOM#{burst_id.attrib['value']}")

        if urlparse(root.attrib["ivorn"]).path.lstrip("/").upper() == "SWIFT":
            trig_id = root.find("./What/Param[@name='TrigID']")
            if trig_id is not None:
                aliases.append(f"SWIFT#{trig_id.attrib['value']}")

    except Exception as e:
        print(f"Could not find aliases in notice: {str(e)}")

    return aliases


def get_skymap_url(root, notice_type, timeout=10):
    url = None
    available = False

    if isinstance(root, dict):
        url = root.get("url")
    else:
        if notice_type == "LVC_PRELIMINARY":
            # we set a longer timeout here, as by experience the LVC Preliminary skymaps can be a little slow to appear
            if timeout < 15:
                timeout = 15
        # Try Fermi GBM convention
        if notice_type == "FERMI_GBM_FIN_POS":
            url = root.find("./What/Param[@name='LocationMap_URL']").attrib["value"]
            url = url.replace("http://", "https://")
            url = url.replace("_locplot_", "_healpix_")
            url = url.replace(".png", ".fit")

        # Try Fermi GBM **subthreshold** convention. Stupid, stupid, stupid!!
        if notice_type == "FERMI_GBM_SUBTHRESH":
            url = root.find("./What/Param[@name='HealPix_URL']").attrib["value"]

        # Try LVC convention
        skymap = root.find("./What/Group[@type='GW_SKYMAP']")
        if skymap is not None and url is None:
            children = skymap.getchildren()
            for child in children:
                if child.attrib["name"] == "skymap_fits":
                    url = child.attrib["value"]
                    break

    if url is not None:
        if url.startswith(("http://", "https://")):
            # we have a URL, but is it available? We don't want to download the file here,
            # so we'll just check the HTTP status code. GraceDB refuses HEAD requests.
            try:
                with requests.get(url, timeout=timeout, stream=True) as response:
                    available = response.status_code == 200
            except requests.exceptions.RequestException:
                pass
        else:
            # A local path (tests and demo data use this to avoid an external
            # fetch); read_sky_map/Table.read read it directly, so it is
            # "available" as long as the file exists.
            available = os.path.exists(url)

    return url, available


def is_retraction(root):
    if isinstance(root, dict):
        retraction = root.get("retraction")
        if retraction:
            return True
        if str(root.get("alert_type", "")).lower() == "retraction":
            return True
    else:
        retraction = root.find(".//Param[@name='Retraction']")
        if retraction is not None:
            return retraction.attrib["value"].strip().lower() in {"1", "true"}

    return False


def error_radius(ra_dec_error):
    """Radius enclosing a notice's localization uncertainty [deg].

    The GCN core Localization schema allows either a circular radius or an
    ellipse given as (semi-major, semi-minor, position angle). The semi-major
    axis is the radius of the circle that contains the ellipse.
    """
    if isinstance(ra_dec_error, list | tuple):
        return ra_dec_error[0] if ra_dec_error else None
    return ra_dec_error


def get_skymap_cone(root):
    ra, dec, error = None, None, None

    if isinstance(root, dict):
        if "coincident_events" in root:
            for coincident_event in root["coincident_events"]:
                if "localization" in coincident_event:
                    ra = coincident_event["localization"].get("ra")
                    dec = coincident_event["localization"].get("dec")
                    error = coincident_event["localization"].get("ra_dec_error")
                    break
        else:
            ra = root.get("ra")
            dec = root.get("dec")
            error = error_radius(root.get("ra_dec_error"))
            if (
                error is not None
                and root.get("pipeline") in ICECUBE_PIPELINE_TO_NOTICE_TYPE
            ):
                error /= gaussian_sigmas_for(root.get("containment_probability") or 0.9)
    else:
        mission = urlparse(root.attrib["ivorn"]).path.lstrip("/")
        # Try error cone
        loc = root.find("./WhereWhen/ObsDataLocation/ObservationLocation")
        if loc is None:
            return ra, dec, error

        ra = loc.find("./AstroCoords/Position2D/Value2/C1")
        dec = loc.find("./AstroCoords/Position2D/Value2/C2")
        error = loc.find("./AstroCoords/Position2D/Error2Radius")

        if None in (ra, dec, error):
            return ra, dec, error

        ra, dec, error = float(ra.text), float(dec.text), float(error.text)

        # Apparently, all experiments *except* AMON report a 1-sigma error radius.
        # AMON reports a 90% radius, so for AMON, we have to convert.
        if mission == "AMON":
            error /= gaussian_sigmas_for(0.90)

    # An update or retraction carries no position; so does a JSON notice whose
    # stream omits one.
    if None in (ra, dec, error):
        return None, None, None

    if error < 0:
        return None, None, None

    if error == 0:
        # if error is 0, we set it to a small value
        # around 4 arcseconds
        error = 0.001  # 4 arcseconds in degrees

    return ra, dec, error


def get_skymap_metadata(root, notice_type, url_timeout=10):
    """Get the skymap for a GCN notice."""

    if isinstance(root, dict):
        if "healpix_file" in root:
            return "healpix_file", root["healpix_file"]
        if root.get("healpix_url"):
            url = root["healpix_url"]
            return "available", {"url": url, "name": url.split("/")[-1]}
    else:
        skymap_url, available = get_skymap_url(root, notice_type, timeout=url_timeout)
        if skymap_url is not None and available:
            return "available", {"url": skymap_url, "name": skymap_url.split("/")[-1]}
        elif skymap_url is not None and not available:
            return "unavailable", {"url": skymap_url, "name": skymap_url.split("/")[-1]}

    if is_retraction(root):
        return "retraction", None

    ra, dec, error = get_skymap_cone(root)
    if None not in (ra, dec, error):
        return "cone", {
            "ra": ra,
            "dec": dec,
            "error": error,
            "name": f"{ra:.5f}_{dec:.5f}_{error:.5f}",
        }

    return "missing", None


def has_skymap(root, notice_type, url_timeout=10):
    """Does this GCN notice have a skymap?"""
    status, _ = get_skymap_metadata(root, notice_type, url_timeout)
    return status in ("available", "cone", "unavailable", "healpix_file")


def get_skymap(root, notice_type, url_timeout=10):
    """Get the skymap for a GCN notice."""
    status, skymap_metadata = get_skymap_metadata(root, notice_type, url_timeout)

    if status == "available":
        skymap, properties, tags = from_url(skymap_metadata["url"])
        return skymap, skymap_metadata["url"], properties, tags
    elif status == "cone":
        return (
            from_cone(
                ra=skymap_metadata["ra"],
                dec=skymap_metadata["dec"],
                error=skymap_metadata["error"],
            ),
            None,
            None,
            [],
        )
    elif status == "healpix_file":
        skymap, properties, tags = from_bytes(skymap_metadata)
        # from_bytes derives the name from a "name=<file>;base64,..." envelope;
        # fall back to a generic name only if none was provided (raw base64
        # yields the whole blob as the "name", hence the length guard).
        name = skymap.get("localization_name")
        if not name or len(name) > 255:
            skymap["localization_name"] = "healpix"
        return skymap, None, properties, tags
    else:
        return None, None, None, []


def get_properties(root):
    property_names = [
        # Gravitational waves
        "HasNS",
        "HasRemnant",
        "HasMassGap",
        "FAR",
        "BNS",
        "NSBH",
        "BBH",
        "MassGap",
        "Terrestrial",
        # GRBs
        "Burst_Signif",
        "Data_Signif",
        "Det_Signif",
        "Image_Signif",
        "Rate_Signif",
        "Trig_Signif",
        "Burst_Inten",
        "Burst_Peak",
        "Data_Timescale",
        "Data_Integ",
        "Integ_Time",
        "Trig_Timescale",
        "Trig_Dur",
        "Hardness_Ratio",
        # Neutrinos
        "signalness",
        "energy",
        # SVOM
        "SNR",
        "Timescale",
        "Mean_Flux",
        "Flux_Error",
        "Lower_Energy_Bound",
        "Upper_Energy_Bound",
        "Trigger_Type",
    ]
    property_dict = {}
    for property_name in property_names:
        path = f".//Param[@name='{property_name}']"
        elem = root.find(path)
        if elem is None:
            continue
        value = elem.attrib.get("value", None)
        if value is not None:
            if property_name in {"Trigger_Type"}:
                value = str(value)
            else:
                value = float(value.strip(">="))
            property_dict[property_name] = value

    tags_list = []
    if "FAR" in property_dict:
        tags_list += get_far_tags(property_dict["FAR"])

    # Get instruments if present.
    try:
        value = root.find(".//Param[@name='Instruments']").attrib["value"]
    except AttributeError:
        pass
    else:
        instruments = value.split(",")
        property_dict["num_instruments"] = len(instruments)

    return property_dict, tags_list


def from_cone(ra, dec, error, n_sigma=4):
    localization_name = f"{ra:.5f}_{dec:.5f}_{error:.5f}"

    center = SkyCoord(ra * u.deg, dec * u.deg)
    radius = error * u.deg

    # Determine resolution such that there are at least
    # 16 pixels across the error radius.
    hpx = HEALPix(
        pixel_resolution_to_nside(radius / 16, round="up"), "nested", frame=ICRS()
    )

    # Find all pixels in the 4-sigma error circle.
    ipix = hpx.cone_search_skycoord(center, n_sigma * radius)

    # Convert to multi-resolution pixel indices and sort.
    uniq = ligo.skymap.moc.nest2uniq(
        np.int8(nside_to_level(hpx.nside)), ipix.astype(np.int64)
    )
    i = np.argsort(uniq)
    ipix = ipix[i]
    uniq = uniq[i]

    # Evaluate Gaussian.
    distance = hpx.healpix_to_skycoord(ipix).separation(center)
    probdensity = np.exp(
        -0.5 * np.square(distance / radius).to_value(u.dimensionless_unscaled)
    )
    probdensity /= probdensity.sum() * hpx.pixel_area.to_value(u.steradian)

    skymap = {
        "localization_name": localization_name,
        "uniq": uniq.tolist(),
        "probdensity": probdensity.tolist(),
    }

    return skymap


def from_polygon(localization_name, polygon):
    xyz = [hp.ang2vec(r, d, lonlat=True) for r, d in polygon]
    ipix = None
    nside = 1024  # order 10
    while nside < 2**30:  # until order 29
        try:
            hpx = HEALPix(nside, "nested", frame=ICRS())
            ipix = hp.query_polygon(hpx.nside, np.array(xyz), nest=True)
        except Exception:
            nside *= 2
            continue
        if ipix is None or len(ipix) == 0:
            nside *= 2
        else:
            break

    if ipix is None or len(ipix) == 0:
        raise ValueError("No pixels found in polygon.")

    # Convert to multi-resolution pixel indices and sort.
    uniq = ligo.skymap.moc.nest2uniq(
        np.int8(nside_to_level(hpx.nside)), ipix.astype(np.int64)
    )
    i = np.argsort(uniq)
    ipix = ipix[i]
    uniq = uniq[i]

    # Evaluate Gaussian.
    probdensity = np.ones(ipix.shape)
    probdensity /= probdensity.sum() * hpx.pixel_area.to_value(u.steradian)

    skymap = {
        "localization_name": localization_name,
        "uniq": uniq.tolist(),
        "probdensity": probdensity.tolist(),
    }

    return skymap


def from_ellipse(localization_name, ra, dec, amaj, amin, phi):
    max_depth = 10
    NSIDE = int(2**max_depth)
    hpx = HEALPix(NSIDE, "nested", frame=ICRS())
    ipix = MOC.from_elliptical_cone(
        lon=Longitude(ra, u.deg),
        lat=Latitude(dec, u.deg),
        a=Angle(amaj, unit="deg"),
        b=Angle(amin, unit="deg"),
        pa=Angle(np.mod(phi, 180.0), unit="deg"),
        max_depth=max_depth,
    ).flatten()

    # Convert to multi-resolution pixel indices and sort.
    uniq = ligo.skymap.moc.nest2uniq(
        np.int8(nside_to_level(NSIDE)), ipix.astype(np.int64)
    )
    i = np.argsort(uniq)
    ipix = ipix[i]
    uniq = uniq[i]

    probdensity = np.ones(ipix.shape)
    probdensity /= probdensity.sum() * hpx.pixel_area.to_value(u.steradian)

    skymap = {
        "localization_name": localization_name,
        "uniq": uniq.tolist(),
        "probdensity": probdensity.tolist(),
    }

    return skymap


def _read_skymap(path, localization_name):
    """Read a multi-order skymap from a path or URL, zeroing Earth-occulted pixels."""

    def get_col(m, name):
        try:
            col = m[name]
        except KeyError:
            return None
        else:
            return col.tolist()

    with fits.open(path, cache=False) as hdus:
        header = hdus[1].header
        # ligo.skymap rejects the lower-case "c" of IceCube maps
        if "COORDSYS" in header:
            header["COORDSYS"] = header["COORDSYS"].upper()
        skymap = ligo.skymap.io.read_sky_map(hdus, moc=True)
    properties_dict, tags_list = properties_tags_from_meta(skymap.meta)

    skymap["PROBDENSITY"] = np.ma.filled(skymap["PROBDENSITY"], 0)
    idx = np.where(
        ~np.isfinite(skymap["PROBDENSITY"]) | (skymap["PROBDENSITY"] < SKYMAP_MIN)
    )[0]
    skymap["PROBDENSITY"][idx] = 0

    nside = 128
    occulted = get_occulted(path, nside=nside)
    if occulted is not None:
        order = hp.nside2order(nside)
        skymap_flat = ligo_bayestar.rasterize(skymap, order)["PROB"]
        skymap_flat = hp.reorder(skymap_flat, "NESTED", "RING")
        skymap_flat[occulted] = 0.0
        skymap_flat = skymap_flat / skymap_flat.sum()
        skymap_flat = hp.reorder(skymap_flat, "RING", "NESTED")
        skymap = ligo_bayestar.derasterize(Table([skymap_flat], names=["PROB"]))

    skymap = {
        "localization_name": localization_name,
        "uniq": get_col(skymap, "UNIQ"),
        "probdensity": get_col(skymap, "PROBDENSITY"),
        "distmu": get_col(skymap, "DISTMU"),
        "distsigma": get_col(skymap, "DISTSIGMA"),
        "distnorm": get_col(skymap, "DISTNORM"),
    }

    return skymap, properties_dict, tags_list


def from_bytes(arr):
    with tempfile.NamedTemporaryFile(suffix=".fits.gz", mode="wb") as f:
        arrSplit = arr.split("base64,")
        filename = arrSplit[0].split("name=")[-1].replace(";", "")
        # the localization name might contain things like '%2B' for '+', or '%3A' for ':'
        # make sure that these are converted to the correct characters
        filename = urllib.parse.unquote(filename)
        f.write(base64.b64decode(arrSplit[-1]))
        f.flush()

        return _read_skymap(f.name, filename)


def get_occulted(url, nside=64):
    m = Table.read(url, format="fits")
    ra = m.meta.get("GEO_RA", None)
    dec = m.meta.get("GEO_DEC", None)
    error = m.meta.get("GEO_RAD", 67.5)

    if (ra is None) or (dec is None) or (error is None):
        return None

    center = SkyCoord(ra * u.deg, dec * u.deg)
    radius = error * u.deg

    hpx = HEALPix(nside, "ring", frame=ICRS())

    # Find all pixels in the circle.
    ipix = hpx.cone_search_skycoord(center, radius)

    return ipix


def properties_tags_from_meta(meta):
    property_names = [
        # Gravitational waves
        "log_bci",
        "log_bsn",
        "distmean",
        "diststd",
    ]

    properties_dict = {}
    tags_list = []
    for property_name in property_names:
        if property_name in meta:
            properties_dict[property_name] = meta[property_name]

    # Distance stats
    if "distmean" in properties_dict:
        thresholds = [150, 250]
        for threshold in thresholds:
            if properties_dict["distmean"] <= threshold:
                tags_list.append(f"< {threshold} Mpc")

    return properties_dict, tags_list


def from_url(url):
    return _read_skymap(url, os.path.basename(urlparse(url).path))


def get_contour(localization):
    # Calculate credible levels.
    prob = localization.flat_2d
    cls = 100 * ligo.skymap.postprocess.find_greedy_credible_levels(prob)

    # Construct contours and return as a GeoJSON feature collection.
    levels = [50, 90]
    paths = ligo.skymap.postprocess.contour(cls, levels, degrees=True, simplify=True)
    center = ligo.skymap.postprocess.posterior_max(prob)
    localization.contour = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "geometry": {
                    "type": "Point",
                    "coordinates": [center.ra.deg, center.dec.deg],
                },
                "properties": {"credible_level": 0},
            }
        ]
        + [
            {
                "type": "Feature",
                "properties": {"credible_level": level},
                "geometry": {"type": "MultiLineString", "coordinates": path},
            }
            for level, path in zip(levels, paths)
        ],
    }

    return localization


def get_skymap_properties(localization):
    sky_map = localization.table_2d

    properties_dict = {}
    tags_list = []
    try:
        result = ligo.skymap.postprocess.crossmatch(
            sky_map, contours=(0.5, 0.9), areas=(500,)
        )
    except Exception:
        return properties_dict, tags_list
    area_50, area = result.contour_areas
    prob = result.area_probs[0]

    if not np.isnan(area_50):
        properties_dict["area_50"] = area_50
    if not np.isnan(area):
        properties_dict["area_90"] = area
        thresholds = [200, 500, 1000]
        for threshold in thresholds:
            if properties_dict["area_90"] < threshold:
                tags_list.append(f"< {threshold} sq. deg.")
    if not np.isnan(prob):
        properties_dict["probability_500"] = prob
        if properties_dict["probability_500"] >= 0.9:
            tags_list.append("> 0.9 in 500 sq. deg.")

    return properties_dict, tags_list


def get_xml_notice_type(root):
    # This is only useful for events that aren't automatically
    # ingested by the GCN service. For these, we can only try to
    # guess the notice type from the root.
    # As GCN adds new VOEVENT notice types, this needs to be updated.
    # Here we could in theory rely on the "./What/Param[@name='Packet_Type']"
    # but it's unclear if these will be used for future notices.
    # So we will just look at the ivorn which is guaranteed to be there
    ivorn = str(root.attrib.get("ivorn", ""))
    if ivorn.startswith("ivo://nasa.gsfc.gcn/SNEWS"):
        return "SNEWS"
    if str(ivorn).startswith("ivo://org.svom/"):
        if "_eclairs" in ivorn:
            return "svom.voevent.eclairs"
        if "_grm" in ivorn:
            return "svom.voevent.grm"
        if "_mxt" in ivorn:
            return "svom.voevent.mxt"
    return None
