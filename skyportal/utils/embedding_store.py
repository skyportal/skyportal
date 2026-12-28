"""Searching the summary embeddings kept in pgvector.

Reads are scoped to one embedding model, since Postgres cannot compare vectors of
different widths. Callers pass the objs the requester may read as a subquery, so
the access rule stays in `Source.select` rather than being copied here.
"""

__all__ = [
    "vector_literal",
    "parse_vector",
    "upsert_embedding",
    "delete_embedding",
    "search_embeddings",
    "search_embeddings_by_obj",
    "centroid_similarity",
]

import math
from collections import defaultdict

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import insert

from ..models import Obj, SummaryEmbedding
from ..models.summary_embedding import Vector

_embeddings = SummaryEmbedding.c
_objs = Obj.__table__


def vector_literal(vector) -> str:
    """A float sequence in the text form pgvector parses, cast in the statement."""
    components = [float(v) for v in vector]
    # pgvector takes no NaN or infinity, and says so from deep inside a statement.
    if not all(math.isfinite(v) for v in components):
        raise ValueError("A vector cannot hold NaN or infinity")
    return "[" + ",".join(repr(v) for v in components) + "]"


def parse_vector(raw):
    """Parse a pgvector text literal or sequence into a list of floats."""
    if raw is None:
        return None
    if isinstance(raw, str):
        text = raw.strip().strip("[]")
        return [float(x) for x in text.split(",")] if text else None
    return [float(x) for x in raw]


def upsert_embedding(obj_id, vector, model):
    """The statement recording one summary's vector, replacing any the obj had."""
    stmt = insert(SummaryEmbedding).values(
        obj_id=obj_id,
        embedding=sa.cast(vector_literal(vector), Vector()),
        model=model,
    )
    return stmt.on_conflict_do_update(
        index_elements=[_embeddings.obj_id],
        set_={
            "embedding": stmt.excluded.embedding,
            "model": stmt.excluded.model,
            "modified": sa.func.now(),
        },
    )


def delete_embedding(obj_id):
    """The statement dropping an obj's vector, for a summary it no longer has."""
    return sa.delete(SummaryEmbedding).where(_embeddings.obj_id == obj_id)


def _restrict(
    stmt, model, accessible_objs, classifications, z_min, z_max, classification_types
):
    """Everything a search is allowed to look at, before similarity is considered."""
    stmt = stmt.where(_embeddings.model == model)

    if accessible_objs is not None:
        stmt = stmt.where(_embeddings.obj_id.in_(accessible_objs))

    # Redshift and class are read live: a change counts without a new embedding.
    if z_min is not None or z_max is not None:
        stmt = stmt.where(
            sa.exists(
                sa.select(sa.literal(1))
                .select_from(_objs)
                .where(
                    _objs.c.id == _embeddings.obj_id,
                    # A source with no redshift cannot satisfy a redshift cut.
                    _objs.c.redshift.isnot(None),
                    *([_objs.c.redshift >= z_min] if z_min is not None else []),
                    *([_objs.c.redshift <= z_max] if z_max is not None else []),
                )
            )
        )

    if classification_types:
        stmt = stmt.where(
            sa.exists(
                sa.select(sa.literal(1))
                .select_from(classifications)
                .where(
                    classifications.c.obj_id == _embeddings.obj_id,
                    classifications.c.classification.in_(list(classification_types)),
                )
            )
        )
    return stmt


async def _nearest(
    session,
    target,
    k,
    model,
    accessible_objs,
    classifications,
    z_min,
    z_max,
    classes,
    min_score,
):
    """The k rows closest to `target`.

    The score is cosine similarity: 1 for identical, 0 for unrelated, down to -1
    for opposite.
    """
    distance = _embeddings.embedding.op("<=>", return_type=sa.Float)(target)
    scored = _restrict(
        sa.select(_embeddings.obj_id, (1 - distance).label("score")),
        model,
        accessible_objs,
        classifications,
        z_min,
        z_max,
        classes,
    ).subquery()

    # Read off `scored`: each mention of the expression would measure again.
    nearest = sa.select(scored.c.obj_id, scored.c.score)
    # An obj with no stored vector gives a NULL target, and NULL every score.
    nearest = nearest.where(scored.c.score.isnot(None))
    if min_score is not None:
        nearest = nearest.where(scored.c.score >= min_score)
    nearest = nearest.order_by(scored.c.score.desc()).limit(k).subquery()

    # Described after the cut, so these lookups run for k rows and no more.
    stmt = (
        sa.select(
            nearest.c.obj_id,
            nearest.c.score,
            _objs.c.summary,
            _objs.c.redshift,
            sa.select(sa.func.array_agg(sa.distinct(classifications.c.classification)))
            .where(classifications.c.obj_id == nearest.c.obj_id)
            .scalar_subquery()
            .label("classes"),
        )
        .select_from(nearest.join(_objs, _objs.c.id == nearest.c.obj_id))
        .order_by(nearest.c.score.desc())
    )

    rows = (await session.execute(stmt)).mappings().all()
    return [
        {
            "id": row["obj_id"],
            "score": float(row["score"]),
            "metadata": {
                "summary": row["summary"],
                "redshift": row["redshift"],
                "class": row["classes"],
            },
        }
        for row in rows
    ]


async def search_embeddings(
    session,
    vector,
    k,
    model,
    accessible_objs,
    accessible_classifications,
    z_min=None,
    z_max=None,
    classification_types=None,
    min_score=None,
):
    """Summaries most similar to `vector`, nearest first."""
    target = sa.cast(sa.literal(vector_literal(vector)), Vector())
    return await _nearest(
        session,
        target,
        k,
        model,
        accessible_objs,
        accessible_classifications.subquery(),
        z_min,
        z_max,
        classification_types,
        min_score,
    )


async def search_embeddings_by_obj(
    session,
    obj_id,
    k,
    model,
    accessible_objs,
    accessible_classifications,
    z_min=None,
    z_max=None,
    classification_types=None,
    min_score=None,
):
    """Summaries most similar to `obj_id`'s own, which is itself excluded."""
    anchor = SummaryEmbedding.alias("anchor")
    anchor_where = [anchor.c.obj_id == obj_id, anchor.c.model == model]
    if accessible_objs is not None:
        anchor_where.append(anchor.c.obj_id.in_(accessible_objs))
    target = sa.select(anchor.c.embedding).where(*anchor_where).scalar_subquery()
    results = await _nearest(
        session,
        target,
        k + 1,
        model,
        accessible_objs,
        accessible_classifications.subquery(),
        z_min,
        z_max,
        classification_types,
        min_score,
    )
    return [r for r in results if r["id"] != obj_id][:k]


async def centroid_similarity(session, seed_obj_ids, candidate_obj_ids, max_seeds=25):
    """Cosine similarity between ``candidate_obj_ids`` and the centroid of ``seed_obj_ids``."""
    if not seed_obj_ids or not candidate_obj_ids:
        return {}
    try:
        async with session.begin_nested():
            rows = (
                await session.execute(
                    sa.select(_embeddings.model, _embeddings.embedding)
                    .where(_embeddings.obj_id.in_(list(seed_obj_ids)[:max_seeds]))
                    .limit(max_seeds)
                )
            ).all()
            if not rows:
                return {}
            by_model = defaultdict(list)
            for model_name, raw_vec in rows:
                vec = parse_vector(raw_vec)
                if vec:
                    by_model[model_name].append(vec)
            if not by_model:
                return {}
            best_model, vecs = max(by_model.items(), key=lambda pair: len(pair[1]))
            dim = len(vecs[0])
            vecs = [v for v in vecs if len(v) == dim]
            if not vecs:
                return {}
            centroid = [sum(col) / len(vecs) for col in zip(*vecs)]
            target = sa.cast(vector_literal(centroid), Vector())
            distance = _embeddings.embedding.op("<=>", return_type=sa.Float)(target)
            sim_rows = (
                await session.execute(
                    sa.select(_embeddings.obj_id, (1 - distance).label("sim")).where(
                        _embeddings.model == best_model,
                        _embeddings.obj_id.in_(candidate_obj_ids),
                    )
                )
            ).all()
            return {
                obj_id: float(sim)
                for obj_id, sim in sim_rows
                if sim is not None and math.isfinite(sim)
            }
    except Exception:
        return {}
