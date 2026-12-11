import uuid

import sqlalchemy as sa

from skyportal import models
from skyportal.model_util import create_token, delete_token
from skyportal.tests import api
from skyportal.tests.api_tests.groups_users_analysis.test_sync_links import (
    _cleanup,
    _issue_group_admin_token,
    _plug_self,
    _propose_and_accept,
)


def _bespoke_token(user_id: int, acls: list[str]) -> str:
    return create_token(ACLs=acls, user_id=user_id, name=str(uuid.uuid4()))


def _bot_token_for(outgoing_id: int) -> str:
    """Decrypt and return the bot token the sender stored for a link."""
    models.DBSession().expire_all()
    link = models.DBSession().get(models.GroupSyncLink, outgoing_id)
    assert link is not None
    assert link.bot_token is not None
    return link.bot_token


def _marker(
    kind: str,
    local_id: int,
    sender_url: str = "http://other.example",
    author: str = "alice",
) -> str:
    return f"{sender_url}|{author}|{kind}|{local_id}"


def test_comment_marker_dedup(
    super_admin_token,
    group_admin_user_two_groups,
    public_group,
    public_group2,
    public_source,
):
    """Posting a marked comment twice yields one row; the second call updates
    the text in place.
    """
    peer_id = _plug_self(super_admin_token)
    ga_token = _issue_group_admin_token(
        group_admin_user_two_groups.id, [public_group.id, public_group2.id]
    )
    outgoing_id, _, bot_id = _propose_and_accept(
        ga_token, peer_id, public_group.id, public_group2.id
    )
    bot_token = _bot_token_for(outgoing_id)
    marker = _marker("comment", 12345)
    try:
        status, data = api(
            "POST",
            f"sources/{public_source.id}/comments",
            data={
                "text": "first copy",
                "group_ids": [public_group2.id],
                "sync_marker": marker,
            },
            token=bot_token,
        )
        assert status == 200, data
        first_id = data["data"]["comment_id"]

        status, data = api(
            "POST",
            f"sources/{public_source.id}/comments",
            data={
                "text": "updated copy",
                "group_ids": [public_group2.id],
                "sync_marker": marker,
            },
            token=bot_token,
        )
        assert status == 200, data
        assert data["data"]["comment_id"] == first_id

        models.DBSession().expire_all()
        c = models.DBSession().get(models.Comment, first_id)
        assert c.text == "updated copy"
        assert c.sync_marker == marker
    finally:
        _cleanup(peer_id, bot_id)


def test_marker_from_non_bot_refused(comment_token, public_source, public_group):
    """A normal token cannot post a comment carrying a sync_marker."""
    status, data = api(
        "POST",
        f"sources/{public_source.id}/comments",
        data={
            "text": "sneaky copy",
            "group_ids": [public_group.id],
            "sync_marker": _marker("comment", 1),
        },
        token=comment_token,
    )
    assert status == 400
    assert "sync bot" in data["message"].lower()


def test_own_url_marker_refused(
    super_admin_token,
    group_admin_user_two_groups,
    public_group,
    public_group2,
    public_source,
):
    """A marker whose sender URL is this instance's own canonical URL must be
    refused (loop guard, PR 1 URL identity)."""
    from skyportal.utils.sync_marker import _this_instance_url

    peer_id = _plug_self(super_admin_token)
    ga_token = _issue_group_admin_token(
        group_admin_user_two_groups.id, [public_group.id, public_group2.id]
    )
    outgoing_id, _, bot_id = _propose_and_accept(
        ga_token, peer_id, public_group.id, public_group2.id
    )
    bot_token = _bot_token_for(outgoing_id)
    own = _this_instance_url()
    try:
        status, data = api(
            "POST",
            f"sources/{public_source.id}/comments",
            data={
                "text": "echo",
                "group_ids": [public_group2.id],
                "sync_marker": _marker("comment", 2, sender_url=own),
            },
            token=bot_token,
        )
        assert status == 400
        assert "this instance" in data["message"].lower()
    finally:
        _cleanup(peer_id, bot_id)


def test_marker_wrong_kind_refused(
    super_admin_token,
    group_admin_user_two_groups,
    public_group,
    public_group2,
    public_source,
):
    """A marker's kind must match the endpoint it's posted to."""
    peer_id = _plug_self(super_admin_token)
    ga_token = _issue_group_admin_token(
        group_admin_user_two_groups.id, [public_group.id, public_group2.id]
    )
    outgoing_id, _, bot_id = _propose_and_accept(
        ga_token, peer_id, public_group.id, public_group2.id
    )
    bot_token = _bot_token_for(outgoing_id)
    try:
        status, data = api(
            "POST",
            f"sources/{public_source.id}/comments",
            data={
                "text": "mislabelled",
                "group_ids": [public_group2.id],
                "sync_marker": _marker("classification", 3),
            },
            token=bot_token,
        )
        assert status == 400
        assert "kind" in data["message"].lower()
    finally:
        _cleanup(peer_id, bot_id)


def test_user_cannot_edit_or_delete_copy(
    super_admin_token,
    group_admin_user_two_groups,
    user_two_groups,
    public_group,
    public_group2,
    public_source,
):
    """A locally-authenticated user is refused edits, deletes and group changes
    on a comment that carries a marker.
    """
    peer_id = _plug_self(super_admin_token)
    ga_token = _issue_group_admin_token(
        group_admin_user_two_groups.id, [public_group.id, public_group2.id]
    )
    outgoing_id, _, bot_id = _propose_and_accept(
        ga_token, peer_id, public_group.id, public_group2.id
    )
    bot_token = _bot_token_for(outgoing_id)
    # A local Comment token belonging to a user who's in both groups.
    local_token = _bespoke_token(user_two_groups.id, ["Comment"])
    marker = _marker("comment", 42)
    try:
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
        assert status == 200
        comment_id = data["data"]["comment_id"]

        # Edit refused.
        status, data = api(
            "PUT",
            f"sources/{public_source.id}/comments/{comment_id}",
            data={"text": "local edit attempt"},
            token=local_token,
        )
        assert status == 403
        assert "sync copy" in data["message"].lower()

        # Group change refused (same PUT endpoint).
        status, data = api(
            "PUT",
            f"sources/{public_source.id}/comments/{comment_id}",
            data={"group_ids": [public_group.id]},
            token=local_token,
        )
        assert status == 403

        # Delete refused.
        status, data = api(
            "DELETE",
            f"sources/{public_source.id}/comments/{comment_id}",
            token=local_token,
        )
        assert status == 403

        # Copy is still there.
        models.DBSession().expire_all()
        assert models.DBSession().get(models.Comment, comment_id) is not None
    finally:
        delete_token(local_token)
        _cleanup(peer_id, bot_id)


def test_source_copy_can_be_unsaved_locally(
    super_admin_token,
    group_admin_user_two_groups,
    user_two_groups,
    public_group,
    public_group2,
    public_source,
):
    """A member of the partner group can unsave an incoming saved-source copy;
    the design explicitly allows that.
    """
    peer_id = _plug_self(super_admin_token)
    ga_token = _issue_group_admin_token(
        group_admin_user_two_groups.id, [public_group.id, public_group2.id]
    )
    _, _, bot_id = _propose_and_accept(
        ga_token,
        peer_id,
        public_group.id,
        public_group2.id,
        data_types=("saved_sources",),
    )
    # Full user role doesn't have "Manage sources"; use super_admin so the
    # ACL check passes and only the sync-marker lockdown (absent for source
    # DELETE by design) is under test.
    local_token = super_admin_token
    marker = _marker("source", 77)
    try:
        # Insert the copy directly; exercising the full POST /api/sources
        # path belongs with the sync service tests (PR 4). What this test
        # cares about is the unsave behaviour on a pre-existing copy.
        source_row = models.Source(
            obj_id=public_source.id,
            group_id=public_group2.id,
            saved_by_id=bot_id,
            active=True,
            sync_marker=marker,
        )
        models.DBSession().add(source_row)
        models.DBSession().commit()
        assert source_row.sync_marker == marker
        assert source_row.active is True

        # Local user unsaves the copy — the design explicitly allows this.
        status, data = api(
            "DELETE",
            f"sources/{public_source.id}",
            data={"group_id": public_group2.id},
            token=local_token,
        )
        assert status == 200, data

        models.DBSession().expire_all()
        refreshed = models.DBSession().get(models.Source, source_row.id)
        assert refreshed is not None
        assert refreshed.active is False
        assert refreshed.sync_marker == marker
    finally:
        # Source.saved_by_id references the bot user with no ON DELETE; wipe
        # the copy row we created so _cleanup can delete the bot.
        models.DBSession().execute(
            sa.delete(models.Source).where(models.Source.sync_marker == marker)
        )
        models.DBSession().commit()
        _cleanup(peer_id, bot_id)


def test_marker_format_helpers_roundtrip():
    from skyportal.models.sync_copy import (
        SyncCopyError,
        build_sync_marker,
        parse_sync_marker,
    )

    url = "http://icare.example"
    m = build_sync_marker(url, "alice", "comment", 5012)
    assert m == f"{url}|alice|comment|5012"
    assert parse_sync_marker(m) == (url, "alice", "comment", 5012)

    bad_markers = [
        "",
        f"{url}|alice|comment",
        f"{url}|alice|unknown|1",
        f"{url}|alice|comment|x",
    ]
    for bad in bad_markers:
        try:
            parse_sync_marker(bad)
        except SyncCopyError:
            continue
        raise AssertionError(f"Expected SyncCopyError for {bad!r}")

    # build_sync_marker rejects a '|' in sender_url or author.
    for bad_pair in [("ic|are", "alice"), (url, "al|ice")]:
        try:
            build_sync_marker(*bad_pair, "comment", 1)
        except SyncCopyError:
            continue
        raise AssertionError(f"Expected SyncCopyError for {bad_pair!r}")
    # Unknown kind on build.
    try:
        build_sync_marker(url, "alice", "nope", 1)
    except SyncCopyError:
        pass
    else:
        raise AssertionError("Expected SyncCopyError for unknown kind")
