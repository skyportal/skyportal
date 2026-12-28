import sqlalchemy as sa
from skyportal_py_models.group_sync_links import (
    GroupSyncLinkPostBody,
    GroupSyncLinkRejectBody,
    SyncLinkAcceptedBody,
    SyncLinkProposeBody,
    SyncLinkRejectedBody,
    SyncLinkRemovedBody,
)
from skyportal_py_models.peer_instances import normalize_peer_url
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import selectinload

from baselayer.app.access import auth_or_token, permissions

from ...model_util import SYNC_BOT_ROLE_NAME, create_token, delete_token
from ...models import (
    Comment,
    DBSession,
    Group,
    GroupComment,
    GroupSpectrum,
    GroupSyncLink,
    GroupUser,
    Obj,
    PeerInstance,
    Role,
    Spectrum,
    Stream,
    StreamUser,
    Token,
    User,
    UserNotification,
)
from ...models.group_sync_link import DATA_TYPE_ACLS
from ...utils.app import get_app_base_url
from ...utils.peer_client import PeerCallError, peer_post_async
from ...utils.sync_marker import is_copy_of, resolve_sync_bot_link
from ..base import BaseHandler


async def _notify_group_sync_links_changed(session, flow, group_id: int) -> None:
    # Scoped refresh so only the group's members get the websocket push.
    uids = (
        await session.scalars(
            sa.select(GroupUser.user_id).where(GroupUser.group_id == group_id)
        )
    ).all()
    for uid in uids:
        flow.push(uid, "skyportal/REFRESH_SYNC_LINKS", {})


async def _assert_group_admin(session, user_or_token, group_id: int) -> bool:
    if getattr(user_or_token, "is_system_admin", False):
        return True
    user_id = getattr(user_or_token, "id", None)
    if hasattr(user_or_token, "created_by_id") and user_or_token.created_by_id:
        user_id = user_or_token.created_by_id
    row = await session.scalar(
        sa.select(GroupUser).where(
            GroupUser.group_id == group_id,
            GroupUser.user_id == user_id,
            GroupUser.admin.is_(True),
        )
    )
    return row is not None


def sync_link_to_dict(link: GroupSyncLink) -> dict:
    peer = link.peer_instance
    return {
        "id": link.id,
        "group_id": link.group_id,
        "peer_instance_id": link.peer_instance_id,
        "peer_instance_name": peer.name if peer else None,
        "peer_instance_url": peer.url if peer else None,
        "partner_group_id": link.partner_group_id,
        "partner_group_name": link.partner_group_name,
        "remote_link_id": link.remote_link_id,
        "direction": link.direction,
        "state": link.state,
        "data_types": list(link.data_types or []),
        "message": link.message,
        "rejection_reason": link.rejection_reason,
        "bot_user_id": link.bot_user_id,
        "created_at": link.created_at.isoformat() if link.created_at else None,
        "modified": link.modified.isoformat() if link.modified else None,
    }


class GroupSyncLinkHandler(BaseHandler):
    @auth_or_token
    async def get(self, group_id: int, link_id: int | None = None):
        """
        ---
        summary: List a group's sync links, or fetch one by id
        tags:
          - sync links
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
            group = await session.scalar(
                Group.select(session.user_or_token).where(Group.id == group_id)
            )
            if group is None:
                return self.error("Group not found.")
            if link_id is not None:
                link = await session.scalar(
                    GroupSyncLink.select(session.user_or_token)
                    .options(selectinload(GroupSyncLink.peer_instance))
                    .where(
                        GroupSyncLink.group_id == group_id,
                        GroupSyncLink.id == link_id,
                    )
                )
                if link is None:
                    return self.error("Sync link not found.")
                return self.success(data=sync_link_to_dict(link))
            links = (
                await session.scalars(
                    GroupSyncLink.select(session.user_or_token)
                    .options(selectinload(GroupSyncLink.peer_instance))
                    .where(GroupSyncLink.group_id == group_id)
                    .order_by(GroupSyncLink.created_at.desc())
                )
            ).all()
            return self.success(data=[sync_link_to_dict(link) for link in links])

    @auth_or_token
    async def post(self, group_id: int, link_id: int | None = None):
        """
        ---
        summary: Propose an outgoing sync link to a peer group
        description: Group admins only. Calls the peer's /api/sync_links/propose
          endpoint and stores the returned remote id.
        tags:
          - sync links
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
        if link_id is not None:
            return self.error("POST does not take a link id.")
        body = self.parse_body(GroupSyncLinkPostBody)

        async with self.AsyncSession() as session:
            if not await _assert_group_admin(session, session.user_or_token, group_id):
                return self.error("Only group admins can create sync links.")
            group = await session.scalar(sa.select(Group).where(Group.id == group_id))
            if group is None:
                return self.error("Group not found.")
            peer = await session.scalar(
                sa.select(PeerInstance).where(PeerInstance.id == body.peer_instance_id)
            )
            if peer is None:
                return self.error("Peer instance not found.")
            dup = await session.scalar(
                sa.select(GroupSyncLink).where(
                    GroupSyncLink.group_id == group_id,
                    GroupSyncLink.peer_instance_id == peer.id,
                    GroupSyncLink.partner_group_id == body.partner_group_id,
                    GroupSyncLink.direction == "outgoing",
                    GroupSyncLink.state.notin_(("removed", "rejected")),
                )
            )
            if dup is not None:
                return self.error("A link to that group already exists.")

            link = GroupSyncLink(
                group_id=group_id,
                peer_instance_id=peer.id,
                direction="outgoing",
                state="pending_outgoing",
                data_types=list(body.data_types),
                message=body.message,
                partner_group_id=body.partner_group_id,
                partner_group_name=body.partner_group_name,
            )
            session.add(link)
            await session.commit()

            error = None
            remote_id = None
            try:
                result = await peer_post_async(
                    peer,
                    "/api/sync_links/propose",
                    body={
                        "remote_link_id": link.id,
                        "sender_url": normalize_peer_url(get_app_base_url()),
                        "sender_group_id": group_id,
                        "sender_group_name": group.name,
                        "partner_group_id": body.partner_group_id,
                        "data_types": list(body.data_types),
                        "message": body.message,
                    },
                )
            except PeerCallError as exc:
                error = f"Peer did not accept the proposal: {exc}"
            else:
                remote_id = (result or {}).get("link_id")
                if remote_id is None:
                    error = "Peer did not return a link id for the proposal."
            if error is not None:
                await session.delete(link)
                await session.commit()
                return self.error(error)
            link.remote_link_id = int(remote_id)
            await session.commit()
            await _notify_group_sync_links_changed(session, self.flow, group_id)
            return self.success(data={"id": link.id})

    @auth_or_token
    async def delete(self, group_id: int, link_id: int | None = None):
        """
        ---
        summary: Remove a sync link
        description: Deletes the sender's token and expires the receiver-side
          bot, then best-effort notifies the peer so both sides end up removed.
        tags:
          - sync links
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
        if link_id is None:
            return self.error("A sync link id is required.")
        async with self.AsyncSession() as session:
            if not await _assert_group_admin(session, session.user_or_token, group_id):
                return self.error("Only group admins can remove sync links.")
            link = await session.scalar(
                sa.select(GroupSyncLink)
                .options(selectinload(GroupSyncLink.peer_instance))
                .where(
                    GroupSyncLink.group_id == group_id,
                    GroupSyncLink.id == link_id,
                )
            )
            if link is None:
                return self.error("Sync link not found.")

            peer = link.peer_instance
            remote_link_id = link.remote_link_id
            bot_user_id = link.bot_user_id

            link._bot_token = None
            link.state = "removed"
            await session.commit()
            if bot_user_id is not None:
                _revoke_sync_bot(bot_user_id)

            await _notify_peer_removed(peer, remote_link_id, link_id)
            await _notify_group_sync_links_changed(session, self.flow, group_id)
            return self.success()


class GroupSyncLinkAcceptHandler(BaseHandler):
    @auth_or_token
    async def post(self, group_id: int, link_id: int):
        """
        ---
        summary: Accept an incoming sync link proposal
        description: Group admins only. Creates the sync bot, issues its token
          and ships it back to the sender over the peer channel.
        tags:
          - sync links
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
            if not await _assert_group_admin(session, session.user_or_token, group_id):
                return self.error("Only group admins can accept sync links.")
            link = await session.scalar(
                sa.select(GroupSyncLink)
                .options(selectinload(GroupSyncLink.peer_instance))
                .where(
                    GroupSyncLink.group_id == group_id,
                    GroupSyncLink.id == link_id,
                    GroupSyncLink.direction == "incoming",
                )
            )
            if link is None:
                return self.error("Incoming sync link not found.")
            if link.state != "pending_incoming":
                return self.error(f"Link is in state {link.state!r}, cannot accept.")
            group = await session.scalar(sa.select(Group).where(Group.id == group_id))
            if group is None:
                return self.error("Group not found.")
            peer = link.peer_instance
            if peer is None:
                return self.error("Peer instance missing for this link.")

            # Persist bot_user_id BEFORE the peer call so a failed peer call
            # leaves a recoverable state (same bot is reused on retry).
            bot_user_id = link.bot_user_id
            if bot_user_id is None:
                bot_user_id = _create_bot_user(
                    group_id=group_id,
                    group_name=group.name,
                    link_id=link_id,
                    peer_name=peer.name,
                    sender_group_id=link.partner_group_id,
                    data_types=link.data_types,
                )
                link.bot_user_id = bot_user_id
                await session.commit()
            token_value = _issue_bot_token(
                bot_user_id, link_id=link_id, data_types=link.data_types
            )

            try:
                await peer_post_async(
                    peer,
                    f"/api/sync_links/{link.remote_link_id}/accepted",
                    body={"remote_link_id": link_id, "bot_token": token_value},
                )
            except PeerCallError as exc:
                delete_token(token_value)
                return self.error(f"Could not notify peer: {exc}")

            _delete_bot_tokens(bot_user_id, keep=token_value)
            link.state = "active"
            await session.commit()
            await _notify_group_sync_links_changed(session, self.flow, group_id)
            return self.success()


class GroupSyncLinkRejectHandler(BaseHandler):
    @auth_or_token
    async def post(self, group_id: int, link_id: int):
        """
        ---
        summary: Reject an incoming sync link proposal
        tags:
          - sync links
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
        body = self.parse_body(GroupSyncLinkRejectBody)
        reason = body.reason
        async with self.AsyncSession() as session:
            if not await _assert_group_admin(session, session.user_or_token, group_id):
                return self.error("Only group admins can reject sync links.")
            link = await session.scalar(
                sa.select(GroupSyncLink)
                .options(selectinload(GroupSyncLink.peer_instance))
                .where(
                    GroupSyncLink.group_id == group_id,
                    GroupSyncLink.id == link_id,
                    GroupSyncLink.direction == "incoming",
                )
            )
            if link is None:
                return self.error("Incoming sync link not found.")
            if link.state != "pending_incoming":
                return self.error(f"Link is in state {link.state!r}, cannot reject.")
            peer = link.peer_instance
            try:
                await peer_post_async(
                    peer,
                    f"/api/sync_links/{link.remote_link_id}/rejected",
                    body={"remote_link_id": link_id, "reason": reason},
                )
            except PeerCallError as exc:
                await session.rollback()
                return self.error(f"Could not notify peer: {exc}")
            link.state = "rejected"
            link.rejection_reason = reason
            await session.commit()
            # Accept persists bot_user_id *before* the peer call, so a prior
            # accept whose peer call failed leaves a live bot behind; reject
            # must tear it down.
            if link.bot_user_id is not None:
                _revoke_sync_bot(link.bot_user_id)
            await _notify_group_sync_links_changed(session, self.flow, group_id)
            return self.success()


class SyncLinkProposeHandler(BaseHandler):
    @permissions(["Sync peers"])
    async def post(self):
        """
        ---
        summary: Receive a sync link proposal from a peer
        description: Peer-triggered endpoint. Stores an incoming row and
          notifies every admin of the target group.
        tags:
          - sync links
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
        body = self.parse_body(SyncLinkProposeBody)
        async with self.AsyncSession() as session:
            # body.sender_url has already been normalized by the pydantic
            # validator, so PeerInstance.url (stored in canonical form) matches
            # by string equality.
            peer = await session.scalar(
                sa.select(PeerInstance).where(PeerInstance.url == body.sender_url)
            )
            if peer is None:
                return self.error(f"No plugged peer at URL {body.sender_url!r}.")
            group = await session.scalar(
                sa.select(Group).where(Group.id == body.partner_group_id)
            )
            if group is None:
                return self.error("Target group does not exist on this instance.")

            existing = await session.scalar(
                sa.select(GroupSyncLink).where(
                    GroupSyncLink.peer_instance_id == peer.id,
                    GroupSyncLink.remote_link_id == body.remote_link_id,
                    GroupSyncLink.direction == "incoming",
                    GroupSyncLink.state != "removed",
                )
            )
            if existing is not None:
                return self.success(data={"link_id": existing.id})

            link = GroupSyncLink(
                group_id=body.partner_group_id,
                peer_instance_id=peer.id,
                direction="incoming",
                state="pending_incoming",
                data_types=list(body.data_types),
                message=body.message,
                partner_group_id=body.sender_group_id,
                partner_group_name=body.sender_group_name,
                remote_link_id=body.remote_link_id,
            )
            session.add(link)
            await session.flush()

            admin_ids = (
                await session.scalars(
                    sa.select(GroupUser.user_id).where(
                        GroupUser.group_id == body.partner_group_id,
                        GroupUser.admin.is_(True),
                    )
                )
            ).all()
            text = (
                f"New incoming sync-link proposal from {peer.name!r} "
                f"to group {group.name}."
            )
            for uid in admin_ids:
                session.add(
                    UserNotification(
                        user_id=uid,
                        text=text,
                        url=f"/group/{body.partner_group_id}?tab=sync_links",
                    )
                )
            await session.commit()
            for uid in admin_ids:
                self.flow.push(uid, "skyportal/FETCH_NOTIFICATIONS", {})
            await _notify_group_sync_links_changed(
                session, self.flow, body.partner_group_id
            )
            return self.success(data={"link_id": link.id})


async def _lookup_outgoing_link(session, link_id: int, remote_link_id: int):
    # Match on id + direction + remote_link_id so a peer can only flip
    # a link it actually owns the remote id of.
    link = await session.scalar(
        sa.select(GroupSyncLink).where(
            GroupSyncLink.id == link_id,
            GroupSyncLink.direction == "outgoing",
            GroupSyncLink.remote_link_id == remote_link_id,
        )
    )
    return link


class SyncLinkAcceptedHandler(BaseHandler):
    @permissions(["Sync peers"])
    async def post(self, link_id: int):
        """
        ---
        summary: Receive an acceptance notification from a peer
        tags:
          - sync links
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
        body = self.parse_body(SyncLinkAcceptedBody)
        async with self.AsyncSession() as session:
            link = await _lookup_outgoing_link(session, link_id, body.remote_link_id)
            if link is None:
                return self.error("Outgoing sync link not found.")
            if link.state not in ("pending_outgoing", "active"):
                return self.error(f"Link is in state {link.state!r}.")
            link._bot_token = body.bot_token
            link.state = "active"
            await session.commit()
            await _notify_group_sync_links_changed(session, self.flow, link.group_id)
            return self.success()


class SyncLinkRejectedHandler(BaseHandler):
    @permissions(["Sync peers"])
    async def post(self, link_id: int):
        """
        ---
        summary: Receive a rejection notification from a peer
        tags:
          - sync links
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
        body = self.parse_body(SyncLinkRejectedBody)
        async with self.AsyncSession() as session:
            link = await _lookup_outgoing_link(session, link_id, body.remote_link_id)
            if link is None or link.state == "removed":
                return self.success()
            if link.state != "pending_outgoing":
                return self.error(f"Link is in state {link.state!r}.")
            link.state = "rejected"
            link.rejection_reason = body.reason
            await session.commit()
            await _notify_group_sync_links_changed(session, self.flow, link.group_id)
            return self.success()


class SyncLinkRemovedHandler(BaseHandler):
    @permissions(["Sync peers"])
    async def post(self, link_id: int):
        """
        ---
        summary: Receive a removal notification from a peer
        tags:
          - sync links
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
        body = self.parse_body(SyncLinkRemovedBody)
        async with self.AsyncSession() as session:
            link = await session.scalar(
                sa.select(GroupSyncLink).where(
                    GroupSyncLink.id == link_id,
                    GroupSyncLink.remote_link_id == body.remote_link_id,
                )
            )
            if link is None:
                return self.success()
            link._bot_token = None
            bot_user_id = link.bot_user_id
            link.state = "removed"
            await session.commit()
            if bot_user_id is not None:
                _revoke_sync_bot(bot_user_id)
            await _notify_group_sync_links_changed(session, self.flow, link.group_id)
            return self.success()


class SyncCopyHandler(BaseHandler):
    @auth_or_token
    async def delete(self, kind: str, local_id: int):
        """
        ---
        summary: Take the copy of a peer's record out of the link's group
        description: Sync bots only. The copy is deleted once no group has it.
        tags:
          - sync links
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
        table, copy_id_col = {
            "comment": (Comment, GroupComment.comment_id),
            "spectrum": (Spectrum, GroupSpectrum.spectr_id),
        }[kind]
        group_table = copy_id_col.class_
        async with self.AsyncSession() as session:
            link = await resolve_sync_bot_link(session, self.current_user)
            if link is None:
                return self.error("Only a sync bot may remove a sync copy.", status=403)
            copy = (
                await session.execute(
                    sa.select(table.id, Obj.internal_key)
                    .join(Obj, Obj.id == table.obj_id)
                    .where(is_copy_of(table, link.peer_instance.url, kind, local_id))
                )
            ).first()
            if copy is None:
                return self.success()
            # Core statements: the copy may belong to the bot of another link.
            await session.execute(
                sa.delete(group_table).where(
                    copy_id_col == copy.id, group_table.group_id == link.group_id
                )
            )
            await session.execute(
                sa.delete(table).where(
                    table.id == copy.id,
                    ~sa.exists().where(copy_id_col == copy.id),
                )
            )
            await session.commit()

        self.push_all(
            action="skyportal/REFRESH_SOURCE",
            payload={"obj_key": copy.internal_key},
        )
        if kind == "spectrum":
            self.push_all(
                action="skyportal/REFRESH_SOURCE_SPECTRA",
                payload={"obj_internal_key": copy.internal_key},
            )
        return self.success()


class SyncPeerHandshakeHandler(BaseHandler):
    @permissions(["Sync peers"])
    async def get(self):
        """
        ---
        summary: Peer-only reachability + canonical URL probe
        description: Returns this instance's canonical base URL. Used by a
          peer to smoke-test its stored credential at plug time and to
          discover the URL to match proposals against.
        tags:
          - sync links
        responses:
          200:
            content:
              application/json:
                schema: Success
        """
        return self.success(data={"url": normalize_peer_url(get_app_base_url())})


class SyncPeerGroupsHandler(BaseHandler):
    @permissions(["Sync peers"])
    async def get(self):
        """
        ---
        summary: Peer-only list of this instance's groups
        description: Returns non-single-user groups ({id, name}) for the peer's
          link picker. Replaces the former /api/groups call.
        tags:
          - sync links
        responses:
          200:
            content:
              application/json:
                schema: Success
        """
        async with self.AsyncSession() as session:
            rows = (
                await session.execute(
                    sa.select(Group.id, Group.name)
                    .where(Group.single_user_group.is_(False))
                    .order_by(Group.name)
                )
            ).all()
        return self.success(data=[{"id": gid, "name": gname} for gid, gname in rows])


async def _notify_peer_removed(peer, remote_link_id, link_id: int) -> None:
    if remote_link_id is None or peer is None:
        return
    try:
        await peer_post_async(
            peer,
            f"/api/sync_links/{remote_link_id}/removed",
            body={"remote_link_id": link_id},
        )
    except PeerCallError:
        pass


async def group_sync_link_teardowns(session, group_id: int) -> list:
    rows = await session.execute(
        sa.select(
            GroupSyncLink.id,
            GroupSyncLink.remote_link_id,
            GroupSyncLink.bot_user_id,
            PeerInstance,
        )
        .join(PeerInstance, PeerInstance.id == GroupSyncLink.peer_instance_id)
        .where(
            GroupSyncLink.group_id == group_id,
            GroupSyncLink.state.notin_(("removed", "rejected")),
        )
    )
    return rows.all()


async def tear_down_sync_links(teardowns) -> None:
    for link_id, remote_link_id, bot_user_id, peer in teardowns:
        if bot_user_id is not None:
            _revoke_sync_bot(bot_user_id)
        await _notify_peer_removed(peer, remote_link_id, link_id)


def _delete_bot_tokens(bot_user_id: int, keep: str | None = None) -> None:
    with DBSession() as session:
        tokens = session.scalars(
            sa.select(Token).where(Token.created_by_id == bot_user_id)
        ).all()
        for t in tokens:
            if t.id != keep:
                session.delete(t)
        session.commit()


def _revoke_sync_bot(bot_user_id: int) -> None:
    # Sync DBSession: expires a User row and deletes its Tokens, writes a
    # group admin has no model-level access to.
    with DBSession() as session:
        bot = session.get(User, bot_user_id)
        if bot is not None:
            bot.expiration_date = sa.func.now()
        session.execute(
            sa.delete(GroupUser).where(
                GroupUser.user_id == bot_user_id,
                GroupUser.group_id.in_(
                    sa.select(Group.id).where(Group.single_user_group.is_(False))
                ),
            )
        )
        session.execute(sa.delete(StreamUser).where(StreamUser.user_id == bot_user_id))
        session.commit()
    _delete_bot_tokens(bot_user_id)


def sync_bot_ids(group_id: int, *, require_filters: bool = False):
    stmt = sa.select(GroupSyncLink.bot_user_id).where(
        GroupSyncLink.group_id == group_id,
        GroupSyncLink.direction == "incoming",
        GroupSyncLink.state.in_(("pending_incoming", "active")),
        GroupSyncLink.bot_user_id.is_not(None),
    )
    if require_filters:
        # Streams only matter for bots whose link syncs filters; other links
        # never need StreamUser rows on the bot.
        stmt = stmt.where(GroupSyncLink.data_types.any("filters"))
    return stmt


async def grant_stream_to_sync_bots(session, group_id: int, stream_id: int) -> None:
    # Core insert: StreamUser.create is restricted.
    bot_ids = (
        await session.scalars(sync_bot_ids(group_id, require_filters=True))
    ).all()
    if not bot_ids:
        return
    if await session.scalar(sa.select(Stream.id).where(Stream.id == stream_id)) is None:
        return
    await session.execute(
        pg_insert(StreamUser.__table__).on_conflict_do_nothing(),
        [{"user_id": bot_id, "stream_id": stream_id} for bot_id in bot_ids],
    )


async def revoke_stream_from_sync_bots(session, group_id: int, stream_id: int) -> None:
    await session.execute(
        sa.delete(StreamUser).where(
            StreamUser.user_id.in_(sync_bot_ids(group_id)),
            StreamUser.stream_id == stream_id,
        )
    )


def _create_bot_user(
    *,
    group_id: int,
    group_name: str,
    link_id: int,
    peer_name: str,
    sender_group_id: int,
    data_types: list[str],
) -> int:
    # Sync DBSession: creates a User row the caller has no model-level write
    # access to. Mirrors provision_skybot in model_util.py.
    with DBSession() as session:
        role = session.get(Role, SYNC_BOT_ROLE_NAME)
        if role is None:
            raise RuntimeError(
                f"Role {SYNC_BOT_ROLE_NAME!r} is missing; run setup_permissions()."
            )
        bot = User(
            username=f"sync_bot_g{group_id}_l{link_id}",
            first_name="Sync Bot",
            last_name=group_name,
            bio=(
                f"Automatic sync bot for group {group_name!r}, linked to "
                f"{peer_name}:{sender_group_id}. Do not edit."
            ),
            is_bot=True,
        )
        bot.roles = [role]
        session.add(bot)
        session.flush()
        session.add(
            GroupUser(user_id=bot.id, group_id=group_id, admin=False, can_save=True)
        )
        # Grant the group's streams only when the link carries filters: that
        # is the only data type that needs the bot to have StreamUser rows
        # (mirrors add_user_and_setup_groups in handlers/api/user.py).
        if "filters" in data_types:
            group = session.get(Group, group_id)
            if group is not None:
                for stream in group.streams:
                    session.add(StreamUser(stream_id=stream.id, user_id=bot.id))
        session.commit()
        return bot.id


def _issue_bot_token(bot_user_id: int, *, link_id: int, data_types: list[str]) -> str:
    # Sync DBSession: writes Token rows the caller has no model-level write
    # access to. The role caps what the token can carry (baselayer limits a
    # token's permissions to its owner's); the link's data_types narrow it
    # further so a comments-only link cannot upload photometry.
    with DBSession() as session:
        role = session.get(Role, SYNC_BOT_ROLE_NAME)
        if role is None:
            raise RuntimeError(
                f"Role {SYNC_BOT_ROLE_NAME!r} is missing; run setup_permissions()."
            )
        role_acl_ids = {acl.id for acl in role.acls}
    wanted = {acl for dt in data_types for acl in DATA_TYPE_ACLS.get(dt, [])}
    acl_ids = sorted(wanted & role_acl_ids)
    return create_token(
        ACLs=acl_ids,
        user_id=bot_user_id,
        name=f"sync_bot_link_{link_id}",
    )
