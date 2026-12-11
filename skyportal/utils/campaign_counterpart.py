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
)


def broker_counterpart(
    session, filter_ids, group_id, dateobs, localization_id, confirmed=False
):
    if not filter_ids:
        return None
    statuses = ("confirmed",) if confirmed else ("confirmed", "pending")
    result = session.execute(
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
        .order_by(
            (GcnEventObj.status == "confirmed").desc(),
            Candidate.passed_at.desc(),
            Candidate.id.desc(),
        )
        .limit(1)
    ).first()
    if result is None:
        return None
    candidate, association, obj, broker_id = result
    return {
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
