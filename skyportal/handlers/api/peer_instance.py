import sqlalchemy as sa
from skyportal_py_models.peer_instances import (
    PeerInstancePatchBody,
    PeerInstancePostBody,
    normalize_peer_url,
)

from baselayer.app.access import auth_or_token, permissions

from ...models import GroupSyncLink, GroupUser, PeerInstance
from ...utils.peer_client import PeerCallError, peer_get_async
from ..base import BaseHandler


async def _verify_peer(peer: PeerInstance) -> tuple[str | None, str | None]:
    # /api/sync_links/handshake is Sync-peers-gated, so one call checks URL +
    # token + ACL. Returns ``(error, peer_reported_url)``: on success the peer
    # reports the URL its own ``get_app_base_url`` produces, which is the
    # canonical value to store so both sides compare equal by design.
    try:
        data = await peer_get_async(peer, "/api/sync_links/handshake")
    except PeerCallError as exc:
        return str(exc), None
    reported = (data or {}).get("url")
    if not isinstance(reported, str) or not reported:
        return "Peer did not return a canonical URL from the handshake.", None
    try:
        return None, normalize_peer_url(reported)
    except ValueError as exc:
        return f"Peer reported an invalid URL: {exc}", None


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
    async def get(self, peer_id: int | None = None):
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
            if peer_id is not None:
                peer = await session.scalar(
                    PeerInstance.select(session.user_or_token).where(
                        PeerInstance.id == peer_id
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
    async def post(self, peer_id: int | None = None):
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
        if peer_id is not None:
            return self.error("POST does not take a peer id.")
        body = self.parse_body(PeerInstancePostBody)
        async with self.AsyncSession() as session:
            existing = await session.scalar(
                sa.select(PeerInstance).where(PeerInstance.name == body.name)
            )
            if existing is not None:
                return self.error(f"A peer named {body.name!r} is already plugged.")
            peer = PeerInstance(
                name=body.name,
                url=body.url,
                _peer_token=body.peer_token,
            )
            err, canonical_url = await _verify_peer(peer)
            if err is not None:
                return self.error(err)
            # Trust the peer's own URL over what the admin typed: keeps both
            # sides in agreement without relying on identical input.
            peer.url = canonical_url
            clash = await session.scalar(
                sa.select(PeerInstance).where(PeerInstance.url == peer.url)
            )
            if clash is not None:
                return self.error(f"A peer at URL {peer.url!r} is already plugged.")
            session.add(peer)
            await session.commit()
            return self.success(data={"id": peer.id})

    @permissions(["System admin"])
    async def patch(self, peer_id: int | None = None):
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
        if peer_id is None:
            return self.error("A peer id is required.")
        body = self.parse_body(PeerInstancePatchBody)
        async with self.AsyncSession() as session:
            peer = await session.scalar(
                sa.select(PeerInstance).where(PeerInstance.id == peer_id)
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
            url_or_token_changed = body.url is not None or body.peer_token is not None
            if body.url is not None:
                peer.url = body.url
            if body.peer_token is not None:
                peer._peer_token = body.peer_token
            if url_or_token_changed:
                err, canonical_url = await _verify_peer(peer)
                if err is not None:
                    return self.error(err)
                if canonical_url != peer.url:
                    clash = await session.scalar(
                        sa.select(PeerInstance).where(
                            PeerInstance.url == canonical_url,
                            PeerInstance.id != peer.id,
                        )
                    )
                    if clash is not None:
                        return self.error(
                            f"A peer at URL {canonical_url!r} is already plugged."
                        )
                    peer.url = canonical_url
            await session.commit()
            return self.success()

    @permissions(["System admin"])
    async def delete(self, peer_id: int | None = None):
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
        if peer_id is None:
            return self.error("A peer id is required.")
        async with self.AsyncSession() as session:
            peer = await session.scalar(
                sa.select(PeerInstance).where(PeerInstance.id == peer_id)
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
            await session.execute(
                sa.delete(GroupSyncLink).where(
                    GroupSyncLink.peer_instance_id == peer.id
                )
            )
            await session.delete(peer)
            await session.commit()
            return self.success()


class PeerInstanceGroupsHandler(BaseHandler):
    @auth_or_token
    async def get(self, peer_id: int):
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
                    PeerInstance.id == peer_id
                )
            )
            if peer is None:
                return self.error("Peer instance not found.")
        try:
            data = await peer_get_async(peer, "/api/sync_links/groups")
        except PeerCallError as exc:
            return self.error(f"Peer call failed: {exc}")
        # Peer already filters single-user groups; keep the shape the UI expects.
        return self.success(data=data or [])
