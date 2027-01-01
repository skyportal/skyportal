import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import sqlalchemy as sa
from astropy.time import Time

from baselayer.app.env import load_env
from baselayer.app.flow import Flow
from baselayer.app.models import init_db, new_session
from baselayer.log import make_log
from skyportal.broker_apis.interface import survey_permissions
from skyportal.models import (
    Annotation,
    AnomalyQueue,
    Broker,
    Group,
    GroupPhotometry,
    GroupUser,
    Obj,
    ObjPriorityScore,
    Photometry,
    Source,
)
from skyportal.models.photometry import REDUCED_IMAGE_ORIGIN
from skyportal.utils.anomaly_review import (
    REVIEW_LABELS,
    add_flags,
    add_look_alikes,
    flagging_comments,
    matched_examples,
    multiband_light_curve_features,
    publish_metric,
    rank_anomalies,
    review_origin,
)
from skyportal.utils.naive_datetime import utcnow_naive
from skyportal.utils.services import check_loaded

_, cfg = load_env()
log = make_log("anomaly_review")

init_db(**cfg["database"])

POLL_SECONDS = 10
RESCORE_INTERVAL = timedelta(hours=1)
# Outlives a few missed runs, so a short outage does not empty the queues.
SCORE_LIFETIME = timedelta(hours=24)
MAX_SOURCES = 5000
MAX_EXAMPLES = 50
LOOK_ALIKES_PER_EXAMPLE = 10
SEARCH_THREADS = 8


def due_queue_ids(session):
    """Queues never scored, scored too long ago, or reviewed since."""
    reviewed = sa.exists().where(
        Annotation.origin == sa.func.concat(review_origin(""), AnomalyQueue.id),
        Annotation.modified > AnomalyQueue.last_run,
    )
    return session.scalars(
        sa.select(AnomalyQueue.id)
        .where(
            AnomalyQueue.active.is_(True),
            sa.or_(
                AnomalyQueue.last_run.is_(None),
                AnomalyQueue.last_run <= utcnow_naive() - RESCORE_INTERVAL,
                reviewed,
            ),
        )
        .order_by(AnomalyQueue.last_run.nulls_first())
    ).all()


def search_look_alikes(broker, obj_id, permissions):
    """IDs of the objects closest to one, or None if the search failed."""
    try:
        neighbors = broker.broker_class.similar_objects(
            broker,
            obj_id,
            None,
            top_k=LOOK_ALIKES_PER_EXAMPLE,
            permissions=permissions,
        )
    except Exception as e:
        log(f"Similarity search failed for {obj_id}: {e}")
        return None
    return [neighbor["object_id"] for neighbor in neighbors or []]


def example_ids(session, queue, now):
    """Sources marked interesting, then unreviewed ones flagged by a comment."""
    verdict = Annotation.data["verdict"].as_string()
    reviews = session.execute(
        sa.select(Annotation.obj_id, verdict)
        .where(Annotation.origin == review_origin(queue.id), verdict.in_(REVIEW_LABELS))
        .order_by(Annotation.modified.desc())
    ).all()
    interesting = [obj_id for obj_id, label in reviews if label == "interesting"]
    statement = flagging_comments(queue, now)
    flags = [] if statement is None else session.execute(statement).all()
    reviewed = {obj_id for obj_id, _ in reviews}
    # Comment IDs increase with time, so this puts the latest first.
    flagged = [
        flag.obj_id
        for flag in sorted(flags, key=lambda flag: flag.comment_id, reverse=True)
        if flag.obj_id not in reviewed
    ]
    return (interesting + flagged)[:MAX_EXAMPLES]


def find_look_alikes(session, queue, now):
    """The group's recent sources closest to each interesting or flagged one."""
    brokers = session.scalars(
        sa.select(Broker).where(Broker.active.is_(True)).order_by(Broker.id)
    )
    broker = next(
        (b for b in brokers if b.broker_class.implements()["similar_objects"]), None
    )
    if broker is None:
        return {}
    examples = example_ids(session, queue, now)
    permissions = survey_permissions(session.get(Group, queue.group_id).streams)
    # The searches can be slow, so they must not hold a transaction open.
    session.expunge(broker)
    session.commit()
    with ThreadPoolExecutor(SEARCH_THREADS) as pool:
        results = pool.map(
            lambda obj_id: search_look_alikes(broker, obj_id, permissions), examples
        )
        found = dict(zip(examples, results, strict=True))
    for example, obj_ids in found.items():
        if obj_ids is None:
            found[example] = queue.look_alikes.get(example, [])

    listed = set(
        session.scalars(
            sa.select(Source.obj_id).where(
                Source.obj_id.in_({i for obj_ids in found.values() for i in obj_ids}),
                Source.group_id == queue.group_id,
                Source.active.is_(True),
                Source.saved_at >= now - timedelta(days=queue.days),
            )
        )
    )
    return {
        example: kept
        for example, obj_ids in found.items()
        if (kept := [i for i in obj_ids if i in listed and i != example])
    }


def rank_queue(session, queue, now):
    """Score the queue's unreviewed sources, keyed by object ID."""
    since = now - timedelta(days=queue.days)
    statement = flagging_comments(queue, now)
    flagged = (
        [] if statement is None else [row.obj_id for row in session.execute(statement)]
    )
    recent = (
        sa.select(Source.obj_id)
        .where(
            Source.group_id == queue.group_id,
            Source.active.is_(True),
            Source.saved_at >= since,
        )
        .order_by(Source.saved_at.desc(), Source.obj_id)
        .limit(MAX_SOURCES)
    )
    # A slow riser can be flagged long after it was saved.
    cohort = sa.union(
        recent.subquery().select(),
        sa.select(Obj.id.label("obj_id")).where(Obj.id.in_(flagged)),
    ).cte("cohort")
    # OFFSET 0 makes Postgres read one source at a time, not the whole table.
    detections = (
        sa.select(
            Photometry.id,
            Photometry.filter,
            Photometry.mjd,
            Photometry.flux,
            Photometry.fluxerr,
        )
        .where(
            Photometry.obj_id == cohort.c.obj_id,
            Photometry.instrument_id == queue.instrument_id,
            Photometry.filter.in_(queue.bands),
            Photometry.mjd.between(Time(since).mjd, Time(now).mjd),
            Photometry.origin.is_distinct_from(REDUCED_IMAGE_ORIGIN),
            sa.exists().where(
                GroupPhotometry.photometr_id == Photometry.id,
                GroupPhotometry.group_id == queue.group_id,
            ),
        )
        .offset(0)
        .lateral()
    )
    photometry = session.execute(
        sa.select(
            cohort.c.obj_id,
            detections.c.filter,
            detections.c.mjd,
            detections.c.flux,
            detections.c.fluxerr,
        )
        .select_from(cohort)
        .join(detections, sa.true())
        .order_by(cohort.c.obj_id, detections.c.id)
    )
    points = defaultdict(dict)
    for obj_id, band, mjd, flux, error in photometry:
        points[obj_id].setdefault(band, []).append((mjd, flux, error))
    min_snr = cfg["misc.photometry_detection_threshold_nsigma"]
    features = {
        obj_id: summary
        for obj_id, observations in points.items()
        if (summary := multiband_light_curve_features(observations, min_snr))
        is not None
    }
    verdict = Annotation.data["verdict"].as_string()
    reviews = dict(
        session.execute(
            sa.select(Annotation.obj_id, verdict).where(
                Annotation.origin == review_origin(queue.id),
                verdict.in_(REVIEW_LABELS),
            )
        ).all()
    )
    scores = rank_anomalies(features, reviews)
    add_look_alikes(scores, matched_examples(queue.look_alikes), reviews)
    return add_flags(scores, flagged, reviews)


def publish_scores(session, queue, scores, now):
    existing = {
        row.obj_id: row
        for row in session.scalars(
            sa.select(ObjPriorityScore)
            .where(ObjPriorityScore.metric_id == queue.metric_id)
            .with_for_update()
        )
    }
    for obj_id, score in scores.items():
        row = existing.pop(obj_id, None)
        if row is None:
            row = ObjPriorityScore(obj_id=obj_id, metric_id=queue.metric_id)
            session.add(row)
        elif row.score != score:
            row.prev_score = row.score
        row.score = score
        row.reason = (
            f"{'+'.join(queue.bands)} light-curve outlier score informed by "
            "group reviews, comments and similar sources"
        )
        row.expires_at = now + SCORE_LIFETIME
        row.author_id = queue.author_id
    for row in existing.values():
        if row.expires_at is None or row.expires_at > now:
            row.expires_at = now


def score_queue(queue_id):
    """Rescore one queue and tell its group. A failure is recorded on the queue."""
    # Taken before reading the verdicts, so one that lands mid-run triggers another.
    now = utcnow_naive()
    with new_session() as session:
        try:
            queue = session.get(AnomalyQueue, queue_id)
            if queue is None:
                return
            look_alikes = find_look_alikes(session, queue, now)
            queue = session.scalar(
                sa.select(AnomalyQueue)
                .where(AnomalyQueue.id == queue_id, AnomalyQueue.active.is_(True))
                .with_for_update(of=AnomalyQueue)
                .execution_options(populate_existing=True)
            )
            # Turned off or deleted since it was listed.
            if queue is None:
                return
            publish_metric(queue)
            session.flush()
            queue.look_alikes = look_alikes
            scores = rank_queue(session, queue, now)
            publish_scores(session, queue, scores, now)
            queue.last_run = now
            queue.last_error = None
            queue.num_scored = len(scores)
            session.commit()
        except Exception as e:
            session.rollback()
            log(f"Failed to score anomaly queue {queue_id}: {e}")
            session.execute(
                sa.update(AnomalyQueue)
                .where(AnomalyQueue.id == queue_id)
                .values(last_run=now, last_error="Scoring failed. Retrying hourly.")
            )
            session.commit()

        group_id, metric_id = session.execute(
            sa.select(AnomalyQueue.group_id, AnomalyQueue.metric_id).where(
                AnomalyQueue.id == queue_id
            )
        ).one_or_none() or (None, None)
        user_ids = session.scalars(
            sa.select(GroupUser.user_id).where(GroupUser.group_id == group_id)
        ).all()
    flow = Flow()
    for user_id in user_ids:
        flow.push(user_id, "skyportal/REFRESH_ANOMALY_QUEUES", {"metric_id": metric_id})


@check_loaded(logger=log)
def service(*args, **kwargs):
    while True:
        try:
            with new_session() as session:
                queue_ids = due_queue_ids(session)
            for queue_id in queue_ids:
                score_queue(queue_id)
        except Exception as e:
            log(f"Error scoring anomaly queues: {e}")
        time.sleep(POLL_SECONDS)


if __name__ == "__main__":
    service()
