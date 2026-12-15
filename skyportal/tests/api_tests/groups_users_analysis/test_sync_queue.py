import uuid

import sqlalchemy as sa

from skyportal import models
from skyportal.tests import api
from skyportal.tests.api_tests.groups_users_analysis.test_sync_copy_marker import (
    _marker_for_bot,
)
from skyportal.tests.api_tests.groups_users_analysis.test_sync_copy_marker import (
    _propose_and_accept as _propose_and_accept_rewriting_peer,
)
from skyportal.tests.api_tests.groups_users_analysis.test_sync_links import (
    _cleanup,
    _issue_group_admin_token,
    _plug_self,
    _propose_and_accept,
)


def _queue_rows_for_link(link_id):
    return (
        models.DBSession()
        .scalars(sa.select(models.SyncQueue).where(models.SyncQueue.link_id == link_id))
        .all()
    )


def test_comment_enqueues_one_row_per_active_outgoing_link(
    super_admin_token,
    super_admin_user,
    public_source,
    public_group,
    public_group2,
):
    """A locally-authored comment in a linked group queues one row for the link."""
    peer_id = _plug_self(super_admin_token)
    admin_token = _issue_group_admin_token(
        super_admin_user.id, [public_group.id, public_group2.id]
    )
    outgoing_id, _, bot_id = _propose_and_accept(
        admin_token, peer_id, public_group.id, public_group2.id, data_types=["comments"]
    )

    try:
        status, data = api(
            "POST",
            f"sources/{public_source.id}/comments",
            data={
                "text": f"hello {uuid.uuid4().hex[:6]}",
                "group_ids": [public_group.id],
            },
            token=super_admin_token,
        )
        assert status == 200, data

        rows = _queue_rows_for_link(outgoing_id)
        assert len(rows) == 1
        row = rows[0]
        assert row.kind == "comment"
        assert row.local_id == data["data"]["comment_id"]
        assert row.action == "changed"
        assert row.state == "pending"
    finally:
        _cleanup(peer_id, bot_id)


def test_comment_outside_linked_group_enqueues_nothing(
    super_admin_token,
    super_admin_user,
    public_source,
    public_group,
    public_group2,
):
    """A comment whose groups don't intersect the link produces no queue row."""
    peer_id = _plug_self(super_admin_token)
    admin_token = _issue_group_admin_token(
        super_admin_user.id, [public_group.id, public_group2.id]
    )
    # Link is from public_group2 → partner; the comment below only sits in public_group.
    outgoing_id, _, bot_id = _propose_and_accept(
        admin_token,
        peer_id,
        public_group2.id,
        public_group.id,
        data_types=["comments"],
    )

    try:
        status, data = api(
            "POST",
            f"sources/{public_source.id}/comments",
            data={
                "text": f"hello {uuid.uuid4().hex[:6]}",
                "group_ids": [public_group.id],
            },
            token=super_admin_token,
        )
        assert status == 200, data
        assert _queue_rows_for_link(outgoing_id) == []
    finally:
        _cleanup(peer_id, bot_id)


def test_two_comments_in_linked_group_produce_two_queue_rows(
    super_admin_token,
    super_admin_user,
    public_source,
    public_group,
    public_group2,
):
    """Distinct comments in a linked group each get their own queue row."""
    peer_id = _plug_self(super_admin_token)
    admin_token = _issue_group_admin_token(
        super_admin_user.id, [public_group.id, public_group2.id]
    )
    outgoing_id, _, bot_id = _propose_and_accept(
        admin_token, peer_id, public_group.id, public_group2.id, data_types=["comments"]
    )

    try:
        ids = []
        for _ in range(2):
            status, data = api(
                "POST",
                f"sources/{public_source.id}/comments",
                data={
                    "text": f"c {uuid.uuid4().hex[:6]}",
                    "group_ids": [public_group.id],
                },
                token=super_admin_token,
            )
            assert status == 200, data
            ids.append(data["data"]["comment_id"])

        rows = _queue_rows_for_link(outgoing_id)
        assert sorted(r.local_id for r in rows) == sorted(ids)
    finally:
        _cleanup(peer_id, bot_id)


def test_received_copy_does_not_enqueue(
    super_admin_token,
    super_admin_user,
    public_source,
    public_group,
    public_group2,
):
    """A marked (received-copy) comment on the sender must not re-queue."""
    peer_id = _plug_self(super_admin_token)
    admin_token = _issue_group_admin_token(
        super_admin_user.id, [public_group.id, public_group2.id]
    )
    # Rewrite peer URL to a sentinel so the own-URL loop guard lets markers through.
    outgoing_id, _, bot_id = _propose_and_accept_rewriting_peer(
        admin_token, peer_id, public_group.id, public_group2.id, data_types=["comments"]
    )

    try:
        # Simulate the receiver path: the bot posts a comment with a marker.
        from skyportal.model_util import create_token

        bot_token = create_token(
            ACLs=["Comment", "Upload data"],
            user_id=bot_id,
            name=str(uuid.uuid4()),
        )
        marker = _marker_for_bot(bot_id, "comment", 424242)
        status, data = api(
            "POST",
            f"sources/{public_source.id}/comments",
            data={
                "text": "copy",
                "group_ids": [public_group2.id],
                "sync_marker": marker,
            },
            token=bot_token,
        )
        assert status == 200, data
        # No new outgoing queue row for the copy.
        assert _queue_rows_for_link(outgoing_id) == []
    finally:
        _cleanup(peer_id, bot_id)
