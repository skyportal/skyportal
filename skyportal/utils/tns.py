import json
import re
import time
import traceback
import urllib

import astropy.units as u
import pandas as pd
import requests
import sqlalchemy as sa
from astropy.coordinates import SkyCoord
from astropy.table import Table
from astropy.time import Time

from baselayer.app.env import load_env
from baselayer.log import make_log

from ..models import Instrument
from .cache import Cache, cache_folder
from .calculations import great_circle_distance
from .parse import is_null
from .spectrum_pointing import pointing_offset
from .survey import (
    JWST_TRANSIENT_ID_PATTERN,
    OBJECT_ID_PATTERNS,
    ROMAN_TRANSIENT_ID_PATTERN,
)

env, cfg = load_env()

TNS_URL = cfg.get("app.tns.endpoint")

tns_url_dict = {
    "base": TNS_URL,
    "search": "api/get/search",
    "object": "api/get/object",
    "report": "api/set/bulk-report",
    "file_upload": "api/set/file-upload",
    "report_reply": "api/get/bulk-report-reply",
    "values": "api/get/values",
    "groups": "groups",
}

log = make_log("tns_utils")

tns_values_cache = Cache(
    cache_dir=f"{cache_folder}/tns_values",
    max_age=cfg.get("app.tns.values_cache_hours", 24) * 3600,
)

# IDs here: https://www.wis-tns.org/api/values

TNS_INSTRUMENT_IDS = {
    "alfosc": 41,
    "asas-sn": 195,
    "atlas": [159, 160, 255, 256, 290],
    "dbsp": 1,
    "decam": 172,
    "efosc2": 31,
    "gaia": 163,
    "goodman": 127,
    "goto": [218, 264],
    "goto-s": [265, 266],
    "jwst_nircam": 185,
    "kast": 10,
    "lsst": 287,
    "lsstcomcam": 289,  # Rubin - LSSTComCam (commissioning camera)
    "ngps": 285,
    "ps1": [155, 257],
    "roman": 312,
    "sedm": 149,
    "sprat": 156,
    "tspec": 109,
    "wifes": 115,
    "ztf": 196,
}

TNS_RETRIEVAL_INSTRUMENT_IDS = {
    **TNS_INSTRUMENT_IDS,
    "asas-sn": [153, 154, 191, 192, 195],
    "wfst": 282,
}

TNS_RETRIEVAL_FALLBACKS = {"goto-s": "goto"}

TNS_OTHER_INSTRUMENT_ID = 0


def tns_instrument_id(instrument):
    """The TNS id to report an instrument under.

    An instrument's own ``tns_id`` wins, so an instance can name an instrument
    TNS knows but this mapping does not; the mapping is the default for the
    instruments every instance shares. Neither one leaves the report as Other,
    which TNS displays in place of the telescope and instrument names.

    Parameters
    ----------
    instrument : `skyportal.models.Instrument`
        The instrument that took the observation

    Returns
    -------
    int
        TNS instrument id
    """
    tns_id = getattr(instrument, "tns_id", None)
    if tns_id is not None:
        return tns_id
    return tns_instrument_id_for_name(getattr(instrument, "name", ""))


def tns_instrument_id_for_name(name):
    """The TNS id the mapping gives an instrument name, or the Other id.

    Parameters
    ----------
    name : str
        The instrument's name

    Returns
    -------
    int
        TNS instrument id
    """
    mapped = TNS_INSTRUMENT_IDS.get(str(name or "").lower(), TNS_OTHER_INSTRUMENT_ID)
    return mapped[0] if isinstance(mapped, list) else mapped


TNS_CLASSIFICATION_IDS = {
    "other": 0,
    "supernova": 1,
    "type i": 2,
    "ia": 3,
    "ia-norm": 3,
    "ib": 4,
    "ib-norm": 4,
    "ic": 5,
    "ic-norm": 5,
    "ib/c": 6,
    "ic-bl": 7,
    "ia-ca-rich": 118,
    "ib-ca-rich": 115,
    "ic-ca-rich": 117,
    "ib/c-ca-rich": 116,
    "ca-rich": 115,
    "ibn": 9,
    "type ii": 10,
    "ii-norm": 10,
    "iip": 11,
    "iil": 12,
    "iin": 13,
    "iib": 14,
    "i-faint": 15,
    "i-rapid": 16,
    "slsn-i": 18,
    "ic-slsn": 18,
    "slsn-ii": 19,
    "ii-slsn": 19,
    "slsn-r": 20,
    "afterglow": 23,
    "lbv": 24,
    "ilrt": 25,
    "novae": 26,
    "classical nova": 26,
    "cataclysmic": 27,
    "stellar variable": 28,
    "agn": 29,
    "qso": 31,
    "light-echo": 40,
    "std-spec": 50,
    "gap": 60,
    "gap i": 61,
    "gap ii": 62,
    "lrn": 65,
    "luminous red nova": 65,
    "fbot": 66,
    "kilonova": 70,
    "impostor-sn": 99,
    "ia-pec": 100,
    "ia-00cx": 100,
    "ia-18byg": 100,
    "ia-sc": 102,
    # TNS still labels 102 "SN Ia-SC", the older name for the 03fg-like class.
    "ia-03fg": 102,
    "ia-91bg": 103,
    "ia-91t": 104,
    "ia-99aa": 104,
    "ia-02cx": 105,
    "ia-csm": 106,
    "ib-pec": 107,
    "ic-pec": 108,
    "icn": 109,
    "ibn/icn": 110,
    "ii-pec": 111,
    "iin-pec": 112,
    "tidal disruption event": 120,
    "frb": 130,
    "wolf-rayet": 200,
    "wr-wn": 201,
    "wr-wc": 202,
    "wr-wo": 203,
    "m dwarf": 210,
    "computed-ia": 1003,
    "computed-iip": 1011,
    "computed-iib": 1014,
    "computed-pisn": 1020,
    "computed-iin": 1021,
}

TNS_SPECTRUM_TYPE_IDS = {
    "source": 1,
    "host": 2,
    "host_center": 2,
}
TNS_DEFAULT_SPECTRUM_TYPE_ID = 1


def tns_classification_id(classification):
    """The TNS object type id for a classification name, or None if unmapped."""
    if classification is None:
        return None
    return TNS_CLASSIFICATION_IDS.get(str(classification).strip().lower())


def missing_spectrum_credits(spectrum):
    """The roles a TNS classification report credits that this spectrum leaves empty.

    Needs ``pis``, ``observers``, ``reducers`` and ``instrument`` loaded.
    """
    missing = []
    if not spectrum.pis and not spectrum.instrument.default_observer:
        missing.append("PI")
    if not spectrum.observers and not spectrum.instrument.default_observer:
        missing.append("observers")
    if not spectrum.reducers:
        missing.append("reducers")
    return missing


def auto_report_blocker(spectrum, obj):
    """Why a classification resting on this spectrum cannot go to TNS on its own, or None."""
    if not spectrum.auto_report_to_tns:
        return "spectrum not opted in"
    offset = pointing_offset(spectrum, obj)
    if offset is not None:
        return f"spectrum taken {offset:.1f} degrees away"
    missing = missing_spectrum_credits(spectrum)
    if missing:
        return f"spectrum has no {', '.join(missing)}"
    return None


def tns_spectrum_type_id(spectrum_type):
    """The TNS spectrum type id for a SkyPortal spectrum type."""
    return TNS_SPECTRUM_TYPE_IDS.get(
        str(spectrum_type or "").strip().lower(), TNS_DEFAULT_SPECTRUM_TYPE_ID
    )


TNS_OTHER_FILTER_ID = 0

SNCOSMO_TO_TNSFILTER = {
    "atlasc": 71,
    "atlaso": 72,
    "sdssu": 20,
    "sdssg": 21,
    "sdssr": 22,
    "sdssi": 23,
    "sdssz": 24,
    "desu": 20,
    "desg": 21,
    "desr": 22,
    "desi": 23,
    "desz": 24,
    "desy": 81,
    "gaia::g": 75,
    "gotol": 120,
    "gotor": 121,
    "gotog": 122,
    "gotob": 123,
    "ps1::g": 56,
    "ps1::r": 57,
    "ps1::i": 58,
    "ps1::z": 59,
    "ps1::y": 25,
    "ps1::w": 26,
    "ztfg": 110,
    "ztfr": 111,
    "ztfi": 112,
    "lsstu": 160,
    "lsstg": 161,
    "lsstr": 162,
    "lssti": 163,
    "lsstz": 164,
    "lssty": 165,
    "f062": 180,
    "f087": 181,
    "f106": 182,
    "f129": 183,
    "f158": 184,
    "f184": 185,
    "f213": 186,
    "f146": 187,
    # NIRCam filters that TNS does not list
    **dict.fromkeys(
        (
            "f070w",
            "f090w",
            "f140m",
            "f162m",
            "f250m",
            "f300m",
            "f360m",
            "f430m",
            "f460m",
            "f480m",
        ),
        TNS_OTHER_FILTER_ID,
    ),
    "f115w": 102,
    "f150w": 103,
    "f182m": 108,
    "f200w": 100,
    "f210m": 109,
    "f277w": 104,
    "f335m": 106,
    "f356w": 105,
    "f410m": 107,
    "f444w": 101,
}

WFST_SNCOSMO_TO_TNSFILTER = {
    "sdssu": 151,
    "sdssg": 152,
    "sdssr": 153,
    "sdssi": 154,
    "sdssz": 155,
    "ps1::w": 156,
}

TNSFILTER_TO_SNCOSMO = {
    tns_id: [name for name, i in filters.items() if i == tns_id]
    for filters in (SNCOSMO_TO_TNSFILTER, WFST_SNCOSMO_TO_TNSFILTER)
    for tns_id in filters.values()
    if tns_id != TNS_OTHER_FILTER_ID
}

SURVEYS = {
    "ZTF": {"discovery_data_source_id": 48, "regex": OBJECT_ID_PATTERNS["ZTF"]},
    "DECAM": {"discovery_data_source_id": 88, "regex": OBJECT_ID_PATTERNS["DECAM"]},
    "LSST": {"discovery_data_source_id": 165, "regex": OBJECT_ID_PATTERNS["LSST"]},
    "ROMAN": {
        "discovery_data_source_id": 228,
        "regex": f"{OBJECT_ID_PATTERNS['ROMAN']}|{ROMAN_TRANSIENT_ID_PATTERN}",
    },
    # TNS has no data source for JWST: its transients go under the reporting group.
    "JWST": {
        "discovery_data_source_id": None,
        "regex": f"{OBJECT_ID_PATTERNS['JWST']}|{JWST_TRANSIENT_ID_PATTERN}",
    },
}


def get_tns_object_id_and_data_source_id(obj_id, photometry):
    """Determine the TNS object ID and discovery data source ID for a given input object ID,
    supporting multiple surveys and input formats.

    Parameters
    ----------
    obj_id : str
        The object ID to analyze.
        For Rubin/LSST, accepts various formats:
        - Already correct: LSST-P-DO-<int64>
        - Variant separators: lsst-p-do-<int64>
        - With diaObject prefix: diaObject<int64>, diaObject_<int64>, diaObject-<int64>, diaObject <int64>
        - With LSST prefix: LSST<int64>, LSST_<int64>, LSST-<int64>, LSST <int64>
        - Raw diaObjectId (int64): <digits>
    photometry : list
        The list of photometry entries to check for LSST filters when input is a raw diaObjectId.

    Returns
    -------
    tuple
        A tuple containing the normalized object ID and the discovery data source ID, or (None, None) if the input format is unrecognized.
        Only the data source ID is None for surveys without one on TNS.
    """
    if re.match(SURVEYS["ZTF"]["regex"], obj_id):
        survey = SURVEYS["ZTF"]
    elif re.match(SURVEYS["DECAM"]["regex"], obj_id):
        survey = SURVEYS["DECAM"]
    elif re.match(SURVEYS["ROMAN"]["regex"], obj_id):
        survey = SURVEYS["ROMAN"]
    elif re.match(SURVEYS["JWST"]["regex"], obj_id):
        survey = SURVEYS["JWST"]
    else:  # Accept various input formats for Rubin/LSST object IDs and normalize to the TNS-friendly format
        survey = SURVEYS["LSST"]

        # When the input is just the raw diaObjectId (integer) we need to check the photometry to confirm it's an LSST object
        # TODO: Remove this logic once LSST objects are not using raw diaObjectId as the object ID anymore.
        if re.match(r"^\d+$", obj_id):
            for phot in photometry:
                if phot.filter in {
                    "lsstu",
                    "lsstg",
                    "lsstr",
                    "lssti",
                    "lsstz",
                    "lssty",
                }:
                    return f"LSST-P-DO-{obj_id}", survey["discovery_data_source_id"]

        variants = [
            r"^LSST[-_\s]?(\d+)$",  # LSST + diaObjectId with optional separators
            r"^LSST[-_\s]?P[-_\s]?DO[-_\s]?(\d+)$",  # LSST-P-DO- + diaObjectId with optional separators
            r"^diaObject[-_\s]?(\d+)$",  # diaObject + diaObjectId with optional separators
        ]
        for pattern in variants:
            match = re.match(pattern, obj_id, re.IGNORECASE)
            if match:
                return f"LSST-P-DO-{match.group(1)}", survey["discovery_data_source_id"]

        return None, None
    return obj_id, survey["discovery_data_source_id"]


def get_tns_headers(bot_id, bot_name):
    """Get the headers to use for TNS requests.
    Parameters
    ----------
    bot_id : int
        The ID of the tns bot.
    bot_name : str
        The name of the tns bot.
    Returns
    -------
    dict
        The headers to use for TNS requests.
    """
    return {
        "User-Agent": f'tns_marker{{"tns_id":{bot_id},"type":"bot", "name":"{bot_name}"}}'
    }


def get_tns_url(url_type):
    """Get the TNS URL for the specified type.
    Parameters
    ----------
    url_type : str
        Type of TNS URL to retrieve.
    Returns
    -------
    str
        The TNS URL for the specified type.
    """
    if TNS_URL is None:
        raise ValueError(
            "TNS URL is not configured. Please set 'app.tns.endpoint' in the configuration."
        )
    if url_type not in tns_url_dict:
        raise ValueError(
            "Invalid TNS URL type specified. Valid types are: "
            + ", ".join(tns_url_dict.keys())
        )
    return urllib.parse.urljoin(TNS_URL, tns_url_dict[url_type])


def _tns_request(
    api_key, headers, req_data, url_type="search", max_retries=24, retry_delay=30
):
    """Post a request to TNS with retry logic for rate limiting.

    Parameters
    ----------
    api_key : str
        TNS api key
    headers : dict
        TNS query headers
    req_data : dict
        The request data
    url_type : str
        TNS URL type ("search" or "object")
    max_retries : int
        Maximum number of retries on rate limit (429)
    retry_delay : int
        Seconds to wait between retries

    Returns
    -------
    requests.Response
        The response from the TNS API
    """
    data = {"api_key": api_key, "data": json.dumps(req_data)}
    kwargs = {}
    if url_type == "object":
        kwargs = {"allow_redirects": True, "stream": True, "timeout": 10}
    r = None
    for _ in range(max_retries):
        r = requests.post(get_tns_url(url_type), headers=headers, data=data, **kwargs)
        if r.status_code != 429:
            break
        try:
            content = r.json()
        except Exception:
            content = r.text
        log(
            f"TNS request rate limited: {str(content)}.  Waiting {retry_delay} seconds to try again."
        )
        time.sleep(retry_delay)
    return r


def get_tns_values(refresh_cache=False):
    """Return the TNS lists of groups, instruments, filters and object types, keyed by TNS ID."""
    cached = None if refresh_cache else tns_values_cache["values"]
    if cached is not None:
        return json.loads(cached.read_bytes())

    r = requests.post(
        get_tns_url("values"),
        headers=get_tns_headers(cfg["app.tns.bot_id"], cfg["app.tns.bot_name"]),
        data={"api_key": cfg["app.tns.api_key"]},
        timeout=30,
    )
    r.raise_for_status()
    data = r.json()["data"]
    values = {
        key: data.get(key, {})
        for key in ("groups", "instruments", "filters", "objtypes")
    }
    tns_values_cache["values"] = json.dumps(values).encode()

    hardcoded = {
        "groups": [
            s["discovery_data_source_id"]
            for s in SURVEYS.values()
            if s["discovery_data_source_id"] is not None
        ],
        "instruments": [
            i
            for ids in TNS_INSTRUMENT_IDS.values()
            for i in (ids if isinstance(ids, list) else [ids])
        ],
        "filters": list(SNCOSMO_TO_TNSFILTER.values()),
        "objtypes": list(TNS_CLASSIFICATION_IDS.values()),
    }
    for key, ids in hardcoded.items():
        unknown = sorted({i for i in ids if str(i) not in values[key]})
        if unknown:
            log(f"TNS no longer lists these {key} IDs used by SkyPortal: {unknown}")
    return values


def get_recent_TNS(api_key, headers, public_timestamp, get_data=True):
    """Query the TNS for all public sources posted since a given timestamp.
    Optionally, retrieve full source data (RA/Dec) for each object by querying individual object entries.

    Parameters
    ----------
    api_key : str
        TNS api key
    headers : dict
        TNS query headers
    public_timestamp : str
        Start date in ISO format.
    get_data : bool
        If True, retrieve full source data (RA/Dec) for each object.
    Returns
    -------
    List[dict]
        Source entries of id, ra, and dec.
    """

    req_data = {
        "ra": "",
        "dec": "",
        "radius": "",
        "units": "",
        "objname": "",
        "internal_name": "",
        "public_timestamp": public_timestamp,
        "objid": "",
    }

    r = _tns_request(api_key, headers, req_data, retry_delay=30)

    if r.status_code != 200:
        try:
            content = r.json()
        except Exception:
            content = r.text
        log(f"TNS request failed: {str(content)}.")
        return []
    try:
        json_response = json.loads(r.text)
        reply = json_response["data"]
    except Exception as e:
        traceback.print_exc()
        log(f"TNS request failed: {str(e)}.")
        return []

    sources = []
    log(f"Found {len(reply)} recent sources from TNS since {str(public_timestamp)}")
    for i, obj in enumerate(reply):
        if get_data:
            r = _tns_request(
                api_key,
                headers,
                {"objname": obj["objname"]},
                url_type="object",
                max_retries=5,
                retry_delay=30,
            )
            if r is None or r.status_code == 429:
                raise ValueError("TNS request failed: request rate exceeded.")

            if r.status_code == 200:
                try:
                    source_data = r.json().get("data", {})
                except Exception as e:
                    log(f"Failed to parse TNS response: {str(e)} ({str(r.json())})")
                    source_data = None
                if source_data:
                    sources.append(
                        {
                            "id": obj["objname"],
                            "ra": source_data["radeg"],
                            "dec": source_data["decdeg"],
                        }
                    )
            if i % 10 == 0 and get_data:
                log(f"Fetched data of {i + 1}/{len(reply)} recent TNS sources")
        else:
            sources.append(
                {
                    "id": obj["objname"],
                    "prefix": obj["prefix"],
                }
            )
    return sources


def tns_error_message(status_code):
    if status_code in (401, 403):
        return "TNS refused the API key of this instance"
    if status_code == 429:
        return "TNS is limiting requests, try again in a few minutes"
    if status_code >= 500:
        return "TNS is down"
    return f"TNS answered with error {status_code}"


def tns_designation(tns_name):
    """The year-and-letters part of a TNS name, without its AT or SN prefix."""
    return str(tns_name or "").strip().split(" ")[-1].strip().lower()


def should_replace_tns_name(obj, tns_name, tns_ra, tns_dec):
    """Whether a TNS source supersedes the name already stored on an object.

    Two things win: a TNS source closer to the object than the stored one, and
    the stored source re-designated, which is how an AT becomes an SN once TNS
    accepts a classification for it.
    """
    if obj.tns_name == tns_name:
        return False
    if is_null(obj.tns_name):
        return True

    if (
        isinstance(obj.tns_info, dict)
        and "radeg" in obj.tns_info
        and "decdeg" in obj.tns_info
    ):
        existing_tns_dist = great_circle_distance(
            obj.ra,
            obj.dec,
            float(obj.tns_info["radeg"]),
            float(obj.tns_info["decdeg"]),
        )
        new_tns_dist = great_circle_distance(
            obj.ra, obj.dec, float(tns_ra), float(tns_dec)
        )
        if new_tns_dist < existing_tns_dist:
            return True

    # A prefix only upgrades the name it already belongs to; a farther source
    # takes the object over on distance or leaves it alone.
    return (
        tns_designation(obj.tns_name) == tns_designation(tns_name)
        and not str(obj.tns_name).lower().strip().startswith("sn")
        and "AT" not in str(tns_name)
    )


def get_IAUname(
    api_key, headers, obj_id=None, ra=None, dec=None, radius=2.0, closest=False
):
    """Query TNS for the IAU name of an object by internal name or sky position.
    Parameters
    ----------
    api_key : str
        TNS api key
    headers : dict
        TNS query headers
    obj_id : str
        Object name to search for
    ra : float
        Right ascension of object to search for
    dec : float
        Declination of object to search for
    radius : float
        Radius of object to search for
    closest : bool
        If True, return the closest object within the search radius
        (default is False, which returns the first object found)
    Returns
    -------
    list
        IAU prefix, IAU name
    """
    if obj_id is not None:
        req_data = {
            "ra": "",
            "dec": "",
            "radius": "",
            "units": "",
            "objname": "",
            "objname_exact_match": 0,
            "internal_name": obj_id.replace("_", " "),
            "internal_name_exact_match": 0,
            "objid": "",
        }
    elif ra is not None and dec is not None:
        c = SkyCoord(ra=ra * u.degree, dec=dec * u.degree, frame="icrs")
        req_data = {
            # TNS 500s on astropy's default ~8-decimal coords; cap precision.
            "ra": c.ra.to_string(unit=u.hour, sep=":", pad=True, precision=3),
            "dec": c.dec.to_string(
                unit=u.degree, sep=":", alwayssign=True, pad=True, precision=3
            ),
            "radius": f"{radius}",
            "units": "arcsec",
            "objname": "",
            "objname_exact_match": 0,
            "internal_name": "",
            "internal_name_exact_match": 0,
            "objid": "",
        }
    else:
        raise ValueError("Must define obj_id or ra/dec.")

    r = _tns_request(api_key, headers, req_data, retry_delay=10)

    if r is None:
        raise ValueError(tns_error_message(429))

    if r.status_code != 200:
        log(f"TNS search failed with status {r.status_code}: {r.text}")
        raise ValueError(tns_error_message(r.status_code))

    try:
        reply = r.json().get("data", {})
    except Exception as e:
        log(f"Failed to parse TNS response: {str(e)} ({str(r.json())})")
        reply = []

    if reply:
        prefix, objname = reply[-1]["prefix"], reply[-1]["objname"]
        if closest and len(reply) > 1:
            closest_separation = float(radius)
            for obj in reply:
                r = _tns_request(
                    api_key,
                    headers,
                    {"objname": obj["objname"]},
                    url_type="object",
                    retry_delay=10,
                )

                if r is None or r.status_code != 200:
                    # ignore this object
                    continue

                try:
                    source_data = r.json().get("data", {})
                except Exception:
                    source_data = None
                if source_data:
                    tns_ra, tns_dec = source_data["radeg"], source_data["decdeg"]

                    separation = (
                        great_circle_distance(ra, dec, tns_ra, tns_dec) * 3600
                    )  # arcsec
                    if separation < closest_separation:
                        closest_separation = separation
                        prefix, objname = obj["prefix"], obj["objname"]

        return prefix, objname
    else:
        return None, None


def get_internal_names(api_key, headers, tns_name=None):
    """Query TNS to get internal names of an object

    Parameters
    ----------
    api_key : str
        TNS api key
    headers : dict
        TNS query headers
    tns_name : str
        Name of the object to query TNS for

    Returns
    -------
    list
        Internal names of the object
    """
    r = _tns_request(
        api_key,
        headers,
        {"objname": tns_name},
        url_type="object",
        retry_delay=10,
    )

    if r is None or r.status_code == 429:
        raise ValueError("TNS request failed: request rate exceeded.")

    if r.status_code == 401:
        raise ValueError("Request failed, invalid TNS API key.")
    if r.status_code != 200:
        try:
            content = r.json()
        except Exception:
            content = r.text
        raise ValueError(f"Request failed, {str(content)}.")

    try:
        reply = json.loads(r.text)
        internal_names = reply["data"]["internal_names"]
        # comma separated list of internal names, starting with a comma (so we filter out the first empty string after splitting)
        internal_names = list(filter(None, map(str.strip, internal_names.split(","))))
    except Exception as e:
        raise ValueError(
            f"Failed to parse TNS response to retrieve internal names, {str(e)}"
        )

    return internal_names


def _resolve_tns_instrument(tns_instrument_id, session):
    """Resolve a TNS instrument ID to a local Instrument object.

    Parameters
    ----------
    tns_instrument_id : int
        TNS instrument ID
    session : sqlalchemy.orm.Session
        Database session

    Returns
    -------
    Instrument
        The matching Instrument object
    """
    inst_name = None
    for key, value in TNS_RETRIEVAL_INSTRUMENT_IDS.items():
        if isinstance(value, list):
            if tns_instrument_id in value:
                inst_name = key
                break
        else:
            if tns_instrument_id == value:
                inst_name = key
                break
    if inst_name is None:
        raise ValueError(f"Cannot find TNS ID mapping for {tns_instrument_id}")

    for name in filter(None, [inst_name, TNS_RETRIEVAL_FALLBACKS.get(inst_name)]):
        instrument = session.scalars(
            sa.select(Instrument).where(sa.func.lower(Instrument.name) == name)
        ).first()
        if instrument is not None:
            return instrument
    raise ValueError(f"Cannot find instrument with name {inst_name}")


def read_tns_photometry(photometry, session):
    """Read TNS photometry data

    Parameters
    ----------
    photometry : dict
        TNS photometry data
    session : Session
        Database session

    Returns
    -------
    dict
        Formatted photometry data
    """
    instrument = _resolve_tns_instrument(photometry["instrument"]["id"], session)

    flux_unit = photometry["flux_unit"]
    if not flux_unit["name"] == "ABMag":
        raise ValueError(f"Cannot understand flux_unit name: {flux_unit['name']}")

    tns_filter_id = photometry["filters"]["id"]
    if tns_filter_id not in TNSFILTER_TO_SNCOSMO:
        raise ValueError(f"Cannot find TNS filter ID mapping for {tns_filter_id}")
    filter_names = TNSFILTER_TO_SNCOSMO[tns_filter_id]
    filter_name = next((f for f in filter_names if f in instrument.filters), None)

    if filter_name is None:
        raise ValueError(f"{' or '.join(filter_names)} not in {instrument.name}")

    if is_null(photometry["limflux"]):
        data_out = {
            "mjd": [Time(photometry["jd"], format="jd").mjd],
            "mag": [photometry["flux"]],
            "magerr": [photometry["fluxerr"]]
            if photometry["fluxerr"] not in ["", None]
            else [0.0],
            "limiting_mag": [photometry["flux"]],
            "filter": [filter_name],
            "magsys": ["ab"],
        }
    else:
        data_out = {
            "mjd": [Time(photometry["jd"], format="jd").mjd],
            "mag": None,
            "magerr": None,
            "limiting_mag": [photometry["limflux"]],
            "filter": [filter_name],
            "magsys": ["ab"],
        }

    df = pd.DataFrame.from_dict(data_out)

    return df, instrument.id


def read_tns_spectrum(spectrum, session):
    """Read TNS spectrum data

    Parameters
    ----------
    spectrum : dict
        TNS spectrum data
    session : Session
        Database session

    Returns
    -------
    dict
        Formatted spectrum data
    """
    try:
        tab = Table.read(spectrum["asciifile"], format="ascii")
        tab.rename_column(tab.columns[0].name, "wavelengths")
        tab.rename_column(tab.columns[1].name, "fluxes")
        if len(tab.columns) == 3:
            tab.rename_column(tab.columns[2].name, "errors")
    except Exception:
        tab = Table.read(spectrum["asciifile"], format="fits")

    data = tab.to_pandas().to_dict(orient="list")
    data["observed_at"] = Time(spectrum["jd"], format="jd").datetime
    data["origin"] = "TNS"

    instrument = _resolve_tns_instrument(spectrum["instrument"]["id"], session)
    data["instrument_id"] = instrument.id

    return data
