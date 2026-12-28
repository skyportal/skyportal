"""Unit tests for query_skymap dispatch in GCN crossmatch (no DB required)."""

import asyncio
from datetime import datetime
from types import SimpleNamespace

from astropy.time import Time

import skyportal.utils.gcn_crossmatch as xm


class _FakeSession:
    async def scalar(self, *args, **kwargs):
        return None

    async def get(self, *args, **kwargs):
        return None

    async def commit(self):
        return None

    async def rollback(self):
        return None


def _make_objects(broker_cls, survey="LSST", dateobs=None):
    dateobs = dateobs or datetime(2026, 12, 26, 12, 0, 0)
    stream = SimpleNamespace(
        altdata={"collection": f"{survey}_alerts", "selector": [1]}
    )
    broker = SimpleNamespace(
        id=1,
        name="Fink LSST",
        active=True,
        altdata={"survey": survey},
        broker_class=broker_cls,
    )
    filter_ = SimpleNamespace(
        id=7,
        name="Fink GW",
        group_id=3,
        broker=broker,
        stream=stream,
        altdata={"gcn_crossmatch": {"enabled": True}},
    )
    event = SimpleNamespace(
        id=11,
        dateobs=dateobs,
        trigger_id="S261226a",
        aliases=["IGWN#S261226a"],
        groups=[SimpleNamespace(id=3)],
    )
    localization = SimpleNamespace(
        id=19,
        localization_name="bayestar.multiorder.fits",
        dateobs=dateobs,
        uniq=[4, 5, 6, 7],
        probdensity=[0.25, 0.25, 0.25, 0.25],
    )
    state = SimpleNamespace(
        id=23,
        status="pending",
        last_alert_jd=None,
        last_queried=None,
        archival_done=False,
        error=None,
    )
    user = SimpleNamespace(id=1)
    return user, event, localization, filter_, state


def test_wide_localization_dispatches_to_query_skymap(monkeypatch):
    """When a localization exceeds max_radius_deg, a broker implementing
    query_skymap is queried directly instead of being skipped."""
    calls = []

    class _SkymapBroker:
        max_cone_radius_deg = float("inf")

        @classmethod
        def implements(cls):
            return {"query_alerts": True, "query_skymap": True}

        @staticmethod
        def query_skymap(broker, session, localization, **kwargs):
            calls.append((localization, kwargs))
            return []

        @staticmethod
        def query_alerts(*args, **kwargs):
            raise AssertionError("cone query_alerts should not be called for wide maps")

    async def fake_load_skymap(session, localization):
        return None

    async def fake_credible_levels(session, localization, positions, cumprob=0.9):
        return {}

    monkeypatch.setattr(xm, "load_skymap", fake_load_skymap)
    monkeypatch.setattr(
        xm, "search_cone", lambda loc, credible_level=90: (10.0, -20.0, 15.0)
    )
    monkeypatch.setattr(xm, "credible_levels_in_localization", fake_credible_levels)

    user, event, loc, filt, state = _make_objects(_SkymapBroker, survey="LSST")
    matched = asyncio.run(
        xm.process_event_filter(
            _FakeSession(),
            user,
            event,
            loc,
            filt,
            state,
            config={"max_radius_deg": 5.0, "credible_level": 90, "cumprob": 0.9},
        )
    )
    assert matched == 0
    assert state.status != "skipped"
    assert len(calls) == 1
    called_loc, kwargs = calls[0]
    assert called_loc is loc
    assert kwargs["credible_level"] == 0.9
    assert kwargs["survey"] == "LSST"
    assert kwargs["graceid"] == "S261226a"
    assert kwargs["event_jd"] == float(Time(event.dateobs).jd)
    assert kwargs["jd_start"] < kwargs["jd_end"]


def test_event_graceid_extraction():
    assert (
        xm._event_graceid(SimpleNamespace(aliases=["IGWN#S261226a"], trigger_id="999"))
        == "S261226a"
    )
    assert (
        xm._event_graceid(SimpleNamespace(aliases=[], trigger_id="MS261226a"))
        == "MS261226a"
    )
    assert (
        xm._event_graceid(
            SimpleNamespace(aliases=["FERMI#bn261219613"], trigger_id="bn261219613")
        )
        is None
    )


def test_query_broker_skymap_normalizes_percentage_and_forwards_graceid(monkeypatch):
    import skyportal.handlers.api.broker as broker_handler

    captured = []

    class _FakeBrokerCls:
        @staticmethod
        def query_skymap(broker, session, localization, **kwargs):
            captured.append((localization, kwargs))
            return [{"objectId": "ZTF26abc"}]

    dateobs = datetime(2026, 12, 26, 12, 0, 0)
    event = SimpleNamespace(
        dateobs=dateobs, aliases=["IGWN#S261226a"], trigger_id="S261226a"
    )
    loc = SimpleNamespace(dateobs=dateobs, localization_name="bayestar.fits")
    broker = SimpleNamespace(id=5, name="Fink", broker_class=_FakeBrokerCls)

    class _Session:
        def __init__(self):
            self._calls = 0

        def scalar(self, stmt):
            self._calls += 1
            return event if self._calls == 1 else loc

    monkeypatch.setattr(broker_handler, "alert_permissions", lambda a, s: {"LSST": [1]})
    monkeypatch.setattr(broker_handler, "own_upstream_token", lambda s, b, u: {})

    class _FakeSelect:
        def where(self, *args, **kwargs):
            return self

        def order_by(self, *args, **kwargs):
            return self

    monkeypatch.setattr(
        broker_handler.GcnEvent, "select", classmethod(lambda cls, a: _FakeSelect())
    )
    monkeypatch.setattr(
        broker_handler.Localization,
        "select",
        classmethod(lambda cls, a, options=None: _FakeSelect()),
    )

    rows = broker_handler.query_broker_skymap(
        broker,
        _Session(),
        SimpleNamespace(),
        1,
        {"dateobs": "2026-12-26T12:00:00", "credible_level": 90, "survey": "LSST"},
    )
    assert rows == [{"objectId": "ZTF26abc"}]
    called_loc, kwargs = captured[0]
    assert called_loc is loc
    assert kwargs["credible_level"] == 0.9
    assert kwargs["graceid"] == "S261226a"
    assert kwargs["survey"] == "LSST"
    assert kwargs["permissions"] == {"LSST": [1]}
    assert kwargs["event_jd"] == float(Time(dateobs).jd)


def test_wide_localization_still_respects_skip_radius_for_query_skymap(monkeypatch):
    """A configured skip_radius_deg skips wide maps even for query_skymap brokers."""
    called = False

    class _SkymapBroker:
        max_cone_radius_deg = float("inf")

        @classmethod
        def implements(cls):
            return {"query_alerts": True, "query_skymap": True}

        @staticmethod
        def query_skymap(*args, **kwargs):
            nonlocal called
            called = True
            return []

    async def fake_load_skymap(session, localization):
        return None

    monkeypatch.setattr(xm, "load_skymap", fake_load_skymap)
    monkeypatch.setattr(
        xm, "search_cone", lambda loc, credible_level=90: (10.0, -20.0, 25.0)
    )

    user, event, loc, filt, state = _make_objects(_SkymapBroker, survey="ZTF")
    asyncio.run(
        xm.process_event_filter(
            _FakeSession(),
            user,
            event,
            loc,
            filt,
            state,
            config={"max_radius_deg": 5.0, "skip_radius_deg": 10.0},
        )
    )
    assert state.status == "skipped"
    assert not called


def test_wide_localization_skips_broker_without_moc_or_query_skymap(monkeypatch):
    """Providers without Mongo pipelines or query_skymap are still skipped."""

    class _ConeOnlyBroker:
        max_cone_radius_deg = float("inf")

        @classmethod
        def implements(cls):
            return {"query_alerts": True}

    async def fake_load_skymap(session, localization):
        return None

    monkeypatch.setattr(xm, "load_skymap", fake_load_skymap)
    monkeypatch.setattr(
        xm, "search_cone", lambda loc, credible_level=90: (10.0, -20.0, 15.0)
    )

    user, event, loc, filt, state = _make_objects(_ConeOnlyBroker, survey="ZTF")
    asyncio.run(
        xm.process_event_filter(
            _FakeSession(),
            user,
            event,
            loc,
            filt,
            state,
            config={"max_radius_deg": 5.0},
        )
    )
    assert state.status == "skipped"
