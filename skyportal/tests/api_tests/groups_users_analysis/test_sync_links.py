import uuid

import sqlalchemy as sa

from skyportal import models
from skyportal.model_util import SYNC_BOT_ROLE_NAME
from skyportal.tests import api


def test_sync_bot_role_provisioned():
    role = models.DBSession().get(models.Role, SYNC_BOT_ROLE_NAME)
    assert role is not None
    acl_ids = {a.id for a in role.acls}
    for required in (
        "Upload data",
        "Comment",
        "Classify",
        "Manage photometry",
        "Manage instruments",
        "Manage telescopes",
    ):
        assert required in acl_ids


def test_plug_peer_requires_system_admin(view_only_token):
    status, data = api(
        "POST",
        "peer_instances",
        data={
            "name": f"peer-{uuid.uuid4().hex[:6]}",
            "url": "http://127.0.0.1:1",
            "super_admin_token": "x" * 40,
        },
        token=view_only_token,
    )
    assert status == 401 or data["status"] == "error"


def test_plug_peer_unreachable_url_fails(super_admin_token):
    name = f"peer-{uuid.uuid4().hex[:6]}"
    status, data = api(
        "POST",
        "peer_instances",
        data={
            "name": name,
            "url": "http://127.0.0.1:1",
            "super_admin_token": "x" * 40,
        },
        token=super_admin_token,
    )
    assert data["status"] == "error"
    row = (
        models.DBSession()
        .execute(sa.select(models.PeerInstance).where(models.PeerInstance.name == name))
        .scalar_one_or_none()
    )
    assert row is None


def test_list_peers_does_not_leak_token(super_admin_token):
    peer = models.PeerInstance(
        name=f"peer-{uuid.uuid4().hex[:6]}",
        url="http://example.invalid",
        _super_admin_token="super-secret-token-should-not-appear",
    )
    models.DBSession().add(peer)
    models.DBSession().commit()
    try:
        status, data = api("GET", "peer_instances", token=super_admin_token)
        assert status == 200
        assert data["status"] == "success"
        for entry in data["data"]:
            assert "super_admin_token" not in entry
            assert "_super_admin_token" not in entry
    finally:
        models.DBSession().delete(peer)
        models.DBSession().commit()


def test_create_sync_link_requires_group_admin(view_only_token, public_group):
    status, data = api(
        "POST",
        f"groups/{public_group.id}/sync_links",
        data={
            "peer_instance_id": 999999,
            "partner_group_id": 1,
            "data_types": ["comments"],
        },
        token=view_only_token,
    )
    assert status != 200 or data["status"] != "success"


def test_dup_check_ignores_rejected_rows(super_admin_token, public_group):
    peer = models.PeerInstance(
        name=f"peer-{uuid.uuid4().hex[:6]}",
        url="http://127.0.0.1:1",
        _super_admin_token="t" * 40,
    )
    models.DBSession().add(peer)
    models.DBSession().commit()

    partner_group_id = 424242
    rejected = models.GroupSyncLink(
        group_id=public_group.id,
        peer_instance_id=peer.id,
        direction="outgoing",
        state="rejected",
        data_types=["comments"],
        partner_group_id=partner_group_id,
    )
    models.DBSession().add(rejected)
    models.DBSession().commit()

    try:
        status, data = api(
            "POST",
            f"groups/{public_group.id}/sync_links",
            data={
                "peer_instance_id": peer.id,
                "partner_group_id": partner_group_id,
                "data_types": ["comments"],
            },
            token=super_admin_token,
        )
        assert data["status"] == "error"
        assert "already exists" not in (data.get("message") or "")
    finally:
        models.DBSession().delete(rejected)
        models.DBSession().delete(peer)
        models.DBSession().commit()
