from collections import defaultdict
from datetime import UTC, datetime, timedelta

import sqlalchemy as sa
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload

from baselayer.app.access import auth_or_token

from ...models import (
    ALLOWED_SOURCE_REACTIONS,
    HYPE_WINDOW_DAYS,
    WEEKLY_HYPE_BUDGET,
    Classification,
    Obj,
    SourceHype,
    SourceReaction,
    SourceView,
    Spectrum,
    Thumbnail,
    basic_user_display_info,
)
from ..base import BaseHandler


async def user_hype_budget(session, user_id):
    """Return remaining and total weekly hype slots for ``user_id``."""
    since = datetime.now(UTC).replace(tzinfo=None) - timedelta(days=HYPE_WINDOW_DAYS)
    used = (
        await session.scalar(
            sa.select(func.count(SourceHype.id)).where(
                SourceHype.user_id == user_id,
                SourceHype.created_at > since,
            )
        )
        or 0
    )
    return {
        "remaining": max(WEEKLY_HYPE_BUDGET - used, 0),
        "limit": WEEKLY_HYPE_BUDGET,
        "window_days": HYPE_WINDOW_DAYS,
    }


async def hype_summary_for_objs(session, viewer, user_id, obj_ids):
    """Per-object hype count, caller state, and up to 3 recent hyper avatars."""
    if not obj_ids:
        return {}
    rows = (
        (
            await session.scalars(
                SourceHype.select(viewer, options=[selectinload(SourceHype.user)])
                .where(SourceHype.obj_id.in_(obj_ids))
                .order_by(SourceHype.created_at.desc())
            )
        )
        .unique()
        .all()
    )
    counts = defaultdict(int)
    mine = set()
    users_by_obj = defaultdict(list)
    for row in rows:
        counts[row.obj_id] += 1
        if row.user_id == user_id:
            mine.add(row.obj_id)
        if row.user is not None and len(users_by_obj[row.obj_id]) < 3:
            users_by_obj[row.obj_id].append(basic_user_display_info(row.user))
    return {
        obj_id: {
            "count": counts[obj_id],
            "hyped_by_me": obj_id in mine,
            "users": users_by_obj[obj_id],
        }
        for obj_id in obj_ids
    }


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
    """Sources the user hyped recently that went on to gain traction or a spectrum."""
    since = datetime.now(UTC).replace(tzinfo=None) - timedelta(days=14)
    my_hypes = (
        await session.execute(
            SourceHype.select(
                viewer, columns=[SourceHype.obj_id, SourceHype.created_at]
            )
            .where(SourceHype.user_id == user_id, SourceHype.created_at > since)
            .order_by(SourceHype.created_at.desc())
            .limit(15)
        )
    ).all()
    if not my_hypes:
        return []
    hype_time_by_obj = dict(my_hypes)
    obj_ids = list(hype_time_by_obj)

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
        if spec_ts > hype_time_by_obj[obj_id]:
            new_spec_objs.add(obj_id)

    highlights = []
    for obj_id in obj_ids:
        viewers = int(viewers_by_obj.get(obj_id, 0))
        has_spec = obj_id in new_spec_objs
        if viewers >= 5 or has_spec:
            highlights.append(
                {
                    "obj_id": obj_id,
                    "viewers": viewers,
                    "has_new_spectrum": has_spec,
                }
            )
            if len(highlights) >= limit:
                break
    return highlights


THUMB_PREFERENCE = {"ps1": 0, "ls": 1, "sdss": 2, "new": 3, "ref": 4, "sub": 5}


async def top_hyped_this_week(session, viewer, user_id, limit=5):
    """Top accessible sources hyped within the rolling weekly hype window."""
    since = datetime.now(UTC).replace(tzinfo=None) - timedelta(days=HYPE_WINDOW_DAYS)
    readable_ids = SourceHype.select(viewer, columns=[SourceHype.id]).where(
        SourceHype.created_at > since
    )
    rows = (
        await session.execute(
            sa.select(
                SourceHype.obj_id,
                func.count(SourceHype.id).label("cnt"),
                func.max(SourceHype.created_at).label("latest"),
            )
            .where(SourceHype.id.in_(readable_ids))
            .group_by(SourceHype.obj_id)
            .order_by(sa.desc("cnt"), sa.desc("latest"))
            .limit(limit)
        )
    ).all()
    if not rows:
        return []

    obj_ids = [r[0] for r in rows]
    my_hyped = set(
        (
            await session.scalars(
                sa.select(SourceHype.obj_id).where(
                    SourceHype.obj_id.in_(obj_ids),
                    SourceHype.user_id == user_id,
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
    cls_by_obj = {}
    for obj_id, cls_name, _prob, _ml in cls_rows:
        cls_by_obj.setdefault(obj_id, cls_name)

    thumbs = (
        (
            await session.scalars(
                Thumbnail.select(viewer).where(Thumbnail.obj_id.in_(obj_ids))
            )
        )
        .unique()
        .all()
    )
    thumb_by_obj = {}
    for t in sorted(thumbs, key=lambda t: THUMB_PREFERENCE.get(t.type, 99)):
        thumb_by_obj.setdefault(t.obj_id, t.public_url)

    return [
        {
            "obj_id": obj_id,
            "count": int(cnt),
            "hyped_by_me": obj_id in my_hyped,
            "classification": cls_by_obj.get(obj_id),
            "thumbnail_url": thumb_by_obj.get(obj_id),
        }
        for obj_id, cnt, _latest in rows
    ]


class SourceHypeHandler(BaseHandler):
    @auth_or_token
    async def get(self, obj_id: str):
        """
        ---
        summary: Retrieve hype status for a source
        description: Retrieve hype count, users who hyped a source, and caller's remaining weekly budget.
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
            hypes = (
                await session.scalars(
                    SourceHype.select(
                        session.user_or_token,
                        options=[selectinload(SourceHype.user)],
                    )
                    .where(SourceHype.obj_id == obj_id)
                    .order_by(SourceHype.created_at.desc())
                )
            ).all()
            me_id = self.associated_user_object.id
            budget = await user_hype_budget(session, me_id)
            return self.success(
                data={
                    "obj_id": obj_id,
                    "count": len(hypes),
                    "hyped_by_me": any(h.user_id == me_id for h in hypes),
                    "users": [basic_user_display_info(h.user) for h in hypes if h.user],
                    **budget,
                }
            )

    @auth_or_token
    async def post(self, obj_id: str):
        """
        ---
        summary: Hype a source
        description: >
            Spend one of the caller's weekly hype slots to boost a source in
            the news feed. Limited to 5 hypes per rolling 7-day window.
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
                sa.select(SourceHype).where(
                    SourceHype.obj_id == obj_id, SourceHype.user_id == me_id
                )
            )
            if existing is None:
                budget = await user_hype_budget(session, me_id)
                if budget["remaining"] <= 0:
                    return self.error(
                        f"Weekly hype limit reached ({WEEKLY_HYPE_BUDGET} per "
                        f"{HYPE_WINDOW_DAYS} days). Un-hype a source or wait for a slot to free up."
                    )
                session.add(SourceHype(obj_id=obj_id, user_id=me_id))
                try:
                    await session.commit()
                except IntegrityError:
                    await session.rollback()

            count = (
                await session.scalar(
                    sa.select(func.count(SourceHype.id)).where(
                        SourceHype.obj_id == obj_id
                    )
                )
                or 0
            )
            budget = await user_hype_budget(session, me_id)
            return self.success(
                data={
                    "obj_id": obj_id,
                    "count": count,
                    "hyped_by_me": True,
                    **budget,
                }
            )

    @auth_or_token
    async def delete(self, obj_id: str):
        """
        ---
        summary: Remove your hype from a source
        description: Remove the caller's hype on a source, freeing the weekly slot if within 7 days.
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
            hype = await session.scalar(
                SourceHype.select(session.user_or_token, mode="delete").where(
                    SourceHype.obj_id == obj_id, SourceHype.user_id == me_id
                )
            )
            if hype is not None:
                await session.delete(hype)
                await session.commit()

            count = (
                await session.scalar(
                    sa.select(func.count(SourceHype.id)).where(
                        SourceHype.obj_id == obj_id
                    )
                )
                or 0
            )
            budget = await user_hype_budget(session, me_id)
            return self.success(
                data={
                    "obj_id": obj_id,
                    "count": count,
                    "hyped_by_me": False,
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
