#!/usr/bin/env python

import argparse
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from urllib.parse import quote

import sqlalchemy as sa
from astropy.time import Time
from sqlalchemy.orm import selectinload

from skyportal.utils.anomaly_review import (
    METRIC_ORIGIN,
    REVIEW_LABELS,
    multiband_light_curve_features,
    rank_anomalies,
)


def score_queue(session, args, min_snr):
    from skyportal.models import (
        Annotation,
        Group,
        GroupAnnotation,
        GroupPhotometry,
        GroupUser,
        Instrument,
        ObjPriorityScore,
        Photometry,
        PriorityMetric,
        Source,
    )

    group = session.scalar(
        sa.select(Group).where(Group.id == args.group_id).with_for_update()
    )
    if group is None or not session.scalar(
        sa.select(GroupUser.id).where(
            GroupUser.group_id == group.id, GroupUser.user_id == args.author_id
        )
    ):
        raise ValueError("The score author must be a member of the review group.")

    instrument = session.get(Instrument, args.instrument_id)
    bands = sorted(set(args.band))
    if instrument is None or not set(bands).issubset(instrument.filters or []):
        raise ValueError("Choose an existing instrument and filters it supports.")

    band_label = "+".join(bands)
    metric_name = f"group-{group.id}-instrument-{instrument.id}-{band_label}"
    if len(bands) > 1:
        band_key = "+".join(quote(band, safe="") for band in bands)
        metric_name = (
            f"group-{group.id}-multiband-instrument-{instrument.id}-{band_key}"
        )
    metric = session.scalar(
        sa.select(PriorityMetric)
        .options(selectinload(PriorityMetric.groups))
        .where(
            PriorityMetric.origin == METRIC_ORIGIN, PriorityMetric.name == metric_name
        )
        .with_for_update()
    )
    if metric is None:
        metric = PriorityMetric(
            origin=METRIC_ORIGIN,
            name=metric_name,
            display_name=f"Anomaly review ({group.name}, {instrument.name} {band_label})",
            description="Light-curve outliers ranked using group review decisions.",
            higher_is_better=True,
            author_id=args.author_id,
            groups=[group],
        )
        session.add(metric)
        session.flush()
    elif {g.id for g in metric.groups} != {group.id} or not metric.higher_is_better:
        raise ValueError(
            "The anomaly metric must be scoped to the review group and sort descending."
        )

    now = datetime.now(UTC).replace(tzinfo=None)
    since = now - timedelta(days=args.days)
    cohort = (
        sa.select(Source.obj_id)
        .where(
            Source.group_id == group.id,
            Source.active.is_(True),
            Source.saved_at >= since,
        )
        .order_by(Source.saved_at.desc(), Source.obj_id)
        .limit(args.limit)
        .cte("cohort")
    )
    photometry = session.execute(
        sa.select(
            Photometry.obj_id,
            Photometry.filter,
            Photometry.mjd,
            Photometry.flux,
            Photometry.fluxerr,
        )
        .join(cohort, cohort.c.obj_id == Photometry.obj_id)
        .join(GroupPhotometry, GroupPhotometry.photometr_id == Photometry.id)
        .where(
            GroupPhotometry.group_id == group.id,
            Photometry.instrument_id == instrument.id,
            Photometry.filter.in_(bands),
            Photometry.mjd.between(Time(since).mjd, Time(now).mjd),
        )
        .order_by(Photometry.obj_id, Photometry.id)
    )
    points = defaultdict(dict)
    for obj_id, band, mjd, flux, error in photometry:
        points[obj_id].setdefault(band, []).append((mjd, flux, error))
    features = {
        obj_id: summary
        for obj_id, observations in points.items()
        if (summary := multiband_light_curve_features(observations, min_snr))
        is not None
    }
    reviews = dict(
        session.execute(
            sa.select(Annotation.obj_id, Annotation.data["verdict"].as_string())
            .join(cohort, cohort.c.obj_id == Annotation.obj_id)
            .join(GroupAnnotation, GroupAnnotation.annotation_id == Annotation.id)
            .where(
                GroupAnnotation.group_id == group.id,
                Annotation.origin == f"{METRIC_ORIGIN}:{metric_name}",
                Annotation.data["verdict"].as_string().in_(REVIEW_LABELS),
            )
        ).all()
    )
    scores = rank_anomalies(features, reviews)
    reason = f"{band_label} light-curve outlier score informed by group reviews"
    expiry = now + timedelta(hours=24)
    existing = {
        row.obj_id: row
        for row in session.scalars(
            sa.select(ObjPriorityScore)
            .where(
                ObjPriorityScore.metric_id == metric.id,
                sa.or_(
                    ObjPriorityScore.obj_id.in_(scores),
                    ObjPriorityScore.expires_at.is_(None),
                    ObjPriorityScore.expires_at > now,
                ),
            )
            .with_for_update()
        )
    }
    for obj_id, score in scores.items():
        row = existing.pop(obj_id, None)
        if row is None:
            row = ObjPriorityScore(obj_id=obj_id, metric_id=metric.id)
            session.add(row)
        elif row.score != score:
            row.prev_score = row.score
        row.score = score
        row.reason = reason
        row.expires_at = expiry
        row.author_id = args.author_id

    for row in existing.values():
        row.expires_at = now

    return metric.id, len(scores)


def main():
    parser = argparse.ArgumentParser(description="Rescore a group's anomaly queue.")
    parser.add_argument("-C", "--config", action="append", help="SkyPortal config file")
    parser.add_argument("--group-id", type=int, required=True)
    parser.add_argument("--instrument-id", type=int, required=True)
    parser.add_argument(
        "--band",
        action="append",
        required=True,
        help="Filter to score. Repeat for multiband photometry.",
    )
    parser.add_argument("--author-id", type=int, required=True)
    parser.add_argument("--days", type=int, default=30)
    parser.add_argument("--limit", type=int, default=500)
    args = parser.parse_args()
    if args.days < 1 or not 1 <= args.limit <= 5000:
        parser.error("--days must be positive and --limit must be between 1 and 5000.")

    from baselayer.app.env import load_env
    from skyportal.models import DBSession, init_db

    _, cfg = load_env()
    init_db(**cfg["database"])
    with DBSession() as session, session.begin():
        metric_id, count = score_queue(
            session, args, cfg["misc.photometry_detection_threshold_nsigma"]
        )
    print(f"Published {count} scores. Open /sources?priorityMetricId={metric_id}.")


if __name__ == "__main__":
    main()
