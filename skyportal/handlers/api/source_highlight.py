from collections import defaultdict
from datetime import UTC, datetime, timedelta

import arrow
import sqlalchemy as sa
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload

from baselayer.app.access import auth_or_token

from ...models import (
    ALLOWED_SOURCE_REACTIONS,
    HIGHLIGHT_WINDOW_DAYS,
    WEEKLY_HIGHLIGHT_BUDGET,
    AstroNoteHighlight,
    Classification,
    GcnEvent,
    GcnEventHighlight,
    Obj,
    SourceHighlight,
    SourcePrediction,
    SourceReaction,
    SourceView,
    Spectrum,
    TNSAstroNote,
    basic_user_display_info,
)
from ...utils.source_predictions import (
    ALLOWED_PREDICTIONS,
    prediction_summary_for_objs,
)
from ..base import BaseHandler


async def user_highlight_budget(session, user_id):
    """Return remaining and total weekly highlight slots for ``user_id``."""
    since = datetime.now(UTC).replace(tzinfo=None) - timedelta(
        days=HIGHLIGHT_WINDOW_DAYS
    )
    used = (
        await session.scalar(
            sa.select(
                sa.select(func.count(SourceHighlight.id))
                .where(
                    SourceHighlight.user_id == user_id,
                    SourceHighlight.created_at > since,
                )
                .scalar_subquery()
                + sa.select(func.count(AstroNoteHighlight.id))
                .where(
                    AstroNoteHighlight.user_id == user_id,
                    AstroNoteHighlight.created_at > since,
                )
                .scalar_subquery()
                + sa.select(func.count(GcnEventHighlight.id))
                .where(
                    GcnEventHighlight.user_id == user_id,
                    GcnEventHighlight.created_at > since,
                )
                .scalar_subquery()
            )
        )
        or 0
    )
    return {
        "remaining": max(WEEKLY_HIGHLIGHT_BUDGET - used, 0),
        "limit": WEEKLY_HIGHLIGHT_BUDGET,
        "window_days": HIGHLIGHT_WINDOW_DAYS,
    }


async def _highlight_summary(session, viewer, user_id, model, key_attr, keys):
    """Aggregate highlight count, caller state, and up to 3 recent highlighter avatars."""
    if not keys:
        return {}
    key_col = getattr(model, key_attr)
    rows = (
        (
            await session.scalars(
                model.select(viewer, options=[selectinload(model.user)])
                .where(key_col.in_(keys))
                .order_by(model.created_at.desc())
            )
        )
        .unique()
        .all()
    )
    counts = defaultdict(int)
    mine = set()
    users_by_key = defaultdict(list)
    for row in rows:
        key = getattr(row, key_attr)
        counts[key] += 1
        if row.user_id == user_id:
            mine.add(key)
        if row.user is not None and len(users_by_key[key]) < 3:
            users_by_key[key].append(basic_user_display_info(row.user))
    return {
        key: {
            "count": counts[key],
            "highlighted_by_me": key in mine,
            "users": users_by_key[key],
        }
        for key in keys
    }


async def highlight_summary_for_objs(session, viewer, user_id, obj_ids):
    """Per-object highlight count, caller state, and up to 3 recent highlighter avatars."""
    return await _highlight_summary(
        session, viewer, user_id, SourceHighlight, "obj_id", obj_ids
    )


async def highlight_summary_for_astronotes(session, viewer, user_id, astronote_ids):
    """Per-AstroNote highlight count, caller state, and up to 3 recent highlighter avatars."""
    return await _highlight_summary(
        session, viewer, user_id, AstroNoteHighlight, "astronote_id", astronote_ids
    )


async def highlight_summary_for_gcns(session, viewer, user_id, dateobs_values):
    """Per-GCN-event highlight count, caller state, and up to 3 recent highlighter avatars.

    Returns a mapping keyed by ``dateobs.isoformat()``.
    """
    normalized = []
    for val in dateobs_values or ():
        if isinstance(val, datetime):
            normalized.append(val.replace(tzinfo=None))
        elif isinstance(val, str) and val.strip():
            try:
                normalized.append(arrow.get(val).naive)
            except (arrow.parser.ParserError, ValueError):
                continue
    if not normalized:
        return {}
    raw = await _highlight_summary(
        session, viewer, user_id, GcnEventHighlight, "dateobs", set(normalized)
    )
    return {dt.isoformat(): summary for dt, summary in raw.items()}


async def reaction_summary_for_objs(session, viewer, user_id, obj_ids):
    """Per-object counts and caller state for each astronomer reaction."""
    if not obj_ids:
        return {}
    rows = (
        await session.execute(
            SourceReaction.select(
                viewer,
                columns=[
                    SourceReaction.obj_id,
                    SourceReaction.user_id,
                    SourceReaction.reaction,
                ],
            ).where(SourceReaction.obj_id.in_(obj_ids))
        )
    ).all()
    by_obj = {obj_id: {} for obj_id in obj_ids}
    for obj_id, uid, reaction in rows:
        entry = by_obj[obj_id].setdefault(
            reaction, {"count": 0, "reacted_by_me": False}
        )
        entry["count"] += 1
        if uid == user_id:
            entry["reacted_by_me"] = True
    return by_obj


async def early_spotter_highlights(session, viewer, user_id, limit=3):
    """Sources the user highlighted or flagged that later paid off with a classification, spectrum, or traction."""
    since = datetime.now(UTC).replace(tzinfo=None) - timedelta(days=14)
    my_highlights = (
        await session.execute(
            SourceHighlight.select(
                viewer, columns=[SourceHighlight.obj_id, SourceHighlight.created_at]
            )
            .where(
                SourceHighlight.user_id == user_id, SourceHighlight.created_at > since
            )
            .order_by(SourceHighlight.created_at.desc())
            .limit(15)
        )
    ).all()
    my_reactions = (
        await session.execute(
            SourceReaction.select(
                viewer,
                columns=[
                    SourceReaction.obj_id,
                    SourceReaction.reaction,
                    SourceReaction.created_at,
                ],
            )
            .where(
                SourceReaction.user_id == user_id,
                SourceReaction.reaction.in_(("telescope", "rocket")),
                SourceReaction.created_at > since,
            )
            .order_by(SourceReaction.created_at.desc())
            .limit(15)
        )
    ).all()

    spotted: dict[str, tuple[datetime, str]] = {}
    for obj_id, ts in my_highlights:
        spotted[obj_id] = (ts, "highlight")
    for obj_id, reaction, ts in my_reactions:
        if obj_id not in spotted:
            spotted[obj_id] = (ts, reaction)
    if not spotted:
        return []
    obj_ids = list(spotted)
    highlighted_obj_ids = {obj_id for obj_id, _ in my_highlights}

    first_highlight_by_obj = {}
    if highlighted_obj_ids:
        first_rows = (
            await session.execute(
                sa.select(
                    SourceHighlight.obj_id,
                    func.min(SourceHighlight.created_at),
                )
                .where(SourceHighlight.obj_id.in_(highlighted_obj_ids))
                .group_by(SourceHighlight.obj_id)
            )
        ).all()
        first_highlight_by_obj = dict(first_rows)

    viewer_rows = (
        await session.execute(
            sa.select(
                SourceView.obj_id,
                func.count(func.distinct(SourceView.username_or_token_id)),
            )
            .where(
                SourceView.obj_id.in_(obj_ids),
                SourceView.is_token.is_(False),
                SourceView.created_at > since,
            )
            .group_by(SourceView.obj_id)
        )
    ).all()
    viewers_by_obj = dict(viewer_rows)

    spec_rows = (
        await session.execute(
            Spectrum.select(viewer, columns=[Spectrum.obj_id, Spectrum.created_at])
            .where(Spectrum.obj_id.in_(obj_ids))
            .order_by(Spectrum.created_at.desc())
        )
    ).all()
    new_spec_objs = set()
    for obj_id, spec_ts in spec_rows:
        if spec_ts > spotted[obj_id][0]:
            new_spec_objs.add(obj_id)

    cls_rows = (
        await session.execute(
            Classification.select(
                viewer,
                columns=[
                    Classification.obj_id,
                    Classification.classification,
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
    new_cls_by_obj = {}
    for obj_id, cls_name, cls_ts in cls_rows:
        if obj_id not in new_cls_by_obj and cls_ts > spotted[obj_id][0]:
            new_cls_by_obj[obj_id] = cls_name

    highlights = []
    for obj_id in obj_ids:
        my_ts, via = spotted[obj_id]
        viewers = int(viewers_by_obj.get(obj_id, 0))
        has_spec = obj_id in new_spec_objs
        new_cls = new_cls_by_obj.get(obj_id)
        is_first = (
            via == "highlight"
            and first_highlight_by_obj.get(obj_id) is not None
            and my_ts <= first_highlight_by_obj[obj_id]
        )
        if viewers >= 5 or has_spec or new_cls is not None:
            highlights.append(
                {
                    "obj_id": obj_id,
                    "viewers": viewers,
                    "has_new_spectrum": has_spec,
                    "new_classification": new_cls,
                    "first_highlighter": is_first,
                    "via": via,
                }
            )
            if len(highlights) >= limit:
                break
    return highlights


async def _top_rows(session, viewer, model, key_col, since, limit):
    readable_ids = model.select(viewer, columns=[model.id]).where(
        model.created_at > since
    )
    return (
        await session.execute(
            sa.select(
                key_col,
                func.count(model.id).label("cnt"),
                func.max(model.created_at).label("latest"),
            )
            .where(model.id.in_(readable_ids))
            .group_by(key_col)
            .order_by(sa.desc("cnt"), sa.desc("latest"))
            .limit(limit)
        )
    ).all()


async def top_highlighted_this_week(session, viewer, user_id, limit=5):
    """Top accessible sources, AstroNotes, and GCN events highlighted this week."""
    since = datetime.now(UTC).replace(tzinfo=None) - timedelta(
        days=HIGHLIGHT_WINDOW_DAYS
    )
    src_rows = await _top_rows(
        session, viewer, SourceHighlight, SourceHighlight.obj_id, since, limit
    )
    an_rows = await _top_rows(
        session,
        viewer,
        AstroNoteHighlight,
        AstroNoteHighlight.astronote_id,
        since,
        limit,
    )
    gcn_rows = await _top_rows(
        session, viewer, GcnEventHighlight, GcnEventHighlight.dateobs, since, limit
    )

    combined = (
        [("source", key, int(cnt), latest) for key, cnt, latest in src_rows]
        + [("astronote", key, int(cnt), latest) for key, cnt, latest in an_rows]
        + [("gcn", key, int(cnt), latest) for key, cnt, latest in gcn_rows]
    )
    if not combined:
        return []
    combined.sort(key=lambda r: (r[2], r[3]), reverse=True)
    combined = combined[:limit]

    obj_ids = [key for kind, key, _, _ in combined if kind == "source"]
    an_ids = [key for kind, key, _, _ in combined if kind == "astronote"]
    gcn_dateobs = [key for kind, key, _, _ in combined if kind == "gcn"]

    my_highlighted_objs = set()
    cls_by_obj = {}
    if obj_ids:
        my_highlighted_objs = set(
            (
                await session.scalars(
                    sa.select(SourceHighlight.obj_id).where(
                        SourceHighlight.obj_id.in_(obj_ids),
                        SourceHighlight.user_id == user_id,
                    )
                )
            ).all()
        )
        cls_rows = (
            await session.execute(
                Classification.select(
                    viewer,
                    columns=[
                        Classification.obj_id,
                        Classification.classification,
                        Classification.probability,
                        Classification.ml,
                    ],
                )
                .where(
                    Classification.obj_id.in_(obj_ids),
                    sa.or_(
                        Classification.probability.is_(None),
                        Classification.probability > 0,
                    ),
                )
                .order_by(
                    Classification.ml.asc(),
                    sa.desc(Classification.probability),
                    sa.desc(Classification.created_at),
                )
            )
        ).all()
        for obj_id, cls_name, _prob, _ml in cls_rows:
            cls_by_obj.setdefault(obj_id, cls_name)

    my_highlighted_notes = set()
    notes_by_id = {}
    if an_ids:
        my_highlighted_notes = set(
            (
                await session.scalars(
                    sa.select(AstroNoteHighlight.astronote_id).where(
                        AstroNoteHighlight.astronote_id.in_(an_ids),
                        AstroNoteHighlight.user_id == user_id,
                    )
                )
            ).all()
        )
        notes = (
            (
                await session.scalars(
                    TNSAstroNote.select(viewer).where(
                        TNSAstroNote.astronote_id.in_(an_ids)
                    )
                )
            )
            .unique()
            .all()
        )
        notes_by_id = {note.astronote_id: note for note in notes}

    my_highlighted_gcns = set()
    events_by_dateobs = {}
    if gcn_dateobs:
        my_highlighted_gcns = set(
            (
                await session.scalars(
                    sa.select(GcnEventHighlight.dateobs).where(
                        GcnEventHighlight.dateobs.in_(gcn_dateobs),
                        GcnEventHighlight.user_id == user_id,
                    )
                )
            ).all()
        )
        events = (
            (
                await session.scalars(
                    GcnEvent.select(
                        viewer, options=[selectinload(GcnEvent._tags)]
                    ).where(GcnEvent.dateobs.in_(gcn_dateobs))
                )
            )
            .unique()
            .all()
        )
        events_by_dateobs = {ev.dateobs: ev for ev in events}

    results = []
    for kind, key, cnt, _latest in combined:
        if kind == "source":
            results.append(
                {
                    "kind": "source",
                    "obj_id": key,
                    "count": cnt,
                    "highlighted_by_me": key in my_highlighted_objs,
                    "classification": cls_by_obj.get(key),
                }
            )
        elif kind == "astronote":
            note = notes_by_id.get(key)
            results.append(
                {
                    "kind": "astronote",
                    "astronote_id": key,
                    "label": f"AstroNote {key}",
                    "title": note.title if note is not None else None,
                    "url": (
                        note.url
                        if note is not None
                        else f"https://www.wis-tns.org/astronotes/astronote/{key}"
                    ),
                    "count": cnt,
                    "highlighted_by_me": key in my_highlighted_notes,
                }
            )
        else:
            ev = events_by_dateobs.get(key)
            aliases = list(ev.aliases or []) if ev is not None else []
            label = aliases[0] if aliases else key.strftime("%y%m%d %H:%M UTC")
            tags = list(dict.fromkeys(ev.tags))[:2] if ev is not None else []
            results.append(
                {
                    "kind": "gcn",
                    "dateobs": key.isoformat(),
                    "label": label,
                    "tags": tags,
                    "count": cnt,
                    "highlighted_by_me": key in my_highlighted_gcns,
                }
            )
    return results


class SourceHighlightHandler(BaseHandler):
    @auth_or_token
    async def get(self, obj_id: str):
        """
        ---
        summary: Retrieve highlight status for a source
        description: Retrieve highlight count, users who highlighted a source, and caller's remaining weekly budget.
        tags:
          - sources
        parameters:
          - in: path
            name: obj_id
            required: true
            schema:
              type: string
        responses:
          200:
            content:
              application/json:
                schema: Success
          400:
            content:
              application/json:
                schema: Error
        """
        async with self.AsyncSession() as session:
            obj = await session.scalar(
                Obj.select(session.user_or_token).where(Obj.id == obj_id)
            )
            if obj is None:
                return self.error("Invalid objId")
            highlights = (
                (
                    await session.scalars(
                        SourceHighlight.select(
                            session.user_or_token,
                            options=[selectinload(SourceHighlight.user)],
                        )
                        .where(SourceHighlight.obj_id == obj_id)
                        .order_by(SourceHighlight.created_at.desc())
                    )
                )
                .unique()
                .all()
            )
            me_id = self.associated_user_object.id
            budget = await user_highlight_budget(session, me_id)
            return self.success(
                data={
                    "obj_id": obj_id,
                    "count": len(highlights),
                    "highlighted_by_me": any(h.user_id == me_id for h in highlights),
                    "users": [
                        basic_user_display_info(h.user) for h in highlights if h.user
                    ],
                    **budget,
                }
            )

    @auth_or_token
    async def post(self, obj_id: str):
        """
        ---
        summary: Highlight a source
        description: >
            Spend one of the caller's weekly highlight slots to boost a source in
            the news feed. Limited to 5 highlights per rolling 7-day window.
        tags:
          - sources
        parameters:
          - in: path
            name: obj_id
            required: true
            schema:
              type: string
        responses:
          200:
            content:
              application/json:
                schema: Success
          400:
            content:
              application/json:
                schema: Error
        """
        async with self.AsyncSession() as session:
            obj = await session.scalar(
                Obj.select(session.user_or_token).where(Obj.id == obj_id)
            )
            if obj is None:
                return self.error("Invalid objId")

            me_id = self.associated_user_object.id
            existing = await session.scalar(
                sa.select(SourceHighlight).where(
                    SourceHighlight.obj_id == obj_id, SourceHighlight.user_id == me_id
                )
            )
            if existing is None:
                budget = await user_highlight_budget(session, me_id)
                if budget["remaining"] <= 0:
                    return self.error(
                        f"Weekly highlight limit reached ({WEEKLY_HIGHLIGHT_BUDGET} per "
                        f"{HIGHLIGHT_WINDOW_DAYS} days). Remove a highlight or wait for a slot to free up."
                    )
                session.add(SourceHighlight(obj_id=obj_id, user_id=me_id))
                try:
                    await session.commit()
                except IntegrityError:
                    await session.rollback()

            count = (
                await session.scalar(
                    sa.select(func.count(SourceHighlight.id)).where(
                        SourceHighlight.obj_id == obj_id
                    )
                )
                or 0
            )
            budget = await user_highlight_budget(session, me_id)
            return self.success(
                data={
                    "obj_id": obj_id,
                    "count": count,
                    "highlighted_by_me": True,
                    **budget,
                }
            )

    @auth_or_token
    async def delete(self, obj_id: str):
        """
        ---
        summary: Remove your highlight from a source
        description: Remove the caller's highlight on a source, freeing the weekly slot if within 7 days.
        tags:
          - sources
        parameters:
          - in: path
            name: obj_id
            required: true
            schema:
              type: string
        responses:
          200:
            content:
              application/json:
                schema: Success
          400:
            content:
              application/json:
                schema: Error
        """
        async with self.AsyncSession() as session:
            obj = await session.scalar(
                Obj.select(session.user_or_token).where(Obj.id == obj_id)
            )
            if obj is None:
                return self.error("Invalid objId")

            me_id = self.associated_user_object.id
            highlight = await session.scalar(
                SourceHighlight.select(session.user_or_token, mode="delete").where(
                    SourceHighlight.obj_id == obj_id, SourceHighlight.user_id == me_id
                )
            )
            if highlight is not None:
                await session.delete(highlight)
                await session.commit()

            count = (
                await session.scalar(
                    sa.select(func.count(SourceHighlight.id)).where(
                        SourceHighlight.obj_id == obj_id
                    )
                )
                or 0
            )
            budget = await user_highlight_budget(session, me_id)
            return self.success(
                data={
                    "obj_id": obj_id,
                    "count": count,
                    "highlighted_by_me": False,
                    **budget,
                }
            )


class AstroNoteHighlightHandler(BaseHandler):
    @auth_or_token
    async def get(self, astronote_id: str):
        """
        ---
        summary: Retrieve highlight status for a TNS AstroNote
        description: Retrieve highlight count, users who highlighted a TNS AstroNote, and caller's remaining weekly budget.
        tags:
          - astronotes
        parameters:
          - in: path
            name: astronote_id
            required: true
            schema:
              type: string
        responses:
          200:
            content:
              application/json:
                schema: Success
          400:
            content:
              application/json:
                schema: Error
        """
        async with self.AsyncSession() as session:
            note = await session.scalar(
                TNSAstroNote.select(session.user_or_token).where(
                    TNSAstroNote.astronote_id == astronote_id
                )
            )
            if note is None:
                return self.error("Invalid astronote_id")
            highlights = (
                (
                    await session.scalars(
                        AstroNoteHighlight.select(
                            session.user_or_token,
                            options=[selectinload(AstroNoteHighlight.user)],
                        )
                        .where(AstroNoteHighlight.astronote_id == astronote_id)
                        .order_by(AstroNoteHighlight.created_at.desc())
                    )
                )
                .unique()
                .all()
            )
            me_id = self.associated_user_object.id
            budget = await user_highlight_budget(session, me_id)
            return self.success(
                data={
                    "astronote_id": astronote_id,
                    "count": len(highlights),
                    "highlighted_by_me": any(h.user_id == me_id for h in highlights),
                    "users": [
                        basic_user_display_info(h.user) for h in highlights if h.user
                    ],
                    **budget,
                }
            )

    @auth_or_token
    async def post(self, astronote_id: str):
        """
        ---
        summary: Highlight a TNS AstroNote
        description: >
            Spend one of the caller's weekly highlight slots to boost a TNS AstroNote
            in the news feed. Shares the limit of 5 highlights per rolling 7-day window.
        tags:
          - astronotes
        parameters:
          - in: path
            name: astronote_id
            required: true
            schema:
              type: string
        responses:
          200:
            content:
              application/json:
                schema: Success
          400:
            content:
              application/json:
                schema: Error
        """
        async with self.AsyncSession() as session:
            note = await session.scalar(
                TNSAstroNote.select(session.user_or_token).where(
                    TNSAstroNote.astronote_id == astronote_id
                )
            )
            if note is None:
                return self.error("Invalid astronote_id")

            me_id = self.associated_user_object.id
            existing = await session.scalar(
                sa.select(AstroNoteHighlight).where(
                    AstroNoteHighlight.astronote_id == astronote_id,
                    AstroNoteHighlight.user_id == me_id,
                )
            )
            if existing is None:
                budget = await user_highlight_budget(session, me_id)
                if budget["remaining"] <= 0:
                    return self.error(
                        f"Weekly highlight limit reached ({WEEKLY_HIGHLIGHT_BUDGET} per "
                        f"{HIGHLIGHT_WINDOW_DAYS} days). Remove a highlight or wait for a slot to free up."
                    )
                session.add(
                    AstroNoteHighlight(astronote_id=astronote_id, user_id=me_id)
                )
                try:
                    await session.commit()
                except IntegrityError:
                    await session.rollback()

            count = (
                await session.scalar(
                    sa.select(func.count(AstroNoteHighlight.id)).where(
                        AstroNoteHighlight.astronote_id == astronote_id
                    )
                )
                or 0
            )
            budget = await user_highlight_budget(session, me_id)
            return self.success(
                data={
                    "astronote_id": astronote_id,
                    "count": count,
                    "highlighted_by_me": True,
                    **budget,
                }
            )

    @auth_or_token
    async def delete(self, astronote_id: str):
        """
        ---
        summary: Remove your highlight from a TNS AstroNote
        description: Remove the caller's highlight on a TNS AstroNote, freeing the weekly slot if within 7 days.
        tags:
          - astronotes
        parameters:
          - in: path
            name: astronote_id
            required: true
            schema:
              type: string
        responses:
          200:
            content:
              application/json:
                schema: Success
          400:
            content:
              application/json:
                schema: Error
        """
        async with self.AsyncSession() as session:
            note = await session.scalar(
                TNSAstroNote.select(session.user_or_token).where(
                    TNSAstroNote.astronote_id == astronote_id
                )
            )
            if note is None:
                return self.error("Invalid astronote_id")

            me_id = self.associated_user_object.id
            highlight = await session.scalar(
                AstroNoteHighlight.select(session.user_or_token, mode="delete").where(
                    AstroNoteHighlight.astronote_id == astronote_id,
                    AstroNoteHighlight.user_id == me_id,
                )
            )
            if highlight is not None:
                await session.delete(highlight)
                await session.commit()

            count = (
                await session.scalar(
                    sa.select(func.count(AstroNoteHighlight.id)).where(
                        AstroNoteHighlight.astronote_id == astronote_id
                    )
                )
                or 0
            )
            budget = await user_highlight_budget(session, me_id)
            return self.success(
                data={
                    "astronote_id": astronote_id,
                    "count": count,
                    "highlighted_by_me": False,
                    **budget,
                }
            )


class GcnEventHighlightHandler(BaseHandler):
    @staticmethod
    def _parse_dateobs(dateobs: str):
        try:
            return arrow.get(dateobs.strip().strip("/")).naive
        except (arrow.parser.ParserError, ValueError):
            return None

    @auth_or_token
    async def get(self, dateobs: str):
        """
        ---
        summary: Retrieve highlight status for a GCN event
        description: Retrieve highlight count, users who highlighted a GCN event, and caller's remaining weekly budget.
        tags:
          - gcn events
        parameters:
          - in: path
            name: dateobs
            required: true
            schema:
              type: string
        responses:
          200:
            content:
              application/json:
                schema: Success
          400:
            content:
              application/json:
                schema: Error
        """
        dateobs_parsed = self._parse_dateobs(dateobs)
        if dateobs_parsed is None:
            return self.error("Invalid dateobs")
        async with self.AsyncSession() as session:
            event = await session.scalar(
                GcnEvent.select(session.user_or_token).where(
                    GcnEvent.dateobs == dateobs_parsed
                )
            )
            if event is None:
                return self.error("Invalid dateobs")
            highlights = (
                (
                    await session.scalars(
                        GcnEventHighlight.select(
                            session.user_or_token,
                            options=[selectinload(GcnEventHighlight.user)],
                        )
                        .where(GcnEventHighlight.dateobs == dateobs_parsed)
                        .order_by(GcnEventHighlight.created_at.desc())
                    )
                )
                .unique()
                .all()
            )
            me_id = self.associated_user_object.id
            budget = await user_highlight_budget(session, me_id)
            return self.success(
                data={
                    "dateobs": dateobs_parsed.isoformat(),
                    "count": len(highlights),
                    "highlighted_by_me": any(h.user_id == me_id for h in highlights),
                    "users": [
                        basic_user_display_info(h.user) for h in highlights if h.user
                    ],
                    **budget,
                }
            )

    @auth_or_token
    async def post(self, dateobs: str):
        """
        ---
        summary: Highlight a GCN event
        description: >
            Spend one of the caller's weekly highlight slots to boost a GCN event
            in the news feed. Shares the limit of 5 highlights per rolling 7-day window.
        tags:
          - gcn events
        parameters:
          - in: path
            name: dateobs
            required: true
            schema:
              type: string
        responses:
          200:
            content:
              application/json:
                schema: Success
          400:
            content:
              application/json:
                schema: Error
        """
        dateobs_parsed = self._parse_dateobs(dateobs)
        if dateobs_parsed is None:
            return self.error("Invalid dateobs")
        async with self.AsyncSession() as session:
            event = await session.scalar(
                GcnEvent.select(session.user_or_token).where(
                    GcnEvent.dateobs == dateobs_parsed
                )
            )
            if event is None:
                return self.error("Invalid dateobs")

            me_id = self.associated_user_object.id
            existing = await session.scalar(
                sa.select(GcnEventHighlight).where(
                    GcnEventHighlight.dateobs == dateobs_parsed,
                    GcnEventHighlight.user_id == me_id,
                )
            )
            if existing is None:
                budget = await user_highlight_budget(session, me_id)
                if budget["remaining"] <= 0:
                    return self.error(
                        f"Weekly highlight limit reached ({WEEKLY_HIGHLIGHT_BUDGET} per "
                        f"{HIGHLIGHT_WINDOW_DAYS} days). Remove a highlight or wait for a slot to free up."
                    )
                session.add(GcnEventHighlight(dateobs=dateobs_parsed, user_id=me_id))
                try:
                    await session.commit()
                except IntegrityError:
                    await session.rollback()

            count = (
                await session.scalar(
                    sa.select(func.count(GcnEventHighlight.id)).where(
                        GcnEventHighlight.dateobs == dateobs_parsed
                    )
                )
                or 0
            )
            budget = await user_highlight_budget(session, me_id)
            return self.success(
                data={
                    "dateobs": dateobs_parsed.isoformat(),
                    "count": count,
                    "highlighted_by_me": True,
                    **budget,
                }
            )

    @auth_or_token
    async def delete(self, dateobs: str):
        """
        ---
        summary: Remove your highlight from a GCN event
        description: Remove the caller's highlight on a GCN event, freeing the weekly slot if within 7 days.
        tags:
          - gcn events
        parameters:
          - in: path
            name: dateobs
            required: true
            schema:
              type: string
        responses:
          200:
            content:
              application/json:
                schema: Success
          400:
            content:
              application/json:
                schema: Error
        """
        dateobs_parsed = self._parse_dateobs(dateobs)
        if dateobs_parsed is None:
            return self.error("Invalid dateobs")
        async with self.AsyncSession() as session:
            event = await session.scalar(
                GcnEvent.select(session.user_or_token).where(
                    GcnEvent.dateobs == dateobs_parsed
                )
            )
            if event is None:
                return self.error("Invalid dateobs")

            me_id = self.associated_user_object.id
            highlight = await session.scalar(
                GcnEventHighlight.select(session.user_or_token, mode="delete").where(
                    GcnEventHighlight.dateobs == dateobs_parsed,
                    GcnEventHighlight.user_id == me_id,
                )
            )
            if highlight is not None:
                await session.delete(highlight)
                await session.commit()

            count = (
                await session.scalar(
                    sa.select(func.count(GcnEventHighlight.id)).where(
                        GcnEventHighlight.dateobs == dateobs_parsed
                    )
                )
                or 0
            )
            budget = await user_highlight_budget(session, me_id)
            return self.success(
                data={
                    "dateobs": dateobs_parsed.isoformat(),
                    "count": count,
                    "highlighted_by_me": False,
                    **budget,
                }
            )


class SourceReactionHandler(BaseHandler):
    @auth_or_token
    async def post(self, obj_id: str):
        """
        ---
        summary: Add an astronomer reaction to a source
        description: Add a quick reaction (telescope, eyes, rocket, bogus) to a source.
        tags:
          - sources
        parameters:
          - in: path
            name: obj_id
            required: true
            schema:
              type: string
        requestBody:
          content:
            application/json:
              schema:
                type: object
                properties:
                  reaction:
                    type: string
                    enum: [telescope, eyes, rocket, bogus]
                required:
                  - reaction
        responses:
          200:
            content:
              application/json:
                schema: Success
          400:
            content:
              application/json:
                schema: Error
        """
        data = self.get_json()
        reaction = data.get("reaction")
        if reaction not in ALLOWED_SOURCE_REACTIONS:
            return self.error(
                f"reaction must be one of {', '.join(ALLOWED_SOURCE_REACTIONS)}"
            )
        async with self.AsyncSession() as session:
            obj = await session.scalar(
                Obj.select(session.user_or_token).where(Obj.id == obj_id)
            )
            if obj is None:
                return self.error("Invalid objId")
            me_id = self.associated_user_object.id
            existing = await session.scalar(
                sa.select(SourceReaction).where(
                    SourceReaction.obj_id == obj_id,
                    SourceReaction.user_id == me_id,
                    SourceReaction.reaction == reaction,
                )
            )
            if existing is None:
                session.add(
                    SourceReaction(obj_id=obj_id, user_id=me_id, reaction=reaction)
                )
                try:
                    await session.commit()
                except IntegrityError:
                    await session.rollback()
            summary = await reaction_summary_for_objs(
                session, session.user_or_token, me_id, [obj_id]
            )
            return self.success(
                data={"obj_id": obj_id, "reactions": summary.get(obj_id, {})}
            )

    @auth_or_token
    async def delete(self, obj_id: str):
        """
        ---
        summary: Remove an astronomer reaction from a source
        description: Remove the caller's reaction from a source.
        tags:
          - sources
        parameters:
          - in: path
            name: obj_id
            required: true
            schema:
              type: string
          - in: query
            name: reaction
            required: true
            schema:
              type: string
              enum: [telescope, eyes, rocket, bogus]
        responses:
          200:
            content:
              application/json:
                schema: Success
          400:
            content:
              application/json:
                schema: Error
        """
        reaction = self.get_query_argument("reaction", None)
        if reaction not in ALLOWED_SOURCE_REACTIONS:
            return self.error(
                f"reaction must be one of {', '.join(ALLOWED_SOURCE_REACTIONS)}"
            )
        async with self.AsyncSession() as session:
            obj = await session.scalar(
                Obj.select(session.user_or_token).where(Obj.id == obj_id)
            )
            if obj is None:
                return self.error("Invalid objId")
            me_id = self.associated_user_object.id
            row = await session.scalar(
                SourceReaction.select(session.user_or_token, mode="delete").where(
                    SourceReaction.obj_id == obj_id,
                    SourceReaction.user_id == me_id,
                    SourceReaction.reaction == reaction,
                )
            )
            if row is not None:
                await session.delete(row)
                await session.commit()
            summary = await reaction_summary_for_objs(
                session, session.user_or_token, me_id, [obj_id]
            )
            return self.success(
                data={"obj_id": obj_id, "reactions": summary.get(obj_id, {})}
            )


class SourcePredictionHandler(BaseHandler):
    @auth_or_token
    async def get(self, obj_id: str):
        """
        ---
        summary: Retrieve class predictions for a source
        description: Retrieve pre-classification prediction counts (revealed once the caller predicts or the source is classified) and resolution status.
        tags:
          - sources
        parameters:
          - in: path
            name: obj_id
            required: true
            schema:
              type: string
        responses:
          200:
            content:
              application/json:
                schema: Success
          400:
            content:
              application/json:
                schema: Error
        """
        async with self.AsyncSession() as session:
            obj = await session.scalar(
                Obj.select(session.user_or_token).where(Obj.id == obj_id)
            )
            if obj is None:
                return self.error("Invalid objId")
            me_id = self.associated_user_object.id
            summary = await prediction_summary_for_objs(
                session, session.user_or_token, me_id, [obj_id]
            )
            return self.success(
                data={"obj_id": obj_id, "prediction": summary.get(obj_id)}
            )

    @auth_or_token
    async def post(self, obj_id: str):
        """
        ---
        summary: Place or update a class prediction on a source
        description: Record the caller's high-level predicted class before a human classification lands.
        tags:
          - sources
        parameters:
          - in: path
            name: obj_id
            required: true
            schema:
              type: string
        requestBody:
          content:
            application/json:
              schema:
                type: object
                properties:
                  prediction:
                    type: string
                required:
                  - prediction
        responses:
          200:
            content:
              application/json:
                schema: Success
          400:
            content:
              application/json:
                schema: Error
        """
        data = self.get_json()
        prediction = (data.get("prediction") or "").strip()
        if prediction not in ALLOWED_PREDICTIONS:
            return self.error(
                f"prediction must be one of {', '.join(ALLOWED_PREDICTIONS)}"
            )
        async with self.AsyncSession() as session:
            viewer = session.user_or_token
            obj = await session.scalar(Obj.select(viewer).where(Obj.id == obj_id))
            if obj is None:
                return self.error("Invalid objId")
            has_human_cls = await session.scalar(
                Classification.select(viewer, columns=[Classification.id])
                .where(
                    Classification.obj_id == obj_id,
                    Classification.ml.is_(False),
                    sa.or_(
                        Classification.probability.is_(None),
                        Classification.probability > 0,
                    ),
                )
                .limit(1)
            )
            if has_human_cls is not None:
                return self.error("This source is already classified.")
            me_id = self.associated_user_object.id
            existing = await session.scalar(
                sa.select(SourcePrediction).where(
                    SourcePrediction.obj_id == obj_id,
                    SourcePrediction.user_id == me_id,
                )
            )
            if existing is not None:
                existing.prediction = prediction
            else:
                session.add(
                    SourcePrediction(
                        obj_id=obj_id, user_id=me_id, prediction=prediction
                    )
                )
            try:
                await session.commit()
            except IntegrityError:
                await session.rollback()
                existing = await session.scalar(
                    sa.select(SourcePrediction).where(
                        SourcePrediction.obj_id == obj_id,
                        SourcePrediction.user_id == me_id,
                    )
                )
                if existing is not None:
                    existing.prediction = prediction
                    await session.commit()
            summary = await prediction_summary_for_objs(
                session, viewer, me_id, [obj_id]
            )
            return self.success(
                data={"obj_id": obj_id, "prediction": summary.get(obj_id)}
            )

    @auth_or_token
    async def delete(self, obj_id: str):
        """
        ---
        summary: Withdraw an open class prediction from a source
        description: Remove the caller's prediction while the source is still unclassified.
        tags:
          - sources
        parameters:
          - in: path
            name: obj_id
            required: true
            schema:
              type: string
        responses:
          200:
            content:
              application/json:
                schema: Success
          400:
            content:
              application/json:
                schema: Error
        """
        async with self.AsyncSession() as session:
            viewer = session.user_or_token
            obj = await session.scalar(Obj.select(viewer).where(Obj.id == obj_id))
            if obj is None:
                return self.error("Invalid objId")
            has_human_cls = await session.scalar(
                Classification.select(viewer, columns=[Classification.id])
                .where(
                    Classification.obj_id == obj_id,
                    Classification.ml.is_(False),
                    sa.or_(
                        Classification.probability.is_(None),
                        Classification.probability > 0,
                    ),
                )
                .limit(1)
            )
            if has_human_cls is not None:
                return self.error("This source is already classified.")
            me_id = self.associated_user_object.id
            row = await session.scalar(
                SourcePrediction.select(viewer, mode="delete").where(
                    SourcePrediction.obj_id == obj_id,
                    SourcePrediction.user_id == me_id,
                )
            )
            if row is not None:
                await session.delete(row)
                await session.commit()
            summary = await prediction_summary_for_objs(
                session, viewer, me_id, [obj_id]
            )
            return self.success(
                data={"obj_id": obj_id, "prediction": summary.get(obj_id)}
            )
