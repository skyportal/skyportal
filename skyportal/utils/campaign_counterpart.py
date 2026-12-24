import healpix_alchemy as ha
import sqlalchemy as sa

from ..models import (
    Broker,
    Candidate,
    Filter,
    GcnEventObj,
    InstrumentField,
    InstrumentFieldTile,
    Obj,
    PhotStat,
)


def confirmed_counterpart_for_event(session, dateobs, group_id=None):
    """Return the most recently confirmed GcnEventObj counterpart for an event (survey/broker agnostic)."""
    del (
        group_id
    )  # confirmed event associations are shared across all participating surveys
    result = session.execute(
        sa.select(GcnEventObj, Obj)
        .join(Obj, Obj.id == GcnEventObj.obj_id)
        .where(
            GcnEventObj.dateobs == dateobs,
            GcnEventObj.status == "confirmed",
            Obj.ra.isnot(None),
            Obj.dec.isnot(None),
            Obj.healpix.isnot(None),
        )
        .order_by(GcnEventObj.modified.desc(), GcnEventObj.id.desc())
        .limit(1)
    ).first()
    if result is None:
        return None
    association, obj = result
    return {
        "obj_id": obj.id,
        "candidate_id": None,
        "broker_id": None,
        "filter_id": None,
        "association_id": association.id,
        "status": association.status,
        "ra": obj.ra,
        "dec": obj.dec,
        "healpix": int(obj.healpix),
    }


def broker_counterparts(
    session,
    filter_ids,
    group_id,
    dateobs,
    localization_id,
    *,
    confirmed=False,
    limit=1,
    exclude_obj_ids=None,
    ranking="most_recent",
):
    """Return up to ``limit`` deduplicated candidate counterparts ranked by policy."""
    excluded = set(exclude_obj_ids or ())
    if confirmed and not filter_ids:
        match = confirmed_counterpart_for_event(session, dateobs, group_id)
        if match is None or match["obj_id"] in excluded:
            return []
        return [match]
    if not filter_ids:
        return []
    statuses = ("confirmed",) if confirmed else ("confirmed", "pending")
    stmt = (
        sa.select(Candidate, GcnEventObj, Obj, Broker.id)
        .select_from(Candidate)
        .join(Filter, Filter.id == Candidate.filter_id)
        .join(Broker, Broker.id == Filter.broker_id)
        .join(GcnEventObj, GcnEventObj.obj_id == Candidate.obj_id)
        .join(Obj, Obj.id == Candidate.obj_id)
        .where(
            Filter.id.in_(filter_ids),
            Filter.group_id == group_id,
            Broker.active.is_(True),
            GcnEventObj.dateobs == dateobs,
            GcnEventObj.status.in_(statuses),
            sa.or_(
                GcnEventObj.status == "confirmed",
                GcnEventObj.localization_id == localization_id,
            ),
            Candidate.passed_at >= dateobs,
            Obj.ra.isnot(None),
            Obj.dec.isnot(None),
            Obj.healpix.isnot(None),
        )
    )
    if excluded:
        stmt = stmt.where(Obj.id.notin_(excluded))
    if ranking == "brightest":
        stmt = stmt.outerjoin(PhotStat, PhotStat.obj_id == Obj.id).order_by(
            (GcnEventObj.status == "confirmed").desc(),
            sa.nulls_last(PhotStat.peak_mag_global.asc()),
            Candidate.passed_at.desc(),
            Candidate.id.desc(),
        )
    elif ranking == "skymap_probability":
        stmt = stmt.order_by(
            (GcnEventObj.status == "confirmed").desc(),
            (GcnEventObj.localization_id == localization_id).desc(),
            Candidate.passed_at.desc(),
            Candidate.id.desc(),
        )
    else:
        stmt = stmt.order_by(
            (GcnEventObj.status == "confirmed").desc(),
            Candidate.passed_at.desc(),
            Candidate.id.desc(),
        )

    rows = session.execute(stmt.limit(max(int(limit) * 4, int(limit)))).all()
    seen = set(excluded)
    matches = []
    for candidate, association, obj, broker_id in rows:
        if obj.id in seen:
            continue
        seen.add(obj.id)
        matches.append(
            {
                "obj_id": obj.id,
                "candidate_id": candidate.id,
                "broker_id": broker_id,
                "filter_id": candidate.filter_id,
                "association_id": association.id,
                "status": association.status,
                "ra": obj.ra,
                "dec": obj.dec,
                "healpix": int(obj.healpix),
            }
        )
        if len(matches) >= int(limit):
            break
    return matches


def broker_counterpart(
    session, filter_ids, group_id, dateobs, localization_id, confirmed=False
):
    matches = broker_counterparts(
        session,
        filter_ids,
        group_id,
        dateobs,
        localization_id,
        confirmed=confirmed,
        limit=1,
    )
    return matches[0] if matches else None


def fields_covering_counterpart(session, instrument_id, healpix, allowed_fields):
    query = (
        sa.select(InstrumentField.field_id)
        .join(
            InstrumentFieldTile,
            InstrumentFieldTile.instrument_field_id == InstrumentField.id,
        )
        .where(
            InstrumentField.instrument_id == instrument_id,
            InstrumentFieldTile.instrument_id == instrument_id,
            InstrumentFieldTile.healpix.contains(sa.literal(healpix, ha.Point)),
        )
        .distinct()
        .order_by(InstrumentField.field_id)
    )
    if allowed_fields:
        query = query.where(InstrumentField.field_id.in_(allowed_fields))
    return list(session.scalars(query))
