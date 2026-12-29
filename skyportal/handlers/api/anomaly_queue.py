import sqlalchemy as sa
from skyportal_py_models.anomaly_queues import (
    DEFAULT_COMMENT_TERMS,
    AnomalyQueuePatchBody,
    AnomalyQueuePostBody,
    AnomalyQueueResponse,
    AnomalyReviewPutBody,
)
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import selectinload

from baselayer.app.access import auth_or_token, permissions

from ...models import (
    Annotation,
    AnomalyQueue,
    Group,
    GroupAnnotation,
    GroupUser,
    Instrument,
    Obj,
    ObjPriorityScore,
    Source,
)
from ...utils.anomaly_review import (
    flagging_comments,
    matched_examples,
    publish_metric,
    review_origin,
)
from ...utils.naive_datetime import utcnow_naive
from ..base import BaseHandler

QUEUE_OPTIONS = (
    selectinload(AnomalyQueue.group),
    selectinload(AnomalyQueue.instrument),
    selectinload(AnomalyQueue.metric),
)


def serialize_queue(queue, flags=()):
    return {
        "id": queue.id,
        "group_id": queue.group_id,
        "instrument_id": queue.instrument_id,
        "instrument_name": queue.instrument.name,
        "bands": queue.bands,
        "days": queue.days,
        "commenter_ids": queue.commenter_ids,
        "comment_terms": queue.comment_terms,
        "flags": [dict(flag._mapping) for flag in flags],
        "look_alikes": [
            {"obj_id": obj_id, "similar_to": examples}
            for obj_id, examples in matched_examples(queue.look_alikes).items()
        ]
        if queue.active
        else [],
        "active": queue.active,
        "metric_id": queue.metric_id,
        "last_run": queue.last_run,
        "last_error": queue.last_error,
        "num_scored": queue.num_scored,
    }


async def _resolve_instrument(session, instrument_id, bands):
    instrument = await session.scalar(
        Instrument.select(session.user_or_token).where(Instrument.id == instrument_id)
    )
    if instrument is None:
        return None, f"Cannot find instrument {instrument_id}."
    unknown = sorted(set(bands) - set(instrument.filters or []))
    if unknown:
        return None, f"{instrument.name} does not have: {', '.join(unknown)}."
    return instrument, None


async def _check_commenters(session, group_id, user_ids):
    members = await session.scalars(
        sa.select(GroupUser.user_id).where(
            GroupUser.group_id == int(group_id), GroupUser.user_id.in_(user_ids)
        )
    )
    unknown = sorted(set(user_ids) - set(members))
    if unknown:
        return f"Not members of this group: {', '.join(map(str, unknown))}."


async def _get_flags(session, queue):
    statement = flagging_comments(queue, utcnow_naive()) if queue.active else None
    return [] if statement is None else (await session.execute(statement)).all()


async def _notify(session, flow, group_id):
    user_ids = await session.scalars(
        sa.select(GroupUser.user_id).where(GroupUser.group_id == int(group_id))
    )
    for user_id in user_ids:
        flow.push(user_id, "skyportal/REFRESH_ANOMALY_QUEUES", {})


class AnomalyQueuesHandler(BaseHandler):
    @auth_or_token
    async def get(self, group_id: int) -> list[AnomalyQueueResponse]:
        """
        ---
        summary: List a group's anomaly review queues
        description: List a group's anomaly review queues, on or off
        tags:
          - groups
        """
        async with self.AsyncSession() as session:
            queues = await session.scalars(
                AnomalyQueue.select(session.user_or_token)
                .where(AnomalyQueue.group_id == int(group_id))
                .options(*QUEUE_OPTIONS)
                .order_by(AnomalyQueue.id)
            )
            return self.success(
                data=[
                    serialize_queue(queue, await _get_flags(session, queue))
                    for queue in queues.unique().all()
                ]
            )

    @auth_or_token
    async def post(
        self, group_id: int, *, body: AnomalyQueuePostBody = None
    ) -> AnomalyQueueResponse:
        """
        ---
        summary: Create an anomaly review queue
        description: |
          Rank the sources recently saved to a group by how unusual their light
          curves are. Group admins only. The queue starts turned on.
        tags:
          - groups
        """
        body = self.parse_body(AnomalyQueuePostBody)
        async with self.AsyncSession() as session:
            group = await session.scalar(
                Group.select(session.user_or_token, mode="update").where(
                    Group.id == int(group_id)
                )
            )
            if group is None:
                return self.error("Only group admins can manage anomaly queues.")
            instrument, err = await _resolve_instrument(
                session, body.instrument_id, body.bands
            )
            if err is None:
                err = await _check_commenters(session, group_id, body.commenter_ids)
            if err:
                return self.error(err)

            queue = AnomalyQueue(
                group=group,
                instrument=instrument,
                author_id=self.associated_user_object.id,
                bands=body.bands,
                days=body.days,
                commenter_ids=body.commenter_ids,
                comment_terms=body.comment_terms,
                active=True,
                metric=None,
            )
            session.add(queue)
            # The metric is named after the queue's ID.
            await session.flush()
            publish_metric(queue)
            await session.commit()
            await _notify(session, self.flow, group_id)
            return self.success(data=serialize_queue(queue))


class AnomalyQueueHandler(BaseHandler):
    async def _get_queue(self, session, group_id, queue_id, mode):
        # Locked so that a scoring run cannot publish to a queue being turned off.
        return await session.scalar(
            AnomalyQueue.select(session.user_or_token, mode=mode)
            .where(
                AnomalyQueue.id == int(queue_id),
                AnomalyQueue.group_id == int(group_id),
            )
            .options(*QUEUE_OPTIONS)
            .with_for_update(of=AnomalyQueue)
        )

    @auth_or_token
    async def patch(
        self, group_id: int, queue_id: int, *, body: AnomalyQueuePatchBody = None
    ) -> AnomalyQueueResponse:
        """
        ---
        summary: Edit an anomaly review queue, or turn it on or off
        description: |
          Group admins only. Turning a queue off withdraws its scores and keeps
          the group's verdicts for when it is turned back on.
        tags:
          - groups
        """
        body = self.parse_body(AnomalyQueuePatchBody)
        async with self.AsyncSession() as session:
            queue = await self._get_queue(session, group_id, queue_id, mode="update")
            if queue is None:
                return self.error("Anomaly queue not found.", status=404)

            if body.instrument_id is not None or body.bands is not None:
                bands = body.bands or queue.bands
                instrument, err = await _resolve_instrument(
                    session, body.instrument_id or queue.instrument_id, bands
                )
                if err:
                    return self.error(err)
                queue.instrument = instrument
                queue.bands = bands
            if body.days is not None:
                queue.days = body.days
            if body.commenter_ids is not None:
                err = await _check_commenters(session, group_id, body.commenter_ids)
                if err:
                    return self.error(err)
                queue.commenter_ids = body.commenter_ids
            if body.comment_terms is not None:
                queue.comment_terms = body.comment_terms
            if queue.commenter_ids and not queue.comment_terms:
                queue.comment_terms = list(DEFAULT_COMMENT_TERMS)
            if body.active is not None:
                queue.active = body.active

            queue.last_run = queue.last_error = queue.num_scored = None
            if queue.active:
                publish_metric(queue)
            elif queue.metric is not None:
                await session.delete(queue.metric)
                queue.metric = None
            await session.commit()
            await _notify(session, self.flow, group_id)
            return self.success(data=serialize_queue(queue))

    @auth_or_token
    async def delete(self, group_id: int, queue_id: int):
        """
        ---
        summary: Delete an anomaly review queue
        description: |
          Group admins only. The group's verdicts stay on the sources as annotations.
        tags:
          - groups
        responses:
          200:
            content:
              application/json:
                schema: Success
          404:
            content:
              application/json:
                schema: Error
        """
        async with self.AsyncSession() as session:
            queue = await self._get_queue(session, group_id, queue_id, mode="delete")
            if queue is None:
                return self.error("Anomaly queue not found.", status=404)
            metric = queue.metric
            await session.delete(queue)
            if metric is not None:
                await session.delete(metric)
            await session.commit()
            await _notify(session, self.flow, group_id)
            return self.success()


class AnomalyReviewHandler(BaseHandler):
    @permissions(["Annotate"])
    async def put(
        self,
        group_id: int,
        queue_id: int,
        obj_id: str,
        *,
        body: AnomalyReviewPutBody = None,
    ):
        """
        ---
        summary: Record a group's verdict on a source in an anomaly queue
        description: |
          Any group member who can annotate may set or change the verdict. The
          source leaves the ranking at once, and the rest is reranked shortly after.
        tags:
          - groups
        responses:
          200:
            content:
              application/json:
                schema: Success
          404:
            content:
              application/json:
                schema: Error
        """
        body = self.parse_body(AnomalyReviewPutBody)
        async with self.AsyncSession() as session:
            queue = await session.scalar(
                AnomalyQueue.select(session.user_or_token).where(
                    AnomalyQueue.id == int(queue_id),
                    AnomalyQueue.group_id == int(group_id),
                )
            )
            if queue is None or not queue.active:
                return self.error("Anomaly queue not found or turned off.", status=404)
            obj = await session.scalar(
                Obj.select(session.user_or_token).where(
                    Obj.id == obj_id,
                    sa.exists().where(
                        Source.obj_id == Obj.id,
                        Source.group_id == queue.group_id,
                        Source.active.is_(True),
                    ),
                )
            )
            if obj is None:
                return self.error("Source not found in this group.", status=404)

            now = utcnow_naive()
            values = {
                "data": {"verdict": body.verdict},
                "author_id": self.associated_user_object.id,
                "modified": now,
            }
            annotation_id = await session.scalar(
                pg_insert(Annotation)
                .values(
                    obj_id=obj.id,
                    origin=review_origin(queue.id),
                    created_at=now,
                    **values,
                )
                .on_conflict_do_update(index_elements=["obj_id", "origin"], set_=values)
                .returning(Annotation.id)
            )
            await session.execute(
                pg_insert(GroupAnnotation)
                .values(
                    group_id=queue.group_id,
                    annotation_id=annotation_id,
                    created_at=now,
                    modified=now,
                )
                .on_conflict_do_nothing()
            )
            await session.execute(
                sa.update(ObjPriorityScore)
                .where(
                    ObjPriorityScore.metric_id == queue.metric_id,
                    ObjPriorityScore.obj_id == obj.id,
                )
                .values(expires_at=now)
            )
            internal_key = obj.internal_key
            await session.commit()
            self.push_all(
                action="skyportal/REFRESH_SOURCE", payload={"obj_key": internal_key}
            )
            return self.success()
