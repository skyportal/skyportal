"""Light-curve features and feedback for the source anomaly review queue."""

import re
from datetime import timedelta

import numpy as np
import sqlalchemy as sa

from baselayer.app.env import load_env

_, cfg = load_env()

METRIC_ORIGIN = "skyportal-anomaly-review"
REVIEW_LABELS = frozenset({"interesting", "routine", "skip"})
# Above any light-curve score, so that flagged sources are reviewed first.
FLAG_BONUS = 2.0
# As much as a light curve matching an interesting one.
LOOK_ALIKE_BONUS = 0.5
# One shared neighbour is weak evidence: most are ordinary sources.
MIN_MATCHED_EXAMPLES = 2


def metric_name(queue_id):
    return f"queue-{queue_id}"


def review_origin(queue_id):
    """The origin of the annotations holding a queue's verdicts."""
    return f"{METRIC_ORIGIN}:{metric_name(queue_id)}"


def comment_pattern(terms):
    """A Postgres regex finding words that start with a term, as in "50d rise"."""
    return f"(^|[^[:alpha:]])({'|'.join(re.escape(term) for term in terms)})"


def flagging_comments(queue, now):
    """The latest comment flagging each of the group's sources, or None."""
    from skyportal.models import Comment, Group, GroupComment, Source, User

    if not queue.commenter_ids or not queue.comment_terms:
        return None
    return (
        sa.select(
            Comment.obj_id,
            Comment.id.label("comment_id"),
            Comment.text,
            sa.func.coalesce(
                sa.func.nullif(
                    sa.func.concat_ws(" ", User.first_name, User.last_name), ""
                ),
                User.username,
            ).label("author"),
        )
        .join(User, User.id == Comment.author_id)
        .where(
            Comment.author_id.in_(queue.commenter_ids),
            Comment.created_at >= now - timedelta(days=queue.days),
            Comment.text.op("~*")(comment_pattern(queue.comment_terms)),
            Comment.system.is_(False),
            Comment.bot.is_(False),
            # The whole group sees the flags, so it must see the comments.
            sa.exists().where(
                GroupComment.comment_id == Comment.id,
                GroupComment.group_id == Group.id,
                sa.or_(
                    Group.id == queue.group_id,
                    Group.name == cfg["misc.public_group_name"],
                ),
            ),
            sa.exists().where(
                Source.obj_id == Comment.obj_id,
                Source.group_id == queue.group_id,
                Source.active.is_(True),
            ),
        )
        .distinct(Comment.obj_id)
        .order_by(Comment.obj_id, Comment.created_at.desc())
    )


def add_flags(scores, flagged, reviews):
    """Put flagged sources first, even those too sparsely observed to be scored."""
    for obj_id in flagged:
        if obj_id not in reviews:
            scores[obj_id] = scores.get(obj_id, 0) + FLAG_BONUS
    return scores


def matched_examples(look_alikes):
    """The interesting sources each look-alike resembles, if there are enough."""
    matches = {}
    for example, obj_ids in look_alikes.items():
        for obj_id in obj_ids:
            matches.setdefault(obj_id, []).append(example)
    return {
        obj_id: examples
        for obj_id, examples in matches.items()
        if len(examples) >= MIN_MATCHED_EXAMPLES
    }


def add_look_alikes(scores, obj_ids, reviews):
    """Raise look-alikes, even those too sparsely observed to be scored."""
    for obj_id in obj_ids:
        if obj_id not in reviews:
            scores[obj_id] = scores.get(obj_id, 0) + LOOK_ALIKE_BONUS
    return scores


def publish_metric(queue):
    """Give a queue the priority metric that lists it in the Source List."""
    from skyportal.models import PriorityMetric

    if queue.metric is None:
        queue.metric = PriorityMetric(
            origin=METRIC_ORIGIN,
            name=metric_name(queue.id),
            description="Light-curve outliers ranked using group review decisions.",
            higher_is_better=True,
            author_id=queue.author_id,
            groups=[queue.group],
        )
    queue.metric.display_name = (
        f"Anomaly review ({queue.group.name}, {queue.instrument.name} "
        f"{'+'.join(queue.bands)})"
    )


def _detections(points, min_snr):
    detections = {}
    for mjd, flux, error in points:
        if not np.isfinite([mjd, flux, error]).all() or flux <= 0 or error <= 0:
            continue
        snr = flux / error
        if snr >= min_snr and snr > detections.get(mjd, (0, 0))[0]:
            detections[mjd] = (snr, flux)
    return detections


def _magnitudes(detections, times):
    return -2.5 * np.log10([detections[mjd][1] for mjd in times])


def _summarize(times, mags):
    if len(set(times)) < 5:
        return None

    low, high = np.percentile(mags, [10, 90])
    quarter = max(1, len(mags) // 4)
    return (
        high - low,
        np.log1p(times[-1] - times[0]),
        np.median(mags[-quarter:]) - np.median(mags[:quarter]),
    )


def light_curve_features(points, min_snr):
    """Summarize one band from at least five distinct detected epochs."""
    detections = _detections(points, min_snr)
    times = sorted(detections)
    return _summarize(times, _magnitudes(detections, times))


def multiband_light_curve_features(points_by_band, min_snr):
    """Summarize pooled detections from bands with at least two epochs each."""
    if len(points_by_band) == 1:
        return light_curve_features(next(iter(points_by_band.values())), min_snr)

    samples = []
    for band in sorted(points_by_band):
        detections = _detections(points_by_band[band], min_snr)
        if len(detections) < 2:
            continue
        times = sorted(detections)
        mags = _magnitudes(detections, times)
        # Band offsets can otherwise masquerade as variability.
        samples.extend(zip(times, mags - np.median(mags), strict=True))

    if not samples:
        return None
    times, mags = zip(*sorted(samples, key=lambda sample: sample[0]), strict=True)
    return _summarize(times, mags)


def rank_anomalies(features, reviews):
    """Score pending sources against the cohort and its reviewed examples."""
    if not features:
        return {}

    ids = list(features)
    values = np.array(list(features.values()))
    q25, q75 = np.percentile(values, [25, 75], axis=0)
    # Floors keep tiny magnitude or cadence differences from dominating.
    scale = np.maximum(q75 - q25, [0.05, 0.25, 0.05])
    normalized = (values - np.median(values, axis=0)) / scale
    labels = np.array([reviews.get(obj_id, "") for obj_id in ids])
    pending = ~np.isin(labels, list(REVIEW_LABELS))
    candidates = normalized[pending]
    if not len(candidates):
        return {}

    distance = np.sqrt(np.mean(candidates**2, axis=1))
    scores = distance / (1 + distance)
    for label, weight in (("interesting", 0.5), ("routine", -0.5)):
        examples = normalized[labels == label]
        if len(examples):
            squared_distance = np.full(len(candidates), np.inf)
            for example in examples:
                np.minimum(
                    squared_distance,
                    np.mean((candidates - example) ** 2, axis=1),
                    out=squared_distance,
                )
            scores += weight * np.exp(-squared_distance / 2)

    return dict(zip(np.array(ids)[pending].tolist(), scores.tolist(), strict=True))
