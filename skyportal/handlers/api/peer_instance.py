import sqlalchemy as sa
from skyportal_py_models.peer_instances import (
    PeerInstancePatchBody,
    PeerInstancePostBody,
)

from baselayer.app.access import auth_or_token, permissions

from ...models import GroupSyncLink, GroupUser, PeerInstance
from ...utils.peer_client import (
    PeerCallError,
    peer_get_async,
    this_instance_name,
)
from ..base import BaseHandler


async def _verify_peer(peer: PeerInstance) -> str | None:
    # /api/db_stats is System-admin-gated, so one call checks URL + token + ACL.
    try:
        await peer_get_async(peer, "/api/db_stats")
    except PeerCallError as exc:
        return str(exc)
    return None


def peer_instance_to_dict(peer: PeerInstance) -> dict:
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
        """
        ---
        summary: List plugged peer instances, or fetch one by id
        description: Any authenticated user can read. The stored super-admin
          token is never returned.
        tags:
          - peer instances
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
            if peer_id is not None and peer_id.strip("/"):
                peer = await session.scalar(
                    PeerInstance.select(session.user_or_token).where(
                        PeerInstance.id == int(peer_id.strip("/"))
                    )
                )
                if peer is None:
                    return self.error("Peer instance not found.")
                return self.success(data=peer_instance_to_dict(peer))

            peers = (
                await session.scalars(
                    PeerInstance.select(session.user_or_token).order_by(
                        PeerInstance.name
                    )
                )
            ).all()
            return self.success(data=[peer_instance_to_dict(p) for p in peers])

    @permissions(["System admin"])
    async def post(self, peer_id: str | None = None):
        """
        ---
        summary: Plug a new peer instance
        description: Smoke-tests the peer with a System-admin-gated call before
          storing the credential.
        tags:
          - peer instances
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
        if peer_id is not None and peer_id.strip("/"):
            return self.error("POST does not take a peer id.")
        if not this_instance_name():
            return self.error(
                "This instance has no name; set app.title in config.yaml before plugging peers."
            )
        body = self.parse_body(PeerInstancePostBody)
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
            err = await _verify_peer(peer)
            if err is not None:
                return self.error(err)
            session.add(peer)
            await session.commit()
            return self.success(data={"id": peer.id})

    @permissions(["System admin"])
    async def patch(self, peer_id: str | None = None):
        """
        ---
        summary: Update a plugged peer instance
        description: Re-runs the plug-time smoke test if URL or token changes.
        tags:
          - peer instances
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
        if peer_id is None or not peer_id.strip("/"):
            return self.error("A peer id is required.")
        peer_id_int = int(peer_id.strip("/"))
        body = self.parse_body(PeerInstancePatchBody)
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
                err = await _verify_peer(peer)
                if err is not None:
                    return self.error(err)
            await session.commit()
            return self.success()

    @permissions(["System admin"])
    async def delete(self, peer_id: str | None = None):
        """
        ---
        summary: Remove a plugged peer instance
        description: Refuses removal while any sync link still references it.
        tags:
          - peer instances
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
        if peer_id is None or not peer_id.strip("/"):
            return self.error("A peer id is required.")
        peer_id_int = int(peer_id.strip("/"))
        async with self.AsyncSession() as session:
            peer = await session.scalar(
                sa.select(PeerInstance).where(PeerInstance.id == peer_id_int)
            )
            if peer is None:
                return self.error("Peer instance not found.")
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
    @auth_or_token
    async def get(self, peer_id: str):
        """
        ---
        summary: List a peer's groups
        description: Group admins only. Proxies the peer's /api/groups with the
          stored super-admin token; returns non-single-user groups for the
          link picker.
        tags:
          - peer instances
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
        peer_id_int = int(peer_id.strip("/"))
        async with self.AsyncSession() as session:
            if not self.current_user.is_system_admin:
                user_id = getattr(self.associated_user_object, "id", None)
                is_group_admin = await session.scalar(
                    sa.select(sa.func.count(GroupUser.id)).where(
                        GroupUser.user_id == user_id,
                        GroupUser.admin.is_(True),
                    )
                )
                if not is_group_admin:
                    return self.error("Only group admins can list a peer's groups.")
            peer = await session.scalar(
                PeerInstance.select(session.user_or_token).where(
                    PeerInstance.id == peer_id_int
                )
            )
            if peer is None:
                return self.error("Peer instance not found.")
        try:
            data = await peer_get_async(peer, "/api/groups")
        except PeerCallError as exc:
            return self.error(f"Peer call failed: {exc}")
        groups = (data or {}).get("all_groups") or []
        trimmed = [
            {
                "id": g.get("id"),
                "name": g.get("name"),
                "nickname": g.get("nickname"),
                "single_user_group": g.get("single_user_group", False),
            }
            for g in groups
            if not g.get("single_user_group", False)
        ]
        return self.success(data=trimmed)
