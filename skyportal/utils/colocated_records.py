"""Other records of the same transient: objects saved within a few arcseconds.

A TNS-named record (2025afws) and the survey's own record of the transient
(ZTF25acgbeof) are separate objects, and the data people add usually lands on
only one of them.
"""

from datetime import datetime
from typing import Any

import conesearch_alchemy as ca
import sqlalchemy as sa

from ..models import Classification, Comment, Group, Obj, Photometry
from .calculations import great_circle_distance
from .survey import match_radius_arcsec

COLOCATED_RADIUS_ARCSEC = 5.0


def record_counts(
    obj_id: str,
    group_ids: list[int],
    session,
    *,
    as_of_dt: datetime | None = None,
) -> dict[str, int]:
    """How many classifications, detections and comments the reader can see on obj_id."""
    counts = {}
    for key, model in (
        ("n_classifications", Classification),
        ("n_photometry", Photometry),
        ("n_comments", Comment),
    ):
        stmt = model.select(session.user_or_token, mode="read").where(
            model.obj_id == obj_id
        )
        if model is Photometry:
            stmt = stmt.where(Photometry.mag.isnot(None))
        if group_ids:
            stmt = stmt.where(model.groups.any(Group.id.in_(group_ids)))
        if as_of_dt is not None:
            stmt = stmt.where(model.created_at <= as_of_dt)
        counts[key] = int(
            session.scalar(sa.select(sa.func.count(sa.distinct(stmt.subquery().c.id))))
            or 0
        )
    return counts


def colocated_records(
    obj_id: str,
    ra: float | None,
    dec: float | None,
    group_ids: list[int],
    session,
    *,
    as_of_dt: datetime | None = None,
    limit: int = 5,
) -> list[dict[str, Any]]:
    """Objects other than obj_id within COLOCATED_RADIUS_ARCSEC (less for two
    space-based records), with what each holds.

    Unlike a source's `duplicates`, this includes objects no group of the reader
    has saved. Moving objects are left out: they only pass through.
    """
    if ra is None or dec is None:
        return []
    stmt = Obj.select(session.user_or_token, mode="read").where(
        Obj.within(ca.Point(ra=ra, dec=dec), COLOCATED_RADIUS_ARCSEC / 3600),
        Obj.id != obj_id,
        Obj.is_roid.isnot(True),
    )
    if as_of_dt is not None:
        stmt = stmt.where(Obj.created_at <= as_of_dt)
    # Filter and sort before the limit, so resolved neighbours never crowd out
    # the nearest records.
    nearby = []
    for obj in session.scalars(stmt).unique().all():
        separation = great_circle_distance(ra, dec, obj.ra, obj.dec) * 3600
        if separation <= match_radius_arcsec(obj_id, obj.id, COLOCATED_RADIUS_ARCSEC):
            nearby.append((separation, obj))
    nearby.sort(key=lambda pair: pair[0])
    return [
        {
            "obj_id": obj.id,
            "separation_arcsec": separation,
            "tns_name": getattr(obj, "tns_name", None),
            "redshift": getattr(obj, "redshift", None),
            **record_counts(obj.id, group_ids, session, as_of_dt=as_of_dt),
        }
        for separation, obj in nearby[:limit]
    ]


def is_richer(record: dict[str, Any], base: dict[str, Any]) -> bool:
    """Whether record holds something base lacks: a redshift, classifications,
    comments, or a substantially longer light curve."""
    n_base_phot = int(base.get("n_photometry") or 0)
    return bool(
        (base.get("redshift") is None and record.get("redshift") is not None)
        or (
            not base.get("n_classifications")
            and int(record.get("n_classifications") or 0) > 0
        )
        or (not base.get("n_comments") and int(record.get("n_comments") or 0) > 0)
        or int(record.get("n_photometry") or 0) >= max(2 * n_base_phot, n_base_phot + 2)
    )
