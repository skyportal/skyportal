import uuid

import sqlalchemy as sa

from skyportal import models
from skyportal.model_util import create_token, delete_token
from skyportal.tests import api
from skyportal.utils.app import get_app_base_url


def _issue_group_admin_token(user_id: int, group_ids: list[int]) -> str:
    # Flip the GroupUser.admin flag on the extra groups the shared fixture
    # doesn't mark; issue a scoped token for the test.
    for gid in group_ids:
        models.DBSession().execute(
            sa.update(models.GroupUser)
            .where(
                models.GroupUser.user_id == user_id,
                models.GroupUser.group_id == gid,
            )
            .values(admin=True)
        )
    models.DBSession().commit()
    return create_token(ACLs=["Upload data"], user_id=user_id, name=str(uuid.uuid4()))


def _plug_self(token: str, name_prefix: str = "self") -> int:
    # Loopback peer: real HTTP, pointed at the test server itself.
    status, data = api(
        "POST",
        "peer_instances",
        data={
            "name": f"{name_prefix}-{uuid.uuid4().hex[:6]}",
            "url": get_app_base_url(),
            "peer_token": token,
        },
        token=token,
    )
    assert status == 200
    assert data["status"] == "success"
    return data["data"]["id"]


def _sync_peers_only_token(user_id: int) -> str:
    return create_token(ACLs=["Sync peers"], user_id=user_id, name=str(uuid.uuid4()))


def test_peer_endpoints_require_sync_peers_acl(view_only_token):
    # A token without Sync peers must be rejected on both peer-only endpoints.
    status, _ = api("GET", "sync_links/handshake", token=view_only_token)
    assert status == 403
    status, _ = api(
        "POST",
        "sync_links/propose",
        data={
            "remote_link_id": 1,
            "sender_url": "http://peer.example",
            "sender_group_id": 1,
            "partner_group_id": 1,
            "data_types": ["comments"],
        },
        token=view_only_token,
    )
    assert status == 403


def test_sync_peers_token_can_drive_a_link(
    super_admin_token, super_admin_user, public_group, public_group2
):
    # The peer-side token only needs "Sync peers", not "System admin": loopback
    # plug + propose + accept with that scoped token must succeed.
    peer_token = _sync_peers_only_token(super_admin_user.id)
    name = f"sp-only-{uuid.uuid4().hex[:6]}"
    bot_id = None
    peer_id = None
    try:
        status, data = api(
            "POST",
            "peer_instances",
            data={
                "name": name,
                "url": get_app_base_url(),
                "peer_token": peer_token,
            },
            token=super_admin_token,
        )
        assert status == 200, data
        peer_id = data["data"]["id"]

        _, _, bot_id = _propose_and_accept(
            super_admin_token, peer_id, public_group.id, public_group2.id
        )
    finally:
        if peer_id is not None:
            _cleanup(peer_id, bot_id)
        delete_token(peer_token)


def test_plug_peer_requires_system_admin(view_only_token):
    status, data = api(
        "POST",
        "peer_instances",
        data={
            "name": f"peer-{uuid.uuid4().hex[:6]}",
            "url": "http://127.0.0.1:1",
            "peer_token": "x" * 40,
        },
        token=view_only_token,
    )
    assert status == 403


def test_plug_peer_unreachable_url_fails(super_admin_token):
    name = f"peer-{uuid.uuid4().hex[:6]}"
    status, data = api(
        "POST",
        "peer_instances",
        data={
            "name": name,
            "url": "http://127.0.0.1:1",
            "peer_token": "x" * 40,
        },
        token=super_admin_token,
    )
    assert status == 400
    assert data["status"] == "error"
    row = (
        models.DBSession()
        .execute(sa.select(models.PeerInstance).where(models.PeerInstance.name == name))
        .scalar_one_or_none()
    )
    assert row is None


def test_plug_peer_dedupes_url(super_admin_token):
    # Two cosmetically different URLs that normalize to the same canonical
    # form must be rejected on the second plug.
    peer_id = _plug_self(super_admin_token, name_prefix="dedupe-a")
    try:
        status, data = api(
            "POST",
            "peer_instances",
            data={
                "name": f"dedupe-b-{uuid.uuid4().hex[:6]}",
                "url": get_app_base_url().rstrip("/") + "/",
                "peer_token": super_admin_token,
            },
            token=super_admin_token,
        )
        assert status == 400
        assert data["status"] == "error"
    finally:
        models.DBSession().execute(
            sa.delete(models.PeerInstance).where(models.PeerInstance.id == peer_id)
        )
        models.DBSession().commit()


def test_list_peers_does_not_leak_token(super_admin_token):
    peer_id = _plug_self(super_admin_token)
    try:
        status, data = api("GET", "peer_instances", token=super_admin_token)
        assert status == 200
        assert data["status"] == "success"
        for entry in data["data"]:
            assert "peer_token" not in entry
            assert "_peer_token" not in entry
    finally:
        models.DBSession().execute(
            sa.delete(models.PeerInstance).where(models.PeerInstance.id == peer_id)
        )
        models.DBSession().commit()


def test_create_sync_link_requires_group_admin(
    view_only_token, super_admin_token, public_group
):
    peer_id = _plug_self(super_admin_token)
    try:
        status, data = api(
            "POST",
            f"groups/{public_group.id}/sync_links",
            data={
                "peer_instance_id": peer_id,
                "partner_group_id": 1,
                "data_types": ["comments"],
            },
            token=view_only_token,
        )
        assert status == 400
        assert data["status"] == "error"
        assert "group admins" in data["message"].lower()
    finally:
        models.DBSession().execute(
            sa.delete(models.PeerInstance).where(models.PeerInstance.id == peer_id)
        )
        models.DBSession().commit()


def test_sync_link_full_lifecycle(
    super_admin_token,
    group_admin_user_two_groups,
    public_group,
    public_group2,
):
    peer_id = _plug_self(super_admin_token)
    ga_token = _issue_group_admin_token(
        group_admin_user_two_groups.id, [public_group.id, public_group2.id]
    )
    outgoing_id = None
    incoming_id = None
    created_bot_id = None
    try:
        status, data = api(
            "POST",
            f"groups/{public_group.id}/sync_links",
            data={
                "peer_instance_id": peer_id,
                "partner_group_id": public_group2.id,
                "partner_group_name": public_group2.name,
                "data_types": ["comments"],
            },
            token=ga_token,
        )
        assert status == 200
        assert data["status"] == "success"
        outgoing_id = data["data"]["id"]

        outgoing = models.DBSession().get(models.GroupSyncLink, outgoing_id)
        assert outgoing.state == "pending_outgoing"
        incoming = models.DBSession().scalar(
            sa.select(models.GroupSyncLink).where(
                models.GroupSyncLink.direction == "incoming",
                models.GroupSyncLink.peer_instance_id == peer_id,
                models.GroupSyncLink.remote_link_id == outgoing_id,
            )
        )
        assert incoming is not None
        assert incoming.state == "pending_incoming"
        assert outgoing.remote_link_id == incoming.id
        incoming_id = incoming.id

        status, data = api(
            "POST",
            f"groups/{public_group2.id}/sync_links/{incoming_id}/accept",
            token=ga_token,
        )
        assert status == 200
        assert data["status"] == "success"

        models.DBSession().expire_all()
        outgoing = models.DBSession().get(models.GroupSyncLink, outgoing_id)
        incoming = models.DBSession().get(models.GroupSyncLink, incoming_id)
        assert outgoing.state == "active"
        assert incoming.state == "active"
        assert outgoing._bot_token
        assert incoming.bot_user_id is not None
        created_bot_id = incoming.bot_user_id

        bot = models.DBSession().get(models.User, created_bot_id)
        assert bot.is_bot is True
        role_ids = {r.id for r in bot.roles}
        assert "Sync bot" in role_ids
        # Comments-only link: bot must NOT inherit the group's streams
        # (streams are only granted when 'filters' is in data_types).
        bot_stream_ids = {
            row.stream_id
            for row in models.DBSession()
            .scalars(
                sa.select(models.StreamUser).where(
                    models.StreamUser.user_id == created_bot_id
                )
            )
            .all()
        }
        assert bot_stream_ids == set()
        bot_tokens = (
            models.DBSession()
            .scalars(
                sa.select(models.Token).where(
                    models.Token.created_by_id == created_bot_id
                )
            )
            .all()
        )
        assert len(bot_tokens) == 1
        # Token ACLs are narrowed to the link's data_types.
        # A comments-link bot saves the source before commenting, so it needs 'Upload data'.
        token_acl_ids = {acl.id for acl in bot_tokens[0].acls}
        assert token_acl_ids == {"Comment", "Upload data"}

        status, data = api(
            "DELETE",
            f"groups/{public_group.id}/sync_links/{outgoing_id}",
            token=ga_token,
        )
        assert status == 200
        assert data["status"] == "success"

        models.DBSession().expire_all()
        outgoing = models.DBSession().get(models.GroupSyncLink, outgoing_id)
        incoming = models.DBSession().get(models.GroupSyncLink, incoming_id)
        assert outgoing.state == "removed"
        assert incoming.state == "removed"
        assert outgoing._bot_token is None
        bot = models.DBSession().get(models.User, created_bot_id)
        assert bot.expiration_date is not None
        still_member = models.DBSession().scalar(
            sa.select(models.GroupUser.id).where(
                models.GroupUser.user_id == created_bot_id,
                models.GroupUser.group_id == public_group2.id,
            )
        )
        assert still_member is None
        remaining = models.DBSession().scalar(
            sa.select(sa.func.count(models.Token.id)).where(
                models.Token.created_by_id == created_bot_id
            )
        )
        assert remaining == 0
    finally:
        for row_id in (outgoing_id, incoming_id):
            if row_id is not None:
                models.DBSession().execute(
                    sa.delete(models.GroupSyncLink).where(
                        models.GroupSyncLink.id == row_id
                    )
                )
        if created_bot_id is not None:
            models.DBSession().execute(
                sa.delete(models.User).where(models.User.id == created_bot_id)
            )
        models.DBSession().execute(
            sa.delete(models.PeerInstance).where(models.PeerInstance.id == peer_id)
        )
        delete_token(ga_token)
        models.DBSession().commit()


def test_group_admin_can_delete_incoming_link(
    super_admin_token,
    group_admin_user_two_groups,
    public_group,
    public_group2,
):
    peer_id = _plug_self(super_admin_token)
    ga_token = _issue_group_admin_token(
        group_admin_user_two_groups.id, [public_group.id, public_group2.id]
    )
    outgoing_id = None
    incoming_id = None
    created_bot_id = None
    try:
        status, data = api(
            "POST",
            f"groups/{public_group.id}/sync_links",
            data={
                "peer_instance_id": peer_id,
                "partner_group_id": public_group2.id,
                "partner_group_name": public_group2.name,
                "data_types": ["comments"],
            },
            token=ga_token,
        )
        assert status == 200
        outgoing_id = data["data"]["id"]
        incoming = models.DBSession().scalar(
            sa.select(models.GroupSyncLink).where(
                models.GroupSyncLink.direction == "incoming",
                models.GroupSyncLink.remote_link_id == outgoing_id,
            )
        )
        incoming_id = incoming.id

        status, data = api(
            "POST",
            f"groups/{public_group2.id}/sync_links/{incoming_id}/accept",
            token=ga_token,
        )
        assert status == 200
        models.DBSession().expire_all()
        created_bot_id = (
            models.DBSession().get(models.GroupSyncLink, incoming_id).bot_user_id
        )

        status, data = api(
            "DELETE",
            f"groups/{public_group2.id}/sync_links/{incoming_id}",
            token=ga_token,
        )
        assert status == 200
        assert data["status"] == "success"

        models.DBSession().expire_all()
        assert (
            models.DBSession().get(models.GroupSyncLink, incoming_id).state == "removed"
        )
        bot = models.DBSession().get(models.User, created_bot_id)
        assert bot.expiration_date is not None
    finally:
        for row_id in (outgoing_id, incoming_id):
            if row_id is not None:
                models.DBSession().execute(
                    sa.delete(models.GroupSyncLink).where(
                        models.GroupSyncLink.id == row_id
                    )
                )
        if created_bot_id is not None:
            models.DBSession().execute(
                sa.delete(models.User).where(models.User.id == created_bot_id)
            )
        models.DBSession().execute(
            sa.delete(models.PeerInstance).where(models.PeerInstance.id == peer_id)
        )
        delete_token(ga_token)
        models.DBSession().commit()


def test_sync_link_reject_and_repropose(super_admin_token, public_group, public_group2):
    peer_id = _plug_self(super_admin_token)
    first_id = None
    second_id = None
    try:
        status, data = api(
            "POST",
            f"groups/{public_group.id}/sync_links",
            data={
                "peer_instance_id": peer_id,
                "partner_group_id": public_group2.id,
                "partner_group_name": public_group2.name,
                "data_types": ["comments"],
            },
            token=super_admin_token,
        )
        assert status == 200
        first_id = data["data"]["id"]
        first_incoming = models.DBSession().scalar(
            sa.select(models.GroupSyncLink).where(
                models.GroupSyncLink.direction == "incoming",
                models.GroupSyncLink.remote_link_id == first_id,
            )
        )

        status, data = api(
            "POST",
            f"groups/{public_group2.id}/sync_links/{first_incoming.id}/reject",
            data={"reason": "no thanks"},
            token=super_admin_token,
        )
        assert status == 200

        models.DBSession().expire_all()
        assert (
            models.DBSession().get(models.GroupSyncLink, first_id).state == "rejected"
        )

        status, data = api(
            "POST",
            f"groups/{public_group.id}/sync_links",
            data={
                "peer_instance_id": peer_id,
                "partner_group_id": public_group2.id,
                "partner_group_name": public_group2.name,
                "data_types": ["comments"],
            },
            token=super_admin_token,
        )
        assert status == 200
        assert data["status"] == "success"
        second_id = data["data"]["id"]
    finally:
        for row_id in (first_id, second_id):
            if row_id is not None:
                models.DBSession().execute(
                    sa.delete(models.GroupSyncLink).where(
                        sa.or_(
                            models.GroupSyncLink.id == row_id,
                            models.GroupSyncLink.remote_link_id == row_id,
                        )
                    )
                )
        models.DBSession().execute(
            sa.delete(models.PeerInstance).where(models.PeerInstance.id == peer_id)
        )
        models.DBSession().commit()


def test_delete_peer_after_removed_link(super_admin_token, public_group, public_group2):
    peer_id = _plug_self(super_admin_token)
    try:
        status, data = api(
            "POST",
            f"groups/{public_group.id}/sync_links",
            data={
                "peer_instance_id": peer_id,
                "partner_group_id": public_group2.id,
                "data_types": ["comments"],
            },
            token=super_admin_token,
        )
        assert status == 200
        outgoing_id = data["data"]["id"]

        status, data = api(
            "DELETE",
            f"groups/{public_group.id}/sync_links/{outgoing_id}",
            token=super_admin_token,
        )
        assert status == 200

        status, data = api(
            "DELETE", f"peer_instances/{peer_id}", token=super_admin_token
        )
        assert status == 200
        assert data["status"] == "success"

        remaining = models.DBSession().scalar(
            sa.select(sa.func.count(models.GroupSyncLink.id)).where(
                models.GroupSyncLink.peer_instance_id == peer_id
            )
        )
        assert remaining == 0
    finally:
        models.DBSession().execute(
            sa.delete(models.GroupSyncLink).where(
                models.GroupSyncLink.peer_instance_id == peer_id
            )
        )
        models.DBSession().execute(
            sa.delete(models.PeerInstance).where(models.PeerInstance.id == peer_id)
        )
        models.DBSession().commit()


def test_reject_proposal_unknown_to_sender(
    super_admin_token, public_group, public_group2
):
    peer_id = _plug_self(super_admin_token)
    try:
        status, data = api(
            "POST",
            "sync_links/propose",
            data={
                "remote_link_id": 2_000_000_000,
                "sender_url": get_app_base_url(),
                "sender_group_id": public_group.id,
                "partner_group_id": public_group2.id,
                "data_types": ["comments"],
            },
            token=super_admin_token,
        )
        assert status == 200
        incoming_id = data["data"]["link_id"]

        status, data = api(
            "POST",
            f"groups/{public_group2.id}/sync_links/{incoming_id}/reject",
            token=super_admin_token,
        )
        assert status == 200
        assert data["status"] == "success"

        models.DBSession().expire_all()
        assert (
            models.DBSession().get(models.GroupSyncLink, incoming_id).state
            == "rejected"
        )
    finally:
        models.DBSession().execute(
            sa.delete(models.GroupSyncLink).where(
                models.GroupSyncLink.peer_instance_id == peer_id
            )
        )
        models.DBSession().execute(
            sa.delete(models.PeerInstance).where(models.PeerInstance.id == peer_id)
        )
        models.DBSession().commit()


def _propose_and_accept(
    token, peer_id, from_group_id, to_group_id, data_types=("comments",)
):
    status, data = api(
        "POST",
        f"groups/{from_group_id}/sync_links",
        data={
            "peer_instance_id": peer_id,
            "partner_group_id": to_group_id,
            "data_types": list(data_types),
        },
        token=token,
    )
    assert status == 200, data
    outgoing_id = data["data"]["id"]
    incoming_id = models.DBSession().scalar(
        sa.select(models.GroupSyncLink.id).where(
            models.GroupSyncLink.direction == "incoming",
            models.GroupSyncLink.peer_instance_id == peer_id,
            models.GroupSyncLink.remote_link_id == outgoing_id,
        )
    )
    status, data = api(
        "POST", f"groups/{to_group_id}/sync_links/{incoming_id}/accept", token=token
    )
    assert status == 200
    models.DBSession().expire_all()
    bot_id = models.DBSession().get(models.GroupSyncLink, incoming_id).bot_user_id
    assert bot_id is not None
    return outgoing_id, incoming_id, bot_id


def _has_stream(user_id, stream_id):
    models.DBSession().expire_all()
    row = models.DBSession().scalar(
        sa.select(models.StreamUser.id).where(
            models.StreamUser.user_id == user_id,
            models.StreamUser.stream_id == stream_id,
        )
    )
    return row is not None


def _cleanup(peer_id, bot_id):
    models.DBSession().rollback()
    models.DBSession().execute(
        sa.delete(models.GroupSyncLink).where(
            models.GroupSyncLink.peer_instance_id == peer_id
        )
    )
    if bot_id is not None:
        models.DBSession().execute(
            sa.delete(models.User).where(models.User.id == bot_id)
        )
    models.DBSession().execute(
        sa.delete(models.PeerInstance).where(models.PeerInstance.id == peer_id)
    )
    models.DBSession().commit()


def test_sync_bot_follows_group_streams(
    super_admin_token, public_group, public_group_no_streams, public_stream
):
    peer_id = _plug_self(super_admin_token)
    group_id = public_group_no_streams.id
    bot_id = None
    try:
        _, incoming_id, bot_id = _propose_and_accept(
            super_admin_token,
            peer_id,
            public_group.id,
            group_id,
            data_types=["filters"],
        )

        status, data = api(
            "POST",
            f"groups/{group_id}/streams",
            data={"stream_id": public_stream.id},
            token=super_admin_token,
        )
        assert status == 200
        assert _has_stream(bot_id, public_stream.id)

        status, data = api(
            "DELETE",
            f"groups/{group_id}/streams/{public_stream.id}",
            token=super_admin_token,
        )
        assert status == 200
        assert not _has_stream(bot_id, public_stream.id)

        status, data = api(
            "DELETE",
            f"groups/{group_id}/sync_links/{incoming_id}",
            token=super_admin_token,
        )
        assert status == 200

        status, data = api(
            "POST",
            f"groups/{group_id}/streams",
            data={"stream_id": public_stream.id},
            token=super_admin_token,
        )
        assert status == 200
        assert not _has_stream(bot_id, public_stream.id)
    finally:
        _cleanup(peer_id, bot_id)


def test_adding_stream_with_comments_only_bot(
    super_admin_token, public_group, public_group_no_streams, public_stream
):
    # A comments-only link's bot has no stream grant and must not block
    # adding a stream to its group.
    peer_id = _plug_self(super_admin_token)
    group_id = public_group_no_streams.id
    bot_id = None
    try:
        _, _, bot_id = _propose_and_accept(
            super_admin_token,
            peer_id,
            public_group.id,
            group_id,
            data_types=["comments"],
        )
        assert not _has_stream(bot_id, public_stream.id)

        status, data = api(
            "POST",
            f"groups/{group_id}/streams",
            data={"stream_id": public_stream.id},
            token=super_admin_token,
        )
        assert status == 200, data
        # Bot stays stream-less: comments syncs don't need stream access.
        assert not _has_stream(bot_id, public_stream.id)
    finally:
        _cleanup(peer_id, bot_id)


def test_reject_after_failed_accept_revokes_bot(
    super_admin_token, public_group, public_group_no_streams, public_stream
):
    # Accept persists bot_user_id before notifying the peer. If that call
    # fails, the link stays pending_incoming with a live bot. Rejecting must
    # then tear the bot down, otherwise the leftover group membership blocks
    # adding streams to the group.
    peer_id = _plug_self(super_admin_token)
    group_id = public_group_no_streams.id
    bot_id = None
    try:
        status, data = api(
            "POST",
            f"groups/{public_group.id}/sync_links",
            data={
                "peer_instance_id": peer_id,
                "partner_group_id": group_id,
                "data_types": ["comments"],
            },
            token=super_admin_token,
        )
        assert status == 200
        outgoing_id = data["data"]["id"]
        incoming_id = models.DBSession().scalar(
            sa.select(models.GroupSyncLink.id).where(
                models.GroupSyncLink.direction == "incoming",
                models.GroupSyncLink.peer_instance_id == peer_id,
                models.GroupSyncLink.remote_link_id == outgoing_id,
            )
        )

        # Repoint the peer to an unreachable URL so accept's /accepted call
        # fails after bot_user_id has been persisted.
        good_url = models.DBSession().get(models.PeerInstance, peer_id).url
        models.DBSession().execute(
            sa.update(models.PeerInstance)
            .where(models.PeerInstance.id == peer_id)
            .values(url="http://127.0.0.1:1")
        )
        models.DBSession().commit()

        status, _ = api(
            "POST",
            f"groups/{group_id}/sync_links/{incoming_id}/accept",
            token=super_admin_token,
        )
        assert status == 400
        models.DBSession().expire_all()
        incoming = models.DBSession().get(models.GroupSyncLink, incoming_id)
        assert incoming.state == "pending_incoming"
        bot_id = incoming.bot_user_id
        assert bot_id is not None

        # Restore the peer URL so reject's /rejected call can reach the peer.
        models.DBSession().execute(
            sa.update(models.PeerInstance)
            .where(models.PeerInstance.id == peer_id)
            .values(url=good_url)
        )
        models.DBSession().commit()

        status, _ = api(
            "POST",
            f"groups/{group_id}/sync_links/{incoming_id}/reject",
            token=super_admin_token,
        )
        assert status == 200

        models.DBSession().expire_all()
        assert models.DBSession().get(models.User, bot_id).expiration_date is not None

        # Leftover bot must no longer block stream additions.
        status, _ = api(
            "POST",
            f"groups/{group_id}/streams",
            data={"stream_id": public_stream.id},
            token=super_admin_token,
        )
        assert status == 200
    finally:
        _cleanup(peer_id, bot_id)


def test_deleting_group_tears_down_sync_links(
    super_admin_token, super_admin_user, public_group2
):
    peer_id = _plug_self(super_admin_token)
    bot_id = None
    group_id = None
    try:
        status, data = api(
            "POST",
            "groups",
            data={
                "name": str(uuid.uuid4()),
                "description": "sync link teardown",
                "group_admins": [super_admin_user.id],
            },
            token=super_admin_token,
        )
        assert status == 200
        group_id = data["data"]["id"]

        outgoing_id, incoming_id, bot_id = _propose_and_accept(
            super_admin_token, peer_id, group_id, public_group2.id
        )

        status, data = api("DELETE", f"groups/{group_id}", token=super_admin_token)
        assert status == 200
        group_id = None

        models.DBSession().expire_all()
        assert models.DBSession().get(models.GroupSyncLink, outgoing_id) is None
        assert (
            models.DBSession().get(models.GroupSyncLink, incoming_id).state == "removed"
        )
        assert models.DBSession().get(models.User, bot_id).expiration_date is not None
    finally:
        _cleanup(peer_id, bot_id)
        if group_id is not None:
            api("DELETE", f"groups/{group_id}", token=super_admin_token)
