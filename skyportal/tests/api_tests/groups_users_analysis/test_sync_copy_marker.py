import uuid

import pytest
import sqlalchemy as sa

from skyportal import models
from skyportal.model_util import create_token, delete_token
from skyportal.tests import api
from skyportal.tests.api_tests.groups_users_analysis.test_sync_links import (
    _cleanup,
    _issue_group_admin_token,
    _plug_self,
)
from skyportal.tests.api_tests.groups_users_analysis.test_sync_links import (
    _propose_and_accept as _orig_propose_and_accept,
)

# Loopback plugs the instance at its own URL, which makes the own-URL loop
# guard and the per-link scope check contradict. After setup, rewrite the
# PeerInstance row's URL to a sentinel so the two checks stay independent.
# The server-side pipeline is left untouched.
_SENTINEL_PEER_URL = "http://test-peer.invalid"


def _propose_and_accept(token, peer_id, *args, **kwargs):
    outgoing_id, incoming_id, bot_id = _orig_propose_and_accept(
        token, peer_id, *args, **kwargs
    )
    # Scope the rewrite to this test's peer (PeerInstance.url is unique).
    models.DBSession().execute(
        sa.update(models.PeerInstance)
        .where(models.PeerInstance.id == peer_id)
        .values(url=_SENTINEL_PEER_URL)
    )
    models.DBSession().commit()
    return outgoing_id, incoming_id, bot_id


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


def _bot_peer_url(bot_id: int) -> str:
    """Peer URL of the incoming link whose bot is this user.
    Scope check requires the marker's sender_url to match this exactly."""
    link = models.DBSession().scalar(
        sa.select(models.GroupSyncLink).where(
            models.GroupSyncLink.direction == "incoming",
            models.GroupSyncLink.bot_user_id == bot_id,
        )
    )
    return link.peer_instance.url


def _marker_for_bot(
    bot_id: int, kind: str, local_id: int, author: str = "alice"
) -> str:
    return _marker(kind, local_id, sender_url=_bot_peer_url(bot_id), author=author)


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
    marker = _marker_for_bot(bot_id, "comment", 12345)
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


def test_marker_sender_url_must_match_bot_link(
    super_admin_token,
    group_admin_user_two_groups,
    public_group,
    public_group2,
    public_source,
):
    """A marker whose sender URL doesn't match the bot's link peer URL is
    refused. In production this also blocks the loop case (own URL would not
    match any bot's peer URL)."""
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
                "text": "forged",
                "group_ids": [public_group2.id],
                # Different URL than the bot's link peer URL.
                "sync_marker": _marker(
                    "comment", 2, sender_url="http://forged.example"
                ),
            },
            token=bot_token,
        )
        assert status == 400
        assert "does not match" in data["message"].lower()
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
    marker = _marker_for_bot(bot_id, "comment", 42)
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

        # Non-author local user: access control refuses (403) before the
        # marker check runs. That's intentional — not leaking the marker.
        status, data = api(
            "PUT",
            f"sources/{public_source.id}/comments/{comment_id}",
            data={"text": "local edit attempt"},
            token=local_token,
        )
        assert status == 403

        status, data = api(
            "PUT",
            f"sources/{public_source.id}/comments/{comment_id}",
            data={"group_ids": [public_group.id]},
            token=local_token,
        )
        assert status == 403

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
    marker = _marker_for_bot(bot_id, "source", 77)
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


def test_owner_retry_does_not_resave_unsaved_copy(
    super_admin_token,
    group_admin_user_two_groups,
    public_group,
    public_group2,
    public_source,
):
    """A local unsave of a copy must survive subsequent owner retries;
    posting the same marker again does not flip ``active`` back to True.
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
    outgoing_link = models.DBSession().scalar(
        sa.select(models.GroupSyncLink).where(
            models.GroupSyncLink.direction == "outgoing",
            models.GroupSyncLink.state == "active",
        )
    )
    bot_token = outgoing_link.bot_token
    marker = _marker_for_bot(bot_id, "source", 101)
    try:
        # Receiver side: a sync bot "saves" the source into group2 with a marker.
        status, data = api(
            "POST",
            "sources",
            data={
                "id": public_source.id,
                "group_ids": [public_group2.id],
                "sync_marker": marker,
            },
            token=bot_token,
        )
        assert status == 200, data

        # Partner member unsaves locally.
        status, data = api(
            "DELETE",
            f"sources/{public_source.id}",
            data={"group_id": public_group2.id},
            token=super_admin_token,
        )
        assert status == 200, data

        models.DBSession().expire_all()
        row = models.DBSession().scalar(
            sa.select(models.Source).where(models.Source.sync_marker == marker)
        )
        assert row is not None and row.active is False

        # Owner retries (same marker). Must not flip active back on.
        status, data = api(
            "POST",
            "sources",
            data={
                "id": public_source.id,
                "group_ids": [public_group2.id],
                "sync_marker": marker,
            },
            token=bot_token,
        )
        assert status == 200, data

        models.DBSession().expire_all()
        row = models.DBSession().scalar(
            sa.select(models.Source).where(models.Source.sync_marker == marker)
        )
        assert row is not None
        assert row.active is False, (
            "Owner retry must not re-save a locally unsaved copy"
        )
    finally:
        models.DBSession().execute(
            sa.delete(models.Source).where(models.Source.sync_marker == marker)
        )
        models.DBSession().commit()
        _cleanup(peer_id, bot_id)


def test_marked_source_skips_auto_publishing(
    super_admin_token,
    group_admin_user_two_groups,
    public_group,
    public_group2,
    public_source,
):
    """A marker on POST /api/sources must suppress auto_source_publishing.

    Sync copies are not re-reported to TNS/Hermes/TROVE/public page: the owner
    already did that on its side, and this sync is meant to replace Hermes.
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
    outgoing_link = models.DBSession().scalar(
        sa.select(models.GroupSyncLink).where(
            models.GroupSyncLink.direction == "outgoing",
            models.GroupSyncLink.state == "active",
        )
    )
    bot_token = outgoing_link.bot_token
    marker = _marker_for_bot(bot_id, "source", 202)
    calls: list[dict] = []

    async def _fake_publish(**kwargs):
        calls.append(kwargs)

    from skyportal.handlers.api import source as source_handler

    original = source_handler.auto_source_publishing_async
    source_handler.auto_source_publishing_async = _fake_publish
    try:
        status, data = api(
            "POST",
            "sources",
            data={
                "id": public_source.id,
                "group_ids": [public_group2.id],
                "sync_marker": marker,
            },
            token=bot_token,
        )
        assert status == 200, data
        assert calls == [], f"expected no auto-publishing, got {calls}"
    finally:
        source_handler.auto_source_publishing_async = original
        models.DBSession().execute(
            sa.delete(models.Source).where(models.Source.sync_marker == marker)
        )
        models.DBSession().commit()
        _cleanup(peer_id, bot_id)


def test_photometry_marker_atomic_and_idempotent(
    super_admin_token,
    group_admin_user_two_groups,
    public_group,
    public_group2,
    public_source,
    ztf_camera,
):
    """Photometry sync-copy row is written atomically with the point: a retry
    hits the ON CONFLICT path and does not duplicate, raise, or orphan rows.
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
        data_types=("photometry",),
    )
    outgoing_link = models.DBSession().scalar(
        sa.select(models.GroupSyncLink).where(
            models.GroupSyncLink.direction == "outgoing",
            models.GroupSyncLink.state == "active",
        )
    )
    bot_token = outgoing_link.bot_token
    marker = _marker_for_bot(bot_id, "photometry", 303)
    payload = {
        "obj_id": public_source.id,
        "mjd": 58234.5,
        "instrument_id": ztf_camera.id,
        "flux": 1.23,
        "fluxerr": 0.1,
        "zp": 25.0,
        "magsys": "ab",
        "filter": "ztfg",
        "group_ids": [public_group2.id],
        "sync_marker": marker,
    }
    try:
        status, data = api("POST", "photometry", data=payload, token=bot_token)
        assert status == 200, data
        first_ids = data["data"]["ids"]
        assert len(first_ids) == 1
        first_id = first_ids[0]

        # Retry with same marker: same photometry id, no duplicate side-table row.
        status, data = api("POST", "photometry", data=payload, token=bot_token)
        assert status == 200, data
        assert data["data"]["ids"] == [first_id]

        models.DBSession().expire_all()
        copies = (
            models.DBSession()
            .execute(
                sa.select(models.PhotometrySyncCopy).where(
                    models.PhotometrySyncCopy.sync_marker == marker
                )
            )
            .scalars()
            .all()
        )
        assert len(copies) == 1
        assert copies[0].photometry_id == first_id
    finally:
        models.DBSession().execute(
            sa.delete(models.PhotometrySyncCopy).where(
                models.PhotometrySyncCopy.sync_marker == marker
            )
        )
        models.DBSession().execute(
            sa.delete(models.Photometry).where(
                models.Photometry.obj_id == public_source.id,
                models.Photometry.mjd == 58234.5,
            )
        )
        models.DBSession().commit()
        _cleanup(peer_id, bot_id)


def test_sharing_refuses_photometry_copies(
    super_admin_token,
    group_admin_user_two_groups,
    public_group,
    public_group2,
    public_source,
    ztf_camera,
):
    """/api/sharing must refuse to re-share a photometry sync copy with
    another local group. Copies stay visible only to the group they arrived in.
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
        data_types=("photometry",),
    )
    outgoing_link = models.DBSession().scalar(
        sa.select(models.GroupSyncLink).where(
            models.GroupSyncLink.direction == "outgoing",
            models.GroupSyncLink.state == "active",
        )
    )
    bot_token = outgoing_link.bot_token
    marker = _marker_for_bot(bot_id, "photometry", 404)
    try:
        status, data = api(
            "POST",
            "photometry",
            data={
                "obj_id": public_source.id,
                "mjd": 58500.0,
                "instrument_id": ztf_camera.id,
                "flux": 2.5,
                "fluxerr": 0.1,
                "zp": 25.0,
                "magsys": "ab",
                "filter": "ztfg",
                "group_ids": [public_group2.id],
                "sync_marker": marker,
            },
            token=bot_token,
        )
        assert status == 200, data
        phot_id = data["data"]["ids"][0]

        # A local user tries to share the copy with another group → refused.
        status, data = api(
            "POST",
            "sharing",
            data={
                "photometryIDs": [phot_id],
                "groupIDs": [public_group.id],
            },
            token=super_admin_token,
        )
        assert status == 400
        assert "sync copies" in data["message"].lower()
    finally:
        models.DBSession().execute(
            sa.delete(models.PhotometrySyncCopy).where(
                models.PhotometrySyncCopy.sync_marker == marker
            )
        )
        models.DBSession().execute(
            sa.delete(models.Photometry).where(
                models.Photometry.obj_id == public_source.id,
                models.Photometry.mjd == 58500.0,
            )
        )
        models.DBSession().commit()
        _cleanup(peer_id, bot_id)


def test_owner_bot_can_delete_its_own_comment_copy(
    super_admin_token,
    group_admin_user_two_groups,
    public_group,
    public_group2,
    public_source,
):
    """The sync bot that authored a comment copy must be allowed to delete it,
    so the owner instance can remove its copies via the sync service.
    """
    peer_id = _plug_self(super_admin_token)
    ga_token = _issue_group_admin_token(
        group_admin_user_two_groups.id, [public_group.id, public_group2.id]
    )
    outgoing_id, _, bot_id = _propose_and_accept(
        ga_token, peer_id, public_group.id, public_group2.id
    )
    bot_token = _bot_token_for(outgoing_id)
    # Loopback can't both carry an own-URL marker (loop guard) AND exercise
    # the owner-bot delete, so insert the copy directly with a matching URL.
    incoming_link = models.DBSession().scalar(
        sa.select(models.GroupSyncLink).where(
            models.GroupSyncLink.direction == "incoming",
            models.GroupSyncLink.bot_user_id == bot_id,
        )
    )
    marker = _marker("comment", 505, sender_url=incoming_link.peer_instance.url)
    comment = models.Comment(
        text="copy to be removed",
        obj_id=public_source.id,
        author_id=bot_id,
        sync_marker=marker,
    )
    comment.groups = [
        models.DBSession().get(models.Group, public_group2.id),
    ]
    models.DBSession().add(comment)
    models.DBSession().commit()
    comment_id = comment.id
    try:
        status, data = api(
            "DELETE",
            f"sources/{public_source.id}/comments/{comment_id}",
            token=bot_token,
        )
        assert status == 200, data
        models.DBSession().expire_all()
        assert models.DBSession().get(models.Comment, comment_id) is None
    finally:
        models.DBSession().execute(
            sa.delete(models.Comment).where(models.Comment.id == comment_id)
        )
        models.DBSession().commit()
        _cleanup(peer_id, bot_id)


def test_marked_comment_skips_mentions(
    super_admin_token,
    group_admin_user_two_groups,
    user_two_groups,
    public_group,
    public_group2,
    public_source,
):
    """A marked comment that mentions a local username must NOT send a
    notification: the handle comes from the sender's namespace."""
    peer_id = _plug_self(super_admin_token)
    ga_token = _issue_group_admin_token(
        group_admin_user_two_groups.id, [public_group.id, public_group2.id]
    )
    outgoing_id, _, bot_id = _propose_and_accept(
        ga_token, peer_id, public_group.id, public_group2.id
    )
    bot_token = _bot_token_for(outgoing_id)
    marker = _marker_for_bot(bot_id, "comment", 606)
    before = models.DBSession().scalar(
        sa.select(sa.func.count(models.UserNotification.id)).where(
            models.UserNotification.user_id == user_two_groups.id,
            models.UserNotification.notification_type == "mention",
        )
    )
    try:
        status, data = api(
            "POST",
            f"sources/{public_source.id}/comments",
            data={
                "text": f"hey @{user_two_groups.username} see this",
                "group_ids": [public_group2.id],
                "sync_marker": marker,
            },
            token=bot_token,
        )
        assert status == 200, data
        models.DBSession().expire_all()
        after = models.DBSession().scalar(
            sa.select(sa.func.count(models.UserNotification.id)).where(
                models.UserNotification.user_id == user_two_groups.id,
                models.UserNotification.notification_type == "mention",
            )
        )
        assert after == before, "marked comment must not spawn mention notifications"
    finally:
        _cleanup(peer_id, bot_id)


def test_classification_marker_retry_no_duplicate_vote(
    super_admin_token,
    group_admin_user_two_groups,
    public_group,
    public_group2,
    public_source,
    public_taxonomy,
):
    """Posting the same classification marker twice must not add a second
    ClassificationVote (and must not add any vote: copies are not local)."""
    peer_id = _plug_self(super_admin_token)
    ga_token = _issue_group_admin_token(
        group_admin_user_two_groups.id, [public_group.id, public_group2.id]
    )
    outgoing_id, _, bot_id = _propose_and_accept(
        ga_token,
        peer_id,
        public_group.id,
        public_group2.id,
        data_types=("classifications",),
    )
    bot_token = _bot_token_for(outgoing_id)
    # Bot needs taxonomy read access; attach it to the partner group too.
    tax = models.DBSession().get(models.Taxonomy, public_taxonomy.id)
    tax.groups.append(models.DBSession().get(models.Group, public_group2.id))
    models.DBSession().commit()
    marker = _marker_for_bot(bot_id, "classification", 707)
    payload = {
        "obj_id": public_source.id,
        "classification": "Algol",
        "taxonomy_id": public_taxonomy.id,
        "probability": 0.8,
        "ml": False,
        "group_ids": [public_group2.id],
        "sync_marker": marker,
    }
    try:
        status, data = api("POST", "classification", data=payload, token=bot_token)
        assert status == 200, data
        cid = data["data"]["classification_id"]

        status, data = api("POST", "classification", data=payload, token=bot_token)
        assert status == 200, data

        models.DBSession().expire_all()
        votes = (
            models.DBSession()
            .execute(
                sa.select(sa.func.count(models.ClassificationVote.id)).where(
                    models.ClassificationVote.classification_id == cid
                )
            )
            .scalar()
        )
        assert votes == 0, f"copy must not spawn ClassificationVote rows, got {votes}"
    finally:
        models.DBSession().execute(
            sa.delete(models.Classification).where(
                models.Classification.sync_marker == marker
            )
        )
        models.DBSession().commit()
        _cleanup(peer_id, bot_id)


def test_filter_marker_retry_preserves_altdata(
    super_admin_token,
    group_admin_user_two_groups,
    public_group,
    public_group2,
    public_stream,
):
    """Owner updates to a marked filter must not wipe altdata: the partner's
    broker-side state lives there after activation."""
    peer_id = _plug_self(super_admin_token)
    ga_token = _issue_group_admin_token(
        group_admin_user_two_groups.id, [public_group.id, public_group2.id]
    )
    outgoing_id, _, bot_id = _propose_and_accept(
        ga_token,
        peer_id,
        public_group.id,
        public_group2.id,
        data_types=("filters",),
    )
    bot_token = _bot_token_for(outgoing_id)
    marker = _marker_for_bot(bot_id, "filter", 808)
    try:
        status, data = api(
            "POST",
            "filters",
            data={
                "name": "orig name",
                "group_id": public_group2.id,
                "stream_id": public_stream.id,
                "altdata": {"owner": "v1"},
                "sync_marker": marker,
            },
            token=bot_token,
        )
        assert status == 200, data
        fid = data["data"]["id"]

        # Partner activates on their broker: writes a broker-side key locally.
        f = models.DBSession().get(models.Filter, fid)
        f.altdata = {"owner": "v1", "boom": {"filter_id": 42}}
        models.DBSession().commit()

        # Owner retries with a new altdata (would normally overwrite). Must not
        # wipe the partner's broker-side key.
        status, data = api(
            "POST",
            "filters",
            data={
                "name": "new name",
                "group_id": public_group2.id,
                "stream_id": public_stream.id,
                "altdata": {"owner": "v2"},
                "sync_marker": marker,
            },
            token=bot_token,
        )
        assert status == 200, data

        models.DBSession().expire_all()
        f = models.DBSession().get(models.Filter, fid)
        assert f.name == "new name", "name must update on retry"
        assert f.altdata == {"owner": "v1", "boom": {"filter_id": 42}}, (
            f"altdata must not be overwritten on retry, got {f.altdata}"
        )
    finally:
        models.DBSession().execute(
            sa.delete(models.Filter).where(models.Filter.sync_marker == marker)
        )
        models.DBSession().commit()
        _cleanup(peer_id, bot_id)


def test_edit_spectrum_comment_regression(
    comment_token, upload_data_token, public_source, lris
):
    """Regression: comment PUT/DELETE used to blindly read table.sync_marker on
    every comment table; only Comment has the mixin. Editing a non-source
    comment now gates the marker check on `table is Comment` and should
    succeed as before."""
    import datetime

    status, data = api(
        "POST",
        "spectrum",
        data={
            "obj_id": str(public_source.id),
            "observed_at": str(datetime.datetime.now()),
            "instrument_id": lris.id,
            "wavelengths": [664, 665, 666],
            "fluxes": [234.2, 232.1, 235.3],
            "group_ids": "all",
        },
        token=upload_data_token,
    )
    assert status == 200, data
    spectrum_id = data["data"]["id"]

    status, data = api(
        "POST",
        f"spectra/{spectrum_id}/comments",
        data={"text": "original"},
        token=comment_token,
    )
    assert status == 200, data
    cid = data["data"]["comment_id"]

    status, data = api(
        "PUT",
        f"spectra/{spectrum_id}/comments/{cid}",
        data={"text": "edited"},
        token=comment_token,
    )
    assert status == 200, data

    status, data = api(
        "DELETE",
        f"spectra/{spectrum_id}/comments/{cid}",
        token=comment_token,
    )
    assert status == 200, data


def test_refuse_own_marker_unit():
    """Covers refuse_own_marker against the real own URL (integration tests
    fake out the peer URL to work around loopback)."""
    from skyportal.utils.sync_marker import (
        SyncMarkerRefused,
        _this_instance_url,
        refuse_own_marker,
    )

    own = _this_instance_url()
    with pytest.raises(SyncMarkerRefused):
        refuse_own_marker(f"{own}|alice|comment|7")
    # A different URL passes.
    refuse_own_marker(f"{_SENTINEL_PEER_URL}|alice|comment|7")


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


def _post_photometry_copy(
    bot_token,
    bot_id,
    public_source,
    public_group2,
    ztf_camera,
    mjd,
    flux,
    local_id,
    origin=None,
):
    """Post a sync-copy photometry row via the bot and return its id."""
    marker = _marker_for_bot(bot_id, "photometry", local_id)
    payload = {
        "obj_id": public_source.id,
        "mjd": mjd,
        "instrument_id": ztf_camera.id,
        "flux": flux,
        "fluxerr": 0.1,
        "zp": 25.0,
        "magsys": "ab",
        "filter": "ztfg",
        "group_ids": [public_group2.id],
        "sync_marker": marker,
    }
    if origin is not None:
        payload["origin"] = origin
    status, data = api("POST", "photometry", data=payload, token=bot_token)
    assert status == 200, data
    return data["data"]["ids"][0], marker


def test_put_photometry_copy_match_adds_groups_not_flux(
    super_admin_token,
    group_admin_user_two_groups,
    public_group,
    public_group2,
    public_source,
    ztf_camera,
):
    """A user re-uploading a point identical to a sync copy gets the copy's
    row id back, the uploader's group is linked, and the copy's flux stays
    untouched even with overwrite_flux + duplicate_ignore_flux.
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
        data_types=("photometry",),
    )
    outgoing_link = models.DBSession().scalar(
        sa.select(models.GroupSyncLink).where(
            models.GroupSyncLink.direction == "outgoing",
            models.GroupSyncLink.state == "active",
        )
    )
    bot_token = outgoing_link.bot_token
    mjd = 58777.25
    # Share the dedup-key origin with the copy; ignore_flux keys on
    # (obj_id, instrument_id, origin, mjd, filter), and a mismatch would skip
    # the duplicate branch and insert a new row instead of hitting the guard.
    origin = "owner"
    copy_id, marker = _post_photometry_copy(
        bot_token,
        bot_id,
        public_source,
        public_group2,
        ztf_camera,
        mjd,
        3.14,
        909,
        origin=origin,
    )
    # Snapshot the stored (standardized) flux: stored_flux != posted flux
    # because standardize_photometry_data rescales to PHOT_ZP, so the guard
    # has to be verified against the stored value, not the raw 3.14.
    flux_before = models.DBSession().get(models.Photometry, copy_id).flux
    try:
        # Super admin reposts the same (jd, instrument, filter, origin) with
        # their own group, forcing overwrite_flux + ignore_flux so the
        # flux-overwrite branch runs. The copy-guard must still skip it.
        status, data = api(
            "PUT",
            "photometry?duplicate_ignore_flux=True&overwrite_flux=True",
            data={
                "obj_id": public_source.id,
                "mjd": mjd,
                "instrument_id": ztf_camera.id,
                "flux": 99.9,
                "fluxerr": 0.1,
                "zp": 25.0,
                "magsys": "ab",
                "filter": "ztfg",
                "origin": origin,
                "group_ids": [public_group.id],
            },
            token=super_admin_token,
        )
        assert status == 200, data
        assert data["data"]["ids"] == [copy_id], (
            f"Should reuse the copy row, got {data['data']['ids']}"
        )

        models.DBSession().expire_all()
        phot = models.DBSession().get(models.Photometry, copy_id)
        assert phot.flux == flux_before, (
            f"Copy flux must stay untouched, got {phot.flux} vs {flux_before}"
        )
        group_ids = {g.id for g in phot.groups}
        assert public_group.id in group_ids, (
            f"Uploader's group {public_group.id} must be linked, got {group_ids}"
        )
        # Sender's original group is still there too.
        assert public_group2.id in group_ids, group_ids
    finally:
        models.DBSession().execute(
            sa.delete(models.PhotometrySyncCopy).where(
                models.PhotometrySyncCopy.sync_marker == marker
            )
        )
        models.DBSession().execute(
            sa.delete(models.Photometry).where(models.Photometry.id == copy_id)
        )
        models.DBSession().commit()
        _cleanup(peer_id, bot_id)


def test_delete_photometry_by_obj_skips_copies(
    super_admin_token,
    group_admin_user_two_groups,
    upload_data_token,
    public_group,
    public_group2,
    public_source,
    ztf_camera,
):
    """DELETE /api/sources/<obj>/photometry removes local points, keeps copies,
    and reports the post-filter count in its success message."""
    peer_id = _plug_self(super_admin_token)
    ga_token = _issue_group_admin_token(
        group_admin_user_two_groups.id, [public_group.id, public_group2.id]
    )
    _, _, bot_id = _propose_and_accept(
        ga_token,
        peer_id,
        public_group.id,
        public_group2.id,
        data_types=("photometry",),
    )
    outgoing_link = models.DBSession().scalar(
        sa.select(models.GroupSyncLink).where(
            models.GroupSyncLink.direction == "outgoing",
            models.GroupSyncLink.state == "active",
        )
    )
    bot_token = outgoing_link.bot_token
    # Earlier tests may leave stray photometry on the shared public_source; wipe
    # it so "Deleted N" can be asserted exactly.
    models.DBSession().execute(
        sa.delete(models.Photometry).where(models.Photometry.obj_id == public_source.id)
    )
    models.DBSession().commit()
    copy_id, marker = _post_photometry_copy(
        bot_token,
        bot_id,
        public_source,
        public_group2,
        ztf_camera,
        58801.5,
        4.2,
        910,
    )
    local_ids: list[int] = []
    try:
        status, data = api(
            "POST",
            "photometry",
            data={
                "obj_id": str(public_source.id),
                "mjd": [58802.0, 58803.0],
                "instrument_id": ztf_camera.id,
                "flux": [5.0, 6.0],
                "fluxerr": [0.1, 0.1],
                "filter": ["ztfg", "ztfg"],
                "zp": [25.0, 25.0],
                "magsys": ["ab", "ab"],
                "group_ids": [public_group.id],
            },
            token=upload_data_token,
        )
        assert status == 200, data
        local_ids = data["data"]["ids"]
        assert len(local_ids) == 2

        status, data = api(
            "DELETE",
            f"sources/{public_source.id}/photometry",
            token=super_admin_token,
        )
        assert status == 200, data
        assert data["data"] == (
            f"Deleted 2 photometry point(s) of {public_source.id}."
        ), data["data"]

        models.DBSession().expire_all()
        for pid in local_ids:
            assert models.DBSession().get(models.Photometry, pid) is None, (
                f"Local point {pid} should have been deleted"
            )
        assert models.DBSession().get(models.Photometry, copy_id) is not None, (
            "Sync copy must survive the bulk delete"
        )
    finally:
        models.DBSession().execute(
            sa.delete(models.PhotometrySyncCopy).where(
                models.PhotometrySyncCopy.sync_marker == marker
            )
        )
        models.DBSession().execute(
            sa.delete(models.Photometry).where(
                models.Photometry.obj_id == public_source.id
            )
        )
        models.DBSession().commit()
        _cleanup(peer_id, bot_id)


def test_delete_photometry_by_upload_skips_copies(
    super_admin_token,
    group_admin_user_two_groups,
    upload_data_token,
    public_group,
    public_group2,
    public_source,
    ztf_camera,
):
    """DELETE /api/photometry/bulk_delete/<upload_id> deletes the upload's
    local points and leaves a sync copy on the same object intact. A sync-marked
    row carries its own upload_id, so the upload here has no copies in it; the
    success count must match the number of rows actually deleted."""
    peer_id = _plug_self(super_admin_token)
    ga_token = _issue_group_admin_token(
        group_admin_user_two_groups.id, [public_group.id, public_group2.id]
    )
    _, _, bot_id = _propose_and_accept(
        ga_token,
        peer_id,
        public_group.id,
        public_group2.id,
        data_types=("photometry",),
    )
    outgoing_link = models.DBSession().scalar(
        sa.select(models.GroupSyncLink).where(
            models.GroupSyncLink.direction == "outgoing",
            models.GroupSyncLink.state == "active",
        )
    )
    bot_token = outgoing_link.bot_token
    copy_id, marker = _post_photometry_copy(
        bot_token,
        bot_id,
        public_source,
        public_group2,
        ztf_camera,
        58901.0,
        7.0,
        911,
    )
    try:
        status, data = api(
            "POST",
            "photometry",
            data={
                "obj_id": str(public_source.id),
                "mjd": [58902.0, 58903.0, 58904.0],
                "instrument_id": ztf_camera.id,
                "flux": [8.0, 9.0, 10.0],
                "fluxerr": [0.1, 0.1, 0.1],
                "filter": ["ztfg", "ztfg", "ztfg"],
                "zp": [25.0, 25.0, 25.0],
                "magsys": ["ab", "ab", "ab"],
                "group_ids": [public_group.id],
            },
            token=upload_data_token,
        )
        assert status == 200, data
        upload_id = data["data"]["upload_id"]
        local_ids = data["data"]["ids"]

        status, data = api(
            "DELETE",
            f"photometry/bulk_delete/{upload_id}",
            token=super_admin_token,
        )
        assert status == 200, data
        assert data["data"] == "Deleted 3 photometry point(s).", data["data"]

        models.DBSession().expire_all()
        for pid in local_ids:
            assert models.DBSession().get(models.Photometry, pid) is None
        assert models.DBSession().get(models.Photometry, copy_id) is not None, (
            "Sync copy must survive the bulk delete"
        )
    finally:
        models.DBSession().execute(
            sa.delete(models.PhotometrySyncCopy).where(
                models.PhotometrySyncCopy.sync_marker == marker
            )
        )
        models.DBSession().execute(
            sa.delete(models.Photometry).where(
                models.Photometry.obj_id == public_source.id
            )
        )
        models.DBSession().commit()
        _cleanup(peer_id, bot_id)


def test_delete_classifications_by_obj_skips_copies(
    super_admin_token,
    group_admin_user_two_groups,
    classification_token,
    public_group,
    public_group2,
    public_source,
    public_taxonomy,
):
    """DELETE /api/sources/<obj>/classifications drops the local classification
    and preserves the sync copy on the same object."""
    peer_id = _plug_self(super_admin_token)
    ga_token = _issue_group_admin_token(
        group_admin_user_two_groups.id, [public_group.id, public_group2.id]
    )
    outgoing_id, _, bot_id = _propose_and_accept(
        ga_token,
        peer_id,
        public_group.id,
        public_group2.id,
        data_types=("classifications",),
    )
    bot_token = _bot_token_for(outgoing_id)
    # Bot needs taxonomy read access; attach it to the partner group too.
    tax = models.DBSession().get(models.Taxonomy, public_taxonomy.id)
    tax.groups.append(models.DBSession().get(models.Group, public_group2.id))
    models.DBSession().commit()
    marker = _marker_for_bot(bot_id, "classification", 912)
    local_id = None
    try:
        status, data = api(
            "POST",
            "classification",
            data={
                "obj_id": public_source.id,
                "classification": "Algol",
                "taxonomy_id": public_taxonomy.id,
                "probability": 0.8,
                "ml": False,
                "group_ids": [public_group2.id],
                "sync_marker": marker,
            },
            token=bot_token,
        )
        assert status == 200, data
        copy_id = data["data"]["classification_id"]

        status, data = api(
            "POST",
            "classification",
            data={
                "obj_id": public_source.id,
                "classification": "Algol",
                "taxonomy_id": public_taxonomy.id,
                "probability": 0.5,
                "ml": False,
                "group_ids": [public_group.id],
            },
            token=classification_token,
        )
        assert status == 200, data
        local_id = data["data"]["classification_id"]

        status, data = api(
            "DELETE",
            f"sources/{public_source.id}/classifications",
            token=super_admin_token,
        )
        assert status == 200, data

        models.DBSession().expire_all()
        assert models.DBSession().get(models.Classification, local_id) is None
        assert models.DBSession().get(models.Classification, copy_id) is not None, (
            "Sync copy must survive the bulk delete"
        )
    finally:
        models.DBSession().execute(
            sa.delete(models.Classification).where(
                models.Classification.obj_id == public_source.id
            )
        )
        models.DBSession().commit()
        _cleanup(peer_id, bot_id)


def test_delete_comment_channel_skips_copies(
    super_admin_token,
    group_admin_user_two_groups,
    public_group,
    public_group2,
    public_source,
):
    """DELETE /api/sources/<obj>/comments/channels removes local comments in
    the channel and keeps the sync copy that shares the channel name."""
    peer_id = _plug_self(super_admin_token)
    ga_token = _issue_group_admin_token(
        group_admin_user_two_groups.id, [public_group.id, public_group2.id]
    )
    outgoing_id, _, bot_id = _propose_and_accept(
        ga_token, peer_id, public_group.id, public_group2.id
    )
    bot_token = _bot_token_for(outgoing_id)
    channel = f"chan_{uuid.uuid4().hex[:8]}"
    marker = _marker_for_bot(bot_id, "comment", 913)
    local_id = None
    try:
        # Super admin opens the channel with a local comment first, then the
        # bot posts a copy into the same channel. Channel delete is restricted
        # to the opener (or a sysadmin).
        status, data = api(
            "POST",
            f"sources/{public_source.id}/comments",
            data={
                "text": "local original",
                "group_ids": [public_group.id],
                "channel": channel,
            },
            token=super_admin_token,
        )
        assert status == 200, data
        local_id = data["data"]["comment_id"]

        status, data = api(
            "POST",
            f"sources/{public_source.id}/comments",
            data={
                "text": "copy in the same channel",
                "group_ids": [public_group2.id],
                "channel": channel,
                "sync_marker": marker,
            },
            token=bot_token,
        )
        assert status == 200, data
        copy_id = data["data"]["comment_id"]

        status, data = api(
            "DELETE",
            f"sources/{public_source.id}/comments/channels",
            params={"channel": channel},
            token=super_admin_token,
        )
        assert status == 200, data

        models.DBSession().expire_all()
        assert models.DBSession().get(models.Comment, local_id) is None
        assert models.DBSession().get(models.Comment, copy_id) is not None, (
            "Sync copy must survive the channel delete"
        )
    finally:
        models.DBSession().execute(
            sa.delete(models.Comment).where(
                models.Comment.obj_id == public_source.id,
                models.Comment.channel == channel,
            )
        )
        models.DBSession().commit()
        _cleanup(peer_id, bot_id)
