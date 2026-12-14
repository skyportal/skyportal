"""BOOM emits cross-survey matches (``survey_matches``) on a passing alert — e.g. a
ZTF result carrying the alert's LSST counterpart. Ingestion must create the
counterpart Obj and link it to the primary via a SuperObj (the "same physical
object" grouping). These tests cover ``_ingest_survey_matches``."""

import asyncio
import random
import string
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
import sqlalchemy as sa

from baselayer.app import models as baselayer_models
from skyportal.broker_apis.boom import _ingest_survey_matches
from skyportal.models import (
    DBSession,
    Instrument,
    Obj,
    ObjToSuperObj,
    SuperObj,
    User,
)
from skyportal.tests.fixtures import InstrumentFactory


@pytest.fixture()
def survey_instruments():
    """The match ingest looks up the survey instrument by name; ensure both the
    primary (ZTF) and counterpart (LSST) instruments exist."""
    created = []
    for name in ("ZTF", "LSST"):
        if (
            DBSession().scalar(sa.select(Instrument).where(Instrument.name == name))
            is None
        ):
            created.append(InstrumentFactory(name=name))
    DBSession().commit()
    yield
    for instrument in created:
        InstrumentFactory.teardown(instrument)


def _make_obj(obj_id, ra=10.0, dec=20.0):
    DBSession().add(Obj(id=obj_id, ra=ra, dec=dec, ra_dis=ra, dec_dis=dec))
    DBSession().commit()


def _cleanup(obj_ids):
    """Delete the test objs; ObjToSuperObj rows cascade, then drop orphan SuperObjs."""
    session = DBSession()
    super_ids = set(
        session.scalars(
            sa.select(ObjToSuperObj.super_obj_id).where(
                ObjToSuperObj.obj_id.in_(obj_ids)
            )
        ).all()
    )
    session.execute(sa.delete(Obj).where(Obj.id.in_(obj_ids)))
    if super_ids:
        session.execute(sa.delete(SuperObj).where(SuperObj.id.in_(super_ids)))
    session.commit()


def _record(lsst_id, ra=10.0, dec=20.0):
    return {
        "survey_matches": {
            "ztf": None,
            "lsst": {
                "objectId": lsst_id,
                "ra": ra,
                "dec": dec,
                "photometry": [
                    {
                        "jd": 2461232.5,
                        "band": "lssti",
                        "flux": 7400.0,
                        "flux_err": 322.0,
                        "ra": ra,
                        "dec": dec,
                        "programid": 1,
                    }
                ],
            },
        }
    }


def _ingest_matches(record, main_obj_id, main_survey, user_id, broker=None):
    # broker=None skips the (best-effort) cutout-thumbnail fetch, keeping these
    # tests to the obj + photometry + SuperObj behavior.
    async def _run():
        async with baselayer_models.async_plain_session_factory() as session:
            user = await session.get(User, user_id)
            await _ingest_survey_matches(
                broker, record, main_obj_id, main_survey, session, user
            )

    asyncio.run(_run())


def _links(obj_ids):
    stmt = sa.select(ObjToSuperObj.obj_id, ObjToSuperObj.super_obj_id).where(
        ObjToSuperObj.obj_id.in_(obj_ids)
    )
    return DBSession().execute(stmt).all()


def test_survey_match_creates_counterpart_obj_and_super_obj(
    super_admin_user, survey_instruments
):
    """A ZTF alert's LSST ``survey_matches`` entry creates the LSST Obj and a
    SuperObj linking the two — the cross-survey association surfaced on the source."""
    main_id = f"ZTF{uuid.uuid4().hex[:10]}"
    lsst_id = str(uuid.uuid4().int)[:18]
    _make_obj(main_id)
    try:
        _ingest_matches(_record(lsst_id), main_id, "ZTF", super_admin_user.id)
        DBSession().expire_all()

        lsst_obj = DBSession().scalar(sa.select(Obj).where(Obj.id == lsst_id))
        assert lsst_obj is not None, "LSST counterpart obj was not created"
        assert lsst_obj.origin == "LSST"

        super_obj = DBSession().scalar(
            sa.select(SuperObj)
            .join(ObjToSuperObj)
            .where(ObjToSuperObj.obj_id == main_id)
        )
        assert super_obj is not None, "SuperObj linking primary + match not created"
        linked = set(
            DBSession()
            .scalars(
                sa.select(ObjToSuperObj.obj_id).where(
                    ObjToSuperObj.super_obj_id == super_obj.id
                )
            )
            .all()
        )
        assert linked == {main_id, lsst_id}
    finally:
        _cleanup([main_id, lsst_id])


def test_survey_match_ingest_is_idempotent(super_admin_user, survey_instruments):
    """Re-ingesting the same match must not create a second SuperObj or duplicate
    the link (associate_super_obj adds only not-yet-linked matches)."""
    main_id = f"ZTF{uuid.uuid4().hex[:10]}"
    lsst_id = str(uuid.uuid4().int)[:18]
    _make_obj(main_id)
    try:
        _ingest_matches(_record(lsst_id), main_id, "ZTF", super_admin_user.id)
        _ingest_matches(_record(lsst_id), main_id, "ZTF", super_admin_user.id)
        DBSession().expire_all()

        super_ids = set(
            DBSession()
            .scalars(
                sa.select(ObjToSuperObj.super_obj_id).where(
                    ObjToSuperObj.obj_id == main_id
                )
            )
            .all()
        )
        assert len(super_ids) == 1, "re-ingest created a duplicate SuperObj"
        links = (
            DBSession()
            .scalars(
                sa.select(ObjToSuperObj.obj_id).where(
                    ObjToSuperObj.super_obj_id == super_ids.pop()
                )
            )
            .all()
        )
        assert sorted(links) == sorted({main_id, lsst_id}), "links not deduped"
    finally:
        _cleanup([main_id, lsst_id])


def test_counterpart_cutouts_are_dated_by_their_alert(
    monkeypatch, super_admin_user, survey_instruments
):
    """BOOM returns a counterpart's cutouts with the jd of the alert they come from,
    which the thumbnails are dated with."""
    from skyportal.broker_apis import _thumbnails, boom

    main_id = f"ZTF{uuid.uuid4().hex[:10]}"
    lsst_id = str(uuid.uuid4().int)[:18]
    record = _record(lsst_id)
    posted = []

    async def fake_add_thumbnails(obj_id, cutouts, survey, session, user_id=1, jd=None):
        posted.append((obj_id, survey, jd))

    monkeypatch.setattr(
        boom,
        "_request",
        lambda broker, method, path, **kw: {
            "candid": 41,
            "jd": 2461230.5,
            "cutoutScience": b"fits",
        },
    )
    monkeypatch.setattr(_thumbnails, "add_thumbnails", fake_add_thumbnails)
    _make_obj(main_id)
    try:
        _ingest_matches(record, main_id, "ZTF", super_admin_user.id, broker=object())
        assert posted == [(lsst_id, "LSST", 2461230.5)]
    finally:
        _cleanup([main_id, lsst_id])


def test_survey_matches_merge_into_one_super_obj(super_admin_user, survey_instruments):
    ztf_ids = [f"ZTF{uuid.uuid4().hex[:10]}" for _ in range(3)]
    lsst_ids = [str(uuid.uuid4().int)[:18] for _ in range(2)]
    for ztf_id in ztf_ids:
        _make_obj(ztf_id)
    try:
        _ingest_matches(_record(lsst_ids[0]), ztf_ids[0], "ZTF", super_admin_user.id)
        _ingest_matches(_record(lsst_ids[0]), ztf_ids[1], "ZTF", super_admin_user.id)
        _ingest_matches(_record(lsst_ids[1]), ztf_ids[2], "ZTF", super_admin_user.id)
        _ingest_matches(_record(lsst_ids[1]), ztf_ids[0], "ZTF", super_admin_user.id)

        links = _links(ztf_ids + lsst_ids)
        assert sorted(o for o, _ in links) == sorted(ztf_ids + lsst_ids)
        assert len({s for _, s in links}) == 1
    finally:
        _cleanup(ztf_ids + lsst_ids)


def test_survey_match_leaves_a_named_super_obj_alone(
    super_admin_user, survey_instruments
):
    main_id = f"ZTF{uuid.uuid4().hex[:10]}"
    lsst_id = str(uuid.uuid4().int)[:18]
    _make_obj(main_id)
    named = SuperObj(
        name=f"AT{uuid.uuid4().hex[:8]}",
        objs=[DBSession().scalar(sa.select(Obj).where(Obj.id == main_id))],
    )
    DBSession().add(named)
    DBSession().commit()
    named_id = named.id
    try:
        _ingest_matches(_record(lsst_id), main_id, "ZTF", super_admin_user.id)

        links = _links([main_id, lsst_id])
        assert [o for o, s in links if s == named_id] == [main_id]
        assert len({s for _, s in links}) == 2
    finally:
        _cleanup([main_id, lsst_id])


def test_concurrent_survey_matches_share_one_super_obj(
    monkeypatch, super_admin_user, survey_instruments
):
    from skyportal.broker_apis import _save

    associate = _save.associate_super_obj

    async def slow_associate(*args):
        await associate(*args)
        await asyncio.sleep(2)

    monkeypatch.setattr(_save, "associate_super_obj", slow_associate)
    main_id = f"ZTF{uuid.uuid4().hex[:10]}"
    lsst_id = str(uuid.uuid4().int)[:18]
    _make_obj(main_id)
    try:
        with ThreadPoolExecutor(2) as pool:
            args = (_record(lsst_id), main_id, "ZTF", super_admin_user.id)
            first = pool.submit(_ingest_matches, *args)
            time.sleep(1)
            second = pool.submit(_ingest_matches, *args)
            first.result()
            second.result()

        links = _links([main_id, lsst_id])
        assert sorted(o for o, _ in links) == sorted([main_id, lsst_id])
        assert len({s for _, s in links}) == 1
    finally:
        _cleanup([main_id, lsst_id])


def test_saved_obj_is_linked_to_its_position_counterparts(
    monkeypatch, super_admin_user, survey_instruments
):
    from types import SimpleNamespace

    from skyportal.broker_apis import boom

    main_id, near_id, far_id = (
        "ZTF26" + "".join(random.choices(string.ascii_lowercase, k=7)) for _ in range(3)
    )
    tns_id = f"2026{uuid.uuid4().hex[:10]}"
    lsst_id, other_lsst_id = (str(uuid.uuid4().int)[:18] for _ in range(2))
    _make_obj(main_id)
    _make_obj(near_id, dec=20.0 + 0.5 / 3600)
    _make_obj(far_id, dec=20.0 + 1.5 / 3600)
    _make_obj(tns_id, dec=20.0 + 1.5 / 3600)
    photometry = _record(lsst_id)["survey_matches"]["lsst"]["photometry"]
    data = {
        "objectId": lsst_id,
        "candidate": {"ra": 10.0, "dec": 20.0},
        "prv_candidates": boom._boom_photometry_to_prv(photometry),
        "fp_hists": boom._boom_photometry_to_prv(photometry, forced=True),
    }
    fetched, radii = [], {}
    monkeypatch.setattr(
        boom.BOOMBROKER,
        "query_alerts",
        lambda broker, session, survey, **kw: (
            radii.__setitem__(survey, kw["radius"])
            or {
                "LSST": [
                    {
                        "objectId": other_lsst_id,
                        "candidate": {"ra": 10.0, "dec": 20.0 + 0.6 / 3600},
                    },
                    {
                        "objectId": lsst_id,
                        "candidate": {"ra": 10.0, "dec": 20.0 + 0.2 / 3600},
                    },
                ],
            }[survey]
        ),
    )
    monkeypatch.setattr(
        boom.BOOMBROKER,
        "get_alert",
        lambda broker, obj_id, session, **kw: fetched.append(obj_id) or data,
    )
    monkeypatch.setattr(boom, "_request", lambda *args, **kwargs: None)
    brokers = [SimpleNamespace(altdata={"surveys": ["ZTF", "LSST"]})]

    async def _run():
        async with baselayer_models.async_plain_session_factory() as session:
            user = await session.get(User, super_admin_user.id)
            return await boom.link_position_counterparts(
                main_id, brokers, session, user
            )

    try:
        assert asyncio.run(_run()) == {tns_id, lsst_id}
        assert fetched == [lsst_id]
        assert radii == {"LSST": 1.0}
        links = _links([main_id, near_id, far_id, tns_id, lsst_id, other_lsst_id])
        assert sorted(o for o, _ in links) == sorted([main_id, tns_id, lsst_id])
        assert len({s for _, s in links}) == 1
    finally:
        _cleanup([main_id, near_id, far_id, tns_id, lsst_id, other_lsst_id])


def _roman_ids():
    digits = "".join(random.choices(string.digits, k=13))
    rapid = f"Roman-J{digits[:6]}.{digits[6:8]}+0{digits[8:13]}.0"
    return (
        rapid,
        f"ROMAN-{uuid.uuid4().int % 10**19}",
        f"ROMAN-{uuid.uuid4().int % 10**19}",
    )


def test_space_based_conflicts_only_pairs_resolved_space_objs():
    from skyportal.broker_apis._save import space_based_conflicts

    rapid, roman, other_roman = _roman_ids()
    positions = {
        rapid: (10.0, 20.0),
        roman: (10.0, 20.0 + 0.01 / 3600),
        other_roman: (10.0, 20.0 + 0.82 / 3600),
        "171303966822367259": (10.0, 20.0 + 0.73 / 3600),
    }
    conflicts = space_based_conflicts({rapid, roman}, set(positions), positions)
    assert sorted((a, b) for a, b, _ in conflicts) == sorted(
        [(rapid, other_roman), (roman, other_roman)]
    )


def test_super_obj_merge_keeps_resolved_roman_objs_apart(super_admin_user):
    """A ground-based obj linked to one Roman obj must not pull a neighbouring
    Roman obj, which Roman resolves, into another's SuperObj."""
    from skyportal.broker_apis._save import associate_super_obj

    rapid, roman, other_roman = _roman_ids()
    lsst_id = str(uuid.uuid4().int)[:18]
    _make_obj(rapid)
    _make_obj(roman, dec=20.0 + 0.01 / 3600)
    _make_obj(other_roman, dec=20.0 + 0.82 / 3600)
    _make_obj(lsst_id, dec=20.0 + 0.73 / 3600)

    async def _associate(obj_id, others):
        async with baselayer_models.async_plain_session_factory() as session:
            await associate_super_obj(session, obj_id, others)
            await session.commit()

    try:
        asyncio.run(_associate(lsst_id, {other_roman}))
        asyncio.run(_associate(rapid, {roman, lsst_id}))
        links = dict(_links([rapid, roman, other_roman, lsst_id]))
        assert links[rapid] == links[roman]
        assert links[lsst_id] == links[other_roman] != links[rapid]
    finally:
        _cleanup([rapid, roman, other_roman, lsst_id])


def test_rapid_roman_obj_links_only_unresolved_counterparts(super_admin_user):
    from skyportal.broker_apis import boom

    rapid, roman, _ = _roman_ids()
    lsst_id = str(uuid.uuid4().int)[:18]
    ztf_id = "ZTF26" + "".join(random.choices(string.ascii_lowercase, k=7))
    _make_obj(rapid)
    _make_obj(roman, dec=20.0 + 0.5 / 3600)
    _make_obj(lsst_id, dec=20.0 + 0.7 / 3600)
    _make_obj(ztf_id, dec=20.0 - 1.5 / 3600)

    async def _run():
        async with baselayer_models.async_plain_session_factory() as session:
            user = await session.get(User, super_admin_user.id)
            return await boom.link_position_counterparts(rapid, [], session, user)

    try:
        # The ROMAN obj is resolved at 0.5", and ZTF matches within Roman's 1",
        # not the 2" of an unknown survey.
        assert asyncio.run(_run()) == {lsst_id}
    finally:
        _cleanup([rapid, roman, lsst_id, ztf_id])
