"""Pre-classification 'chocolate bet' prediction presets, grading, and summaries.

Reuses SkyPortal's taxonomy lineage helpers (``normalize_class_key``,
``normalized_class_lineages``) and Galactic latitude helper
(``_galactic_latitude_deg``) so guesses never pollute real ``Classification``
rows while still grading accurately against spectroscopic/human classifications.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, datetime, timedelta
from typing import Any

import sqlalchemy as sa

from .astronotes import _galactic_latitude_deg
from .similarity import normalize_class_key, normalized_class_lineages

PREDICTION_PRESETS: dict[str, dict[str, Any]] = {
    "extragalactic": {
        "label": "Extragalactic",
        "options": ("SN Ia", "SN II", "SN Ib/c", "SLSN", "Other"),
    },
    "nuclear": {
        "label": "Nuclear",
        "options": ("TDE", "AGN", "Nuclear SN", "Other"),
    },
    "fast": {
        "label": "Fast transient",
        "options": ("CV", "Afterglow", "Kilonova", "FBOT", "Other"),
    },
    "variable": {
        "label": "Galactic / Variable",
        "options": ("CV", "Flare star", "Periodic", "Nova", "Other"),
    },
}

ALLOWED_PREDICTIONS: tuple[str, ...] = tuple(
    dict.fromkeys(
        opt for preset in PREDICTION_PRESETS.values() for opt in preset["options"]
    )
)

_NUCLEAR_HINTS = (
    "tde",
    "tidal",
    "agn",
    "qso",
    "quasar",
    "blazar",
    "seyfert",
    "nuclear",
)
_FAST_HINTS = ("kilonova", "kn", "grb", "afterglow", "fbot", "lfbot", "fast")
_VARIABLE_HINTS = (
    "cv",
    "cataclysmic",
    "dwarf nova",
    "dn",
    "var",
    "variable",
    "flare",
    "eb",
    "eclipsing",
    "rr lyr",
    "cepheid",
    "mira",
    "yso",
    "periodic",
    "nova",
)

# Normalized class aliases/tokens for each specific high-level bucket.
_BUCKET_ALIASES: dict[str, tuple[str, ...]] = {
    "SN Ia": (
        "ia",
        "iax",
        "ia 91t",
        "ia 91bg",
        "ia pec",
        "ia csm",
        "ia norm",
        "ia 02cx",
    ),
    "SN II": ("ii", "iip", "ii p", "iil", "ii l", "iin", "iib", "ii pec", "ii 87a"),
    "SN Ib/c": (
        "ib",
        "ic",
        "ib/c",
        "ib c",
        "ibn",
        "icn",
        "ic bl",
        "ic pec",
        "stripped envelope",
    ),
    "SLSN": ("slsn", "slsn i", "slsn ii", "ic slsn", "ii slsn", "superluminous"),
    "TDE": ("tde", "tidal disruption"),
    "AGN": ("agn", "qso", "quasar", "blazar", "seyfert", "bl lac", "fsrq", "liner"),
    "Nuclear SN": (
        "supernova",
        "sn",
        "ia",
        "ii",
        "ib",
        "ic",
        "ib/c",
        "ib c",
        "slsn",
        "core collapse",
    ),
    "CV": (
        "cv",
        "cataclysmic",
        "cataclysmic variable",
        "dwarf nova",
        "dn",
        "am cvn",
        "ug",
        "u gem",
        "wz sge",
        "su uma",
        "polar",
        "polars",
        "nova like",
    ),
    "Afterglow": ("afterglow", "grb", "orphan afterglow", "xrf"),
    "Kilonova": ("kilonova", "kn"),
    "FBOT": ("fbot", "lfbot", "fast blue", "cow"),
    "Flare star": (
        "flare",
        "flare star",
        "m dwarf",
        "mdwarf",
        "stellar flare",
        "uv cet",
    ),
    "Periodic": (
        "periodic",
        "eb",
        "eclipsing",
        "rr lyr",
        "rrlyrae",
        "cepheid",
        "delta scuti",
        "dscu",
        "w uma",
        "algol",
        "beta lyr",
        "mira",
        "lpv",
        "pulsating",
    ),
    "Nova": ("nova", "classical nova", "cn", "rn", "recurrent nova"),
}


def infer_prediction_preset(
    ra_deg: float | None = None,
    dec_deg: float | None = None,
    *,
    ml_classes: list[str] | tuple[str, ...] | set[str] | None = None,
    is_fast: bool = False,
    is_gcn_linked: bool = False,
) -> str:
    """Choose the most relevant 4–5 option Chocolate Bet preset for an unclassified object."""
    norm_ml = [normalize_class_key(c) for c in (ml_classes or ()) if c]

    if (
        is_gcn_linked
        or is_fast
        or any(any(h in c for h in _FAST_HINTS) for c in norm_ml)
    ):
        return "fast"
    if any(any(h in c for h in _NUCLEAR_HINTS) for c in norm_ml):
        return "nuclear"
    if any(any(h in c for h in _VARIABLE_HINTS) for c in norm_ml):
        return "variable"
    if ra_deg is not None and dec_deg is not None:
        try:
            gal_b = _galactic_latitude_deg(float(ra_deg), float(dec_deg))
            if abs(gal_b) < 12.0:
                return "variable"
        except (TypeError, ValueError):
            pass
    return "extragalactic"


def _matches_specific_bucket(
    bucket: str,
    actual_norm: str,
    norm_lineages: dict[str, set[str]],
) -> bool:
    aliases = _BUCKET_ALIASES.get(bucket, ())
    if not aliases or not actual_norm:
        return False

    if bucket == "Nova" and any(
        bad in actual_norm
        for bad in ("supernova", "kilonova", "dwarf nova", "nova like")
    ):
        return False

    # tdtax files supernovae, GRBs and kilonovae under "Cataclysmic"
    branch = ({actual_norm} | norm_lineages.get(actual_norm, set())) - {"cataclysmic"}
    for alias in (bucket, *aliases):
        alias_norm = normalize_class_key(alias)
        if not alias_norm:
            continue
        if alias_norm in branch:
            return True
        if len(alias_norm) >= 4 and alias_norm in actual_norm:
            return True
        if actual_norm.startswith((f"{alias_norm} ", f"{alias_norm}/")):
            return True
    return False


def prediction_matches_classification(
    prediction: str | None,
    actual_classification: str | None,
    norm_lineages: dict[str, set[str]] | None = None,
) -> bool | None:
    """Return whether a Chocolate Bet matches the confirmed classification.

    None means the class is too broad to settle the bet ("Supernova" for "SN Ia").
    """
    if not prediction or not actual_classification:
        return False
    actual_norm = normalize_class_key(actual_classification)
    if not actual_norm:
        return False
    lineages = norm_lineages or {}

    if _matches_specific_bucket(prediction, actual_norm, lineages):
        return True
    specific = [b for b in _BUCKET_ALIASES if b != "Nuclear SN"]
    if any(_matches_specific_bucket(b, actual_norm, lineages) for b in specific):
        return False
    candidates = specific if prediction == "Other" else [prediction]
    if any(
        actual_norm in lineages.get(normalize_class_key(alias), ())
        for bucket in candidates
        for alias in (bucket, *_BUCKET_ALIASES.get(bucket, ()))
    ):
        return None
    return prediction == "Other"


async def _load_norm_lineages(session, viewer, taxonomy_ids):
    from ..models import Taxonomy

    if not taxonomy_ids:
        return {}
    taxonomies = (
        await session.scalars(
            Taxonomy.select(viewer).where(Taxonomy.id.in_(taxonomy_ids))
        )
    ).all()
    return normalized_class_lineages(
        [t.hierarchy for t in taxonomies if getattr(t, "hierarchy", None)]
    )


async def prediction_summary_for_objs(session, viewer, user_id, obj_ids):
    """Batch-load Chocolate Bet state, blind-until-guessed crowd counts, and verdicts."""
    from ..models import Classification, Obj, SourcePrediction

    if not obj_ids:
        return {}

    pred_rows = (
        await session.execute(
            SourcePrediction.select(
                viewer,
                columns=[
                    SourcePrediction.obj_id,
                    SourcePrediction.user_id,
                    SourcePrediction.prediction,
                    SourcePrediction.created_at,
                ],
            ).where(SourcePrediction.obj_id.in_(obj_ids))
        )
    ).all()

    cls_rows = (
        await session.execute(
            Classification.select(
                viewer,
                columns=[
                    Classification.obj_id,
                    Classification.classification,
                    Classification.ml,
                    Classification.taxonomy_id,
                    Classification.created_at,
                ],
            )
            .where(
                Classification.obj_id.in_(obj_ids),
                sa.or_(
                    Classification.probability.is_(None),
                    Classification.probability > 0,
                ),
            )
            .order_by(Classification.ml.asc(), Classification.created_at.desc())
        )
    ).all()

    coord_rows = (
        await session.execute(
            sa.select(Obj.id, Obj.ra, Obj.dec).where(Obj.id.in_(obj_ids))
        )
    ).all()
    coords_by_obj = {oid: (ra, dec) for oid, ra, dec in coord_rows}

    human_cls: dict[str, tuple[str, int | None]] = {}
    ml_classes_by_obj: dict[str, list[str]] = defaultdict(list)
    taxonomy_ids: set[int] = set()
    for oid, cls_name, is_ml, tax_id, _ts in cls_rows:
        if not cls_name:
            continue
        if not is_ml:
            if oid not in human_cls:
                human_cls[oid] = (cls_name, tax_id)
                if tax_id is not None:
                    taxonomy_ids.add(tax_id)
        else:
            ml_classes_by_obj[oid].append(cls_name)

    norm_lineages = (
        await _load_norm_lineages(session, viewer, taxonomy_ids)
        if pred_rows and taxonomy_ids
        else {}
    )

    counts_by_obj: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    my_pred_by_obj: dict[str, str] = {}
    totals_by_obj: dict[str, int] = defaultdict(int)
    for oid, uid, pred, _ts in pred_rows:
        counts_by_obj[oid][pred] += 1
        totals_by_obj[oid] += 1
        if uid == user_id:
            my_pred_by_obj[oid] = pred

    summaries: dict[str, dict[str, Any]] = {}
    for oid in obj_ids:
        actual = human_cls.get(oid, (None, None))[0]
        closed = actual is not None
        my_pred = my_pred_by_obj.get(oid)
        total = totals_by_obj.get(oid, 0)
        ra, dec = coords_by_obj.get(oid, (None, None))
        default_preset = infer_prediction_preset(
            ra, dec, ml_classes=ml_classes_by_obj.get(oid)
        )
        # Keep crowd consensus hidden until the viewer locks in a call or betting closes.
        reveal_counts = bool(my_pred or closed)
        my_won = (
            prediction_matches_classification(my_pred, actual, norm_lineages)
            if (closed and my_pred)
            else None
        )
        summaries[oid] = {
            "total": total,
            "my_prediction": my_pred,
            "closed": closed,
            "actual_classification": actual,
            "my_won": my_won,
            "counts": dict(counts_by_obj[oid]) if reveal_counts and total > 0 else None,
            "default_preset": default_preset,
        }
    return summaries


async def user_prediction_payoffs(session, viewer, user_id, limit=5, window_days=30):
    """Return the user's rolling Chocolate Bet record and recently resolved bets."""
    from ..models import Classification, SourcePrediction

    since = datetime.now(UTC).replace(tzinfo=None) - timedelta(days=window_days)
    my_rows = (
        await session.execute(
            SourcePrediction.select(
                viewer,
                columns=[
                    SourcePrediction.obj_id,
                    SourcePrediction.prediction,
                    SourcePrediction.created_at,
                ],
            )
            .where(
                SourcePrediction.user_id == user_id,
                SourcePrediction.created_at > since,
            )
            .order_by(SourcePrediction.created_at.desc())
            .limit(100)
        )
    ).all()
    if not my_rows:
        return {"wins": 0, "total_resolved": 0, "open": 0, "resolved": []}

    obj_ids = [oid for oid, _, _ in my_rows]
    cls_rows = (
        await session.execute(
            Classification.select(
                viewer,
                columns=[
                    Classification.obj_id,
                    Classification.classification,
                    Classification.taxonomy_id,
                    Classification.created_at,
                ],
            )
            .where(
                Classification.obj_id.in_(obj_ids),
                Classification.ml.is_(False),
                sa.or_(
                    Classification.probability.is_(None),
                    Classification.probability > 0,
                ),
            )
            .order_by(Classification.created_at.desc())
        )
    ).all()

    latest_cls: dict[str, tuple[str, int | None, datetime]] = {}
    taxonomy_ids: set[int] = set()
    for oid, cls_name, tax_id, cls_ts in cls_rows:
        if cls_name and oid not in latest_cls:
            latest_cls[oid] = (cls_name, tax_id, cls_ts)
            if tax_id is not None:
                taxonomy_ids.add(tax_id)

    norm_lineages = await _load_norm_lineages(session, viewer, taxonomy_ids)

    wins = 0
    total_resolved = 0
    open_count = 0
    resolved_items = []
    for oid, pred, pred_ts in my_rows:
        hit = latest_cls.get(oid)
        if hit is None:
            open_count += 1
            continue
        actual_cls, _tax_id, cls_ts = hit
        if cls_ts < pred_ts:
            continue
        won = prediction_matches_classification(pred, actual_cls, norm_lineages)
        if won is None:
            open_count += 1
            continue
        total_resolved += 1
        if won:
            wins += 1
        if len(resolved_items) < limit:
            resolved_items.append(
                {
                    "obj_id": oid,
                    "prediction": pred,
                    "actual_classification": actual_cls,
                    "won": won,
                }
            )

    return {
        "wins": wins,
        "total_resolved": total_resolved,
        "open": open_count,
        "resolved": resolved_items,
    }


async def top_predictors(
    session,
    viewer,
    *,
    since_days_ago: float = 30.0,
    limit: int = 100,
    team_group_ids=None,
):
    """Rank human users by resolved Chocolate Bet wins within ``since_days_ago``."""
    from ..models import Classification, Source, SourcePrediction, User

    cutoff = datetime.now(UTC).replace(tzinfo=None) - timedelta(days=since_days_ago)
    pred_stmt = SourcePrediction.select(
        viewer,
        columns=[
            SourcePrediction.obj_id,
            SourcePrediction.user_id,
            SourcePrediction.prediction,
            SourcePrediction.created_at,
        ],
    ).where(
        SourcePrediction.created_at >= cutoff,
        SourcePrediction.user_id != 1,
        SourcePrediction.user_id.not_in(sa.select(User.id).where(User.is_bot)),
    )
    if team_group_ids is not None:
        pred_stmt = pred_stmt.where(
            SourcePrediction.obj_id.in_(
                sa.select(Source.obj_id).where(
                    Source.group_id.in_(team_group_ids),
                    Source.active.is_(True),
                )
            )
        )
    pred_rows = (await session.execute(pred_stmt)).all()
    if not pred_rows:
        return []

    obj_ids = {oid for oid, _, _, _ in pred_rows}
    cls_rows = (
        await session.execute(
            Classification.select(
                viewer,
                columns=[
                    Classification.obj_id,
                    Classification.classification,
                    Classification.taxonomy_id,
                    Classification.created_at,
                ],
            )
            .where(
                Classification.obj_id.in_(obj_ids),
                Classification.ml.is_(False),
                sa.or_(
                    Classification.probability.is_(None),
                    Classification.probability > 0,
                ),
            )
            .order_by(Classification.created_at.desc())
        )
    ).all()

    latest_cls: dict[str, tuple[str, int | None, datetime]] = {}
    taxonomy_ids: set[int] = set()
    for oid, cls_name, tax_id, cls_ts in cls_rows:
        if cls_name and oid not in latest_cls:
            latest_cls[oid] = (cls_name, tax_id, cls_ts)
            if tax_id is not None:
                taxonomy_ids.add(tax_id)
    if not latest_cls:
        return []

    norm_lineages = await _load_norm_lineages(session, viewer, taxonomy_ids)

    stats: dict[int, list[int]] = defaultdict(lambda: [0, 0])  # [wins, resolved]
    for oid, uid, pred, pred_ts in pred_rows:
        hit = latest_cls.get(oid)
        if hit is None:
            continue
        actual_cls, _tax_id, cls_ts = hit
        if cls_ts < pred_ts:
            continue
        won = prediction_matches_classification(pred, actual_cls, norm_lineages)
        if won is None:
            continue
        stats[uid][1] += 1
        if won:
            stats[uid][0] += 1

    ranked = sorted(
        (
            (wins, resolved, wins / resolved, uid)
            for uid, (wins, resolved) in stats.items()
            if resolved > 0
        ),
        key=lambda row: (row[0], row[2], row[1]),
        reverse=True,
    )
    return [(wins, resolved, uid) for wins, resolved, _rate, uid in ranked[:limit]]
