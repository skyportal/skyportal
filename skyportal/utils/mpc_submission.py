"""ADES PSV for a track, in the form the Minor Planet Center accepts.

Written against the submission that became MPC track BOOM01: 19 ZTF detections
over a 13-day arc, acknowledged 2026-09-24.
"""

import itertools
import re
from datetime import datetime

import requests
from astropy.time import Time

from .http import serialize_requests_response

MPC_SUBMIT_URL = "https://minorplanetcenter.net/submit_psv"
MPC_IDENTIFICATION_URL = (
    "https://minorplanetcenter.net/mpcops/submissions/identifications/"
)
MPC_WAMO_URL = "https://data.minorplanetcenter.net/api/wamo"

MPC_HEADER_FIELDS = (
    "observatory_code",
    "observers",
    "measurers",
    "telescope_name",
    "telescope_design",
    "telescope_aperture",
    "telescope_detector",
)

SUBMISSION_ID = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d+_\w+")

# trkSub, not permID: permID is reserved for the permanent numbers of known
# objects, and the MPC rejects a new track that claims one.
COLUMNS = ("trkSub", "mode", "stn", "obsTime", "ra", "dec", "astCat", "mag", "band")

# A JD rounded to 5 decimals is only good to 0.86 s, which for a mover is a real
# astrometric error. Submit from the alert's own jd.
MIN_JD_DECIMALS = 6

SUBMISSION_TYPE_FIELDS = {
    "regular": {},
    "neo_candidate": {"ack": "NEO CANDIDATE", "obj_type": "NEO"},
    "new_comet": {"ack": "NEW COMET"},
}

BASE62 = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"

# Not a valid trkSub, so the MPC refuses a preview sent by hand.
UNNAMED_TRK_SUB = "ZTF????"

NIGHT_GAP_DAYS = 0.5


class NotSubmittable(Exception):
    """The track cannot be written as a submission, with the reason."""


def next_trk_sub(taken):
    """The first base-62 ZTFxxxx name not in ``taken``, from ZTF2000 on, clear of
    the ZTF1xxx the ZTF asteroid pipeline has filed."""
    for number in itertools.count(2 * 62**3):
        digits = ""
        while number:
            number, rem = divmod(number, 62)
            digits = BASE62[rem] + digits
        if f"ZTF{digits}" not in taken:
            return f"ZTF{digits}"


def nights(items, day=float):
    """``items`` in time order, split wherever ``day`` jumps by more than half a day."""
    groups = []
    for item in sorted(items, key=day):
        if groups and day(item) - day(groups[-1][-1]) <= NIGHT_GAP_DAYS:
            groups[-1].append(item)
        else:
            groups.append([item])
    return groups


def identification_refusal(groups, day=float):
    """Why the MPC would refuse to link these nights as one new object, else None."""
    if len(groups) < 3:
        return "fewer than 3 nights"
    arc = day(groups[-1][-1]) - day(groups[0][0])
    if arc < 3:
        return "arc shorter than 3 days"
    if len(groups) == 3 and arc > 15:
        return "3 nights over more than 15 days"
    if len(groups[0]) < 2 or len(groups[-1]) < 2:
        return "starts or ends with a single detection"
    return None


def itf_outlook(jds):
    """None when the MPC links the nights itself, which takes three nights of two
    detections; else whether Fritz can link them once they are in the ITF."""
    groups = nights(jds)
    if sum(len(group) >= 2 for group in groups) >= 3:
        return None
    return {"identification_refusal": identification_refusal(groups)}


def obs_time(jd):
    """A detection's JD as the ADES UTC timestamp, to milliseconds."""
    return Time(float(jd), format="jd", scale="utc").isot + "Z"


def _names(names):
    return [f"! name {name.strip()}" for name in names.split(",") if name.strip()]


def _header(observatory, telescope, submitter, observers, measurers):
    lines = [
        "# version=2022",
        "# observatory",
        f"! mpcCode {observatory['mpc_code']}",
        "# submitter",
        f"! name {submitter}",
        "# observers",
        *_names(observers),
        "# measurers",
        *_names(measurers),
        "# telescope",
        f"! name {telescope['name']}",
        f"! design {telescope['design']}",
        f"! aperture {telescope['aperture']}",
        f"! detector {telescope['detector']}",
    ]
    return lines


def psv_submission(
    detections,
    track_id,
    observatory,
    telescope,
    submitter,
    observers,
    measurers,
    astrometric_catalog="Gaia3",
    mode="CCD",
):
    """The track as an ADES PSV document.

    Refuses a detection whose JD is too coarse to timestamp, rather than
    submitting astrometry with a timing error nobody can see in the output.
    """
    rows = sorted(detections, key=lambda d: d["jd"])
    if not rows:
        raise NotSubmittable("a submission needs at least one detection")

    for row in rows:
        for field in ("jd", "ra", "dec"):
            if row.get(field) is None:
                raise NotSubmittable(f"detection is missing {field}")
        if len(str(float(row["jd"])).split(".")[-1]) < MIN_JD_DECIMALS:
            raise NotSubmittable(
                f"jd {row['jd']} is rounded past {MIN_JD_DECIMALS} decimals, "
                "which cannot be timestamped to better than a second"
            )

    lines = _header(observatory, telescope, submitter, observers, measurers)
    lines.append("|".join(COLUMNS))
    for row in rows:
        mag = "" if row.get("mag") is None else f"{float(row['mag']):.2f}"
        lines.append(
            "|".join(
                [
                    track_id,
                    mode,
                    observatory["mpc_code"],
                    obs_time(row["jd"]),
                    f"{float(row['ra']):.6f}",
                    f"{float(row['dec']):+.6f}",
                    astrometric_catalog,
                    mag,
                    row.get("band") or "",
                ]
            )
        )
    return "\n".join(lines) + "\n"


def service_submitters(sharing_service):
    """The names a sharing service files under by default, in order."""
    names = (sharing_service.mpc_altdata or {}).get("submitters") or ""
    return [name.strip() for name in names.split(",") if name.strip()]


def default_submitter(user, sharing_service=None):
    """The service's first submitter, else the user's name as the MPC writes it: "Q. Ye"."""
    if sharing_service is not None and (names := service_submitters(sharing_service)):
        return names[0]
    if user.first_name and user.last_name:
        return f"{user.first_name[0]}. {user.last_name}"
    return user.username


def track_psv(track, survey, sharing_service, submitter, exclude_candids=()):
    """A broker's track as the PSV the sharing service files under ``submitter``."""
    header = sharing_service.mpc_altdata or {}
    missing = [field for field in MPC_HEADER_FIELDS if not header.get(field)]
    if missing:
        raise NotSubmittable(
            f"sharing service {sharing_service.name} is missing MPC {', '.join(missing)}"
        )
    excluded = {str(candid) for candid in exclude_candids}
    return psv_submission(
        [
            {**d, "jd": d["obs_jd"]}
            for d in track["detections"]
            if str(d.get("candid")) not in excluded
        ],
        UNNAMED_TRK_SUB if survey == "ZTF" else track["id"],
        observatory={"mpc_code": header["observatory_code"]},
        telescope={
            "name": header["telescope_name"],
            "design": header["telescope_design"],
            "aperture": header["telescope_aperture"],
            "detector": header["telescope_detector"],
        },
        submitter=submitter,
        observers=header["observers"],
        measurers=header["measurers"],
    )


def ack_email(user, sharing_service):
    """Where the MPC sends its acknowledgement: the submitter, else the service."""
    email = user.contact_email or (sharing_service.mpc_altdata or {}).get("ack_email")
    if not email:
        raise NotSubmittable(
            "No address for the MPC acknowledgement: set a contact email on "
            "your profile or an ack_email on the sharing service"
        )
    return email


def submit_to_mpc(submission_request, sharing_service, user, session):
    """File a queued PSV with the MPC, or with its test endpoint when testing."""
    payload = submission_request.mpc_payload
    url = MPC_SUBMIT_URL + ("_test" if sharing_service.testing else "")
    response = requests.post(
        url,
        data={
            "ack": payload["track_id"],
            "ac2": ack_email(user, sharing_service),
            **SUBMISSION_TYPE_FIELDS[payload.get("submission_type", "regular")],
        },
        files={"source": payload["psv"].encode()},
        timeout=120,
    )
    submission_request.mpc_response = serialize_requests_response(response)
    found = SUBMISSION_ID.search(response.text)
    if not response.ok or found is None:
        submission_request.mpc_status = (
            f"Error: the MPC returned {response.status_code} with no submission "
            f"ID: {response.text.strip()[:300]}"
        )
    else:
        submission_request.mpc_submission_id = found.group(0)
        submission_request.mpc_status = (
            "test submission" if sharing_service.testing else "submitted"
        )
    session.commit()


def wamo(submission_ids):
    """The MPC's outcome for every observation of these submissions, by submission ID."""
    response = requests.get(MPC_WAMO_URL, json=list(submission_ids), timeout=120)
    response.raise_for_status()
    found = {}
    for entry in response.json().get("found") or []:
        found.update(entry)
    return found


def _psv_observations(psv):
    """trkSub, obsTime and stn of every observation of an ADES PSV document."""
    header, *rows = (
        [field.strip() for field in line.split("|")]
        for line in psv.splitlines()
        if line.strip() and line[0] not in "#!"
    )
    columns = [header.index(name) for name in ("trkSub", "obsTime", "stn")]
    return [[row[i] for i in columns] for row in rows]


def _psv_day(observation):
    return datetime.fromisoformat(observation[1]).timestamp() / 86400


def submit_identification(submission_request, sharing_service, user, observations):
    """Link a submission's ITF tracklets as one new object when the MPC would accept it.

    False while the MPC has not placed every observation yet.
    """
    designations = sorted(
        {
            o["iau_desig"]
            for o in observations
            if o["status"] in ("p", "P") and o["iau_desig"]
        }
    )
    if designations:
        submission_request.mpc_identification_status = (
            f"identified as {', '.join(designations)}"
        )
        return True
    if not observations or {o["status"] for o in observations} - {"I", "U"}:
        return False

    groups = nights(_psv_observations(submission_request.mpc_payload["psv"]), _psv_day)
    if refusal := identification_refusal(groups, _psv_day):
        submission_request.mpc_identification_status = f"not linkable: {refusal}"
        return True

    payload = {
        "header": {
            "name": submission_request.custom_publishing_string,
            "email": ack_email(user, sharing_service),
            "comment": f"{submission_request.mpc_payload['track_id']} REPLY_EMAIL",
        },
        "links": {
            "link_0": {
                "trksubs": [
                    [trk_sub, obs_time[:19] + "Z", stn]
                    for trk_sub, obs_time, stn in (group[0] for group in groups)
                ]
            }
        },
    }
    response = requests.get(MPC_IDENTIFICATION_URL, json=payload, timeout=120)
    submission_request.mpc_identification = {
        "payload": payload,
        "response": serialize_requests_response(response),
    }
    submission_request.mpc_identification_status = (
        "identification sent"
        if response.ok
        else f"Error: the MPC returned {response.status_code}: "
        f"{response.text.strip()[:300]}"
    )
    return True
