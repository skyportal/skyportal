import sqlalchemy as sa
from skyportal_py_models.group_sync_links import (
    GroupSyncLinkPostBody,
    SyncLinkAcceptedBody,
    SyncLinkProposeBody,
    SyncLinkRejectedBody,
    SyncLinkRemovedBody,
)
from sqlalchemy.orm import selectinload

from baselayer.app.access import auth_or_token, permissions
from baselayer.app.env import load_env

from ...model_util import SYNC_BOT_ROLE_NAME, create_token
from ...models import (
    DBSession,
    Group,
    GroupSyncLink,
    GroupUser,
    PeerInstance,
    Role,
    Token,
    User,
    UserNotification,
)
from ...utils.peer_client import PeerCallError, peer_post
from ..base import BaseHandler

_, cfg = load_env()


def _this_server_url() -> str:
    scheme = "https" if cfg.get("server.ssl") else "http"
    host = cfg.get("server.host") or "localhost"
    port = cfg.get("server.port") or 5000
    return f"{scheme}://{host}:{port}".rstrip("/")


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


def _link_public_fields(link: GroupSyncLink, peer: PeerInstance | None = None) -> dict:
    return {
        "id": link.id,
        "group_id": link.group_id,
        "peer_instance_id": link.peer_instance_id,
        "peer_instance_name": (peer or link.peer_instance).name
        if (peer or link.peer_instance)
        else None,
        "peer_instance_url": (peer or link.peer_instance).url
        if (peer or link.peer_instance)
        else None,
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


# ---------------------------------------------------------------------------
# Group-admin facing: /api/groups/<group_id>/sync_links
# ---------------------------------------------------------------------------


class GroupSyncLinkHandler(BaseHandler):
    @auth_or_token
    async def get(self, group_id: str, link_id: str | None = None):
        gid = int(group_id)
        async with self.AsyncSession() as session:
            group = await session.scalar(
                Group.select(session.user_or_token).where(Group.id == gid)
            )
            if group is None:
                return self.error("Group not found.")
            if link_id is not None and link_id.strip("/"):
                link = await session.scalar(
                    GroupSyncLink.select(session.user_or_token)
                    .options(selectinload(GroupSyncLink.peer_instance))
                    .where(
                        GroupSyncLink.group_id == gid,
                        GroupSyncLink.id == int(link_id.strip("/")),
                    )
                )
                if link is None:
                    return self.error("Sync link not found.")
                return self.success(data=_link_public_fields(link))
            links = (
                await session.scalars(
                    GroupSyncLink.select(session.user_or_token)
                    .options(selectinload(GroupSyncLink.peer_instance))
                    .where(GroupSyncLink.group_id == gid)
                    .order_by(GroupSyncLink.created_at.desc())
                )
            ).all()
            return self.success(data=[_link_public_fields(link) for link in links])

    @auth_or_token
    async def post(self, group_id: str, link_id: str | None = None):
        if link_id is not None and link_id.strip("/"):
            return self.error("POST does not take a link id.")
        gid = int(group_id)
        body = GroupSyncLinkPostBody(**self.get_json())

        async with self.AsyncSession() as session:
            if not await _assert_group_admin(session, session.user_or_token, gid):
                return self.error("Only group admins can create sync links.")
            group = await session.scalar(sa.select(Group).where(Group.id == gid))
            if group is None:
                return self.error("Group not found.")
            peer = await session.scalar(
                sa.select(PeerInstance).where(PeerInstance.id == body.peer_instance_id)
            )
            if peer is None:
                return self.error("Peer instance not found.")
            dup = await session.scalar(
                sa.select(GroupSyncLink).where(
                    GroupSyncLink.group_id == gid,
                    GroupSyncLink.peer_instance_id == peer.id,
                    GroupSyncLink.partner_group_id == body.partner_group_id,
                    GroupSyncLink.direction == "outgoing",
                    GroupSyncLink.state.notin_(("removed", "rejected")),
                )
            )
            if dup is not None:
                return self.error("A link to that group already exists.")

            link = GroupSyncLink(
                group_id=gid,
                peer_instance_id=peer.id,
                direction="outgoing",
                state="pending_outgoing",
                data_types=list(body.data_types),
                message=body.message,
                partner_group_id=body.partner_group_id,
                partner_group_name=body.partner_group_name,
            )
            session.add(link)
            await session.flush()

            # Propose to the peer; it stores an incoming row and returns its id.
            try:
                result = peer_post(
                    peer,
                    "/api/sync_links/propose",
                    body={
                        "remote_link_id": link.id,
                        "sender_url": _this_server_url(),
                        "sender_group_id": gid,
                        "sender_group_name": group.name,
                        "partner_group_id": body.partner_group_id,
                        "data_types": list(body.data_types),
                        "message": body.message,
                    },
                )
            except PeerCallError as exc:
                await session.rollback()
                return self.error(f"Peer did not accept the proposal: {exc}")

            link.remote_link_id = int((result or {}).get("link_id"))
            await session.commit()
            self.push_all(action="skyportal/REFRESH_SYNC_LINKS")
            return self.success(data={"id": link.id})

    @auth_or_token
    async def delete(self, group_id: str, link_id: str | None = None):
        if link_id is None or not link_id.strip("/"):
            return self.error("A sync link id is required.")
        gid = int(group_id)
        lid = int(link_id.strip("/"))
        async with self.AsyncSession() as session:
            if not await _assert_group_admin(session, session.user_or_token, gid):
                return self.error("Only group admins can remove sync links.")
            link = await session.scalar(
                sa.select(GroupSyncLink)
                .options(selectinload(GroupSyncLink.peer_instance))
                .where(
                    GroupSyncLink.group_id == gid,
                    GroupSyncLink.id == lid,
                )
            )
            if link is None:
                return self.error("Sync link not found.")

            peer = link.peer_instance
            remote_link_id = link.remote_link_id
            bot_user_id = link.bot_user_id

            # Clear sender-side secret, flip state, expire local bot if we hold one.
            link._bot_token = None
            link.state = "removed"
            if bot_user_id is not None:
                bot = await session.scalar(
                    sa.select(User).where(User.id == bot_user_id)
                )
                if bot is not None:
                    bot.expiration_date = sa.func.now()
                # Delete every token the bot owns.
                tokens = (
                    await session.scalars(
                        sa.select(Token).where(Token.created_by_id == bot_user_id)
                    )
                ).all()
                for t in tokens:
                    await session.delete(t)
            await session.commit()

            # Best-effort notify the peer; failures are logged and swallowed.
            if remote_link_id is not None and peer is not None:
                try:
                    peer_post(
                        peer,
                        f"/api/sync_links/{remote_link_id}/removed",
                        body={"remote_link_id": lid},
                    )
                except PeerCallError:
                    pass
            self.push_all(action="skyportal/REFRESH_SYNC_LINKS")
            return self.success()


class GroupSyncLinkAcceptHandler(BaseHandler):
    """Partner's group admin accepts an incoming link."""

    @auth_or_token
    async def post(self, group_id: str, link_id: str):
        gid = int(group_id)
        lid = int(link_id.strip("/"))
        async with self.AsyncSession() as session:
            if not await _assert_group_admin(session, session.user_or_token, gid):
                return self.error("Only group admins can accept sync links.")
            link = await session.scalar(
                sa.select(GroupSyncLink)
                .options(selectinload(GroupSyncLink.peer_instance))
                .where(
                    GroupSyncLink.group_id == gid,
                    GroupSyncLink.id == lid,
                    GroupSyncLink.direction == "incoming",
                )
            )
            if link is None:
                return self.error("Incoming sync link not found.")
            if link.state not in ("pending_incoming", "active"):
                return self.error(f"Link is in state {link.state!r}, cannot accept.")
            group = await session.scalar(sa.select(Group).where(Group.id == gid))
            if group is None:
                return self.error("Group not found.")
            peer = link.peer_instance
            if peer is None:
                return self.error("Peer instance missing for this link.")

            # Reuse an existing bot on retry; otherwise create one and persist
            # the bot_user_id BEFORE calling the peer, so a failed peer call
            # leaves a recoverable state (same bot can be reused on retry).
            bot_user_id = link.bot_user_id
            if bot_user_id is None:
                bot_user_id = _create_bot_user(
                    group_id=gid,
                    group_name=group.name,
                    link_id=lid,
                    peer_name=peer.name,
                    sender_group_id=link.remote_link_id or 0,
                )
                link.bot_user_id = bot_user_id
                await session.commit()
            token_value = _issue_bot_token(bot_user_id, link_id=lid)

            try:
                peer_post(
                    peer,
                    f"/api/sync_links/{link.remote_link_id}/accepted",
                    body={"remote_link_id": lid, "bot_token": token_value},
                )
            except PeerCallError as exc:
                return self.error(f"Could not notify peer: {exc}")

            link.state = "active"
            await session.commit()
            self.push_all(action="skyportal/REFRESH_SYNC_LINKS")
            return self.success()


class GroupSyncLinkRejectHandler(BaseHandler):
    """Partner's group admin rejects an incoming link."""

    @auth_or_token
    async def post(self, group_id: str, link_id: str):
        gid = int(group_id)
        lid = int(link_id.strip("/"))
        reason = (self.get_json() or {}).get("reason")
        async with self.AsyncSession() as session:
            if not await _assert_group_admin(session, session.user_or_token, gid):
                return self.error("Only group admins can reject sync links.")
            link = await session.scalar(
                sa.select(GroupSyncLink)
                .options(selectinload(GroupSyncLink.peer_instance))
                .where(
                    GroupSyncLink.group_id == gid,
                    GroupSyncLink.id == lid,
                    GroupSyncLink.direction == "incoming",
                )
            )
            if link is None:
                return self.error("Incoming sync link not found.")
            if link.state != "pending_incoming":
                return self.error(f"Link is in state {link.state!r}, cannot reject.")
            peer = link.peer_instance
            try:
                peer_post(
                    peer,
                    f"/api/sync_links/{link.remote_link_id}/rejected",
                    body={"remote_link_id": lid, "reason": reason},
                )
            except PeerCallError as exc:
                await session.rollback()
                return self.error(f"Could not notify peer: {exc}")
            link.state = "rejected"
            link.rejection_reason = reason
            await session.commit()
            self.push_all(action="skyportal/REFRESH_SYNC_LINKS")
            return self.success()


# ---------------------------------------------------------------------------
# Peer-triggered endpoints: /api/sync_links/...  (System admin only)
# ---------------------------------------------------------------------------


class SyncLinkProposeHandler(BaseHandler):
    @permissions(["System admin"])
    async def post(self):
        body = SyncLinkProposeBody(**self.get_json())
        async with self.AsyncSession() as session:
            peer = await session.scalar(
                sa.select(PeerInstance).where(
                    PeerInstance.url == body.sender_url.rstrip("/")
                )
            )
            if peer is None:
                return self.error(f"No plugged peer at URL {body.sender_url!r}.")
            group = await session.scalar(
                sa.select(Group).where(Group.id == body.partner_group_id)
            )
            if group is None:
                return self.error("Target group does not exist on this instance.")

            # Idempotent on (peer, remote_link_id).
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

            group = await session.scalar(
                sa.select(Group).where(Group.id == body.partner_group_id)
            )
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
                f"to group {group.name if group else body.partner_group_id!r}."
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
            self.push_all(action="skyportal/REFRESH_SYNC_LINKS")
            return self.success(data={"link_id": link.id})


class SyncLinkAcceptedHandler(BaseHandler):
    @permissions(["System admin"])
    async def post(self, link_id: str):
        lid = int(link_id.strip("/"))
        body = SyncLinkAcceptedBody(**self.get_json())
        async with self.AsyncSession() as session:
            link = await session.scalar(
                sa.select(GroupSyncLink).where(
                    GroupSyncLink.id == lid,
                    GroupSyncLink.direction == "outgoing",
                )
            )
            if link is None:
                return self.error("Outgoing sync link not found.")
            if link.state not in ("pending_outgoing", "active"):
                return self.error(f"Link is in state {link.state!r}.")
            link._bot_token = body.bot_token
            link.remote_link_id = body.remote_link_id
            link.state = "active"
            await session.commit()
            self.push_all(action="skyportal/REFRESH_SYNC_LINKS")
            return self.success()


class SyncLinkRejectedHandler(BaseHandler):
    @permissions(["System admin"])
    async def post(self, link_id: str):
        lid = int(link_id.strip("/"))
        body = SyncLinkRejectedBody(**self.get_json())
        async with self.AsyncSession() as session:
            link = await session.scalar(
                sa.select(GroupSyncLink).where(
                    GroupSyncLink.id == lid,
                    GroupSyncLink.direction == "outgoing",
                )
            )
            if link is None:
                return self.error("Outgoing sync link not found.")
            if link.state != "pending_outgoing":
                return self.error(f"Link is in state {link.state!r}.")
            link.state = "rejected"
            link.rejection_reason = body.reason
            link.remote_link_id = body.remote_link_id
            await session.commit()
            self.push_all(action="skyportal/REFRESH_SYNC_LINKS")
            return self.success()


class SyncLinkRemovedHandler(BaseHandler):
    @permissions(["System admin"])
    async def post(self, link_id: str):
        lid = int(link_id.strip("/"))
        _ = SyncLinkRemovedBody(**self.get_json())
        async with self.AsyncSession() as session:
            link = await session.scalar(
                sa.select(GroupSyncLink).where(GroupSyncLink.id == lid)
            )
            if link is None:
                return self.success()  # already gone
            # Clear any sender-side secret, expire any receiver-side bot.
            link._bot_token = None
            if link.bot_user_id is not None:
                bot = await session.scalar(
                    sa.select(User).where(User.id == link.bot_user_id)
                )
                if bot is not None:
                    bot.expiration_date = sa.func.now()
                tokens = (
                    await session.scalars(
                        sa.select(Token).where(Token.created_by_id == link.bot_user_id)
                    )
                ).all()
                for t in tokens:
                    await session.delete(t)
            link.state = "removed"
            await session.commit()
            self.push_all(action="skyportal/REFRESH_SYNC_LINKS")
            return self.success()


# ---------------------------------------------------------------------------
# Sync bot creation (sync DBSession; mirrors provision_skybot in model_util)
# ---------------------------------------------------------------------------


def _create_bot_user(
    *,
    group_id: int,
    group_name: str,
    link_id: int,
    peer_name: str,
    sender_group_id: int,
) -> int:
    # Sync DBSession for parity with provision_skybot in model_util.py.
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
        session.commit()
        return bot.id


def _issue_bot_token(bot_user_id: int, *, link_id: int) -> str:
    """Issue a fresh token for a sync bot, clearing any previous ones.

    ACLs are derived from the bot's ``Sync bot`` role at runtime, so updating
    the role in ``model_util.role_acls`` is the only place to change them.
    """
    with DBSession() as session:
        role = session.get(Role, SYNC_BOT_ROLE_NAME)
        if role is None:
            raise RuntimeError(
                f"Role {SYNC_BOT_ROLE_NAME!r} is missing; run setup_permissions()."
            )
        acl_ids = [acl.id for acl in role.acls]
        stale = session.scalars(
            sa.select(Token).where(Token.created_by_id == bot_user_id)
        ).all()
        for t in stale:
            session.delete(t)
        session.commit()
    return create_token(
        ACLs=acl_ids,
        user_id=bot_user_id,
        name=f"sync_bot_link_{link_id}",
    )
