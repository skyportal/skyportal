from datetime import UTC, datetime, timedelta

import sqlalchemy as sa
from skyportal_py_models.followup_requests import ClassificationQueueGetQuery
from sqlalchemy.orm import joinedload

from baselayer.app.access import auth_or_token

from ...models import (
    Allocation,
    ClassicalAssignment,
    Classification,
    FollowupRequest,
    Obj,
    ObservingRun,
    PhotStat,
    Source,
)
from ..base import BaseHandler
from .followup_request import followup_status_category_clause


def user_json(user):
    return {"id": user.id, "username": user.username} if user else None


def request_json(request):
    allocation = request.allocation
    return {
        "type": "followup_request",
        "id": request.id,
        "obj_id": request.obj_id,
        "status": request.status,
        "created_at": request.created_at,
        "modified": request.modified,
        "requester": user_json(request.requester),
        "instrument": {
            "id": allocation.instrument.id,
            "name": allocation.instrument.name,
        },
        "allocation": {
            "id": allocation.id,
            "pi": allocation.pi,
            "group": allocation.group.name if allocation.group else None,
        },
        "purpose": request.purpose,
        "priority": (request.payload or {}).get("priority"),
    }


def assignment_json(assignment):
    run = assignment.run
    return {
        "type": "assignment",
        "id": assignment.id,
        "obj_id": assignment.obj_id,
        "status": assignment.status,
        "created_at": assignment.created_at,
        "modified": assignment.modified,
        "requester": user_json(assignment.requester),
        "instrument": {"id": run.instrument.id, "name": run.instrument.name},
        "run": {"id": run.id, "calendar_date": run.calendar_date.isoformat()},
        "purpose": assignment.purpose,
        "priority": assignment.priority,
    }


class ClassificationQueueHandler(BaseHandler):
    @auth_or_token
    async def get(self, *, query: ClassificationQueueGetQuery = None):
        """
        ---
        summary: Get the sources awaiting classification
        description: |
          Sources with a pending or submitted follow-up request, a pending
          assignment on a current or upcoming observing run, or a recently
          completed request or assignment, that no one has classified (non-ML
          classification) since.
        tags:
          - followup requests
          - assignments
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
        query = self.parse_query(ClassificationQueueGetQuery)
        now = datetime.now(UTC).replace(tzinfo=None)
        completed_since = now - timedelta(days=query.completedDays)

        async with self.AsyncSession() as session:
            user = session.user_or_token

            request_stmt = (
                FollowupRequest.select(user)
                .options(
                    joinedload(FollowupRequest.allocation).joinedload(
                        Allocation.instrument
                    ),
                    joinedload(FollowupRequest.allocation).joinedload(Allocation.group),
                    joinedload(FollowupRequest.requester),
                )
                .where(FollowupRequest.created_at >= now - timedelta(days=query.days))
                .where(
                    sa.or_(
                        followup_status_category_clause("pending"),
                        followup_status_category_clause("submitted"),
                        sa.and_(
                            followup_status_category_clause("complete"),
                            FollowupRequest.modified >= completed_since,
                        ),
                    )
                )
            )
            assignment_stmt = (
                ClassicalAssignment.select(user)
                .options(
                    joinedload(ClassicalAssignment.run).joinedload(
                        ObservingRun.instrument
                    ),
                    joinedload(ClassicalAssignment.requester),
                )
                .where(
                    sa.or_(
                        sa.and_(
                            ClassicalAssignment.status == "pending",
                            ClassicalAssignment.run_id.in_(
                                sa.select(ObservingRun.id).where(
                                    ObservingRun.calendar_date
                                    >= (now - timedelta(days=1)).date()
                                )
                            ),
                        ),
                        sa.and_(
                            ClassicalAssignment.status == "complete",
                            ClassicalAssignment.modified >= completed_since,
                        ),
                    )
                )
            )
            if query.purpose:
                request_stmt = request_stmt.where(
                    FollowupRequest.purpose == query.purpose
                )
                assignment_stmt = assignment_stmt.where(
                    ClassicalAssignment.purpose == query.purpose
                )
            if query.sourceID:
                request_stmt = request_stmt.where(
                    FollowupRequest.obj_id.icontains(query.sourceID)
                )
                assignment_stmt = assignment_stmt.where(
                    ClassicalAssignment.obj_id.icontains(query.sourceID)
                )
            if query.groupIDs:
                saved = (
                    Source.select(user, columns=[Source.obj_id])
                    .where(Source.group_id.in_(query.groupIDs))
                    .where(Source.active.is_(True))
                )
                request_stmt = request_stmt.where(FollowupRequest.obj_id.in_(saved))
                assignment_stmt = assignment_stmt.where(
                    ClassicalAssignment.obj_id.in_(saved)
                )

            items = [
                request_json(r)
                for r in (await session.scalars(request_stmt)).unique().all()
            ] + [
                assignment_json(a)
                for a in (await session.scalars(assignment_stmt)).unique().all()
            ]

            obj_ids = list({item["obj_id"] for item in items})
            classifications = (
                await session.scalars(
                    Classification.select(user)
                    .where(Classification.obj_id.in_(obj_ids))
                    .order_by(Classification.created_at)
                )
            ).all()
            last_human = {}
            latest = {}
            for classification in classifications:
                latest[classification.obj_id] = classification
                if not classification.ml:
                    last_human[classification.obj_id] = classification.created_at

            by_obj = {}
            for item in items:
                classified_at = last_human.get(item["obj_id"])
                if classified_at is None or classified_at < item["created_at"]:
                    by_obj.setdefault(item["obj_id"], []).append(item)

            if query.instrumentIDs:
                wanted = set(query.instrumentIDs)
                by_obj = {
                    obj_id: obj_items
                    for obj_id, obj_items in by_obj.items()
                    if any(item["instrument"]["id"] in wanted for item in obj_items)
                }
            if query.multipleOnly:
                by_obj = {
                    obj_id: obj_items
                    for obj_id, obj_items in by_obj.items()
                    if len({item["instrument"]["id"] for item in obj_items}) > 1
                }

            ordered = sorted(
                by_obj.items(),
                key=lambda entry: max(item["created_at"] for item in entry[1]),
                reverse=True,
            )
            start = (query.pageNumber - 1) * query.numPerPage
            page = ordered[start : start + query.numPerPage]
            page_ids = [obj_id for obj_id, _ in page]

            objs = {
                row.id: row
                for row in (
                    await session.execute(
                        Obj.select(user, columns=[Obj.id, Obj.ra, Obj.dec]).where(
                            Obj.id.in_(page_ids)
                        )
                    )
                ).all()
            }
            phot_stats = {
                row.obj_id: row
                for row in (
                    await session.execute(
                        sa.select(
                            PhotStat.obj_id,
                            PhotStat.last_detected_mag,
                            PhotStat.last_detected_mjd,
                        ).where(PhotStat.obj_id.in_(page_ids))
                    )
                ).all()
            }

            sources = []
            for obj_id, obj_items in page:
                obj = objs.get(obj_id)
                if obj is None:
                    continue
                phot_stat = phot_stats.get(obj_id)
                classification = latest.get(obj_id)
                sources.append(
                    {
                        "obj_id": obj_id,
                        "ra": obj.ra,
                        "dec": obj.dec,
                        "last_detected_mag": phot_stat.last_detected_mag
                        if phot_stat
                        else None,
                        "last_detected_mjd": phot_stat.last_detected_mjd
                        if phot_stat
                        else None,
                        "classification": {
                            "classification": classification.classification,
                            "probability": classification.probability,
                            "ml": classification.ml,
                            "created_at": classification.created_at,
                        }
                        if classification
                        else None,
                        "items": sorted(
                            obj_items, key=lambda item: item["created_at"], reverse=True
                        ),
                    }
                )

            return self.success(data={"sources": sources, "totalMatches": len(ordered)})
