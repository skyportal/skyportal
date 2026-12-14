import sqlalchemy as sa
from pydantic import BaseModel, StrictBool
from sqlalchemy.dialects.postgresql import insert

from baselayer.app.access import auth_or_token, permissions

from ...models import Allocation, Obj, Source, SourceAllocationTrigger
from ...models.source_trigger import readable_saved_source_ids
from ...utils.naive_datetime import utcnow_naive
from ..base import BaseHandler


class SourceAllocationTriggerPutBody(BaseModel):
    triggered: StrictBool


class SourceAllocationTriggerHandler(BaseHandler):
    @auth_or_token
    async def get(self, obj_id: str, allocation_id: int | None = None):
        """
        ---
        single:
          summary: Get an object's trigger decision for an allocation
          tags:
            - sources
        multiple:
          summary: List an object's allocation trigger decisions
          tags:
            - sources
        """
        async with self.AsyncSession() as session:
            source_id = await session.scalar(
                readable_saved_source_ids(session.user_or_token)
                .where(Source.obj_id == obj_id)
                .limit(1)
            )
            if source_id is None:
                return self.error("Source not found", status=404)
            statement = SourceAllocationTrigger.select(session.user_or_token).where(
                SourceAllocationTrigger.obj_id == obj_id
            )
            if allocation_id is not None:
                statement = statement.where(
                    SourceAllocationTrigger.allocation_id == allocation_id
                )
            triggers = (await session.scalars(statement)).unique().all()
            return self.success(
                data=[
                    {
                        "allocation_id": trigger.allocation_id,
                        "triggered": trigger.triggered,
                    }
                    for trigger in triggers
                ]
            )

    async def _write(self, obj_id, allocation_id, triggered):
        async with self.AsyncSession() as session:
            obj = await session.scalar(
                Obj.select(session.user_or_token).where(
                    Obj.id == obj_id,
                    Obj.id.in_(readable_saved_source_ids(session.user_or_token)),
                )
            )
            if obj is None:
                return self.error("Source not found", status=404)
            allocation = await session.scalar(
                Allocation.select(session.user_or_token).where(
                    Allocation.id == allocation_id
                )
            )
            if allocation is None or "triggered" not in allocation.types:
                return self.error("Triggered allocation not found", status=404)

            if triggered is None:
                statement = sa.delete(SourceAllocationTrigger).where(
                    SourceAllocationTrigger.obj_id == obj_id,
                    SourceAllocationTrigger.allocation_id == allocation_id,
                )
            else:
                statement = insert(SourceAllocationTrigger).values(
                    obj_id=obj_id, allocation_id=allocation_id, triggered=triggered
                )
                statement = statement.on_conflict_do_update(
                    index_elements=["obj_id", "allocation_id"],
                    set_={"triggered": triggered, "modified": utcnow_naive()},
                )
            obj_key = obj.internal_key
            await session.execute(statement)
            await session.commit()
            self.push_all("skyportal/REFRESH_SOURCE", payload={"obj_key": obj_key})
            return self.success()

    @permissions(["Manage allocations"])
    async def put(
        self,
        obj_id: str,
        allocation_id: int,
        *,
        body: SourceAllocationTriggerPutBody = None,
    ):
        """
        ---
        summary: Record an allocation trigger decision for a source
        tags:
          - sources
        """
        body = self.parse_body(SourceAllocationTriggerPutBody)
        return await self._write(obj_id, allocation_id, body.triggered)

    @permissions(["Manage allocations"])
    async def delete(self, obj_id: str, allocation_id: int):
        """
        ---
        summary: Clear an allocation trigger decision for a source
        tags:
          - sources
        """
        return await self._write(obj_id, allocation_id, None)
