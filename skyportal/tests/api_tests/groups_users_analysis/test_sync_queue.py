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


def _two_links_same_peer(
    super_admin_token, peer_id, s1, s2, p1, p2, data_types=("comments",)
):
    # Both links before the rewrite: the propose handler calls the peer's URL
    # over HTTP, so the sentinel (unresolvable) must only land after the second
    # accept. One peer, two links, URL rewrite once.
    out1, _, bot1 = _propose_and_accept(
        super_admin_token, peer_id, s1, p1, data_types=list(data_types)
    )
    out2, _, bot2 = _propose_and_accept(
        super_admin_token, peer_id, s2, p2, data_types=list(data_types)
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
        assert comment.text == "second"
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


def test_copy_is_deleted_once_every_link_removed_it(
    super_admin_token,
    public_source,
    public_group,
    public_group2,
    public_stream,
    lris,
):
    peer_id = _plug_self(super_admin_token)
    partner_a = GroupFactory(streams=[public_stream])
    partner_b = GroupFactory(streams=[public_stream])
    _, _, bot1, bot2 = _two_links_same_peer(
        super_admin_token,
        peer_id,
        public_group.id,
        public_group2.id,
        partner_a.id,
        partner_b.id,
        data_types=("comments", "spectra"),
    )
    tok1, tok2 = _bot_token(bot1), _bot_token(bot2)
    spectrum = {
        "obj_id": str(public_source.id),
        "observed_at": "2020-02-06T00:00:00",
        "instrument_id": lris.id,
        "wavelengths": [664, 665, 666],
        "fluxes": [234.2, 232.1, 235.3],
        "errors": [1, 1, 1],
        "altdata": {"quality": "limited"},
        "external_reducer": "Ada Lovelace",
        "sync_marker": _marker_for_bot(bot1, "spectrum", 77777),
    }
    edited_spectrum = {
        "obj_id": spectrum["obj_id"],
        "observed_at": spectrum["observed_at"],
        "instrument_id": lris.id,
        "wavelengths": [700, 701],
        "fluxes": [1.5, 2.5],
        "external_pi": "Grace Hopper",
        "sync_marker": _marker_for_bot(bot1, "spectrum", 77777, author="renamed"),
    }
    comment_marker = _marker_for_bot(bot1, "comment", 77777)

    try:
        copy_ids = {}
        for kind, path, id_key, first, edited in (
            ("spectrum", "spectrum", "id", spectrum, edited_spectrum),
            (
                "comment",
                f"sources/{public_source.id}/comments",
                "comment_id",
                {"text": "first", "sync_marker": comment_marker},
                {"text": "edited", "sync_marker": comment_marker},
            ),
        ):
            for body, group, token in (
                (first, partner_a, tok1),
                (edited, partner_b, tok2),
            ):
                status, data = api(
                    "POST", path, data={**body, "group_ids": [group.id]}, token=token
                )
                assert status == 200, data
                copy_id = data["data"][id_key]
                assert copy_ids.setdefault(kind, copy_id) == copy_id

        status, data = api(
            "GET", f"spectrum/{copy_ids['spectrum']}", token=super_admin_token
        )
        assert status == 200, data
        copy = data["data"]
        assert copy["wavelengths"] == [700, 701]
        assert copy["fluxes"] == [1.5, 2.5]
        assert copy["errors"] is None
        assert copy["altdata"] is None
        assert copy["reducers"] == []
        assert copy["external_pi"] == "Grace Hopper"
        assert {g["id"] for g in copy["groups"]} == {partner_a.id, partner_b.id}

        for kind, model in (("spectrum", models.Spectrum), ("comment", models.Comment)):
            path = f"sync_links/copies/{kind}/77777"
            status, _ = api("DELETE", path, token=super_admin_token)
            assert status == 403

            status, data = api("DELETE", path, token=tok1)
            assert status == 200, data
            models.DBSession().expire_all()
            copy = models.DBSession().get(model, copy_ids[kind])
            assert [g.id for g in copy.groups] == [partner_b.id]

            for _ in range(2):
                status, data = api("DELETE", path, token=tok2)
                assert status == 200, data
            models.DBSession().expire_all()
            assert models.DBSession().get(model, copy_ids[kind]) is None
    finally:
        _cleanup(peer_id, bot1)
        _cleanup(peer_id, bot2)
        GroupFactory.teardown(partner_a.id)
        GroupFactory.teardown(partner_b.id)


def test_edits_and_deletions_are_queued_and_sent(
    super_admin_token,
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
        data_types=["comments", "spectra"],
    )
    from services.group_sync import group_sync

    init_db(**cfg["database"])
    sent = []
    monkeypatch.setattr(
        group_sync, "peer_get", lambda peer, path, params, token: [{"id": 303}]
    )
    monkeypatch.setattr(
        group_sync,
        "peer_post",
        lambda peer, path, body, token: sent.append(("POST", path, body)),
    )
    monkeypatch.setattr(
        group_sync,
        "peer_delete",
        lambda peer, path, token: sent.append(("DELETE", path, None)),
    )

    def call(method, path, body=None):
        status, data = api(method, path, data=body, token=super_admin_token)
        assert status == 200, data
        return data.get("data")

    def deliver():
        sent.clear()
        models.DBSession().expire_all()
        (row,) = _queue_rows_for_link(outgoing_id)
        group_sync.DELIVERERS[row.kind](models.DBSession(), row)
        return sent[-1]

    try:
        spectrum_id = call(
            "POST",
            "spectrum",
            {
                "obj_id": str(public_source.id),
                "observed_at": "2020-02-07T00:00:00",
                "instrument_id": lris.id,
                "wavelengths": [664, 665, 666],
                "fluxes": [234.2, 232.1, 235.3],
                "group_ids": [public_group.id],
            },
        )["id"]
        deliver()
        call("PUT", f"spectrum/{spectrum_id}", {"altdata": {"quality": "good"}})
        method, path, body = deliver()
        assert (method, path) == ("POST", "/api/spectrum")
        assert body["altdata"] == {"quality": "good"}
        call("DELETE", f"spectrum/{spectrum_id}")
        assert deliver()[:2] == (
            "DELETE",
            f"/api/sync_links/copies/spectrum/{spectrum_id}",
        )

        comments = f"sources/{public_source.id}/comments"
        comment_id = call(
            "POST", comments, {"text": "first", "group_ids": [public_group.id]}
        )["comment_id"]
        deliver()
        call("PUT", f"{comments}/{comment_id}", {"text": "edited"})
        method, _, body = deliver()
        assert (method, body["text"]) == ("POST", "edited")
        removal = ("DELETE", f"/api/sync_links/copies/comment/{comment_id}")
        call("PUT", f"{comments}/{comment_id}", {"group_ids": [public_group2.id]})
        assert deliver()[:2] == removal
        call("DELETE", f"{comments}/{comment_id}")
        assert deliver()[:2] == removal
    finally:
        _cleanup(peer_id, bot_id)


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


def test_photometry_is_queued_and_sent_with_the_partner_instrument(
    super_admin_token,
    super_admin_user,
    public_source,
    public_group,
    public_group2,
    ztf_camera,
    monkeypatch,
):
    """New photometry from POST and PUT queues and delivers with partner instrument."""
    peer_id = _plug_self(super_admin_token)
    outgoing_id, _, bot_id = _propose_and_accept(
        super_admin_token,
        peer_id,
        public_group.id,
        public_group2.id,
        data_types=["photometry"],
    )
    from services.group_sync import group_sync

    init_db(**cfg["database"])
    created_ids = []

    try:
        # 1. Detection via POST with altdata (including a list-valued key) and limiting_mag
        status, data = api(
            "POST",
            "photometry",
            data={
                "obj_id": str(public_source.id),
                "mjd": 59201.5,
                "instrument_id": ztf_camera.id,
                "mag": 19.2,
                "magerr": 0.08,
                "limiting_mag": 20.8,
                "magsys": "ab",
                "filter": "ztfg",
                "origin": "sedm_pipe",
                "altdata": [{"flags": [1, 2], "note": "ok"}],
                "group_ids": [public_group.id],
            },
            token=super_admin_token,
        )
        assert status == 200, data
        det_id = data["data"]["ids"][0]
        created_ids.append(det_id)

        # 2. Upper limit via PUT (also used by the UI upload form)
        status, data = api(
            "PUT",
            "photometry",
            data={
                "obj_id": str(public_source.id),
                "mjd": 59202.5,
                "instrument_id": ztf_camera.id,
                "mag": None,
                "magerr": None,
                "limiting_mag": 21.1,
                "magsys": "ab",
                "filter": "ztfr",
                "group_ids": [public_group.id],
            },
            token=super_admin_token,
        )
        assert status == 200, data
        ul_id = data["data"]["ids"][0]
        created_ids.append(ul_id)

        rows = _queue_rows_for_link(outgoing_id)
        assert sorted((r.kind, r.local_id) for r in rows) == sorted(
            [("photometry", det_id), ("photometry", ul_id)]
        )

        posts = []
        monkeypatch.setattr(
            group_sync,
            "peer_get",
            lambda peer, path, params, token: (
                [{"id": 404}] if params == {"name": ztf_camera.name} else []
            ),
        )
        monkeypatch.setattr(
            group_sync,
            "peer_post",
            lambda peer, path, body, token: posts.append((path, body)) or {},
        )
        for row in rows:
            group_sync._deliver_photometry(models.DBSession(), row)

        source_posts = [body for path, body in posts if path == "/api/sources"]
        phot_posts = [body for path, body in posts if path == "/api/photometry"]
        assert [p["group_ids"] for p in source_posts] == [[public_group2.id]]
        assert len(phot_posts) == 2

        by_mjd = {p["mjd"]: p for p in phot_posts}
        det_body = by_mjd[59201.5]
        assert det_body["instrument_id"] == 404
        assert det_body["group_ids"] == [public_group2.id]
        assert det_body["filter"] == "ztfg"
        assert det_body["zp"] == models.PHOT_ZP
        assert det_body["magsys"] == models.PHOT_SYS
        assert det_body["flux"] > 0
        assert det_body["fluxerr"] > 0
        assert det_body["limiting_mag"] == 20.8
        assert det_body["origin"] == "sedm_pipe"
        assert det_body["altdata"] == [{"flags": [1, 2], "note": "ok"}]
        assert det_body["sync_marker"].endswith(
            f"|{super_admin_user.username}|photometry|{det_id}"
        )

        ul_body = by_mjd[59202.5]
        assert ul_body["instrument_id"] == 404
        assert ul_body["filter"] == "ztfr"
        assert "flux" in ul_body and ul_body["flux"] is None
        assert ul_body["fluxerr"] > 0
        assert ul_body["limiting_mag"] == 21.1
        assert ul_body["sync_marker"].endswith(
            f"|{super_admin_user.username}|photometry|{ul_id}"
        )

        assert _queue_rows_for_link(outgoing_id) == []
    finally:
        if created_ids:
            models.DBSession().execute(
                sa.delete(models.Photometry).where(
                    models.Photometry.id.in_(created_ids)
                )
            )
            models.DBSession().commit()
        _cleanup(peer_id, bot_id)


def test_photometry_stream_restricted_and_copy_do_not_enqueue(
    super_admin_token,
    public_source,
    public_group,
    public_group2,
    public_stream,
    ztf_camera,
):
    """Stream-restricted photometry and received copies never enqueue."""
    peer_id = _plug_self(super_admin_token)
    outgoing_first, _, bot_id = _propose_and_accept(
        super_admin_token,
        peer_id,
        public_group.id,
        public_group2.id,
        data_types=["photometry"],
    )
    second_partner = GroupFactory(streams=[public_stream])
    outgoing_second, _, bot_id2 = _propose_and_accept(
        super_admin_token,
        peer_id,
        public_group2.id,
        second_partner.id,
        data_types=["photometry"],
    )
    models.DBSession().execute(
        sa.update(models.PeerInstance)
        .where(models.PeerInstance.id == peer_id)
        .values(url=_SENTINEL_PEER_URL)
    )
    models.DBSession().commit()
    created_ids = []

    try:
        # Stream-restricted point in public_group must not enqueue on outgoing_first.
        status, data = api(
            "POST",
            "photometry",
            data={
                "obj_id": str(public_source.id),
                "mjd": 59210.5,
                "instrument_id": ztf_camera.id,
                "flux": 4.0,
                "fluxerr": 0.2,
                "zp": 25.0,
                "magsys": "ab",
                "filter": "ztfg",
                "group_ids": [public_group.id],
                "stream_ids": [public_stream.id],
            },
            token=super_admin_token,
        )
        assert status == 200, data
        created_ids.extend(data["data"]["ids"])
        assert _queue_rows_for_link(outgoing_first) == []

        # Received sync copy landing in public_group2 must not re-enqueue on outgoing_second.
        bot_token = _bot_token(bot_id, acls=("Upload data",))
        marker = _marker_for_bot(bot_id, "photometry", 515151)
        status, data = api(
            "POST",
            "photometry",
            data={
                "obj_id": str(public_source.id),
                "mjd": 59211.5,
                "instrument_id": ztf_camera.id,
                "flux": 5.0,
                "fluxerr": 0.2,
                "zp": 25.0,
                "magsys": "ab",
                "filter": "ztfg",
                "group_ids": [public_group2.id],
                "sync_marker": marker,
            },
            token=bot_token,
        )
        assert status == 200, data
        created_ids.extend(data["data"]["ids"])
        assert _queue_rows_for_link(outgoing_second) == []
    finally:
        if created_ids:
            models.DBSession().execute(
                sa.delete(models.Photometry).where(
                    models.Photometry.id.in_(created_ids)
                )
            )
            models.DBSession().commit()
        _cleanup(peer_id, bot_id2)
        _cleanup(peer_id, bot_id)
        GroupFactory.teardown(second_partner.id)


def test_received_photometry_two_links_same_peer_and_local_collision(
    super_admin_token,
    public_source,
    public_source_group2,
    public_group,
    public_group2,
    public_stream,
    ztf_camera,
):
    """Two links share one copy; bad group_ids/obj_id fail; local duplicates stay local."""
    peer_id = _plug_self(super_admin_token)
    partner_a = GroupFactory(streams=[public_stream])
    partner_b = GroupFactory(streams=[public_stream])
    _, _, bot1, bot2 = _two_links_same_peer(
        super_admin_token,
        peer_id,
        public_group.id,
        public_group2.id,
        partner_a.id,
        partner_b.id,
        data_types=("photometry",),
    )
    tok1 = _bot_token(bot1, acls=("Upload data",))
    tok2 = _bot_token(bot2, acls=("Upload data",))
    marker = _marker_for_bot(bot1, "photometry", 626262)
    created_ids = []

    try:
        # A photometry-only link can also bring its source along via /api/sources.
        source_marker = _marker_for_bot(bot1, "source", 626261)
        status, data = api(
            "POST",
            "sources",
            data={
                "id": str(public_source.id),
                "ra": public_source.ra,
                "dec": public_source.dec,
                "group_ids": [partner_a.id],
                "sync_marker": source_marker,
            },
            token=tok1,
        )
        assert status == 200, data

        # Wrong group_ids on a marked POST is refused.
        status, data = api(
            "POST",
            "photometry",
            data={
                "obj_id": str(public_source.id),
                "mjd": 59220.5,
                "instrument_id": ztf_camera.id,
                "flux": 3.0,
                "fluxerr": 0.1,
                "zp": 25.0,
                "magsys": "ab",
                "filter": "ztfg",
                "group_ids": [partner_b.id],
                "sync_marker": marker,
            },
            token=tok1,
        )
        assert status == 400
        assert "bot's link group" in data["message"]

        # First link delivers into partner_a.
        base_payload = {
            "obj_id": str(public_source.id),
            "mjd": 59220.5,
            "instrument_id": ztf_camera.id,
            "flux": 3.0,
            "fluxerr": 0.1,
            "zp": 25.0,
            "magsys": "ab",
            "filter": "ztfg",
            "group_ids": [partner_a.id],
            "sync_marker": marker,
        }
        status, data = api("POST", "photometry", data=base_payload, token=tok1)
        assert status == 200, data
        copy_id = data["data"]["ids"][0]
        created_ids.append(copy_id)

        # Second link on same peer delivers same marker into partner_b → same copy, both groups.
        status, data = api(
            "POST",
            "photometry",
            data={**base_payload, "group_ids": [partner_b.id]},
            token=tok2,
        )
        assert status == 200, data
        assert data["data"]["ids"] == [copy_id]

        models.DBSession().expire_all()
        phot = models.DBSession().get(models.Photometry, copy_id)
        assert {g.id for g in phot.groups} == {partner_a.id, partner_b.id}

        # Re-posting the same marker for a different obj_id is refused.
        status, data = api(
            "POST",
            "photometry",
            data={**base_payload, "obj_id": str(public_source_group2.id)},
            token=tok1,
        )
        assert status == 400
        assert "sync_marker matches a photometry point of" in data["message"]

        # Pre-existing local photometry colliding on dedup key: delivery shares
        # it with partner_a without turning the local point into a read-only copy.
        local_payload = {
            "obj_id": str(public_source.id),
            "mjd": 59221.5,
            "instrument_id": ztf_camera.id,
            "flux": 6.5,
            "fluxerr": 0.15,
            "zp": 23.9,
            "magsys": "ab",
            "filter": "ztfg",
            "group_ids": [public_group.id],
        }
        status, data = api(
            "POST", "photometry", data=local_payload, token=super_admin_token
        )
        assert status == 200, data
        local_id = data["data"]["ids"][0]
        created_ids.append(local_id)

        collision_marker = _marker_for_bot(bot1, "photometry", 626263)
        status, data = api(
            "POST",
            "photometry",
            data={
                **local_payload,
                "group_ids": [partner_a.id],
                "sync_marker": collision_marker,
            },
            token=tok1,
        )
        assert status == 200, data
        assert data["data"]["ids"] == [local_id]

        models.DBSession().expire_all()
        local_phot = models.DBSession().get(models.Photometry, local_id)
        assert partner_a.id in {g.id for g in local_phot.groups}
        assert (
            models.DBSession().scalar(
                sa.select(models.PhotometrySyncCopy).where(
                    models.PhotometrySyncCopy.photometry_id == local_id
                )
            )
            is None
        )
    finally:
        models.DBSession().execute(
            sa.delete(models.Source).where(
                models.Source.obj_id == str(public_source.id),
                models.Source.group_id.in_([partner_a.id, partner_b.id]),
            )
        )
        if created_ids:
            models.DBSession().execute(
                sa.delete(models.Photometry).where(
                    models.Photometry.id.in_(created_ids)
                )
            )
        models.DBSession().commit()
        _cleanup(peer_id, bot1)
        _cleanup(peer_id, bot2)
        GroupFactory.teardown(partner_a.id)
        GroupFactory.teardown(partner_b.id)
