import sqlalchemy as sa
from skyportal_py_models.peer_instances import (
    PeerInstancePatchBody,
    PeerInstancePostBody,
)

from baselayer.app.access import auth_or_token, permissions

from ...models import GroupSyncLink, PeerInstance
from ...utils.peer_client import PeerCallError, peer_get, this_instance_name
from ..base import BaseHandler


def _verify_peer(peer: PeerInstance) -> str | None:
    # Smoke-tests URL + token + that the token has System admin,
    # which is what link-setup endpoints require. /api/db_stats is the
    # cheapest System-admin-gated GET.
    try:
        peer_get(peer, "/api/db_stats")
    except PeerCallError as exc:
        return str(exc)
    return None


def _public_fields(peer: PeerInstance) -> dict:
    return {
        "id": peer.id,
        "name": peer.name,
        "url": peer.url,
        "created_at": peer.created_at.isoformat() if peer.created_at else None,
        "modified": peer.modified.isoformat() if peer.modified else None,
    }


class PeerInstanceHandler(BaseHandler):
    @auth_or_token
    async def get(self, peer_id: str | None = None):
        """List plugged peers, or fetch one by ID.

        Authenticated users can read; the super-admin token is never returned.
        """
        async with self.AsyncSession() as session:
            if peer_id is not None and peer_id.strip("/"):
                peer = await session.scalar(
                    PeerInstance.select(session.user_or_token).where(
                        PeerInstance.id == int(peer_id.strip("/"))
                    )
                )
                if peer is None:
                    return self.error("Peer instance not found.")
                return self.success(data=_public_fields(peer))

            peers = (
                await session.scalars(
                    PeerInstance.select(session.user_or_token).order_by(
                        PeerInstance.name
                    )
                )
            ).all()
            return self.success(data=[_public_fields(p) for p in peers])

    @permissions(["System admin"])
    async def post(self, peer_id: str | None = None):
        if peer_id is not None and peer_id.strip("/"):
            return self.error("POST does not take a peer id.")
        if not this_instance_name():
            return self.error(
                "This instance has no name; set app.title in config.yaml before plugging peers."
            )
        body = PeerInstancePostBody(**self.get_json())
        async with self.AsyncSession() as session:
            existing = await session.scalar(
                sa.select(PeerInstance).where(PeerInstance.name == body.name)
            )
            if existing is not None:
                return self.error(f"A peer named {body.name!r} is already plugged.")
            peer = PeerInstance(
                name=body.name,
                url=body.url.rstrip("/"),
                _super_admin_token=body.super_admin_token,
            )
            err = _verify_peer(peer)
            if err is not None:
                return self.error(err)
            session.add(peer)
            await session.commit()
            return self.success(data={"id": peer.id})

    @permissions(["System admin"])
    async def patch(self, peer_id: str | None = None):
        if peer_id is None or not peer_id.strip("/"):
            return self.error("A peer id is required.")
        peer_id_int = int(peer_id.strip("/"))
        body = PeerInstancePatchBody(**self.get_json())
        async with self.AsyncSession() as session:
            peer = await session.scalar(
                sa.select(PeerInstance).where(PeerInstance.id == peer_id_int)
            )
            if peer is None:
                return self.error("Peer instance not found.")
            if body.name is not None and body.name != peer.name:
                clash = await session.scalar(
                    sa.select(PeerInstance).where(
                        PeerInstance.name == body.name,
                        PeerInstance.id != peer.id,
                    )
                )
                if clash is not None:
                    return self.error(f"A peer named {body.name!r} is already plugged.")
                peer.name = body.name
            url_or_token_changed = (
                body.url is not None or body.super_admin_token is not None
            )
            if body.url is not None:
                peer.url = body.url.rstrip("/")
            if body.super_admin_token is not None:
                peer._super_admin_token = body.super_admin_token
            if url_or_token_changed:
                err = _verify_peer(peer)
                if err is not None:
                    return self.error(err)
            await session.commit()
            return self.success()

    @permissions(["System admin"])
    async def delete(self, peer_id: str | None = None):
        if peer_id is None or not peer_id.strip("/"):
            return self.error("A peer id is required.")
        peer_id_int = int(peer_id.strip("/"))
        async with self.AsyncSession() as session:
            peer = await session.scalar(
                sa.select(PeerInstance).where(PeerInstance.id == peer_id_int)
            )
            if peer is None:
                return self.error("Peer instance not found.")
            # Refuse removal if any sync link still references this peer.
            has_links = await session.scalar(
                sa.select(sa.func.count(GroupSyncLink.id)).where(
                    GroupSyncLink.peer_instance_id == peer.id,
                    GroupSyncLink.state != "removed",
                )
            )
            if has_links:
                return self.error(
                    "Cannot remove peer: active sync links reference it. "
                    "Remove those links first."
                )
            await session.delete(peer)
            await session.commit()
            return self.success()


class PeerInstanceGroupsHandler(BaseHandler):
    """List the peer's groups so a group admin can pick one to link with."""

    @auth_or_token
    async def get(self, peer_id: str):
        peer_id_int = int(peer_id.strip("/"))
        async with self.AsyncSession() as session:
            peer = await session.scalar(
                PeerInstance.select(session.user_or_token).where(
                    PeerInstance.id == peer_id_int
                )
            )
            if peer is None:
                return self.error("Peer instance not found.")
        try:
            data = peer_get(peer, "/api/groups")
        except PeerCallError as exc:
            return self.error(f"Peer call failed: {exc}")
        # /api/groups returns {user_groups, user_accessible_groups, all_groups};
        # the picker only needs real multi-user groups the peer admin can see.
        groups = (data or {}).get("all_groups") or []
        trimmed = [
            {
                "id": g.get("id"),
                "name": g.get("name"),
                "nickname": g.get("nickname"),
                "single_user_group": g.get("single_user_group", False),
            }
            for g in groups
        ]
        return self.success(data=trimmed)
