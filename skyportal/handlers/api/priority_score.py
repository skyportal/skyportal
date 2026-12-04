from datetime import UTC, datetime

import sqlalchemy as sa
from skyportal_py_models.priority_scores import (
    ObjPriorityScoreBulkPostBody,
    ObjPriorityScoreBulkPostResponse,
    ObjPriorityScoreItem,
    ObjPriorityScorePutBody,
    ObjPriorityScoreResponse,
    PriorityMetricPatchBody,
    PriorityMetricPostBody,
    PriorityMetricPostResponse,
    PriorityMetricResponse,
)
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload

from baselayer.app.access import auth_or_token, permissions

from ...models import Group, Obj, ObjPriorityScore, PriorityMetric
from ...utils.naive_datetime import utcnow_naive
from ..base import BaseHandler


def _to_utc_naive(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is not None:
        return dt.astimezone(UTC).replace(tzinfo=None)
    return dt


def _serialize_metric(metric: PriorityMetric) -> dict:
    return {
        "id": metric.id,
        "created_at": metric.created_at,
        "modified": metric.modified,
        "origin": metric.origin,
        "name": metric.name,
        "display_name": metric.display_name,
        "description": metric.description,
        "higher_is_better": metric.higher_is_better,
        "author_id": metric.author_id,
        "groups": [g.to_dict() for g in metric.groups],
    }


def _serialize_score(score: ObjPriorityScore, include_metric: bool = False) -> dict:
    out = {
        "id": score.id,
        "created_at": score.created_at,
        "modified": score.modified,
        "obj_id": score.obj_id,
        "metric_id": score.metric_id,
        "score": score.score,
        "prev_score": score.prev_score,
        "reason": score.reason,
        "expires_at": score.expires_at,
        "author_id": score.author_id,
    }
    if include_metric and score.metric is not None:
        out["metric"] = _serialize_metric(score.metric)
    return out


async def _resolve_groups(session, user, group_ids: list[int] | None):
    resolved_ids = (
        group_ids if group_ids is not None else [g.id for g in user.accessible_groups]
    )
    if not resolved_ids:
        return None, "At least one accessible group ID is required."
    groups = list(
        (
            await session.scalars(Group.select(user).where(Group.id.in_(resolved_ids)))
        ).all()
    )
    if {g.id for g in groups} != set(resolved_ids):
        return (
            None,
            f"Cannot find one or more accessible groups with IDs: {resolved_ids}.",
        )
    return groups, None


async def _resolve_or_create_metric(session, user, author_id: int, body):
    """Look up a readable PriorityMetric by id or (origin, name), auto-creating if absent."""
    created = False
    if body.metric_id is not None:
        metric = await session.scalar(
            PriorityMetric.select(user)
            .options(selectinload(PriorityMetric.groups))
            .where(PriorityMetric.id == body.metric_id)
        )
        if metric is None:
            return None, False, (f"Priority metric {body.metric_id} not found.", 404)
        return metric, False, None

    metric = await session.scalar(
        PriorityMetric.select(user)
        .options(selectinload(PriorityMetric.groups))
        .where(
            PriorityMetric.origin == body.origin,
            PriorityMetric.name == body.name,
        )
    )
    if metric is not None:
        return metric, False, None

    # Distinguish a hidden metric from a genuinely new (origin, name) pair.
    existing_id = await session.scalar(
        sa.select(PriorityMetric.id).where(
            PriorityMetric.origin == body.origin,
            PriorityMetric.name == body.name,
        )
    )
    if existing_id is not None:
        return (
            None,
            False,
            (
                "A priority metric with this origin and name already exists and is not accessible.",
                403,
            ),
        )

    groups, err = await _resolve_groups(session, user, body.group_ids)
    if err is not None:
        return None, False, (err, 400)

    metric = PriorityMetric(
        origin=body.origin,
        name=body.name,
        display_name=body.display_name or f"{body.origin}: {body.name}",
        description=body.description,
        higher_is_better=body.higher_is_better,
        author_id=author_id,
        groups=groups,
    )
    session.add(metric)
    await session.flush()
    created = True
    return metric, created, None


async def _upsert_scores(
    session,
    user,
    author_id: int,
    metric: PriorityMetric,
    items: list[ObjPriorityScoreItem],
) -> tuple[int, tuple[str, int] | None]:
    """Validate permissions and upsert scores for one metric; preserves prev_score."""
    # Deduplicate by obj_id (last write wins) so ON CONFLICT never hits a row twice.
    deduped = {item.obj_id: item for item in items}
    obj_ids = list(deduped.keys())

    accessible_obj_ids = set(
        (
            await session.scalars(
                Obj.select(user, columns=[Obj.id]).where(Obj.id.in_(obj_ids))
            )
        ).all()
    )
    missing = sorted(set(obj_ids) - accessible_obj_ids)
    if missing:
        preview = ", ".join(missing[:10])
        suffix = f" (and {len(missing) - 10} more)" if len(missing) > 10 else ""
        return 0, (f"Cannot find accessible objects: {preview}{suffix}", 400)

    existing_ids = set(
        (
            await session.scalars(
                sa.select(ObjPriorityScore.obj_id).where(
                    ObjPriorityScore.metric_id == metric.id,
                    ObjPriorityScore.obj_id.in_(obj_ids),
                )
            )
        ).all()
    )
    if existing_ids:
        updatable_ids = set(
            (
                await session.scalars(
                    ObjPriorityScore.select(
                        user, mode="update", columns=[ObjPriorityScore.obj_id]
                    ).where(
                        ObjPriorityScore.metric_id == metric.id,
                        ObjPriorityScore.obj_id.in_(existing_ids),
                    )
                )
            ).all()
        )
        forbidden = existing_ids - updatable_ids
        if forbidden:
            return (
                0,
                (
                    "Not authorized to update existing priority scores for this metric.",
                    403,
                ),
            )

    now = utcnow_naive()
    rows = [
        {
            "created_at": now,
            "modified": now,
            "obj_id": item.obj_id,
            "metric_id": metric.id,
            "score": item.score,
            "prev_score": None,
            "reason": item.reason,
            "expires_at": _to_utc_naive(item.expires_at),
            "author_id": author_id,
        }
        for item in deduped.values()
    ]

    insert_stmt = pg_insert(ObjPriorityScore).values(rows)
    upsert_stmt = insert_stmt.on_conflict_do_update(
        index_elements=["obj_id", "metric_id"],
        set_={
            "prev_score": ObjPriorityScore.__table__.c.score,
            "score": insert_stmt.excluded.score,
            "reason": insert_stmt.excluded.reason,
            "expires_at": insert_stmt.excluded.expires_at,
            "author_id": insert_stmt.excluded.author_id,
            "modified": insert_stmt.excluded.modified,
        },
    )
    await session.execute(upsert_stmt)
    return len(rows), None


class PriorityMetricHandler(BaseHandler):
    @auth_or_token
    async def get(self, metric_id: int | None = None):
        """
        ---
        single:
          summary: Get a priority metric
          description: Retrieve a registered science-priority metric by ID
          tags:
            - sources
          parameters:
            - in: path
              name: metric_id
              required: true
              schema:
                type: integer
          responses:
            200:
              content:
                application/json:
                  schema: Success
            404:
              content:
                application/json:
                  schema: Error
        multiple:
          summary: List priority metrics
          description: Retrieve all science-priority metrics accessible to the current user
          tags:
            - sources
          responses:
            200:
              content:
                application/json:
                  schema: Success
        """
        async with self.AsyncSession() as session:
            if metric_id is None:
                metrics = (
                    (
                        await session.scalars(
                            PriorityMetric.select(session.user_or_token)
                            .options(selectinload(PriorityMetric.groups))
                            .order_by(
                                PriorityMetric.origin, PriorityMetric.display_name
                            )
                        )
                    )
                    .unique()
                    .all()
                )
                return self.success(data=[_serialize_metric(m) for m in metrics])

            metric = await session.scalar(
                PriorityMetric.select(session.user_or_token)
                .options(selectinload(PriorityMetric.groups))
                .where(PriorityMetric.id == int(metric_id))
            )
            if metric is None:
                return self.error("Priority metric not found.", status=404)
            return self.success(data=_serialize_metric(metric))

    @permissions(["Annotate"])
    async def post(
        self, *, body: PriorityMetricPostBody = None
    ) -> PriorityMetricPostResponse:
        """
        ---
        summary: Register a priority metric
        description: Register a named science-priority metric for ranking sources
        tags:
          - sources
        """
        body = self.parse_body(PriorityMetricPostBody)
        author_id = self.associated_user_object.id

        async with self.AsyncSession() as session:
            groups, err = await _resolve_groups(
                session, session.user_or_token, body.group_ids
            )
            if err is not None:
                return self.error(err)

            metric = PriorityMetric(
                origin=body.origin,
                name=body.name,
                display_name=body.display_name or f"{body.origin}: {body.name}",
                description=body.description,
                higher_is_better=body.higher_is_better,
                author_id=author_id,
                groups=groups,
            )
            session.add(metric)
            try:
                await session.commit()
            except IntegrityError:
                await session.rollback()
                return self.error(
                    f"Priority metric ({body.origin}, {body.name}) already exists.",
                    status=409,
                )

            self.push_all(action="skyportal/REFRESH_PRIORITY_METRICS")
            return self.success(data={"id": metric.id})

    @permissions(["Annotate"])
    async def patch(
        self, metric_id: int, *, body: PriorityMetricPatchBody = None
    ) -> PriorityMetricResponse:
        """
        ---
        summary: Update a priority metric
        description: Update display metadata, sort direction, or group access of a priority metric
        tags:
          - sources
        parameters:
          - in: path
            name: metric_id
            required: true
            schema:
              type: integer
        """
        body = self.parse_body(PriorityMetricPatchBody)

        async with self.AsyncSession() as session:
            metric = await session.scalar(
                PriorityMetric.select(session.user_or_token, mode="update")
                .options(selectinload(PriorityMetric.groups))
                .where(PriorityMetric.id == int(metric_id))
            )
            if metric is None:
                return self.error(
                    "Priority metric not found or insufficient permissions.", status=404
                )

            fields = body.model_fields_set
            if "display_name" in fields and body.display_name is not None:
                metric.display_name = body.display_name
            if "description" in fields:
                metric.description = body.description
            if "higher_is_better" in fields and body.higher_is_better is not None:
                metric.higher_is_better = body.higher_is_better
            if "group_ids" in fields and body.group_ids is not None:
                groups, err = await _resolve_groups(
                    session, session.user_or_token, body.group_ids
                )
                if err is not None:
                    return self.error(err)
                metric.groups = groups

            await session.commit()
            await session.refresh(metric, ["modified"])
            self.push_all(action="skyportal/REFRESH_PRIORITY_METRICS")
            return self.success(data=_serialize_metric(metric))

    @permissions(["Annotate"])
    async def delete(self, metric_id: int):
        """
        ---
        summary: Delete a priority metric
        description: Delete a priority metric and all scores associated with it
        tags:
          - sources
        parameters:
          - in: path
            name: metric_id
            required: true
            schema:
              type: integer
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
            metric = await session.scalar(
                PriorityMetric.select(session.user_or_token, mode="delete").where(
                    PriorityMetric.id == int(metric_id)
                )
            )
            if metric is None:
                return self.error(
                    "Priority metric not found or insufficient permissions.", status=404
                )
            await session.delete(metric)
            await session.commit()
            self.push_all(action="skyportal/REFRESH_PRIORITY_METRICS")
            return self.success()


class ObjPriorityScoreBulkHandler(BaseHandler):
    @permissions(["Annotate"])
    async def post(
        self, *, body: ObjPriorityScoreBulkPostBody = None
    ) -> ObjPriorityScoreBulkPostResponse:
        """
        ---
        summary: Bulk upsert object priority scores
        description: |
          Upsert priority scores for many objects under one metric in a single
          request. Existing scores are shifted into prev_score automatically.
          When (origin, name) is provided and not yet registered, the metric is
          created automatically.
        tags:
          - sources
        """
        body = self.parse_body(ObjPriorityScoreBulkPostBody)
        author_id = self.associated_user_object.id

        async with self.AsyncSession() as session:
            metric, created, err = await _resolve_or_create_metric(
                session, session.user_or_token, author_id, body
            )
            if err is not None:
                await session.rollback()
                return self.error(err[0], status=err[1])

            upserted, err = await _upsert_scores(
                session, session.user_or_token, author_id, metric, body.scores
            )
            if err is not None:
                await session.rollback()
                return self.error(err[0], status=err[1])

            await session.commit()
            if created:
                self.push_all(action="skyportal/REFRESH_PRIORITY_METRICS")
            return self.success(data={"metric_id": metric.id, "upserted": upserted})


class ObjPriorityScoreHandler(BaseHandler):
    @auth_or_token
    async def get(self, obj_id: str) -> list[ObjPriorityScoreResponse]:
        """
        ---
        summary: Get priority scores for a source
        description: Retrieve all accessible priority scores attached to an object
        tags:
          - sources
        parameters:
          - in: path
            name: obj_id
            required: true
            schema:
              type: string
        """
        async with self.AsyncSession() as session:
            obj = await session.scalar(
                Obj.select(session.user_or_token, columns=[Obj.id]).where(
                    Obj.id == obj_id
                )
            )
            if obj is None:
                return self.error("Object not found.", status=404)

            scores = (
                (
                    await session.scalars(
                        ObjPriorityScore.select(session.user_or_token)
                        .options(
                            selectinload(ObjPriorityScore.metric).selectinload(
                                PriorityMetric.groups
                            )
                        )
                        .where(ObjPriorityScore.obj_id == obj_id)
                        .order_by(ObjPriorityScore.modified.desc())
                    )
                )
                .unique()
                .all()
            )
            return self.success(
                data=[_serialize_score(s, include_metric=True) for s in scores]
            )

    @permissions(["Annotate"])
    async def put(
        self, obj_id: str, *, body: ObjPriorityScorePutBody = None
    ) -> ObjPriorityScoreResponse:
        """
        ---
        summary: Upsert a priority score for a source
        description: Create or update one object's score under a priority metric
        tags:
          - sources
        parameters:
          - in: path
            name: obj_id
            required: true
            schema:
              type: string
        """
        body = self.parse_body(ObjPriorityScorePutBody)
        author_id = self.associated_user_object.id

        async with self.AsyncSession() as session:
            metric, created, err = await _resolve_or_create_metric(
                session, session.user_or_token, author_id, body
            )
            if err is not None:
                await session.rollback()
                return self.error(err[0], status=err[1])

            item = ObjPriorityScoreItem(
                obj_id=obj_id,
                score=body.score,
                reason=body.reason,
                expires_at=body.expires_at,
            )
            _, err = await _upsert_scores(
                session, session.user_or_token, author_id, metric, [item]
            )
            if err is not None:
                await session.rollback()
                return self.error(err[0], status=err[1])

            await session.commit()
            if created:
                self.push_all(action="skyportal/REFRESH_PRIORITY_METRICS")

            stored = await session.scalar(
                ObjPriorityScore.select(session.user_or_token)
                .options(
                    selectinload(ObjPriorityScore.metric).selectinload(
                        PriorityMetric.groups
                    )
                )
                .where(
                    ObjPriorityScore.obj_id == obj_id,
                    ObjPriorityScore.metric_id == metric.id,
                )
            )
            return self.success(data=_serialize_score(stored, include_metric=True))

    @permissions(["Annotate"])
    async def delete(self, obj_id: str, metric_id: int):
        """
        ---
        summary: Delete a priority score for a source
        description: Delete an object's priority score for the given metric
        tags:
          - sources
        parameters:
          - in: path
            name: obj_id
            required: true
            schema:
              type: string
          - in: path
            name: metric_id
            required: true
            schema:
              type: integer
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
            score = await session.scalar(
                ObjPriorityScore.select(session.user_or_token, mode="delete").where(
                    ObjPriorityScore.obj_id == obj_id,
                    ObjPriorityScore.metric_id == int(metric_id),
                )
            )
            if score is None:
                return self.error(
                    "Priority score not found or insufficient permissions.", status=404
                )
            await session.delete(score)
            await session.commit()
            return self.success()
