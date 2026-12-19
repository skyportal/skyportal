from collections import defaultdict
from datetime import UTC, datetime, timedelta

import sqlalchemy as sa
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload

from baselayer.app.access import auth_or_token

from ...models import (
    HYPE_WINDOW_DAYS,
    WEEKLY_HYPE_BUDGET,
    Obj,
    SourceHype,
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
    """Per-object hype count and whether ``user_id`` hyped each object."""
    if not obj_ids:
        return {}
    rows = (
        await session.execute(
            SourceHype.select(
                viewer, columns=[SourceHype.obj_id, SourceHype.user_id]
            ).where(SourceHype.obj_id.in_(obj_ids))
        )
    ).all()
    counts = defaultdict(int)
    mine = set()
    for obj_id, uid in rows:
        counts[obj_id] += 1
        if uid == user_id:
            mine.add(obj_id)
    return {
        obj_id: {"count": counts[obj_id], "hyped_by_me": obj_id in mine}
        for obj_id in obj_ids
    }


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
