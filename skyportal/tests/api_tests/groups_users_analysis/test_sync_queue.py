import uuid

import sqlalchemy as sa

from baselayer.app.models import init_db
from skyportal import models
from skyportal.model_util import create_token
from skyportal.tests import api, cfg
from skyportal.tests.api_tests.groups_users_analysis.test_sync_copy_marker import (
    _marker_for_bot,
)
from skyportal.tests.api_tests.groups_users_analysis.test_sync_copy_marker import (
    _propose_and_accept as _propose_and_accept_rewriting_peer,
)
from skyportal.tests.api_tests.groups_users_analysis.test_sync_links import (
    _cleanup,
    _plug_self,
    _propose_and_accept,
)
from skyportal.tests.fixtures import GroupFactory


def _queue_rows_for_link(link_id):
    return (
        models.DBSession()
        .scalars(sa.select(models.SyncQueue).where(models.SyncQueue.link_id == link_id))
        .all()
    )


def _bot_token(bot_id, acls=("Comment", "Upload data")):
    return create_token(ACLs=list(acls), user_id=bot_id, name=str(uuid.uuid4()))


# Mirrors the sentinel used by test_sync_copy_marker so the loop-guard lets
# marker-bearing POSTs through on the loopback instance.
_SENTINEL_PEER_URL = "http://test-peer.invalid"


def test_comment_enqueues_one_row_per_active_outgoing_link(
    super_admin_token,
    super_admin_user,
    public_source,
    public_group,
    public_group2,
):
    """A locally-authored comment in a linked group queues one row for the link."""
    peer_id = _plug_self(super_admin_token)
    outgoing_id, _, bot_id = _propose_and_accept(
        super_admin_token,
        peer_id,
        public_group.id,
        public_group2.id,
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
    # Link is from public_group2 → partner; the comment below only sits in public_group.
    outgoing_id, _, bot_id = _propose_and_accept(
        super_admin_token,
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
    outgoing_id, _, bot_id = _propose_and_accept(
        super_admin_token,
        peer_id,
        public_group.id,
        public_group2.id,
        data_types=["comments"],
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
    public_stream,
):
    """The sender-side copy guard must actually fire: post the marked copy into
    a group that has its own outgoing link, so enqueue_sync would find a
    candidate and has to rely on sync_marker to short-circuit."""
    peer_id = _plug_self(super_admin_token)
    # The bot is in public_group2 (incoming side of this link).
    _, _, bot_id = _propose_and_accept(
        super_admin_token,
        peer_id,
        public_group.id,
        public_group2.id,
        data_types=["comments"],
    )
    # A second link where public_group2 is the sender: now public_group2 has
    # an outgoing link, so enqueue_sync will reach the marker check.
    second_partner = GroupFactory(streams=[public_stream])
    outgoing_second, _, bot_id2 = _propose_and_accept(
        super_admin_token,
        peer_id,
        public_group2.id,
        second_partner.id,
        data_types=["comments"],
    )
    # Rewrite peer URL to sentinel after both proposes, so the loop-guard lets
    # the bot post a marked comment below.
    models.DBSession().execute(
        sa.update(models.PeerInstance)
        .where(models.PeerInstance.id == peer_id)
        .values(url=_SENTINEL_PEER_URL)
    )
    models.DBSession().commit()

    try:
        bot_token = _bot_token(bot_id)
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
        # Marker set → enqueue returns 0 even though an outgoing link matches.
        assert _queue_rows_for_link(outgoing_second) == []
    finally:
        _cleanup(peer_id, bot_id2)
        _cleanup(peer_id, bot_id)
        GroupFactory.teardown(second_partner.id)


def test_stream_restricted_comment_does_not_enqueue(
    super_admin_token,
    super_admin_user,
    public_source,
    public_group,
    public_group2,
    public_stream,
):
    """A comment with stream_ids never queues, even in a linked group."""
    peer_id = _plug_self(super_admin_token)
    outgoing_id, _, bot_id = _propose_and_accept(
        super_admin_token,
        peer_id,
        public_group.id,
        public_group2.id,
        data_types=["comments"],
    )

    try:
        status, data = api(
            "POST",
            f"sources/{public_source.id}/comments",
            data={
                "text": f"restricted {uuid.uuid4().hex[:6]}",
                "group_ids": [public_group.id],
                "stream_ids": [public_stream.id],
            },
            token=super_admin_token,
        )
        assert status == 200, data
        assert _queue_rows_for_link(outgoing_id) == []
    finally:
        _cleanup(peer_id, bot_id)


def test_comment_on_unsaved_source_does_not_enqueue(
    super_admin_token,
    super_admin_user,
    public_source,
    public_group,
    public_group2,
):
    """If the owner has already unsaved the source in the sender group, a new
    comment in that group writes no queue row (enqueue-time filter)."""
    peer_id = _plug_self(super_admin_token)
    outgoing_id, _, bot_id = _propose_and_accept(
        super_admin_token,
        peer_id,
        public_group.id,
        public_group2.id,
        data_types=["comments"],
    )

    try:
        # Flip the sources row to active=False directly (the API path to unsave
        # is independent and we only care about the enqueue-time behaviour).
        models.DBSession().execute(
            sa.update(models.Source)
            .where(
                models.Source.obj_id == public_source.id,
                models.Source.group_id == public_group.id,
            )
            .values(active=False)
        )
        models.DBSession().commit()

        status, data = api(
            "POST",
            f"sources/{public_source.id}/comments",
            data={
                "text": f"orphan {uuid.uuid4().hex[:6]}",
                "group_ids": [public_group.id],
            },
            token=super_admin_token,
        )
        assert status == 200, data
        assert _queue_rows_for_link(outgoing_id) == []
    finally:
        models.DBSession().execute(
            sa.update(models.Source)
            .where(
                models.Source.obj_id == public_source.id,
                models.Source.group_id == public_group.id,
            )
            .values(active=True)
        )
        models.DBSession().commit()
        _cleanup(peer_id, bot_id)


def test_public_comment_enqueues_only_when_source_is_saved_in_linked_group(
    super_admin_token,
    public_source,
    public_group,
    public_group2,
):
    """A public comment reaches a linked group only while it has the source saved."""
    peer_id = _plug_self(super_admin_token)
    outgoing_id, _, bot_id = _propose_and_accept(
        super_admin_token,
        peer_id,
        public_group.id,
        public_group2.id,
        data_types=["comments"],
    )

    def post_public_comment():
        status, data = api(
            "POST",
            f"sources/{public_source.id}/comments",
            data={"text": f"public {uuid.uuid4().hex[:6]}"},
            token=super_admin_token,
        )
        assert status == 200, data
        return data["data"]["comment_id"]

    def set_saved(active):
        models.DBSession().execute(
            sa.update(models.Source)
            .where(
                models.Source.obj_id == public_source.id,
                models.Source.group_id == public_group.id,
            )
            .values(active=active)
        )
        models.DBSession().commit()

    try:
        saved_comment_id = post_public_comment()
        set_saved(False)
        post_public_comment()
        rows = _queue_rows_for_link(outgoing_id)
        assert [row.local_id for row in rows] == [saved_comment_id]
    finally:
        set_saved(True)
        _cleanup(peer_id, bot_id)


def test_marked_source_post_reply_includes_active(
    super_admin_token,
    super_admin_user,
    public_source,
    public_group,
    public_group2,
):
    """A marked POST /api/sources returns the active flag of the resulting
    sources row, so the sync service can decide whether to send the comment."""
    peer_id = _plug_self(super_admin_token)
    _, _, bot_id = _propose_and_accept_rewriting_peer(
        super_admin_token,
        peer_id,
        public_group.id,
        public_group2.id,
        data_types=["saved_sources"],
    )

    try:
        bot_token = _bot_token(bot_id, acls=["Upload data"])
        marker = _marker_for_bot(bot_id, "source", 7001)
        status, data = api(
            "POST",
            "sources",
            data={
                "id": public_source.id,
                "ra": public_source.ra,
                "dec": public_source.dec,
                "group_ids": [public_group2.id],
                "sync_marker": marker,
            },
            token=bot_token,
        )
        assert status == 200, data
        assert data["data"].get("active") is True

        # Local unsave on the receiver side.
        models.DBSession().execute(
            sa.update(models.Source)
            .where(
                models.Source.obj_id == public_source.id,
                models.Source.group_id == public_group2.id,
            )
            .values(active=False)
        )
        models.DBSession().commit()

        # Marker retry: finds the existing row, leaves active=False (PR 2 contract),
        # and reports it back so the sync service skips the follow-up comment.
        status, data = api(
            "POST",
            "sources",
            data={
                "id": public_source.id,
                "ra": public_source.ra,
                "dec": public_source.dec,
                "group_ids": [public_group2.id],
                "sync_marker": marker,
            },
            token=bot_token,
        )
        assert status == 200, data
        assert data["data"].get("active") is False
    finally:
        # Null out Source.saved_by_id references so _cleanup can delete the bot.
        # The FK has no ondelete clause.
        models.DBSession().execute(
            sa.update(models.Source)
            .where(models.Source.saved_by_id == bot_id)
            .values(saved_by_id=None)
        )
        models.DBSession().commit()
        _cleanup(peer_id, bot_id)


def test_partial_unique_rejects_flip_when_newer_pending_exists(
    super_admin_token,
    super_admin_user,
    public_group,
    public_group2,
):
    """A sending row cannot be flipped back to pending if a newer pending row
    already covers the same (link, kind, local_id, action). The service's
    IntegrityError path depends on this and deletes the stale row instead."""
    peer_id = _plug_self(super_admin_token)
    outgoing_id, _, bot_id = _propose_and_accept(
        super_admin_token,
        peer_id,
        public_group.id,
        public_group2.id,
        data_types=["comments"],
    )

    try:
        session = models.DBSession()
        session.add(
            models.SyncQueue(
                link_id=outgoing_id,
                kind="comment",
                local_id=99001,
                action="changed",
                state="sending",
                attempts=1,
            )
        )
        session.add(
            models.SyncQueue(
                link_id=outgoing_id,
                kind="comment",
                local_id=99001,
                action="changed",
                state="pending",
                attempts=0,
            )
        )
        session.commit()

        sending = session.scalar(
            sa.select(models.SyncQueue).where(
                models.SyncQueue.link_id == outgoing_id,
                models.SyncQueue.local_id == 99001,
                models.SyncQueue.state == "sending",
            )
        )
        sending.state = "pending"
        from sqlalchemy.exc import IntegrityError

        raised = False
        try:
            session.commit()
        except IntegrityError:
            raised = True
            session.rollback()
        assert raised, "partial unique index should refuse the second pending row"

        # Rows for this link outside of the two we inserted are irrelevant.
        session.execute(
            sa.delete(models.SyncQueue).where(models.SyncQueue.link_id == outgoing_id)
        )
        session.commit()
    finally:
        _cleanup(peer_id, bot_id)


def _two_links_same_peer(super_admin_token, peer_id, s1, s2, p1, p2):
    # Both links before the rewrite: the propose handler calls the peer's URL
    # over HTTP, so the sentinel (unresolvable) must only land after the second
    # accept. One peer, two links, URL rewrite once.
    out1, _, bot1 = _propose_and_accept(
        super_admin_token, peer_id, s1, p1, data_types=["comments"]
    )
    out2, _, bot2 = _propose_and_accept(
        super_admin_token, peer_id, s2, p2, data_types=["comments"]
    )
    models.DBSession().execute(
        sa.update(models.PeerInstance)
        .where(models.PeerInstance.id == peer_id)
        .values(url=_SENTINEL_PEER_URL)
    )
    models.DBSession().commit()
    return out1, out2, bot1, bot2


def test_two_links_same_peer_both_deliveries_land_on_one_copy(
    super_admin_token,
    super_admin_user,
    public_source,
    public_group,
    public_group2,
    public_stream,
):
    """Two outgoing links from the same sender to the same peer, pointing at
    different partner groups. Both deliveries of the same marker end up in one
    receiver Comment, attached to both partner groups."""
    peer_id = _plug_self(super_admin_token)
    partner_a = GroupFactory(streams=[public_stream])
    partner_b = GroupFactory(streams=[public_stream])
    out1, out2, bot1, bot2 = _two_links_same_peer(
        super_admin_token,
        peer_id,
        public_group.id,
        public_group2.id,
        partner_a.id,
        partner_b.id,
    )

    try:
        # First delivery: bot1 writes into partner_a.
        tok1 = _bot_token(bot1)
        marker = _marker_for_bot(bot1, "comment", 55555)
        status, data = api(
            "POST",
            f"sources/{public_source.id}/comments",
            data={
                "text": "first",
                "group_ids": [partner_a.id],
                "sync_marker": marker,
            },
            token=tok1,
        )
        assert status == 200, data
        copy_id = data["data"]["comment_id"]

        # Second delivery: bot2 (same peer, different link) posts the same marker.
        tok2 = _bot_token(bot2)
        status, data = api(
            "POST",
            f"sources/{public_source.id}/comments",
            data={
                "text": "second",
                "group_ids": [partner_b.id],
                "sync_marker": marker,
            },
            token=tok2,
        )
        assert status == 200, data
        assert data["data"]["comment_id"] == copy_id

        models.DBSession().expire_all()
        comment = models.DBSession().get(models.Comment, copy_id)
        group_ids = {g.id for g in comment.groups}
        assert group_ids == {partner_a.id, partner_b.id}
        # Text comes from the original author bot only.
        assert comment.text == "first"
    finally:
        _cleanup(peer_id, bot1)
        _cleanup(peer_id, bot2)
        GroupFactory.teardown(partner_a.id)
        GroupFactory.teardown(partner_b.id)


def test_one_group_linked_to_two_partner_groups_saves_the_source_in_both(
    super_admin_token,
    public_source,
    public_group,
    public_stream,
):
    """Both links send the same source marker; each partner group gets its own row."""
    peer_id = _plug_self(super_admin_token)
    partners = [GroupFactory(streams=[public_stream]) for _ in range(2)]
    partner_ids = [group.id for group in partners]
    _, _, *bots = _two_links_same_peer(
        super_admin_token, peer_id, public_group.id, public_group.id, *partner_ids
    )
    marker = _marker_for_bot(bots[0], "source", 88888)

    try:
        for bot_id, partner_id in zip(bots, partner_ids):
            status, data = api(
                "POST",
                "sources",
                data={
                    "id": public_source.id,
                    "ra": public_source.ra,
                    "dec": public_source.dec,
                    "group_ids": [partner_id],
                    "sync_marker": marker,
                },
                token=_bot_token(bot_id),
            )
            assert status == 200, data
            assert data["data"]["active"] is True

        saved = models.DBSession().scalars(
            sa.select(models.Source.group_id).where(models.Source.sync_marker == marker)
        )
        assert sorted(saved) == sorted(partner_ids)
    finally:
        models.DBSession().execute(
            sa.delete(models.Source).where(models.Source.sync_marker == marker)
        )
        models.DBSession().commit()
        for bot_id, partner_id in zip(bots, partner_ids):
            _cleanup(peer_id, bot_id)
            GroupFactory.teardown(partner_id)


def test_marker_post_body_group_ids_must_equal_bot_link_group(
    super_admin_token,
    super_admin_user,
    public_source,
    public_group,
    public_group2,
    public_stream,
):
    """A marked POST must carry group_ids==[bot_link.group_id]. Any mismatch
    is a sender bug and must fail loudly."""
    peer_id = _plug_self(super_admin_token)
    partner_other = GroupFactory(streams=[public_stream])
    _, _, bot_id = _propose_and_accept_rewriting_peer(
        super_admin_token,
        peer_id,
        public_group.id,
        public_group2.id,
        data_types=["comments"],
    )

    try:
        bot_token = _bot_token(bot_id)
        marker = _marker_for_bot(bot_id, "comment", 13131)

        # group_ids pointing at a different group → refused.
        status, data = api(
            "POST",
            f"sources/{public_source.id}/comments",
            data={
                "text": "forged",
                "group_ids": [partner_other.id],
                "sync_marker": marker,
            },
            token=bot_token,
        )
        assert status == 400
        assert "bot's link group" in data["message"]

        # group_ids with more than one id → refused.
        status, data = api(
            "POST",
            f"sources/{public_source.id}/comments",
            data={
                "text": "forged",
                "group_ids": [public_group2.id, partner_other.id],
                "sync_marker": marker,
            },
            token=bot_token,
        )
        assert status == 400

        # Correct value → accepted.
        status, data = api(
            "POST",
            f"sources/{public_source.id}/comments",
            data={
                "text": "ok",
                "group_ids": [public_group2.id],
                "sync_marker": marker,
            },
            token=bot_token,
        )
        assert status == 200, data
    finally:
        _cleanup(peer_id, bot_id)
        GroupFactory.teardown(partner_other.id)


def test_non_owner_bot_cannot_change_copy_text(
    super_admin_token,
    super_admin_user,
    public_source,
    public_group,
    public_group2,
    public_stream,
):
    """A second link's bot delivering the same marker may only append its own
    link group. Any text it sends is ignored (owner-only content updates)."""
    peer_id = _plug_self(super_admin_token)
    partner_a = GroupFactory(streams=[public_stream])
    partner_b = GroupFactory(streams=[public_stream])
    out1, out2, bot1, bot2 = _two_links_same_peer(
        super_admin_token,
        peer_id,
        public_group.id,
        public_group2.id,
        partner_a.id,
        partner_b.id,
    )

    try:
        tok1 = _bot_token(bot1)
        marker = _marker_for_bot(bot1, "comment", 77777)
        status, data = api(
            "POST",
            f"sources/{public_source.id}/comments",
            data={
                "text": "owner original",
                "group_ids": [partner_a.id],
                "sync_marker": marker,
            },
            token=tok1,
        )
        assert status == 200, data
        copy_id = data["data"]["comment_id"]

        tok2 = _bot_token(bot2)
        status, data = api(
            "POST",
            f"sources/{public_source.id}/comments",
            data={
                "text": "non-owner attempt",
                "group_ids": [partner_b.id],
                "sync_marker": marker,
            },
            token=tok2,
        )
        assert status == 200, data

        models.DBSession().expire_all()
        comment = models.DBSession().get(models.Comment, copy_id)
        assert comment.text == "owner original"
        assert {g.id for g in comment.groups} == {partner_a.id, partner_b.id}
    finally:
        _cleanup(peer_id, bot1)
        _cleanup(peer_id, bot2)
        GroupFactory.teardown(partner_a.id)
        GroupFactory.teardown(partner_b.id)


def test_spectrum_is_queued_and_sent_with_the_partner_instrument(
    super_admin_token,
    super_admin_user,
    public_source,
    public_group,
    public_group2,
    lris,
    monkeypatch,
):
    peer_id = _plug_self(super_admin_token)
    outgoing_id, _, bot_id = _propose_and_accept(
        super_admin_token,
        peer_id,
        public_group.id,
        public_group2.id,
        data_types=["spectra"],
    )
    from services.group_sync import group_sync

    init_db(**cfg["database"])

    try:
        status, data = api(
            "POST",
            "spectrum/ascii",
            data={
                "obj_id": str(public_source.id),
                "observed_at": "2020-02-03T00:00:00",
                "instrument_id": lris.id,
                "group_ids": [public_group.id],
                "reduced_by": [super_admin_user.id],
                "external_reducer": "Ada Lovelace",
                "ascii": "4000 0.01 0.1\n4500 nan 0.1\n5000 0.005 0.2\n",
                "fluxerr_column": 2,
                "filename": "spectrum.ascii",
            },
            token=super_admin_token,
        )
        assert status == 200, data
        spectrum_id = data["data"]["id"]

        (row,) = _queue_rows_for_link(outgoing_id)
        assert (row.kind, row.local_id) == ("spectrum", spectrum_id)

        posted = {}
        monkeypatch.setattr(
            group_sync,
            "peer_get",
            lambda peer, path, params, token: (
                [{"id": 303}] if params == {"name": lris.name} else []
            ),
        )
        monkeypatch.setattr(
            group_sync,
            "peer_post",
            lambda peer, path, body, token: posted.update({path: body}),
        )
        group_sync._deliver_spectrum(models.DBSession(), row)

        assert posted["/api/sources"]["group_ids"] == [public_group2.id]
        body = posted["/api/spectrum"]
        assert body["instrument_id"] == 303
        assert body["group_ids"] == [public_group2.id]
        assert body["wavelengths"] == [4000, 5000]
        assert body["fluxes"] == [0.01, 0.005]
        assert body["errors"] == [0.1, 0.2]
        assert body["external_reducer"] == "Ada Lovelace"
        assert body["sync_marker"].endswith(
            f"|{super_admin_user.username}|spectrum|{spectrum_id}"
        )
        assert _queue_rows_for_link(outgoing_id) == []
    finally:
        _cleanup(peer_id, bot_id)


def test_received_spectrum_is_stored_once_and_read_only(
    super_admin_token,
    public_source,
    public_source_group2,
    public_group,
    public_group2,
    lris,
):
    peer_id = _plug_self(super_admin_token)
    _, _, bot_id = _propose_and_accept_rewriting_peer(
        super_admin_token,
        peer_id,
        public_group.id,
        public_group2.id,
        data_types=["spectra"],
    )
    bot_token = _bot_token(bot_id, ["Upload data"])
    copy = {
        "obj_id": str(public_source.id),
        "observed_at": "2020-02-04T00:00:00",
        "instrument_id": lris.id,
        "wavelengths": [664, 665, 666],
        "fluxes": [234.2, 232.1, 235.3],
        "external_reducer": "Ada Lovelace",
        "group_ids": [public_group2.id],
        "sync_marker": _marker_for_bot(bot_id, "spectrum", 777),
    }

    try:
        ids = set()
        for _ in range(2):
            status, data = api("POST", "spectrum", data=copy, token=bot_token)
            assert status == 200, data
            ids.add(data["data"]["id"])
        (copy_id,) = ids

        status, data = api(
            "POST",
            "spectrum",
            data={**copy, "obj_id": str(public_source_group2.id)},
            token=bot_token,
        )
        assert status == 400
        assert "sync_marker matches a spectrum of" in data["message"]

        status, data = api("GET", f"spectrum/{copy_id}", token=super_admin_token)
        assert status == 200, data
        assert data["data"]["external_reducer"] == "Ada Lovelace"
        assert [g["id"] for g in data["data"]["groups"]] == [public_group2.id]

        status, _ = api(
            "PUT", f"spectrum/{copy_id}", data={"label": "x"}, token=super_admin_token
        )
        assert status == 403
        status, _ = api("DELETE", f"spectrum/{copy_id}", token=super_admin_token)
        assert status == 403
        status, data = api(
            "POST",
            "sharing",
            data={"spectrumIDs": [copy_id], "groupIDs": [public_group.id]},
            token=super_admin_token,
        )
        assert status == 400
        assert "sync copies" in data["message"]

        local = {
            **copy,
            "observed_at": "2020-02-05T00:00:00",
            "group_ids": [public_group.id],
        }
        del local["sync_marker"], local["external_reducer"]
        status, data = api("POST", "spectrum", data=local, token=super_admin_token)
        assert status == 200, data
        local_id = data["data"]["id"]
        status, data = api(
            "POST",
            "spectrum",
            data={
                **local,
                "group_ids": [public_group2.id],
                "sync_marker": _marker_for_bot(bot_id, "spectrum", 778),
            },
            token=bot_token,
        )
        assert status == 200, data
        assert data["data"]["id"] != local_id
        status, data = api("GET", f"spectrum/{local_id}", token=super_admin_token)
        assert public_group2.id not in [g["id"] for g in data["data"]["groups"]]
        assert data["data"]["sync_marker"] is None
    finally:
        _cleanup(peer_id, bot_id)
