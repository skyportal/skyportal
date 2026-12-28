"""Crossmatch broker alerts against active GCN localizations.

For every GCN event still inside its active window, ask each configured broker
for alerts near the event's localization, keep the ones genuinely inside the
credible region, raise them as candidates to scan, and annotate them with how
they relate to the event (time offset, angular separation).

A match is a suggestion, not a conclusion, so nothing is saved as a Source: the
candidate appears on the scanning page and becomes a Source only when a human
saves it.

This replaces the standalone ep-ztf-xmatch service, which did the same for
Einstein Probe against Kowalski only. Nothing here is EP-specific: it works for
any GcnEvent whose localization can be bounded and any broker implementing
``query_alerts`` (BOOM, Babamul, ALeRCE, Fink, Lasair, ...).

Two invariants matter and are easy to get wrong:

* Annotations inherit the *event's* groups, so the link between an object and a
  restricted event stays as restricted as the event. Note the Candidate itself
  is visible to the configured filter's group, so point ``filter_id`` at a
  filter whose group matches the audience for the events being crossmatched.
* The broker is queried with a bounding cone, which over-selects; membership is
  then decided by an exact containment check. The cone is never the answer.

The logic lives here rather than in the service module so it can be imported and
tested without the service's ``init_db`` side effect rebinding the session.
Configuration is passed in explicitly for the same reason.
"""

import json
import math
import re
import traceback
from datetime import datetime, timedelta
from itertools import batched

import arrow
import healpy
import numpy as np
import sqlalchemy as sa
from astropy.time import Time
from sqlalchemy.dialects.postgresql import JSONB, JSONPATH
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import selectinload, undefer
from sqlalchemy.orm.attributes import flag_modified

from baselayer.app import models
from baselayer.log import make_log
from skyportal.broker_apis._save import save_object_photometry
from skyportal.broker_apis.interface import survey_permissions
from skyportal.models import (
    Annotation,
    Broker,
    Candidate,
    Filter,
    GcnAssociationRule,
    GcnEvent,
    GcnEventAssociation,
    GcnEventCrossmatchState,
    GcnEventObj,
    GcnNotice,
    Group,
    Localization,
    Obj,
    User,
)
from skyportal.models.gcn import gcn_crossmatch_alert_associations
from skyportal.utils.crossmatch import (
    DEFAULT_CUMPROB,
    cone_from_localization_name,
    credible_levels_in_localization,
    equatorial_to_galactic,
    great_circle_distance,
    localization_moc,
    moc_ascii,
    search_cone,
    skymap_consistency,
    skymap_overlap_integral,
)
from skyportal.utils.jpl_sbident import (
    enqueue_identification,
    obscode_for_survey,
)
from skyportal.utils.naive_datetime import utcnow_naive
from skyportal.utils.notifications import post_notification_in_background

log = make_log("gcn_crossmatch")

DEFAULTS = {
    "max_event_age": 31.0,
    "recheck_interval_minutes": 60.0,
    "delta_t_before": 1.0,
    "delta_t_after": 31.0,
    "max_radius_deg": 5.0,
    "skip_radius_deg": None,
    "credible_level": 90,
    "cumprob": DEFAULT_CUMPROB,
    # Per-filter cut on a match's credible level. None keeps all of cumprob.
    "max_credible_level": None,
    # A wide localization returns far more than a cone: the widest Fermi GBM
    # region measured here yields a few hundred alerts a slice after the quality
    # cuts, and truncation here is silent, so leave headroom.
    "max_alerts": 10000,
    # Which end of the window survives truncation at max_alerts. A counterpart
    # search wants the alerts nearest the trigger, so those filters set
    # "Ascending"; the default keeps the newest, as a live event feed wants.
    "sort_order": "Descending",
    # A GRB counterpart's first detection follows the trigger and its light
    # curve is short. Both are relative to the event, so they cannot live in the
    # broker-side filter, which is the same pipeline for every event. None
    # leaves the history unconstrained.
    "max_days_to_first_detection": None,
    "max_detection_span_days": None,
    # Epochs required before an alert is a counterpart worth showing. Forced
    # photometry can supply them, so this is not ndethist alone. None leaves the
    # count to the broker-side filter.
    "min_detections": None,
    # Notice types whose localizations this filter ignores. Fermi reports a
    # flight position within seconds and a ground position later, and the ground
    # position supersedes it: the flight one is tens of degrees across, so a
    # match against it can sit far outside the burst's real position. Listing a
    # type here drops it even when no refined one arrives, so an event that only
    # ever has that type is not searched at all.
    "exclude_notice_types": None,
    # One-shot search of the window before the event, to spot positions that
    # were already active and so cannot be counterparts.
    "archival": True,
    "archival_days": 31.0,
    # How long to leave a broker alone after it answers 429. Lasair's quota is
    # hourly, so anything shorter just spends the next window's allowance.
    "rate_limit_backoff_minutes": 60.0,
    # Overlap with the previous search, for alerts the broker made queryable late.
    "requery_overlap_days": 1.0,
}

ANNOTATION_ORIGIN = "GCN-crossmatch"

SKYMAP_COLUMNS = ["uniq", "probdensity", "distmu", "distsigma", "distnorm", "contour"]

# A superset of same_event: a dateobs not in isoformat()'s shape is left to it.
EVENT_ENTRY_PATH = (
    '$.* ? (@.dateobs == $iso || @.dateobs == $iso_us || @.dateobs.type() == "number"'
    ' || (@.dateobs.type() == "string" && !(@.dateobs like_regex'
    ' "^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}([.][0-9]{6})?$")))'
)

# Brokers rate-limit per account, not per query, so a 429 means every later call
# this window fails too -- and the quota is shared with the rest of the app, so
# retrying also starves interactive users. Park the whole broker rather than
# burning the remaining allowance one event at a time. Held in memory: a restart
# retrying once is harmless, and it keeps this off the state table.
_rate_limited_until: dict = {}


# Filter configuration changes rarely, so reporting it every cycle is noise --
# but never reporting it hides a misconfiguration. Log only when it changes.
_last_filter_report: dict = {}

# When the last association pass started; in memory, so a restart runs a full one.
_association_pass: dict = {"since": None}

_applied_windows: dict = {}


def report_once(key, message):
    """Log `message` only when it differs from the last one for `key`."""
    if _last_filter_report.get(key) == message:
        return
    _last_filter_report[key] = message
    log(message)


def rate_limited_until(broker_id):
    """When this broker's backoff expires, or None if it is not backed off."""
    until = _rate_limited_until.get(broker_id)
    if until is None:
        return None
    if utcnow_naive() >= until:
        del _rate_limited_until[broker_id]
        return None
    return until


def note_rate_limited(broker_id, minutes):
    until = utcnow_naive() + timedelta(minutes=float(minutes))
    _rate_limited_until[broker_id] = until
    return until


def is_rate_limited(error):
    """True for a broker refusing on quota (HTTP 429)."""
    return getattr(getattr(error, "response", None), "status_code", None) == 429


def conf(config, key):
    """Read a crossmatch setting, falling back to the documented default."""
    return (config or {}).get(key, DEFAULTS[key])


def requeue_crossmatch_for_filter(session, filter_id, config=None):
    """Re-search still-active events after a filter's definition changes.

    A crossmatch state records how far it has got, and a window that has been
    searched in full is never searched again: that is right while the filter
    holds still, and wrong the moment someone edits it. Broadening a filter
    would otherwise leave every event it had already passed over untouched, so
    the new cuts would only ever apply to events still to come.

    Only events inside ``max_event_age`` are reset, because older ones are no
    longer polled at all; the cost is the same as enabling the filter today.
    ``config`` is the instance's ``gcn_crossmatch`` settings, passed in rather
    than read here, as everything else in this module is.

    Returns the number of states requeued.
    """
    from ..models import GcnEvent, GcnEventCrossmatchState

    cutoff = utcnow_naive() - timedelta(days=float(conf(config, "max_event_age")))
    with session.begin_nested():
        result = session.execute(
            sa.update(GcnEventCrossmatchState)
            .where(
                GcnEventCrossmatchState.filter_id == int(filter_id),
                GcnEventCrossmatchState.gcnevent_id.in_(
                    sa.select(GcnEvent.id).where(GcnEvent.dateobs >= cutoff)
                ),
            )
            .values(
                status="pending",
                last_queried=None,
                last_alert_jd=None,
                archival_done=False,
                error=None,
                n_matches=0,
            )
        )
    if result.rowcount:
        log(
            f"Requeued {result.rowcount} crossmatch state(s) for filter "
            f"{filter_id} after its definition changed"
        )
    return result.rowcount


CROSSMATCH_ALTDATA_KEY = "gcn_crossmatch"


def filter_settings(filter_, config):
    """Crossmatch settings for one filter: global config, then its overrides.

    A filter is the unit of configuration -- it already names a broker, a stream
    (hence survey and programids) and the group that sees the candidates -- so
    per-survey differences (LSST's cadence and depth are not ZTF's) belong here
    rather than in one global block.
    """
    overrides = (filter_.altdata or {}).get(CROSSMATCH_ALTDATA_KEY) or {}
    merged = dict(config or {})
    merged.update({k: v for k, v in overrides.items() if k != "enabled"})
    return merged


def crossmatch_enabled(filter_):
    return bool(
        ((filter_.altdata or {}).get(CROSSMATCH_ALTDATA_KEY) or {}).get("enabled")
    )


def association_detection(filter_):
    settings = (filter_.altdata or {}).get(CROSSMATCH_ALTDATA_KEY) or {}
    return settings.get("associate_on_detection") if settings.get("enabled") else None


def valid_association_detection(detection):
    if not isinstance(detection, dict):
        return False
    field, number = detection.get("field"), detection.get("number")
    window = detection.get("first_point_window_days")
    return (
        isinstance(field, str)
        and re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*(\.[A-Za-z_][A-Za-z_0-9]*)*", field)
        is not None
        and type(number) is int
        and 0 < number <= 2**31 - 1
        and (
            window is None
            or (
                isinstance(window, list)
                and len(window) == 2
                and all(
                    isinstance(v, int | float) and not isinstance(v, bool)
                    for v in window
                )
                and window[0] <= window[1]
            )
        )
    )


def event_matches(filter_, event, localization):
    """Whether this filter should be run against this event.

    Uses the same ``filters`` shape as DefaultGcnTag and the default
    observation-plan/follow-up requests: an absent or empty list means "no
    restriction", otherwise the event must match at least one listed value.
    Lets one filter serve only EP events while another serves GRBs.
    """
    filters = ((filter_.altdata or {}).get(CROSSMATCH_ALTDATA_KEY) or {}).get(
        "filters"
    ) or {}

    wanted = filters.get("gcn_tags") or []
    if wanted and not any(tag in (event.tags or []) for tag in wanted):
        return False

    wanted = filters.get("localization_tags") or []
    if wanted:
        tags = [t.text for t in (localization.tags or [])]
        if not any(tag in tags for tag in wanted):
            return False

    return True


_GRACEID_RE = re.compile(r"^(?:M?S)\d{6}[a-z]+$")


def _event_graceid(event):
    """Extract an LVK GraceDB ID from ``event.aliases`` or ``event.trigger_id``
    without triggering a lazy load of ``event.gcn_notices``."""
    for alias in getattr(event, "aliases", None) or ():
        if not isinstance(alias, str) or "#" not in alias:
            continue
        prefix, value = alias.split("#", 1)
        if prefix.upper() in ("IGWN", "LVC", "LVK", "GRACEDB") and value:
            return value
    trigger_id = getattr(event, "trigger_id", None)
    if isinstance(trigger_id, str) and _GRACEID_RE.match(trigger_id):
        return trigger_id
    return None


def filter_survey(filter_):
    """Survey a filter covers, from its stream's collection (ZTF_alerts -> ZTF)."""
    collection = ((filter_.stream.altdata or {}) if filter_.stream else {}).get(
        "collection"
    )
    return str(collection).split("_")[0].upper() if collection else None


def alert_position(alert):
    """(ra, dec) for a broker alert, tolerating the common payload shapes."""
    for container in (alert, alert.get("candidate") or {}):
        if not isinstance(container, dict):
            continue
        ra, dec = container.get("ra"), container.get("dec")
        if ra is not None and dec is not None:
            return float(ra), float(dec)

    # BOOM's raw alert documents carry the position only as GeoJSON, with
    # longitude shifted into [-180, 180]; pipeline results are raw documents,
    # unlike cone_search results which are decorated with ra/dec.
    coords = ((alert.get("coordinates") or {}).get("radec_geojson") or {}).get(
        "coordinates"
    )
    if isinstance(coords, (list, tuple)) and len(coords) == 2:
        return float(coords[0]) + 180.0, float(coords[1])
    return None


POSITION_FIELD = "coordinates.radec_geojson"
JD_FIELD = "candidate.jd"
NDETHIST_FIELD = "candidate.ndethist"
FP_HISTS_FIELD = "fp_hists"
AUX_FIELDS = (
    "prv_candidates",
    "prv_nondetections",
    "fp_hists",
    "cross_matches",
    "host_galaxy",
    "aliases",
)
MATCH_PROJECTION = {"$project": {"objectId": 1, "candidate": 1, "coordinates": 1}}


def _overlaps(key, field):
    return key == field or field.startswith(f"{key}.") or key.startswith(f"{field}.")


def _reads(value, field):
    if isinstance(value, dict):
        return any(_reads(k, field) or _reads(v, field) for k, v in value.items())
    if isinstance(value, list):
        return any(_reads(item, field) for item in value)
    if isinstance(value, str):
        path = value.strip().removeprefix("$")
        return path == field or path.startswith(f"{field}.")
    return False


def first_aux_stage(pipeline):
    return next(
        (
            i
            for i, stage in enumerate(pipeline or [])
            if any(_reads(stage, field) for field in AUX_FIELDS)
        ),
        None,
    )


def with_fields_projected(pipeline, fields):
    patched = []
    for stage in pipeline or []:
        spec = stage.get("$project") if isinstance(stage, dict) else None
        if not isinstance(spec, dict) or not spec:
            patched.append(stage)
            continue
        if all(not value for value in spec.values()):
            kept = {
                k: v
                for k, v in spec.items()
                if not any(_overlaps(k, field) for field in fields)
            }
            if kept:
                patched.append({**stage, "$project": kept})
            continue
        spec = {
            k: v
            for k, v in spec.items()
            if not any(k.startswith(f"{field}.") for field in fields)
        }
        missing = {
            field: 1
            for field in fields
            if not any(_overlaps(key, field) for key in spec)
        }
        patched.append({**stage, "$project": {**spec, **missing}})
    return patched


def alert_jd(alert):
    """Detection JD for a broker alert, or None."""
    for container in (alert, alert.get("candidate") or {}):
        if not isinstance(container, dict):
            continue
        for key in ("jd", "mjd"):
            value = container.get(key)
            if value is not None:
                return float(value) + (2400000.5 if key == "mjd" else 0.0)
    return None


def alert_object_id(alert):
    for key in ("objectId", "object_id", "objectid", "oid"):
        value = alert.get(key)
        if value:
            return str(value)
    return None


# Alert fields carried onto the annotation, as (annotation key, candidate key).
ALERT_ANNOTATION_FIELDS = (
    ("drb", "drb"),
    ("sgscore", "sgscore1"),
    ("distpsnr", "distpsnr1"),
    ("ssdistnr", "ssdistnr"),
    ("ssmagnr", "ssmagnr"),
    ("ndethist", "ndethist"),
)


def _candidate(alert):
    candidate = alert.get("candidate")
    return candidate if isinstance(candidate, dict) else {}


def build_annotation_data(
    event_jd,
    ra0,
    dec0,
    radius_deg,
    alert,
    archival=False,
    distance_at=None,
    credible_level=None,
    association_position=None,
):
    """Event-relative and alert-quality values for one matched alert.

    Mirrors ep_fritz.py's annotation, so the same columns are available for
    sorting. Its ``ep_mjd`` is ``event_mjd`` here, nothing being EP-specific.
    """
    data = {}
    jd = alert_jd(alert)
    if jd is not None and event_jd is not None:
        data["delta_t"] = round(jd - event_jd, 4)

    if credible_level is not None:
        data["credible_level"] = credible_level

    position = association_position or alert_position(alert)
    if position is not None:
        # A region search has no centre to measure from, so the distance fields
        # are omitted rather than filled with a number that means nothing. Key
        # absence is what a scanner filter already treats as "not applicable".
        if ra0 is not None and dec0 is not None:
            separation = float(great_circle_distance(ra0, dec0, *position))
            data["distance_arcmin"] = round(separation * 60.0, 4)
            if radius_deg:
                data["distance_ratio"] = round(separation / radius_deg, 4)
        gal_lat, gal_long = equatorial_to_galactic(*position)
        data["gal_lat"] = round(float(gal_lat), 4)
        data["gal_long"] = round(float(gal_long), 4)

    candidate = _candidate(alert)
    for key, source in ALERT_ANNOTATION_FIELDS:
        value = candidate.get(source)
        if value is not None:
            data[key] = round(value, 4) if isinstance(value, float) else value

    # days since the object's first detection: separates a months-old variable
    # from a genuinely new transient
    jdstarthist = candidate.get("jdstarthist")
    if jd is not None and jdstarthist is not None:
        data["age"] = round(jd - float(jdstarthist), 4)

    # For a 3D (GW) skymap, what distance the event implies *here*. Recorded
    # rather than cut on: an alert rarely has a host redshift at discovery, so
    # this is for a scanner to compare against once one is known.
    if distance_at is not None and position is not None:
        distance = distance_at(*position)
        if distance is not None:
            data["dist_mean"], data["dist_std"] = (
                round(distance[0], 2),
                round(distance[1], 2),
            )

    if event_jd is not None:
        data["event_mjd"] = round(event_jd - 2400000.5, 6)

    # An archival match means the position was already active before the event,
    # so it cannot be a counterpart. Recorded as its own flag rather than as the
    # window this entry came from, because the annotation is keyed per event: a
    # later contemporaneous match would otherwise overwrite the very fact that
    # rules the candidate out.
    if archival:
        data["prior_activity"] = True
    return data


def describes_later_alert(payload, existing):
    """Whether `payload` is from a later alert than the entry already stored.

    An object can match one event on many alerts, and the broker returns them
    newest first, so writing each in turn left the oldest as the last word: a
    source whose latest alert was 1.8 days before an EP trigger was annotated
    at -30.7, from an archival match a month earlier. Scanners read delta_t as
    the latest alert's offset from the trigger, and were reading the earliest.

    delta_t is alert_jd - event_jd and the event is fixed within a key, so
    comparing it compares the alerts. An entry that carries no delta_t says
    nothing about when it was, and loses to one that does.
    """
    if not existing:
        return True
    later, earlier = payload.get("delta_t"), existing.get("delta_t")
    if later is None:
        return False
    if earlier is None:
        return True
    return later > earlier


async def already_matched(session, user_id, obj_id, filter_id, event_key, event_jd, jd):
    raised = await session.scalar(
        sa.select(Candidate.id)
        .where(
            Candidate.obj_id == obj_id,
            Candidate.filter_id == filter_id,
            Candidate.uploader_id == user_id,
            Candidate.passed_at == Time(jd, format="jd").datetime,
        )
        .limit(1)
    )
    if raised is None:
        return False
    data = await session.scalar(
        sa.select(Annotation.data).where(
            Annotation.obj_id == obj_id, Annotation.origin == ANNOTATION_ORIGIN
        )
    )
    delta_t = ((data or {}).get(event_key) or {}).get("delta_t")
    return delta_t is not None and delta_t >= round(jd - event_jd, 4)


async def annotate_match(
    session, user, obj_id, event_key, event_dateobs, group_ids, data
):
    """Attach (or refresh) this event's entry on an object's crossmatch annotation.

    One object can fall inside several events' localizations, so the annotation
    is keyed by event name within a single origin rather than one annotation per
    event -- the same shape ep_fritz.py used.
    """
    if not data:
        return False

    annotation = await session.scalar(
        Annotation.select(user, mode="update").where(
            Annotation.obj_id == obj_id, Annotation.origin == ANNOTATION_ORIGIN
        )
    )
    payload = dict(data)
    payload["dateobs"] = event_dateobs.isoformat()

    if annotation is None:
        annotation = Annotation(
            obj_id=obj_id,
            origin=ANNOTATION_ORIGIN,
            data={event_key: payload},
            author_id=user.id,
        )
        annotation.groups = (
            await session.scalars(sa.select(Group).where(Group.id.in_(group_ids)))
        ).all()
        session.add(annotation)
        return True
    else:
        merged = dict(annotation.data or {})
        existing = merged.get(event_key) or {}
        # Sticky: an archival match showing the object was active before the
        # trigger stays true however many alerts follow it.
        if existing.get("prior_activity") or payload.get("prior_activity"):
            payload["prior_activity"] = True
        later = describes_later_alert(payload, existing)
        if later:
            merged[event_key] = payload
        elif payload.get("prior_activity") and not existing.get("prior_activity"):
            # The older alert owns nothing here but what it proves.
            merged[event_key] = {**existing, "prior_activity": True}
        else:
            return False
        annotation.data = merged
        flag_modified(annotation, "data")
        return later


async def ensure_candidate(
    session, user, alert, obj_id, filter_id, survey=None, association_position=None
):
    """Create the Obj (if new) and a Candidate for it, without saving a Source.

    A match is something for a human to scan, not something already accepted:
    the Obj and Candidate make it appear on the scanning page, and it only
    becomes a Source once someone saves it. Photometry is ingested separately
    (see ``ingest_match_photometry``) -- a light curve is what a scanner judges
    the candidate on, and it implies no acceptance.

    Returns True if a candidate now exists for this (obj, filter, epoch).
    """
    candidate = _candidate(alert)
    position = association_position or alert_position(alert)

    obj = await session.scalar(sa.select(Obj).where(Obj.id == obj_id))
    if obj is None:
        if position is None:
            log(f"Cannot create {obj_id}: alert carries no position")
            return False
        obj = Obj(
            id=obj_id,
            ra=position[0],
            dec=position[1],
            ra_dis=position[0],
            dec_dis=position[1],
            score=candidate.get("drb"),
            origin=survey,
        )
        session.add(obj)
        await session.flush()

    if filter_id is None:
        # Nothing to scan against. The annotation is still written, so the
        # match is not lost, but it will not appear on a scanning page.
        return False

    jd = alert_jd(alert)
    passed_at = Time(jd, format="jd").datetime if jd is not None else utcnow_naive()

    existing = await session.scalar(
        sa.select(Candidate).where(
            Candidate.obj_id == obj_id,
            Candidate.filter_id == int(filter_id),
            Candidate.passed_at == passed_at,
        )
    )
    if existing is not None:
        return True

    session.add(
        Candidate(
            obj_id=obj_id,
            filter_id=int(filter_id),
            passing_alert_id=candidate.get("candid") or alert.get("candid"),
            passed_at=passed_at,
            uploader_id=user.id,
        )
    )
    return True


def match_cutouts(broker, data, session, survey, permissions):
    """The alert's science/template/difference cutouts, or None.

    ``get_cutouts`` is keyed by candid, not object id, so it needs the alert
    fetched for the photometry. Failing here only costs the thumbnails, so it
    stays separate from the light curve.
    """
    if not broker.broker_class.implements().get("get_cutouts"):
        return None
    candid = data.get("candid") or (data.get("candidate") or {}).get("candid")
    if candid is None:
        return None
    try:
        cutouts = broker.broker_class.get_cutouts(
            broker, candid, session, survey=survey, permissions=permissions
        )
        if isinstance(cutouts, list):
            cutouts = cutouts[0] if cutouts else None
        return cutouts or None
    except Exception as e:
        log(f"No cutouts for {data.get('objectId')}: {e}")
        return None


async def ingest_match_photometry(
    session, user, broker, obj_id, survey, permissions, group_ids=None
):
    """Ingest the matched object's light curve and cutouts, so a scanner has
    something to judge it on.

    The crossmatch query projects only enough of each alert to place it in space
    and time -- no detection history -- so the full object is refetched here.
    Photometry only: the obj is a candidate awaiting review, not a Source.

    ``permissions`` must be the same stream scope the alert query ran under.
    Brokers fail closed on it -- BOOM reads the accessible programids straight
    out of it -- so omitting it matches nothing instead of raising.

    ``group_ids`` are the groups that scan the candidate. A scanner may belong
    to the filter's group without being a member of the photometry's stream, so
    the points are shared with those groups too.

    Best effort. A broker that cannot serve the history, or an object it no
    longer has, must not cost us the match itself.
    """
    if not broker.broker_class.implements().get("get_alert"):
        return False
    try:
        data = broker.broker_class.get_alert(
            broker, obj_id, session, survey=survey, permissions=permissions
        )
        # get_alert may hand back the raw pipeline result rather than one object
        if isinstance(data, list):
            data = data[0] if data else None
        if not data:
            log(f"No photometry for {obj_id}: {broker.name} returned no alert")
            return False
        cutouts = match_cutouts(broker, data, session, survey, permissions)
        await save_object_photometry(
            data, survey, session, user, cutouts=cutouts, share_group_ids=group_ids
        )
        return True
    except Exception as e:
        log(f"No photometry ingested for {obj_id}: {e}")
        return False


async def load_skymap(session, localization):
    """Fetch a localization's deferred skymap columns, unless already loaded."""
    if sa.inspect(localization).unloaded.intersection(SKYMAP_COLUMNS):
        await session.refresh(localization, SKYMAP_COLUMNS)


def alert_field(alert, path):
    value = alert
    for part in path.split("."):
        if not isinstance(value, dict):
            return None
        value = value.get(part)
    return value


async def find_alert_associations(
    session,
    localization,
    state_id,
    detection,
    find_alerts,
    jd_start,
    jd_end,
    cumprob,
    first_point=(),
):
    table = gcn_crossmatch_alert_associations
    field, number = detection["field"], detection["number"]
    query = sa.select(table).where(
        table.c.state_id == state_id,
        table.c.count_field == field,
        table.c.detection_number == number,
    )
    existing = {row.object_id: row for row in (await session.execute(query)).all()}
    match = {field: number}
    if existing:
        match = {"$and": [match, {"objectId": {"$nin": list(existing)}}]}
    projection = with_fields_projected([MATCH_PROJECTION], (field,))
    candidates = {}
    for alert in find_alerts([{"$match": match}, *first_point, *projection]):
        object_id = alert_object_id(alert)
        jd = alert_jd(alert)
        position = alert_position(alert)
        earlier = candidates.get(object_id)
        if (
            object_id is not None
            and object_id not in existing
            and jd is not None
            and jd_start <= jd <= jd_end
            and position is not None
            and alert_field(alert, field) == number
            and (earlier is None or jd < earlier[0])
        ):
            candidates[object_id] = (jd, position)
    ids = list(candidates)
    levels = await credible_levels_in_localization(
        session,
        localization,
        [candidates[obj_id][1] for obj_id in ids],
        cumprob=cumprob,
    )
    if levels:
        rows = []
        for index, level in levels.items():
            object_id = ids[index]
            jd, (ra, dec) = candidates[object_id]
            rows.append(
                {
                    "state_id": state_id,
                    "count_field": field,
                    "detection_number": number,
                    "object_id": object_id,
                    "alert_jd": jd,
                    "ra": ra,
                    "dec": dec,
                    "credible_level": level,
                }
            )
        await session.execute(pg_insert(table).on_conflict_do_nothing(), rows)
        # A failed science pass must leave the association available for retry.
        await session.commit()
        # Use the stored winner when another worker admitted the same object.
        existing = {row.object_id: row for row in (await session.execute(query)).all()}
    return existing


async def process_event_filter(
    session, user, event, localization, filter_, state, config=None, archival=False
):
    """Query one filter's broker for one event and save whatever genuinely matches.

    ``archival`` searches the window *before* the event instead of around it.
    Those alerts cannot have been caused by the event, so they exist to rule a
    candidate out: a position already flaring last month is a variable, not a
    counterpart.
    """
    cumprob = float(conf(config, "cumprob"))
    if cone_from_localization_name(localization.localization_name) is None:
        await load_skymap(session, localization)
    # never query narrower than containment accepts
    level = max(int(conf(config, "credible_level")), math.ceil(cumprob * 100))
    cone = search_cone(localization, credible_level=level)
    skip_radius = conf(config, "skip_radius_deg")
    if cone is not None and skip_radius is not None and cone[2] > float(skip_radius):
        log(
            f"Localization {localization.id} ({localization.localization_name}) "
            f"bounds to {cone[2]:.3f} deg, over the {float(skip_radius):.3f} deg "
            f"skip radius of filter {filter_.id}; not searching it"
        )
        state.status = "skipped"
        state.last_queried = utcnow_naive()
        return 0
    max_radius = min(
        float(conf(config, "max_radius_deg")),
        filter_.broker.broker_class.max_cone_radius_deg,
    )
    if cone is not None and cone[2] > max_radius:
        cone = None
    # A localization no single cone bounds usefully is searched as its own
    # region instead: Mongo brokers (BOOM) take a MOC stage in their pipeline,
    # and brokers implementing ``query_skymap`` (e.g. Fink) accept the
    # localization skymap directly.
    implements = filter_.broker.broker_class.implements()
    moc = None
    supports_moc = implements.get("filter_pipeline") == "mongo"
    supports_skymap = bool(implements.get("query_skymap"))
    if cone is None and (supports_moc or supports_skymap):
        await load_skymap(session, localization)
        if supports_moc:
            moc = localization_moc(localization, credible_level=level)

    use_skymap = (
        cone is None
        and moc is None
        and supports_skymap
        and localization.uniq is not None
        and len(localization.uniq) > 0
    )

    if cone is None and moc is None and not use_skymap:
        state.status = "skipped"
        state.last_queried = utcnow_naive()
        return 0

    ra0, dec0, radius = cone if cone is not None else (None, None, None)
    event_jd = float(Time(event.dateobs).jd)

    if archival:
        # A one-shot look back; nothing new appears in a window that has closed.
        jd_end = event_jd - float(conf(config, "delta_t_before"))
        jd_start = jd_end - float(conf(config, "archival_days"))
    else:
        jd_start = event_jd - float(conf(config, "delta_t_before"))
        overlap = float(conf(config, "requery_overlap_days"))
        if state.last_alert_jd is not None:
            jd_start = max(jd_start, state.last_alert_jd - overlap)
        if state.status == "done" and state.last_queried is not None:
            jd_start = max(jd_start, float(Time(state.last_queried).jd) - overlap)
        jd_end = event_jd + float(conf(config, "delta_t_after"))
        # The history cuts cap the epoch of anything that can match: a first
        # detection no later than the trigger plus one window, and an alert no
        # later than that first detection plus the span. Searching past that is
        # provably empty, and the broker walks a wide window in slices, so the
        # saving is whole requests rather than rows.
        horizon = detection_horizon(
            event_jd,
            conf(config, "max_days_to_first_detection"),
            conf(config, "max_detection_span_days"),
        )
        if horizon is not None:
            jd_end = min(jd_end, horizon)

    # The resume point can sit past the end of the window: state.last_alert_jd
    # records how far a previous run got, so narrowing delta_t_after (or the
    # history horizon) leaves nothing left to search. The broker rejects
    # start >= end outright, which would fail the state on every retry.
    if jd_start >= jd_end:
        state.last_queried = utcnow_naive()
        state.status = "done"
        state.error = None
        return 0

    seen = await session.scalar(
        sa.select(GcnEventCrossmatchState.modified).where(
            GcnEventCrossmatchState.id == state.id
        )
    )
    broker = filter_.broker
    survey = filter_survey(filter_)
    # Bounded by the filter's own stream: its group is who sees the candidates,
    # so they already hold that stream.
    permissions = survey_permissions([filter_.stream] if filter_.stream else [])

    detection = None if archival else association_detection(filter_)
    reuse_associations = detection is not None
    associations = {}

    if implements.get("filter_pipeline") == "mongo":
        # Preferred path: run the quality cuts as a broker-side filter pipeline,
        # with the cone prepended as a spatial stage. This keeps the cuts in the
        # same versioned, editable place as every other broker filter, and means
        # artifacts, asteroids and variable stars are rejected before they cross
        # the wire rather than after.
        cuts, cuts_source = await resolve_quality_pipeline(session, broker, filter_.id)
        min_detections = conf(config, "min_detections")
        fields = (POSITION_FIELD, JD_FIELD)
        if min_detections:
            fields += (NDETHIST_FIELD,)
        # BOOM joins the aux collection before the first stage naming one of its fields.
        aux_index = first_aux_stage(cuts) if min_detections else None
        if aux_index is None:
            cuts = with_fields_projected(cuts, fields)
        else:
            cuts = with_fields_projected(
                cuts[:aux_index], fields
            ) + with_fields_projected(cuts[aux_index:], (*fields, FP_HISTS_FIELD))
        # First: the broker joins the alert history collection lazily, before the
        # first stage that reads it, so a cut placed after that stage is applied
        # to the joined set rather than shrinking it.
        history = history_window_stages(
            event_jd,
            conf(config, "max_days_to_first_detection"),
            conf(config, "max_detection_span_days"),
        )
        # Last: it reads the joined alert history, which the earlier stages
        # have already shrunk.
        detections = detection_count_stages(event_jd, min_detections)
        region = [cone_match_stage(ra0, dec0, radius)] if cone is not None else []
        region_moc = moc_ascii(moc) if moc is not None else None

        def query_broker(pipeline, search_moc, start_jd=jd_start):
            result = broker.broker_class.test_filter(
                broker,
                session,
                pipeline=pipeline,
                moc_ascii=search_moc,
                survey=survey,
                permissions=permissions,
                start_jd=start_jd,
                end_jd=jd_end,
                sort_by="candidate.jd",
                sort_order=str(conf(config, "sort_order")),
                limit=int(conf(config, "max_alerts")),
            )
            return (
                result.get("results", [])
                if isinstance(result, dict)
                else (result or [])
            )

        science = [*history, *cuts, *detections, MATCH_PROJECTION]
        if reuse_associations:
            max_cl = conf(config, "max_credible_level")
            association_level = (
                cumprob if max_cl is None else min(cumprob, float(max_cl))
            )
            associations = await find_alert_associations(
                session,
                localization,
                state.id,
                detection,
                lambda stages: query_broker([*region, *stages], region_moc),
                jd_start,
                jd_end,
                association_level,
                first_point=first_point_window_stages(
                    event_jd, detection.get("first_point_window_days")
                ),
            )
            earliest = event_jd - float(conf(config, "delta_t_before"))
            associations = {
                obj_id: row
                for obj_id, row in associations.items()
                if earliest <= row.alert_jd <= jd_end
                and row.credible_level <= association_level
            }
            alerts = []
            if associations and not cuts_source.startswith("broker filter "):
                raise ValueError(
                    f"Cannot evaluate crossmatch science cuts: {cuts_source}"
                )
            for object_ids in batched(associations, 250):
                start = max(
                    jd_start,
                    min(associations[obj_id].alert_jd for obj_id in object_ids),
                )
                if start < jd_end:
                    alerts.extend(
                        query_broker(
                            [
                                {"$match": {"objectId": {"$in": list(object_ids)}}},
                                *science,
                            ],
                            None,
                            start_jd=start,
                        )
                    )
        else:
            alerts = query_broker([*region, *science], region_moc)
        log(
            f"{filter_.name} via {broker.name}: {len(alerts)} alert(s) for "
            f"{event.dateobs} using {cuts_source}"
        )
    elif use_skymap:
        try:
            alerts = (
                broker.broker_class.query_skymap(
                    broker,
                    session,
                    localization,
                    credible_level=min(level / 100.0, 1.0),
                    jd_start=jd_start,
                    jd_end=min(jd_end, float(Time.now().jd)),
                    event_jd=event_jd,
                    graceid=_event_graceid(event),
                    survey=survey,
                    permissions=permissions,
                    is_rock=False,
                )
                or []
            )
        except NotImplementedError as e:
            log(f"{filter_.name} via {broker.name}: skipping {event.dateobs}: {e}")
            state.status = "skipped"
            state.last_queried = utcnow_naive()
            return 0
        max_alerts = int(conf(config, "max_alerts"))
        if len(alerts) > max_alerts:
            log(
                f"{filter_.name} via {broker.name}: keeping {max_alerts} of "
                f"{len(alerts)} alerts for {event.dateobs}"
            )
            alerts = sorted(
                alerts,
                key=lambda alert: alert_jd(alert) or 0.0,
                reverse=str(conf(config, "sort_order")) != "Ascending",
            )[:max_alerts]
    else:
        # Fallback for providers with no filter support: an unfiltered positional
        # query. Correct, but noisier -- nothing rejects artifacts or asteroids.
        alerts = (
            broker.broker_class.query_alerts(
                broker,
                session,
                ra=ra0,
                dec=dec0,
                radius=radius,
                radius_units="deg",
                jd_start=jd_start,
                jd_end=jd_end,
                permissions=permissions,
            )
            or []
        )

    # Honouring jd_start/jd_end is best-effort per the BrokerAPI contract (BOOM
    # pushes it into its Mongo filter; a provider whose backend cannot express it
    # may ignore it), so the window is re-checked here. Skipping this check would
    # let an unbounded provider match alerts years from the event and annotate
    # them with a delta_t to match -- a failure that reads as data, not as a bug.
    positions, keep, levels = [], [], {}
    undated = 0
    for alert in alerts:
        position = alert_position(alert)
        object_id = alert_object_id(alert)
        if position is None or object_id is None:
            continue
        jd = alert_jd(alert)
        if jd is None:
            # Without a JD the alert cannot be placed relative to the event, and
            # keeping it would assert a temporal association we cannot check.
            undated += 1
            continue
        if not (jd_start <= jd <= jd_end):
            continue
        if reuse_associations:
            association = associations.get(object_id)
            if association is None or jd < association.alert_jd:
                continue
            levels[len(keep)] = association.credible_level
        positions.append(position)
        keep.append(alert)

    if undated:
        log(
            f"{filter_.name} via {broker.name}: dropped {undated} alert(s) with "
            f"no JD near {event.dateobs} (cannot place them in the event window)"
        )

    # Geometry once, at the widest region this filter accepts; the cuts below
    # are arithmetic on the credible level it returns.
    if not reuse_associations:
        levels = await credible_levels_in_localization(
            session, localization, positions, cumprob=cumprob
        )

    max_cl = conf(config, "max_credible_level")
    if max_cl is not None:
        dropped = {i: cl for i, cl in levels.items() if cl > float(max_cl)}
        levels = {i: cl for i, cl in levels.items() if cl <= float(max_cl)}
        if dropped:
            log(
                f"{filter_.name} via {broker.name}: {len(dropped)} match(es) inside "
                f"the {conf(config, 'cumprob')} region but outside this filter's "
                f"max_credible_level={max_cl}"
            )

    group_ids = [g.id for g in event.groups]
    newest_jd = state.last_alert_jd
    matched = 0

    # Everything the loop needs is captured as plain values first. save_as_source
    # commits, and a commit expires every ORM object in the session -- touching
    # event.dateobs or state.* afterwards would trigger a lazy refresh, which in
    # an async session raises MissingGreenlet rather than reloading.
    event_key = str(event.trigger_id or event.dateobs)
    event_dateobs = event.dateobs
    state_id = state.id
    user_id = user.id
    event_id = event.id
    filter_id = filter_.id
    filter_group_id = filter_.group_id
    distance_at = distance_lookup(localization) if levels else None
    window_start = Time(
        event_jd - float(conf(config, "delta_t_before")), format="jd"
    ).datetime
    new_obj_ids = []
    ingested_obj_ids = set()

    for index in sorted(levels):
        alert = keep[index]
        object_id = alert_object_id(alert)
        association = associations.get(object_id)
        association_position = (
            (association.ra, association.dec) if association is not None else None
        )
        try:
            if not archival and await already_matched(
                session,
                user_id,
                object_id,
                filter_id,
                event_key,
                event_jd,
                alert_jd(alert),
            ):
                continue
            already_raised = await session.scalar(
                sa.select(Candidate.id)
                .where(
                    Candidate.obj_id == object_id,
                    Candidate.filter_id == filter_id,
                    Candidate.uploader_id == user_id,
                    Candidate.passed_at >= window_start,
                )
                .limit(1)
            )
            raised = await ensure_candidate(
                session,
                user,
                alert,
                object_id,
                filter_.id,
                survey=survey,
                association_position=association_position,
            )
            if object_id not in ingested_obj_ids:
                await ingest_match_photometry(
                    session,
                    user,
                    broker,
                    object_id,
                    survey,
                    permissions,
                    group_ids=[filter_group_id],
                )
            annotated = await annotate_match(
                session,
                user,
                object_id,
                event_key,
                event_dateobs,
                group_ids,
                build_annotation_data(
                    event_jd,
                    ra0,
                    dec0,
                    radius,
                    alert,
                    archival=archival,
                    distance_at=distance_at,
                    credible_level=levels[index],
                    association_position=association_position,
                ),
            )
            proposed = await propose_association(
                session, user_id, object_id, event_dateobs, localization.id
            )
            await session.commit()
            ingested_obj_ids.add(object_id)
            if raised and not archival and (proposed or already_raised is None):
                new_obj_ids.append(object_id)
            # Ask whether the candidate is a known minor planet. Every survey is
            # asked, not just the ones whose alerts carry their own solar-system
            # match: a field a survey does not populate would otherwise read as
            # "no minor planet here" for exactly the candidates nobody checked.
            alert_time = alert_jd(alert)
            if annotated and alert_time is not None:
                enqueue_identification(
                    object_id,
                    user_id,
                    Time(alert_time, format="jd").datetime,
                    group_ids=group_ids,
                    obscode=await obscode_for_survey(session, survey),
                )
            matched += 1
        except Exception as e:
            await session.rollback()
            log(f"Failed to save {object_id} for {event_dateobs}: {e}")
            continue

        jd = alert_jd(alert)
        if jd is not None and (newest_jd is None or jd > newest_jd):
            newest_jd = jd

    if new_obj_ids:
        post_notification_in_background(
            {
                "target_class_name": "GcnEventMatches",
                "target_id": event_id,
                "filter_id": filter_id,
                "obj_ids": new_obj_ids,
            }
        )

    modified = await session.scalar(
        sa.select(GcnEventCrossmatchState.modified).where(
            GcnEventCrossmatchState.id == state_id
        )
    )
    # Re-fetch rather than reuse the (possibly expired) instance for the same
    # reason.
    state = await session.get(GcnEventCrossmatchState, state_id)
    if state is not None and modified != seen:
        # requeued during the search: keep the reset, not this pass's progress
        await session.refresh(state)
    elif state is not None:
        if archival:
            state.archival_done = True
        else:
            state.last_alert_jd = newest_jd
            state.last_queried = utcnow_naive()
        state.status = "done"
        state.error = None
        state.n_matches = (state.n_matches or 0) + matched
    return matched


async def associate_events(session, user, config=None, since=None):
    """Record pairs of GcnEvents whose localizations overlap.

    The pair is the unit, not the event, so each is stored once ordered by
    dateobs. Existing rows keep their verdict: a scanner's ruling must survive
    the next cycle, and a later skymap only refreshes the numbers.
    """
    rules = (await session.scalars(sa.select(GcnAssociationRule))).all()
    if not rules:
        return 0  # nobody has said what counts as coincident yet
    if since is not None and any(rule.modified > since for rule in rules):
        since = None
    # record anything that could matter to someone; each user cuts it to their
    # own rules when they read it
    window = timedelta(days=max(rule.days for rule in rules))
    min_consistency = min(rule.min_consistency for rule in rules)
    cutoff = utcnow_naive() - timedelta(days=float(conf(config, "max_event_age")))

    recent = (
        (await session.scalars(sa.select(GcnEvent).where(GcnEvent.dateobs >= cutoff)))
        .unique()
        .all()
    )
    if len(recent) < 2:
        return 0

    dateobs_list = sorted(event.dateobs for event in recent)
    # A pair is only worth recomputing when one of its events has a new skymap.
    changed = None
    if since is not None:
        changed = set(
            (
                await session.scalars(
                    sa.select(Localization.dateobs).where(
                        Localization.dateobs >= cutoff, Localization.created_at > since
                    )
                )
            ).all()
        )
        if not changed:
            return 0
    skymaps = {}

    async def skymap(dateobs):
        if dateobs not in skymaps:
            skymaps[dateobs] = await newest_localization(session, user, dateobs)
        return skymaps[dateobs]

    found = 0
    for index, dateobs in enumerate(dateobs_list):
        for other in dateobs_list[index + 1 :]:
            if other - dateobs > window:
                break  # sorted, so everything later is further away
            if changed is not None and dateobs not in changed and other not in changed:
                continue
            localization = await skymap(dateobs)
            if localization is None:
                break
            other_localization = await skymap(other)
            if other_localization is None:
                continue
            try:
                overlap = skymap_overlap_integral(localization, other_localization)
            except Exception as e:
                log(f"Could not overlap {dateobs} with {other}: {e}")
                continue
            if overlap <= 0:
                continue
            consistency = skymap_consistency(localization, other_localization)
            if consistency < min_consistency:
                continue
            existing = await session.scalar(
                sa.select(GcnEventAssociation).where(
                    GcnEventAssociation.dateobs_1 == dateobs,
                    GcnEventAssociation.dateobs_2 == other,
                )
            )
            dt_days = (other - dateobs).total_seconds() / 86400.0
            if existing is not None:
                existing.overlap = overlap
                existing.consistency = consistency
                existing.dt_days = dt_days
                continue
            session.add(
                GcnEventAssociation(
                    dateobs_1=dateobs,
                    dateobs_2=other,
                    overlap=overlap,
                    consistency=consistency,
                    dt_days=dt_days,
                    confirmer_id=user.id,
                )
            )
            found += 1
        skymaps.pop(dateobs, None)
    await session.commit()
    if found:
        log(f"Recorded {found} new event association(s)")
    return found


async def retract_superseded_matches(
    session, user, filter_, event, localizations, config
):
    """Drop this filter's matches on an event that its current regions exclude.

    A refined localization supersedes the coarse one it replaces, and a filter
    can be told to ignore a notice type outright. Either way an annotation made
    earlier keeps asserting an association the filter would not make now, and
    nothing else removes it: a Fermi flight position tens of degrees across
    leaves matches far outside the burst once the ground position lands.

    Containment is re-tested with the same call the match used, so a position
    retracted here is one the filter would no longer return.
    """
    cumprob = float(conf(config, "cumprob"))
    max_cl = conf(config, "max_credible_level")

    def same_event(value):
        # Annotations carry the dateobs in ISO form ("...T23:48:13"), which is
        # not what str() gives for a datetime, so compare the parsed values.
        try:
            return datetime.fromisoformat(str(value)) == event.dateobs
        except (TypeError, ValueError):
            return False

    stamps = {
        "iso": event.dateobs.isoformat(),
        "iso_us": event.dateobs.isoformat(timespec="microseconds"),
    }
    rows = (
        await session.execute(
            sa.select(Annotation, Obj.ra, Obj.dec)
            .join(Obj, Obj.id == Annotation.obj_id)
            .join(Candidate, Candidate.obj_id == Annotation.obj_id)
            .where(
                Annotation.origin == ANNOTATION_ORIGIN,
                Candidate.filter_id == filter_.id,
                Obj.ra.isnot(None),
                Obj.dec.isnot(None),
                sa.func.jsonb_path_exists(
                    Annotation.data,
                    sa.cast(EVENT_ENTRY_PATH, JSONPATH),
                    sa.cast(stamps, JSONB),
                ),
            )
            .distinct()
        )
    ).all()

    anchors = {}
    detection = association_detection(filter_)
    if rows and detection is not None:
        table = gcn_crossmatch_alert_associations
        state = GcnEventCrossmatchState
        anchor_rows = await session.execute(
            sa.select(table.c.object_id, state.localization_id, table.c.credible_level)
            .join(state, state.id == table.c.state_id)
            .where(
                state.gcnevent_id == event.id,
                state.filter_id == filter_.id,
                table.c.count_field == detection["field"],
                table.c.detection_number == detection["number"],
            )
        )
        for object_id, localization_id, level in anchor_rows:
            anchors.setdefault(object_id, []).append((localization_id, level))
    searchable_ids = {loc.id for loc in localizations}

    retracted = 0
    for annotation, ra, dec in rows:
        data = dict(annotation.data or {})
        stale = [
            key
            for key, entry in data.items()
            if isinstance(entry, dict) and same_event(entry.get("dateobs"))
        ]
        if not stale:
            continue

        # Inside any one of the regions still searched is enough to keep it.
        if annotation.obj_id in anchors:
            threshold = cumprob if max_cl is None else min(cumprob, float(max_cl))
            still_matches = any(
                loc_id in searchable_ids and level <= threshold
                for loc_id, level in anchors[annotation.obj_id]
            )
        else:
            still_matches = False
            for localization in localizations:
                levels = await credible_levels_in_localization(
                    session, localization, [(ra, dec)], cumprob=cumprob
                )
                level = levels.get(0)
                if level is None or (max_cl is not None and level > float(max_cl)):
                    continue
                still_matches = True
                break
        if still_matches:
            continue

        await drop_matches(session, annotation, stale, filter_.id)
        retracted += len(stale)

    if retracted:
        await session.commit()
        log(
            f"{filter_.name}: retracted {retracted} match(es) for {event.dateobs} "
            f"that its current localizations no longer contain"
        )
    return retracted


def entry_dateobs(entry):
    try:
        return datetime.fromisoformat(str(entry.get("dateobs")))
    except (TypeError, ValueError):
        return None


async def drop_matches(session, annotation, keys, filter_id):
    data = dict(annotation.data or {})
    dateobs = {entry_dateobs(data.pop(key, None) or {}) for key in keys} - {None}
    if data:
        annotation.data = data
        flag_modified(annotation, "data")
    else:
        await session.delete(annotation)
        # The candidacy existed only because of this match, so it goes too.
        await session.execute(
            sa.delete(Candidate).where(
                Candidate.obj_id == annotation.obj_id,
                Candidate.filter_id == filter_id,
            )
        )
    if dateobs:
        await session.execute(
            sa.delete(GcnEventObj).where(
                GcnEventObj.obj_id == annotation.obj_id,
                GcnEventObj.dateobs.in_(dateobs),
                GcnEventObj.status == "pending",
            )
        )


def outside_window(entry, before, after):
    delta_t = entry.get("delta_t")
    if not isinstance(delta_t, int | float):
        return False
    if delta_t < -before:
        return not entry.get("prior_activity")
    age = entry.get("age")
    # delta_t is the latest alert's, so the upper bound uses the first detection
    return isinstance(age, int | float) and delta_t - age > after


async def retract_out_of_window(session, filter_, before, after):
    annotations = (
        await session.scalars(
            sa.select(Annotation)
            .join(Candidate, Candidate.obj_id == Annotation.obj_id)
            .where(
                Annotation.origin == ANNOTATION_ORIGIN,
                Candidate.filter_id == filter_.id,
            )
            .distinct()
        )
    ).all()
    found = []
    for annotation in annotations:
        keys = [
            key
            for key, entry in (annotation.data or {}).items()
            if isinstance(entry, dict) and outside_window(entry, before, after)
        ]
        if keys:
            found.append((annotation, keys))
    if not found:
        return 0

    dateobs = {
        entry_dateobs(annotation.data[key])
        for annotation, keys in found
        for key in keys
    } - {None}
    events = {
        event.dateobs: event
        for event in (
            await session.scalars(
                sa.select(GcnEvent)
                .where(GcnEvent.dateobs.in_(dateobs))
                .options(
                    selectinload(GcnEvent._tags),
                    selectinload(GcnEvent.localizations).selectinload(
                        Localization.tags
                    ),
                )
            )
        )
        .unique()
        .all()
    }

    def applies(entry):
        event = events.get(entry_dateobs(entry))
        if event is None or not event.localizations:
            return False
        first = min(event.localizations, key=lambda loc: loc.created_at)
        return event_matches(filter_, event, first)

    retracted = 0
    for annotation, keys in found:
        keys = [key for key in keys if applies(annotation.data[key])]
        if keys:
            await drop_matches(session, annotation, keys, filter_.id)
            retracted += len(keys)

    if retracted:
        await session.commit()
        log(
            f"{filter_.name}: retracted {retracted} match(es) outside its window "
            f"of {before} day(s) before to {after} day(s) after the event"
        )
    return retracted


async def newest_localization(session, user, dateobs):
    """The most recent localization's skymap for an event, as a plain row."""
    return (
        await session.execute(
            Localization.select(
                user, columns=[Localization.uniq, Localization.probdensity]
            )
            .where(Localization.dateobs == dateobs)
            .order_by(Localization.created_at.desc())
            .limit(1)
        )
    ).first()


async def run_cycle(config=None, user_id=1):
    """One pass over every due (event, broker) pair."""
    max_age = float(conf(config, "max_event_age"))
    recheck_minutes = float(conf(config, "recheck_interval_minutes"))
    now = utcnow_naive()
    cutoff = now - timedelta(days=max_age)
    stale_before = now - timedelta(minutes=recheck_minutes)

    total = 0
    async with models.async_plain_session_factory() as session:
        user = await session.scalar(sa.select(User).where(User.id == user_id))
        if user is None:
            log(f"User {user_id} not found in DB, cannot crossmatch")
            return 0
        session.user_or_token = user

        # A filter is one crossmatch configuration: it names the broker, the
        # stream (hence survey and programids) and the group that sees the
        # candidates. Opt in per filter so a second survey is a filter, not code.
        filters = (
            (
                await session.scalars(
                    sa.select(Filter).options(
                        selectinload(Filter.stream), selectinload(Filter.broker)
                    )
                )
            )
            .unique()
            .all()
        )
        # A filter that opted in but cannot be used is a misconfiguration, not a
        # preference: say which and why, rather than dropping it silently and
        # looking like the service simply found nothing to do.
        opted_in = [f for f in filters if crossmatch_enabled(f)]
        filters = []
        for f in opted_in:
            problem = None
            if f.broker is None:
                problem = "no broker set on the filter"
            elif not f.broker.active:
                problem = f"broker {f.broker.name} is not active"
            elif not (
                f.broker.broker_class.implements().get("query_alerts")
                or f.broker.broker_class.implements().get("query_skymap")
            ):
                problem = f"broker {f.broker.name} does not implement query_alerts or query_skymap"
            elif filter_survey(f) is None:
                problem = (
                    "its stream names no survey "
                    "(needs altdata.collection, e.g. ZTF_alerts)"
                )
            elif (detection := association_detection(f)) is not None:
                if not valid_association_detection(detection):
                    problem = "associate_on_detection needs a field path, a positive integer number and an optional [start, end] first_point_window_days"
                elif (
                    f.broker.broker_class.implements().get("filter_pipeline") != "mongo"
                ):
                    problem = "associate_on_detection requires a Mongo broker"
            if problem:
                report_once(
                    f"filter:{f.id}",
                    f"Filter {f.id} ({f.name}) opted in but is being skipped: {problem}",
                )
            else:
                report_once(f"filter:{f.id}", f"Filter {f.id} ({f.name}) is active")
                filters.append(f)

        if not filters:
            report_once(
                "active",
                f"No usable filter opted into the crossmatch ({len(opted_in)} opted "
                f"in); set altdata.{CROSSMATCH_ALTDATA_KEY}.enabled on a filter with "
                "an active broker and a survey stream",
            )
            return 0

        report_once(
            "active",
            f"Crossmatching against {len(filters)} filter(s): "
            + ", ".join(
                f"{f.name} [{filter_survey(f)} via {f.broker.name}]" for f in filters
            ),
        )

        for filter_ in filters:
            settings = filter_settings(filter_, config)
            window = (
                float(conf(settings, "delta_t_before")),
                float(conf(settings, "delta_t_after")),
            )
            if _applied_windows.get(filter_.id) == window:
                continue
            try:
                await retract_out_of_window(session, filter_, *window)
                _applied_windows[filter_.id] = window
            except Exception as e:
                await session.rollback()
                log(f"Could not retract matches outside {filter_.name}'s window: {e}")

        events = (
            (
                await session.scalars(
                    sa.select(GcnEvent)
                    .where(GcnEvent.dateobs >= cutoff)
                    .options(
                        selectinload(GcnEvent.groups).selectinload(Group.streams),
                        # GcnEvent.tags is a hybrid over the _tags
                        # relationship, so event_matches would lazy-load it.
                        selectinload(GcnEvent._tags),
                        # tags eagerly: event_matches reads them, and a lazy
                        # load in an async session raises MissingGreenlet.
                        selectinload(GcnEvent.localizations).selectinload(
                            Localization.tags
                        ),
                    )
                )
            )
            .unique()
            .all()
        )

        # Localization carries only notice_id, so the types come in one query
        # rather than a lazy load per localization inside the loop.
        notice_ids = {
            loc.notice_id
            for event in events
            for loc in (event.localizations or [])
            if loc.notice_id is not None
        }
        notice_types = (
            {
                row.id: row.notice_type
                for row in (
                    await session.execute(
                        sa.select(GcnNotice.id, GcnNotice.notice_type).where(
                            GcnNotice.id.in_(notice_ids)
                        )
                    )
                ).all()
            }
            if notice_ids
            else {}
        )

        for event in events:
            if not event.localizations:
                continue
            # Every localization, not just the newest: one EP observation reports
            # each detected source as its own cone under the shared observation
            # timestamp, so a single event can cover several unrelated patches of
            # sky. Searching only one silently drops the rest.
            localizations = sorted(event.localizations, key=lambda loc: loc.created_at)

            # Before searching, drop what this event's current regions no longer
            # contain. A localization the filter now ignores, or one superseded
            # by a refined map, leaves matches asserting an association that
            # would not be made today.
            for filter_ in filters:
                if not event_matches(filter_, event, localizations[0]):
                    continue
                settings = filter_settings(filter_, config)
                excluded = conf(settings, "exclude_notice_types") or []
                searchable = [
                    loc
                    for loc in localizations
                    if not excluded or notice_types.get(loc.notice_id) not in excluded
                ]
                try:
                    await retract_superseded_matches(
                        session, user, filter_, event, searchable, settings
                    )
                except Exception as e:
                    await session.rollback()
                    log(f"Could not retract matches for {event.dateobs}: {e}")

            for localization in localizations:
                for filter_ in filters:
                    if not event_matches(filter_, event, localization):
                        continue
                    broker = filter_.broker
                    settings = filter_settings(filter_, config)
                    excluded = conf(settings, "exclude_notice_types") or []
                    if (
                        excluded
                        and notice_types.get(localization.notice_id) in excluded
                    ):
                        continue
                    if rate_limited_until(broker.id) is not None:
                        continue
                    state = await session.scalar(
                        sa.select(GcnEventCrossmatchState).where(
                            GcnEventCrossmatchState.gcnevent_id == event.id,
                            GcnEventCrossmatchState.filter_id == filter_.id,
                            GcnEventCrossmatchState.localization_id == localization.id,
                        )
                    )
                    if state is None:
                        state = GcnEventCrossmatchState(
                            gcnevent_id=event.id,
                            filter_id=filter_.id,
                            localization_id=localization.id,
                            status="pending",
                        )
                        session.add(state)
                        await session.commit()
                    elif (
                        state.last_queried is not None
                        and state.last_queried > stale_before
                    ):
                        continue
                    elif state.status == "skipped":
                        continue

                    try:
                        # The pre-event window is searched once, before the first
                        # forward pass, so a candidate that was already active is
                        # flagged as such the first time anyone looks at it.
                        if (
                            conf(settings, "archival")
                            and association_detection(filter_) is None
                            and conf(settings, "max_days_to_first_detection") is None
                            and not state.archival_done
                        ):
                            total += await process_event_filter(
                                session,
                                user,
                                event,
                                localization,
                                filter_,
                                state,
                                settings,
                                archival=True,
                            )
                            await session.commit()
                            state = await session.get(GcnEventCrossmatchState, state.id)

                        total += await process_event_filter(
                            session, user, event, localization, filter_, state, settings
                        )
                    except Exception as e:
                        traceback.print_exc()
                        # A broker's HTTP body carries the actual reason (BOOM says
                        # e.g. which pipeline stage it rejected); raise_for_status
                        # alone reports only the status code.
                        detail = getattr(getattr(e, "response", None), "text", "") or ""
                        message = f"{e}{f' -- {detail[:300]}' if detail else ''}"
                        state.status = "failed"
                        state.error = message[:500]
                        state.last_queried = utcnow_naive()
                        if is_rate_limited(e):
                            until = note_rate_limited(
                                broker.id, conf(settings, "rate_limit_backoff_minutes")
                            )
                            log(
                                f"{broker.name} rate limited; backing off until "
                                f"{until.isoformat(timespec='seconds')}: {message}"
                            )
                        else:
                            log(
                                f"Crossmatch failed for {event.dateobs} / "
                                f"{filter_.name} ({broker.name}): {message}"
                            )
                    await session.commit()
                session.expire(localization, SKYMAP_COLUMNS)

        try:
            started = utcnow_naive()
            await associate_events(
                session, user, config, since=_association_pass["since"]
            )
            # Overlap, so a skymap committed while this pass ran is not skipped.
            _association_pass["since"] = started - timedelta(minutes=10)
        except Exception as e:
            await session.rollback()
            log(f"Event association pass failed: {e}")

    return total


# ---------------------------------------------------------------------------
# Alert quality cuts
# ---------------------------------------------------------------------------

# Ported verbatim from ep-ztf-xmatch's Kowalski query (ep_xmatch.py) and its
# is_red_star() helper. Without cuts like these, every artifact, asteroid and
# variable star inside the error region is reported as a match, which is what
# made that service usable rather than noise.
#
# These are a starting point, not a policy: the intended production setup is to
# register them as a BOOM filter and point ``gcn_crossmatch.filter_id`` at the
# SkyPortal Filter wrapping it, so the cuts are versioned and editable in the
# filter builder instead of frozen here.
ZTF_QUALITY_CUTS = [
    {
        "$match": {
            # real/bogus: random-forest and deep-learning scores
            "candidate.rb": {"$gt": 0.3},
            "candidate.drb": {"$gt": 0.5},
            # positive-subtraction detections only
            "candidate.isdiffpos": {"$in": ["t", "T", "true", "True", True, "1", 1]},
            "$and": [
                {
                    # not a known solar-system object
                    "$or": [
                        {"candidate.ssdistnr": {"$lt": 0}},
                        {"candidate.ssdistnr": {"$gte": 12}},
                        {"candidate.ssmagnr": {"$lt": 0}},
                        {"candidate.ssmagnr": {"$gte": 21}},
                    ]
                },
                {
                    # not coincident with a PS1 point source
                    "$or": [
                        {"candidate.sgscore1": {"$lt": 0.7}},
                        {"candidate.distpsnr1": {"$gt": 2}},
                        {"candidate.distpsnr1": {"$lt": 0}},
                    ]
                },
                {
                    # not a red stellar contaminant: a close, star-like PS1
                    # counterpart with a very red colour in any band pair
                    "$nor": [
                        {
                            "$and": [
                                {"candidate.distpsnr1": {"$gte": 0, "$lte": 1.0}},
                                {"candidate.sgscore1": {"$gt": 0.2}},
                                {
                                    "$or": [
                                        {
                                            "$expr": {
                                                "$and": [
                                                    {"$gt": [f"$candidate.{a}", 0]},
                                                    {"$gt": [f"$candidate.{b}", 0]},
                                                    {
                                                        "$gt": [
                                                            {
                                                                "$subtract": [
                                                                    f"$candidate.{a}",
                                                                    f"$candidate.{b}",
                                                                ]
                                                            },
                                                            3,
                                                        ]
                                                    },
                                                ]
                                            }
                                        }
                                        for a, b in (
                                            ("srmag1", "simag1"),
                                            ("srmag1", "szmag1"),
                                            ("simag1", "szmag1"),
                                        )
                                    ]
                                },
                            ]
                        }
                    ]
                },
            ],
        }
    }
]


def distance_lookup(localization):
    """Return f(ra, dec) -> (mu, sigma) Mpc at that pixel, or None.

    The conditional distance at the candidate's own position, not the skymap's
    marginal distance: for a long arc spanning a range of distances the two
    disagree, and "in the localization volume" means the former. Rasterizing is
    expensive, so it happens once per localization and is then indexed per
    candidate.
    """
    # is_3d would lazy-load a cone's unloaded arrays; from_cone has no distance
    if (
        cone_from_localization_name(localization.localization_name) is not None
        or not localization.is_3d
    ):
        return lambda ra, dec: None

    try:
        prob, distmu, distsigma, _ = localization.flat
    except Exception as e:
        log(f"Could not rasterize localization {localization.id} for distance: {e}")
        return lambda ra, dec: None

    nside = healpy.npix2nside(len(prob))

    def lookup(ra, dec):
        index = healpy.ang2pix(nside, float(ra), float(dec), lonlat=True)
        mu, sigma = float(distmu[index]), float(distsigma[index])
        if not (np.isfinite(mu) and np.isfinite(sigma)) or mu <= 0:
            return None
        return mu, sigma

    return lookup


def detection_horizon(event_jd, max_days_to_first, max_span_days):
    """Latest alert epoch that can satisfy both history cuts, or None.

    Both are needed: without the span an alert may be arbitrarily late, and
    without the first-detection window its start is unbounded.
    """
    if max_days_to_first is None or max_span_days is None:
        return None
    return float(event_jd) + float(max_days_to_first) + float(max_span_days)


def history_window_stages(event_jd, max_days_to_first, max_span_days):
    """Pipeline stages constraining an alert's detection history to the event.

    ``max_days_to_first`` requires the object's first detection to fall between
    the trigger and that many days after it: a counterpart cannot predate the
    explosion, and one that appears a month later is not the same transient.
    ``max_span_days`` caps the alert's own epoch against that first detection,
    which rejects the long-lived variables that dominate a wide localization.
    Per alert, the alert's epoch is the last detection, and a wider search is
    walked in slices, so this is not implied by the query window.

    ZTF field names. BOOM does not store ``jdendhist``, and a missing field
    makes ``$subtract`` null, which compares as less than any bound -- so a span
    written against it would pass everything. A survey without ``jdstarthist``
    matches nothing, so leave these unset for those filters.
    """
    stages = []
    if max_days_to_first is not None:
        stages.append(
            {
                "$match": {
                    "candidate.jdstarthist": {
                        "$gte": float(event_jd),
                        "$lte": float(event_jd) + float(max_days_to_first),
                    }
                }
            }
        )
    if max_span_days is not None:
        stages.append(
            {
                "$match": {
                    "$expr": {
                        "$lte": [
                            {
                                "$subtract": [
                                    "$candidate.jd",
                                    "$candidate.jdstarthist",
                                ]
                            },
                            float(max_span_days),
                        ]
                    }
                }
            }
        )
    return stages


FIRST_POINT_FIELDS = (
    "properties.multisurvey_detection_history.first_pos_jd",
    "properties.detection_history.first_activity_jd",
)


def first_point_window_stages(event_jd, window):
    if not window:
        return []
    first = {"$min": [f"${field}" for field in FIRST_POINT_FIELDS]}
    return [
        {
            "$match": {
                "$expr": {
                    "$and": [
                        {"$gte": [first, float(event_jd) + float(window[0])]},
                        {"$lte": [first, float(event_jd) + float(window[1])]},
                    ]
                }
            }
        }
    ]


# The signal-to-noise at which a forced-photometry epoch counts as a
# detection. BOOM applies its own threshold before it sets ``isdiffpos`` at all,
# so this is presently redundant -- it is stated to pin the meaning of "a
# detection" here rather than inherit whatever the broker currently uses.
FORCED_PHOT_SNR = 3.0


def forced_detections(*jd_cuts):
    """Expression for an alert's forced-photometry detections passing jd_cuts."""
    return {
        "$filter": {
            "input": {"$ifNull": ["$fp_hists", []]},
            "cond": {
                "$and": [
                    {"$eq": ["$$this.isdiffpos", True]},
                    {"$gte": [{"$ifNull": ["$$this.snr_psf", 0]}, FORCED_PHOT_SNR]},
                    *jd_cuts,
                ]
            },
        }
    }


def detection_count_stages(event_jd, min_detections):
    """Require enough epochs that could belong to a counterpart.

    An object with a single alert detection can still be one when forced
    photometry supplies the rest, so those epochs count -- but only from the
    trigger onwards. A forced detection before the burst says the position was
    already active, which argues against a counterpart rather than for one, and
    counting it would let pre-existing variability satisfy the requirement.

    ``ndethist`` needs no such guard: ``max_days_to_first_detection`` already
    places the first alert detection after the trigger.
    """
    if not min_detections:
        return []
    since_event = {"$gte": ["$$this.jd", float(event_jd)]}
    return [
        {
            "$match": {
                "$expr": {
                    "$or": [
                        {"$gte": ["$candidate.ndethist", int(min_detections)]},
                        {
                            "$gte": [
                                {"$size": forced_detections(since_event)},
                                int(min_detections),
                            ]
                        },
                    ]
                }
            }
        }
    ]


def cone_match_stage(ra, dec, radius_deg):
    """A pipeline stage restricting alerts to a cone.

    BOOM stores positions as GeoJSON with longitude shifted into [-180, 180]
    (see the +180 correction when reading cone_search results back), so the
    centre longitude is ``ra - 180``.
    """
    return {
        "$match": {
            "coordinates.radec_geojson": {
                "$geoWithin": {
                    "$centerSphere": [
                        [float(ra) - 180.0, float(dec)],
                        math.radians(float(radius_deg)),
                    ]
                }
            }
        }
    }


async def propose_association(
    session, user_id, obj_id, event_dateobs, localization_id=None
):
    """Record the match as awaiting review: status stays 'pending' until a human
    confirms or rejects it. confirmer_id is NOT NULL, so it records the service
    user that proposed the row, not a verdict. Never overwrites an existing one.
    Returns whether a row was added."""
    existing = await session.scalar(
        sa.select(GcnEventObj).where(
            GcnEventObj.obj_id == obj_id,
            GcnEventObj.dateobs == event_dateobs,
        )
    )
    if existing is None:
        session.add(
            GcnEventObj(
                obj_id=obj_id,
                dateobs=event_dateobs,
                localization_id=localization_id,
                status="pending",
                confirmer_id=user_id,
            )
        )
        return True
    return False


async def resolve_quality_pipeline(session, broker, filter_id):
    """The pipeline stages to apply as quality cuts, and where they came from.

    A configured SkyPortal Filter wins: its ``altdata["boom"]["filter_id"]``
    names a broker-side filter whose active version holds the pipeline, so the
    cuts stay versioned and editable in the filter builder. Falling back to the
    built-in cuts keeps the crossmatch usable before anyone has set one up.
    """
    if filter_id is None:
        return ZTF_QUALITY_CUTS, "built-in ZTF cuts"

    f = await session.scalar(sa.select(Filter).where(Filter.id == int(filter_id)))
    if f is None:
        log(f"Filter {filter_id} not found; falling back to the built-in cuts")
        return ZTF_QUALITY_CUTS, "built-in ZTF cuts (filter not found)"

    boom_filter_id = ((f.altdata or {}).get("boom") or {}).get("filter_id")
    if boom_filter_id is None:
        # Not logged: this is a configuration state, not an event, and the
        # caller already names the source on every query.
        return ZTF_QUALITY_CUTS, "built-in ZTF cuts (no broker filter)"

    try:
        remote = broker.broker_class.get_filters(
            broker, session, boom_filter_id=boom_filter_id
        )
    except Exception as e:
        log(f"Could not fetch broker filter {boom_filter_id}: {e}")
        return ZTF_QUALITY_CUTS, "built-in ZTF cuts (broker fetch failed)"

    return _pipeline_from_broker_filter(remote, boom_filter_id)


def _pipeline_from_broker_filter(remote, boom_filter_id):
    """Pull the active version's stages out of a broker filter record.

    BOOM returns versions under ``fv`` keyed by ``fid``, with ``active_fid``
    naming the live one, and each ``pipeline`` serialized as a JSON string.
    """
    if not isinstance(remote, dict):
        return ZTF_QUALITY_CUTS, "built-in ZTF cuts (unexpected filter payload)"

    versions = remote.get("fv") or []
    active_fid = remote.get("active_fid")
    version = next(
        (v for v in versions if v.get("fid") == active_fid),
        versions[0] if versions else None,
    )
    if version is None:
        return ZTF_QUALITY_CUTS, "built-in ZTF cuts (filter has no versions)"

    pipeline = version.get("pipeline")
    if isinstance(pipeline, str):
        try:
            pipeline = json.loads(pipeline)
        except ValueError:
            return ZTF_QUALITY_CUTS, "built-in ZTF cuts (unparseable pipeline)"
    if not isinstance(pipeline, list):
        return ZTF_QUALITY_CUTS, "built-in ZTF cuts (pipeline is not a list)"

    return pipeline, f"broker filter {boom_filter_id} version {version.get('fid')}"


def with_event_region(session, user, params):
    """Add a GCN event's credible region to preview parameters, from `dateobs`.

    A filter written for a counterpart search is a set of cuts *and* a patch of
    sky, and only the crossmatch service was passing the second half: previewing
    the same filter ran its cuts against the whole stream, so what a scanner saw
    in the preview was not what the filter would do. Naming the event here sends
    the same region the crossmatch sends.

    `credible_level` is a percentage and defaults to the crossmatch's own.
    `event_region` in the result says which localization the region came from.
    """
    from skyportal.utils.crossmatch import localization_moc, moc_ascii

    dateobs = params.pop("dateobs", None)
    credible_level = params.pop("credible_level", None)
    if not dateobs or params.get("moc_ascii"):
        return params
    dateobs = arrow.get(dateobs).naive

    localization = session.scalar(
        Localization.select(
            user,
            options=[
                undefer(Localization.uniq),
                undefer(Localization.probdensity),
                undefer(Localization.contour),
            ],
        )
        .where(Localization.dateobs == dateobs)
        .order_by(Localization.created_at.desc())
    )
    if localization is None:
        raise ValueError(f"No localization for event {dateobs}.")

    level = (
        int(credible_level)
        if credible_level is not None
        else int(DEFAULTS["credible_level"])
    )
    moc = localization_moc(localization, credible_level=level)
    if moc is None:
        raise ValueError(f"Event {dateobs} has a localization with no skymap.")
    params["moc_ascii"] = moc_ascii(moc)
    params["event_region"] = {
        "localization_id": localization.id,
        "localization_name": localization.localization_name,
        "credible_level": level,
    }
    return params
