import sqlalchemy as sa
from skyportal_py_models.filters import (
    FilterGetQuery,
    FilterPatchBody,
    FilterPostBody,
    FilterPostResponse,
)
from sqlalchemy.orm import joinedload, load_only

from baselayer.app.access import auth_or_token, permissions
from baselayer.app.env import load_env
from baselayer.log import make_log

from ...models import Broker, BrokerCredential, Filter, GroupStream
from ...utils.gcn_crossmatch import (
    CROSSMATCH_ALTDATA_KEY,
    requeue_crossmatch_for_filter,
)
from ...utils.sync_marker import (
    SyncMarkerRefused,
    assert_marker_scoped_to_link,
    expect_marker_kind,
    refuse_own_marker,
    reject_edit_on_copy,
    require_bot_for_marker,
    resolve_sync_bot_link,
)
from ..base import BaseHandler
from .group import has_admin_access_for_group

_, cfg = load_env()
log = make_log("api/filter")

# A filter's altdata holds its whole broker definition, which runs to tens of
# kilobytes apiece and is only of use one filter at a time. The list leaves it
# out; GET on a single filter still returns it.
LIST_FIELDS = (
    "id",
    "name",
    "group_id",
    "stream_id",
    "broker_id",
    "autosave",
    "created_at",
    "modified",
)

MOVING_OBJECTS = sa.func.coalesce(
    sa.or_(
        Filter.altdata["sso"].astext == "true",
        Filter.altdata["movingObjects"].astext == "true",
    ),
    False,
)
# A filter with no logged activation counts as active.
ACTIVE = sa.func.coalesce(
    Filter.altdata[("boom", "activations", -1, "active")].astext != "false", True
)


async def clear_filter_from_routing(filter_id, session):
    """Drop a filter from every credential's routing; no foreign key does.
    Other users' credentials stay out of the session: the commit-time access
    check would refuse them, and their altdata is never decrypted."""
    rows = (
        await session.execute(
            sa.select(BrokerCredential.id, BrokerCredential.topic_filter_ids)
        )
    ).all()
    for credential_id, routing in rows:
        routing = routing or {}
        pruned = {
            topic: [fid for fid in ids if fid != filter_id]
            for topic, ids in routing.items()
        }
        pruned = {topic: ids for topic, ids in pruned.items() if ids}
        if pruned != routing:
            await session.execute(
                sa.update(BrokerCredential)
                .where(BrokerCredential.id == credential_id)
                .values(topic_filter_ids=pruned)
            )


def delete_filter_on_broker(broker, f, session):
    """Delete a filter's broker-side counterpart, so that dropping it here does
    not leave it running on the broker. Best-effort: an unreachable broker must
    not make a filter undeletable."""
    broker_filter_id = ((f.altdata or {}).get("boom") or {}).get("filter_id")
    if (
        broker is None
        or broker_filter_id is None
        or not broker.broker_class.implements().get("delete_filter")
    ):
        return
    try:
        broker.broker_class.delete_filter(
            broker, session, boom_filter_id=broker_filter_id
        )
    except Exception as e:
        log(f"Failed to delete filter {f.id} on {broker.name}: {e}")


class FilterHandler(BaseHandler):
    @auth_or_token
    async def get(self, filter_id: int | None = None, *, query: FilterGetQuery = None):
        """
        ---
        single:
          summary: Get a filter
          description: Retrieve a filter
          tags:
            - filters
          responses:
            200:
              content:
                application/json:
                  schema: SingleFilter
            400:
              content:
                application/json:
                  schema: Error
        multiple:
          summary: Get all filters
          description: |
            Retrieve all filters, optionally restricted to one group or stream.
            Each filter is returned without its altdata, which holds the whole
            broker definition; GET on a single filter returns that.
          tags:
            - filters
          responses:
            200:
              content:
                application/json:
                  schema: ArrayOfFilterListItems
            400:
              content:
                application/json:
                  schema: Error
        """

        async with self.AsyncSession() as session:
            if filter_id is not None:
                f = await session.scalar(
                    Filter.select(
                        session.user_or_token, options=[joinedload(Filter.stream)]
                    ).where(Filter.id == filter_id)
                )
                if f is None:
                    return self.error(f"Cannot find a filter with ID: {filter_id}.")

                return self.success(data=f)

            query = self.parse_query(FilterGetQuery)
            stmt = Filter.select(
                session.user_or_token,
                options=[load_only(*(getattr(Filter, f) for f in LIST_FIELDS))],
            ).add_columns(MOVING_OBJECTS, ACTIVE)
            if query.group_id is not None:
                stmt = stmt.where(Filter.group_id == query.group_id)
            if query.stream_id is not None:
                stmt = stmt.where(Filter.stream_id == query.stream_id)

            # The access-control join returns a row per group membership, so the
            # same filter comes back once per member without unique().
            rows = (await session.execute(stmt)).unique().all()
            return self.success(
                data=[
                    {
                        **{f: getattr(fil, f) for f in LIST_FIELDS},
                        "moving_objects": moving_objects,
                        "active": active,
                    }
                    for fil, moving_objects, active in rows
                ]
            )

    @permissions(["Upload data"])
    async def post(self, *, body: FilterPostBody = None) -> FilterPostResponse:
        """
        ---
        summary: Create a new filter
        description: POST a new filter.
        tags:
          - filters
        """
        body = self.parse_body(FilterPostBody)
        marker = body.sync_marker
        async with self.AsyncSession() as session:
            if marker is not None:
                bot_link = await resolve_sync_bot_link(session, self.current_user)
                try:
                    require_bot_for_marker(marker, bot_link)
                    refuse_own_marker(marker)
                    expect_marker_kind(marker, "filter")
                    assert_marker_scoped_to_link(marker, bot_link)
                except SyncMarkerRefused as exc:
                    return self.error(str(exc))
                existing = await session.scalar(
                    sa.select(Filter).where(Filter.sync_marker == marker)
                )
                if existing is not None:
                    # Retry/update: name may change, but don't overwrite altdata.
                    # The partner's broker-side keys live there after activation.
                    existing.name = body.name
                    await session.commit()
                    return self.success(data={"id": existing.id})

            group_stream = await session.scalar(
                GroupStream.select(session.user_or_token).where(
                    GroupStream.group_id == body.group_id,
                    GroupStream.stream_id == body.stream_id,
                )
            )
            if group_stream is None:
                return self.error(
                    f"Stream {body.stream_id} is not one of group {body.group_id}'s "
                    "streams: add it to the group before creating a filter on it."
                )
            fil = Filter(
                name=body.name,
                stream_id=body.stream_id,
                group_id=body.group_id,
                broker_id=body.broker_id,
                altdata=body.altdata,
                created_by_id=self.associated_user_object.id,
                sync_marker=marker,
            )
            session.add(fil)
            await session.commit()
            return self.success(data={"id": fil.id})

    @permissions(["Upload data"])
    async def patch(self, filter_id: int, *, body: FilterPatchBody = None):
        """
        ---
        summary: Update a filter
        description: Update filter name
        tags:
          - filters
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
        body = self.parse_body(FilterPatchBody)
        try:
            filter_id = int(filter_id)
        except (TypeError, ValueError):
            return self.error(f"Invalid filter_id: {filter_id}")
        async with self.AsyncSession() as session:
            f = await session.scalar(
                Filter.select(
                    session.user_or_token,
                    mode="update",
                    options=[joinedload(Filter.broker)],
                ).where(Filter.id == filter_id)
            )
            if f is None:
                return self.error(f"Cannot find a filter with ID: {filter_id}.")
            if f.sync_marker is not None:
                bot_link = await resolve_sync_bot_link(session, self.current_user)
                try:
                    reject_edit_on_copy(f.sync_marker, "edit", bot_link)
                except SyncMarkerRefused as exc:
                    return self.error(str(exc), status=403)

            if not await has_admin_access_for_group(
                self.associated_user_object, f.group_id, session
            ):
                return self.error(
                    "Insufficient permissions: must be a group admin or system "
                    "admin to modify a filter.",
                    status=403,
                )

            if (body.group_id is not None and body.group_id != f.group_id) or (
                body.stream_id is not None and body.stream_id != f.stream_id
            ):
                return self.error("Cannot update group_id or stream_id.")

            # A filter created without one cannot otherwise be attached to a
            # broker at all, and without a broker it is never ingested.
            if body.broker_id is not None and body.broker_id != f.broker_id:
                if f.broker_id is not None:
                    return self.error(
                        "Cannot move a filter to a different broker; create a "
                        "new filter instead."
                    )
                broker = await session.scalar(
                    Broker.select(session.user_or_token).where(
                        Broker.id == body.broker_id
                    )
                )
                if broker is None:
                    return self.error(f"No accessible broker {body.broker_id}.")
                f.broker_id = body.broker_id

            # A renamed filter must be renamed on the broker too, or the two
            # names drift and the broker-side filter becomes unidentifiable.
            # Unlike delete, this is not best-effort: fail rather than drift.
            if body.name is not None and body.name != f.name:
                broker = f.broker
                broker_filter_id = ((f.altdata or {}).get("boom") or {}).get(
                    "filter_id"
                )
                if (
                    broker is not None
                    and broker_filter_id is not None
                    and broker.broker_class.implements().get("update_filter")
                ):
                    try:
                        broker.broker_class.update_filter(
                            broker,
                            session,
                            boom_filter_id=broker_filter_id,
                            name=body.name,
                        )
                    except Exception as e:
                        return self.error(
                            f"Failed to rename filter on {broker.name}: {e}"
                        )

            if body.name is not None:
                f.name = body.name
            if body.altdata is not None:
                crossmatch = (f.altdata or {}).get(CROSSMATCH_ALTDATA_KEY)
                f.altdata = body.altdata
                if body.altdata.get(CROSSMATCH_ALTDATA_KEY) != crossmatch:
                    try:
                        await session.run_sync(
                            requeue_crossmatch_for_filter,
                            f.id,
                            cfg.get("gcn_crossmatch") or {},
                        )
                    except Exception as e:
                        log(
                            "Could not requeue the GCN crossmatch for filter "
                            f"{f.id}: {e}"
                        )
            if body.autosave is not None:
                f.autosave = body.autosave

            await session.commit()
            return self.success()

    @permissions(["Upload data"])
    async def delete(self, filter_id: int):
        """
        ---
        summary: Delete a filter
        description: Delete a filter
        tags:
          - filters
        responses:
          200:
            content:
              application/json:
                schema: Success
        """

        try:
            filter_id = int(filter_id)
        except (TypeError, ValueError):
            return self.error(f"Invalid filter_id: {filter_id}")
        async with self.AsyncSession() as session:
            f = await session.scalar(
                Filter.select(
                    session.user_or_token,
                    mode="delete",
                    options=[joinedload(Filter.broker)],
                ).where(Filter.id == filter_id)
            )
            if f is None:
                return self.error(f"Cannot find a filter with ID: {filter_id}.")
            if f.sync_marker is not None:
                bot_link = await resolve_sync_bot_link(session, self.current_user)
                try:
                    reject_edit_on_copy(f.sync_marker, "delete", bot_link)
                except SyncMarkerRefused as exc:
                    return self.error(str(exc), status=403)

            if f.created_by_id != self.associated_user_object.id and not (
                await has_admin_access_for_group(
                    self.associated_user_object, f.group_id, session
                )
            ):
                return self.error(
                    "Insufficient permissions: must be the filter's creator, a "
                    "group admin or a system admin to delete a filter.",
                    status=403,
                )

            delete_filter_on_broker(f.broker, f, session)
            await clear_filter_from_routing(f.id, session)
            await session.delete(f)
            await session.commit()
            return self.success()
