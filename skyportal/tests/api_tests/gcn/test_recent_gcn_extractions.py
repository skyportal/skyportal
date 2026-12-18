"""The home-page feed of structured extractions read out of GCN Circulars."""

import uuid
from datetime import UTC, datetime, timedelta

import requests
import sqlalchemy as sa

from skyportal.models import DBSession, GcnEvent, GcnEventExtraction, GcnTag, User
from skyportal.tests import api, cfg


def _recent(token):
    status, data = api("GET", "internal/recent_gcn_extractions", token=token)
    assert status == 200, data
    return data["data"]


def test_recent_extractions_summarize_the_record(
    super_admin_token, public_gcn_event_extraction
):
    rows = _recent(super_admin_token)
    match = [r for r in rows if r["id"] == public_gcn_event_extraction.id]
    assert len(match) == 1, "the extraction should appear in the recent feed"

    row = match[0]
    assert row["origin"] == "test"
    assert row["circular_id"] == 12345
    # the widget renders these beneath the event they describe
    assert row["dateobs"] is not None
    assert row["summary"]["event_name"] == "GRB 260604C"
    # a record with no photometry summarizes to zero rather than failing
    assert row["summary"]["n_photometry"] == 0
    assert row["summary"]["bandpasses"] == []


def test_recent_extractions_are_readable_by_a_normal_user(
    view_only_token, public_gcn_event_extraction
):
    assert isinstance(_recent(view_only_token), list)


def test_recent_events_still_load_with_the_activity_join(
    super_admin_token, public_gcn_event_extraction
):
    """The events feed outer-joins extractions to order by activity."""
    status, data = api("GET", "internal/recent_gcn_events", token=super_admin_token)
    assert status == 200, data
    events = data["data"]
    assert isinstance(events, list)
    # an event carrying an extraction is still returned, not dropped by the join
    dateobs = {e["dateobs"] for e in events}
    assert any(
        str(public_gcn_event_extraction.dateobs).startswith(d[:19].replace("T", " "))
        or d.startswith(str(public_gcn_event_extraction.dateobs)[:19])
        for d in dateobs
    ), f"event with an extraction missing from {sorted(dateobs)[:3]}"


def test_recent_events_and_extractions_filter_by_gcn_tags(user, public_group):
    """recentGcnEvents tag keep/remove preferences filter both events and extractions."""
    now = datetime.now(UTC).replace(tzinfo=None, microsecond=0)
    ep_dateobs = now + timedelta(days=30)
    fermi_dateobs = now + timedelta(days=30, seconds=-10)
    suffix = uuid.uuid4().hex[:8]
    ep_tag = f"Einstein Probe {suffix}"
    fermi_tag = f"Fermi {suffix}"

    session = DBSession()
    orig_prefs = session.scalar(sa.select(User.preferences).where(User.id == user.id))
    ep_event = GcnEvent(dateobs=ep_dateobs, sent_by_id=user.id, groups=[public_group])
    fermi_event = GcnEvent(
        dateobs=fermi_dateobs, sent_by_id=user.id, groups=[public_group]
    )
    session.add_all([ep_event, fermi_event])
    session.flush()
    session.add_all(
        [
            GcnTag(dateobs=ep_dateobs, text=ep_tag, sent_by_id=user.id),
            GcnTag(dateobs=fermi_dateobs, text=fermi_tag, sent_by_id=user.id),
            GcnEventExtraction(
                dateobs=ep_dateobs,
                origin="test",
                circular_id=900001,
                data={"subject": "EP trigger"},
                sent_by_id=user.id,
            ),
            GcnEventExtraction(
                dateobs=fermi_dateobs,
                origin="test",
                circular_id=900002,
                data={"subject": "Fermi trigger"},
                sent_by_id=user.id,
            ),
        ]
    )
    session.commit()

    host = f"http://localhost:{cfg['ports.app']}"

    def fetch_with_prefs(prefs):
        DBSession().execute(
            sa.update(User)
            .where(User.id == user.id)
            .values(preferences={"recentGcnEvents": prefs})
        )
        DBSession().commit()
        with requests.Session() as http:
            resp = http.get(f"{host}/become_user/{user.id}")
            assert resp.status_code == 200, resp.text
            events_resp = http.get(f"{host}/api/internal/recent_gcn_events")
            ext_resp = http.get(f"{host}/api/internal/recent_gcn_extractions")
        return events_resp, ext_resp

    try:
        # Exclude Einstein Probe: Fermi remains even with maxNumEvents=1.
        events_resp, ext_resp = fetch_with_prefs(
            {"maxNumEvents": "1", "gcnTagRemove": [ep_tag]}
        )
        assert events_resp.status_code == 200, events_resp.text
        assert ext_resp.status_code == 200, ext_resp.text
        event_dates = [e["dateobs"] for e in events_resp.json()["data"]]
        ext_dates = [e["dateobs"] for e in ext_resp.json()["data"]]
        assert event_dates == [fermi_dateobs.isoformat()]
        assert ext_dates == [fermi_dateobs.isoformat()]

        # Keep only Einstein Probe: only EP appears.
        events_resp, ext_resp = fetch_with_prefs(
            {"maxNumEvents": "5", "gcnTagKeep": [ep_tag]}
        )
        assert events_resp.status_code == 200, events_resp.text
        assert ext_resp.status_code == 200, ext_resp.text
        assert [e["dateobs"] for e in events_resp.json()["data"]] == [
            ep_dateobs.isoformat()
        ]
        assert [e["dateobs"] for e in ext_resp.json()["data"]] == [
            ep_dateobs.isoformat()
        ]

        # Both keep and remove: remove takes precedence over keep.
        events_resp, ext_resp = fetch_with_prefs(
            {
                "maxNumEvents": "5",
                "gcnTagKeep": [ep_tag, fermi_tag],
                "gcnTagRemove": [ep_tag],
            }
        )
        assert events_resp.status_code == 200, events_resp.text
        assert ext_resp.status_code == 200, ext_resp.text
        assert [e["dateobs"] for e in events_resp.json()["data"]] == [
            fermi_dateobs.isoformat()
        ]
        assert [e["dateobs"] for e in ext_resp.json()["data"]] == [
            fermi_dateobs.isoformat()
        ]

        # Malformed tag preference returns 400 on both endpoints.
        events_resp, ext_resp = fetch_with_prefs(
            {"maxNumEvents": "5", "gcnTagKeep": 42}
        )
        assert events_resp.status_code == 400
        assert "gcnTagKeep" in events_resp.json()["message"]
        assert ext_resp.status_code == 400
        assert "gcnTagKeep" in ext_resp.json()["message"]
    finally:
        DBSession().rollback()
        DBSession().execute(
            sa.update(User).where(User.id == user.id).values(preferences=orig_prefs)
        )
        DBSession().execute(
            sa.delete(GcnEventExtraction).where(
                GcnEventExtraction.dateobs.in_([ep_dateobs, fermi_dateobs])
            )
        )
        DBSession().execute(
            sa.delete(GcnTag).where(GcnTag.dateobs.in_([ep_dateobs, fermi_dateobs]))
        )
        DBSession().execute(
            sa.delete(GcnEvent).where(GcnEvent.dateobs.in_([ep_dateobs, fermi_dateobs]))
        )
        DBSession().commit()
