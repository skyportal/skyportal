import re
import types
import uuid

import numpy as np
import pytest
import requests
import sqlalchemy as sa

from skyportal.models import (
    DBSession,
    Instrument,
    Obj,
    RomanPointing,
    RomanSlitlessExposure,
    init_db,
)
from skyportal.tests import api, cfg
from skyportal.tests.api_tests.spectra_misc.test_roman_slitless import (
    WFI17,
    footprint,
    mast_votable,
)
from skyportal.tests.fixtures import InstrumentFactory
from skyportal.utils import roman_coverage as rc
from skyportal.utils import roman_slitless as rs


def name(program, visit, exposure, detector, element):
    """A Roman L2 obs_id; `visit` keeps each test's names apart."""
    return (
        f"r{program:05d}{visit:014d}_{exposure:04d}_wfi{detector:02d}_{element.lower()}"
    )


def row(obs_id, t_min, exptime, ra, dec, region=None):
    element = obs_id.rsplit("_", 1)[-1].upper()
    return (obs_id, element, t_min, exptime, ra, dec, region or footprint(ra, dec))


def serve_mast(monkeypatch, rows):
    """A CAOM TAP stand-in answering each query from `rows`; returns the queries."""
    queries = []

    def post(url, data, timeout):
        query = data["QUERY"]
        queries.append(query)
        element = re.search(r"filters = '(\w+)'", query).group(1)
        start = re.search(r"t_min > ([\d.]+)", query)
        start = float(start.group(1)) if start else -np.inf
        end = re.search(r"t_min <= ([\d.]+)", query)
        end = float(end.group(1)) if end else np.inf
        answer = [r for r in rows if r[1] == element and start < r[2] <= end]
        return types.SimpleNamespace(
            content=mast_votable(answer), raise_for_status=lambda: None
        )

    monkeypatch.setattr(rc, "requests", types.SimpleNamespace(post=post))
    return queries


def import_service():
    """The service's import-time init_db() rebinds the session; undo it."""
    from services.roman_pointings import roman_pointings

    init_db(**cfg["database"])
    return roman_pointings


def settings(svc, **extra):
    return svc.load_settings(
        {"roman_pointings": {"backfill_start_mjd": 61290, **extra}}
    )


@pytest.fixture()
def visit():
    """A visit number of its own, and removal of the pointings made with it."""
    number = int(uuid.uuid4().int % 10**12)
    yield number
    DBSession().execute(
        sa.delete(RomanPointing).where(RomanPointing.obs_id.like(f"%{number:014d}_%"))
    )
    DBSession().commit()


@pytest.fixture()
def roman_source(super_admin_token):
    status, data = api(
        "POST",
        "groups",
        data={"name": f"roman-{uuid.uuid4()}"},
        token=super_admin_token,
    )
    assert status == 200
    group_id = data["data"]["id"]
    obj_id = f"roman-{uuid.uuid4().hex[:12]}"
    ra, dec = float(np.random.uniform(0, 360)), float(np.random.uniform(-60, 60))
    status, _ = api(
        "POST",
        "sources",
        data={"id": obj_id, "ra": ra, "dec": dec, "group_ids": [group_id]},
        token=super_admin_token,
    )
    assert status == 200
    yield types.SimpleNamespace(id=obj_id, ra=ra, dec=dec, group_id=group_id)
    DBSession().execute(sa.delete(Obj).where(Obj.id == obj_id))
    DBSession().commit()
    api("DELETE", f"groups/{group_id}", token=super_admin_token)


@pytest.fixture()
def roman_instrument():
    instrument = DBSession().scalar(
        sa.select(Instrument).where(sa.func.lower(Instrument.name) == "roman")
    )
    if instrument is not None:
        yield instrument
        return
    instrument = InstrumentFactory(name="ROMAN", filters=["f062", "f146", "f158"])
    yield instrument
    InstrumentFactory.teardown(instrument)


def test_one_element_per_mast_query():
    query = rc.pointing_query("F146", 61290, 61300)
    assert "FROM dbo.ObsPointing" in query
    assert "obs_collection = 'ROMAN'" in query
    assert "calib_level = 2" in query
    assert "filters = 'F146'" in query
    assert "t_min > 61290.00000 AND t_min <= 61300.00000" in query
    assert "t_min <=" not in rc.pointing_query("PRISM", 61290)
    assert "t_min >" not in rc.pointing_query("PRISM")


def test_fetch_pointings_reads_program_and_detector(monkeypatch):
    obs_id = "r0102206124001002001_0001_wfi17_prism"
    serve_mast(
        monkeypatch,
        [(obs_id, "PRISM", 61318.1646, 149.0936, 242.8592, 57.7899, WFI17)],
    )
    (pointing,) = rc.fetch_pointings("PRISM", 61318, 61319)
    assert pointing["obs_id"] == obs_id
    assert pointing["program"] == 1022
    assert pointing["detector"] == "WFI17"
    assert pointing["element"] == "PRISM"
    assert pointing["t_exptime"] == pytest.approx(149.0936)
    assert len(pointing["vertices"]) == 4
    assert rc.fetch_pointings("GRISM", 61318, 61319) == []


def test_a_span_is_queried_by_time_only_when_mast_cannot_send_it_whole():
    rows = [{"t_min": t} for t in (61280.0, 61300.0, 61320.0, 61350.0)]
    asked = []

    def fetch(element, lo, hi):
        asked.append((lo, hi))
        if lo is None or hi - lo > 25:
            raise rs.Truncated("MAST TAP query truncated at 3 rows")
        return [r for r in rows if lo < r["t_min"] <= hi]

    found = rc.fetch_span("F146", 61290, 61390, fetch=fetch)
    assert [r["t_min"] for r in found] == [61300.0, 61320.0, 61350.0]
    # The whole element, then halves of the span down to 25 days.
    assert asked[0] == (None, None)
    assert len(asked) == 7

    asked.clear()
    whole = rc.fetch_span("F146", 61310, 61340, fetch=lambda e, lo, hi: rows)
    assert [r["t_min"] for r in whole] == [61320.0]

    def gateway(status):
        def fetch(element, lo, hi):
            if lo is None:
                response = types.SimpleNamespace(status_code=status)
                raise requests.HTTPError(f"{status}", response=response)
            return [r for r in rows if lo < r["t_min"] <= hi]

        return fetch

    assert len(rc.fetch_span("F146", 61290, 61390, fetch=gateway(504))) == 3
    with pytest.raises(requests.HTTPError, match="400"):
        rc.fetch_span("F146", 61290, 61390, fetch=gateway(400))

    def always_truncated(element, lo, hi):
        raise rs.Truncated("MAST TAP query truncated at 3 rows")

    with pytest.raises(rs.Truncated):
        rc.fetch_span("F146", 61290, 61292, fetch=always_truncated)


def test_elements_take_names_and_shorthands():
    assert rc.parse_elements(None) == list(rc.ELEMENTS)
    assert rc.parse_elements(["imaging"]) == list(rc.IMAGING)
    assert rc.parse_elements(["slitless,f146"]) == ["F146", "PRISM", "GRISM"]
    assert rc.parse_elements(["prism", "F062"]) == ["F062", "PRISM"]
    with pytest.raises(ValueError, match="Unknown Roman WFI element 'W146'"):
        rc.parse_elements(["W146"])


def test_search_box_holds_every_covering_footprint_centre():
    dec_min, dec_max, ra_ranges = rc.search_box(359.99, 10.0)
    assert dec_min == pytest.approx(9.88) and dec_max == pytest.approx(10.12)
    (lo, hi), (lo2, hi2) = ra_ranges
    assert lo < 359.9 and hi == 360 and lo2 == 0 and 0.1 < hi2 < 0.2
    assert rc.search_box(10.0, 89.5)[2] is None


def test_coverage_splits_visits_and_templates():
    ra, dec = 150.0, 2.0
    pointings = [
        {
            "obs_id": name(1043, 1, k, 3, "F146"),
            "program": 1043,
            "element": "F146",
            "detector": "WFI03",
            "t_min": t_min,
            "t_exptime": 60.0,
            "vertices": [
                [150.06, 2.06],
                [150.06, 1.94],
                [149.94, 1.94],
                [149.94, 2.06],
            ],
        }
        for k, t_min in enumerate([61311.1, 61311.2, 61312.1, 61320.0, 61330.0])
    ]
    elsewhere = {
        **pointings[0],
        "obs_id": "elsewhere",
        "vertices": [[1, 1], [1, 0], [0, 0], [0, 1]],
    }
    out = rc.coverage([*pointings, elsewhere], ra, dec)
    f146 = out["F146"]
    assert f146["count"] == 5 and f146["kind"] == "imaging"
    assert [v["count"] for v in f146["visits"]] == [3, 1, 1]
    assert f146["exposures"][0]["data_url"] == (
        f"{rc.RETRIEVE_URL}?product_name={pointings[0]['obs_id']}_cal.asdf"
    )
    templates = rc.coverage(pointings, ra, dec, before=61315)["F146"]
    science = rc.coverage(pointings, ra, dec, after=61315)["F146"]
    assert (templates["count"], science["count"]) == (3, 2)
    assert (
        rc.coverage(pointings, ra, dec, max_exposures=2)["F146"]["exposures"][0][
            "t_min"
        ]
        == 61320.0
    )
    assert rc.coverage(pointings, ra, dec, elements=("PRISM",)) == {}
    bad = rc.coverage(pointings, ra, dec, exclude_mjd_ranges=[[61311.0, 61311.5]])
    assert bad["F146"]["count"] == 3
    assert len(bad["F146"]["excluded"]) == 2


def test_service_backfills_then_follows_mast(monkeypatch, visit):
    svc = import_service()
    a = name(1043, visit, 1, 3, "F146")
    b = name(1043, visit, 2, 3, "F146")
    c = name(1022, visit, 1, 4, "PRISM")
    rows = [
        row(a, 61311.10, 60.0, 290.0, 46.0),
        row(b, 61340.20, 60.0, 290.0, 46.0),
        row(c, 61318.16, 149.1, 290.0, 46.0),
        # MAST lists some exposures twice.
        row(c, 61318.16, 149.1, 290.0, 46.0),
    ]
    queries = serve_mast(monkeypatch, rows)
    assert svc.poll_once(settings(svc), backfill=True, now_mjd=61345) == 0
    # One query per element, naming no time range.
    assert len(queries) == len(rc.ELEMENTS)
    assert not any("t_min >" in q for q in queries)
    DBSession().expire_all()
    stored = {
        p.obs_id: p
        for p in DBSession().scalars(
            sa.select(RomanPointing).where(RomanPointing.obs_id.in_([a, b, c]))
        )
    }
    assert set(stored) == {a, b, c}
    assert (stored[c].program, stored[c].detector, stored[c].element) == (
        1022,
        "WFI04",
        "PRISM",
    )

    # A later pass writes only exposures inside the look-back, and rewrites a
    # footprint MAST moved there.
    rows[0] = row(a, 61311.10, 60.0, 290.1, 46.0)
    rows[1] = row(b, 61340.20, 60.0, 290.1, 46.0)
    assert svc.poll_once(settings(svc, look_back_days=15), now_mjd=61345) == 0
    DBSession().expire_all()
    ra = dict(
        DBSession()
        .execute(
            sa.select(RomanPointing.obs_id, RomanPointing.s_ra).where(
                RomanPointing.obs_id.in_([a, b])
            )
        )
        .all()
    )
    assert ra[a] == pytest.approx(290.0) and ra[b] == pytest.approx(290.1)
    assert svc.ingest(settings(svc), 61290, 61346)[0] == 1
    assert svc.ingest(settings(svc), 61290, 61346)[0] == 0


def test_an_element_mast_cannot_serve_is_reported(monkeypatch, visit):
    svc = import_service()

    def post(url, data, timeout):
        raise OSError("gateway timeout")

    monkeypatch.setattr(rc, "requests", types.SimpleNamespace(post=post))
    assert svc.poll_once(settings(svc, elements=["F146", "PRISM"]), now_mjd=61300) == 2


def coverage(obj_id, token, **params):
    status, data = api(
        "GET", f"sources/{obj_id}/roman_coverage", params=params, token=token
    )
    assert status == 200, data
    return data["data"]


def test_coverage_of_a_source(
    monkeypatch,
    visit,
    roman_source,
    roman_instrument,
    super_admin_token,
    view_only_token,
):
    svc = import_service()
    ra, dec = roman_source.ra, roman_source.dec
    templates = [name(1043, visit, k, 3, "F146") for k in (1, 2)]
    science = [name(1043, visit, k, 5, "F146") for k in (3, 4, 5)]
    prism = name(1022, visit, 1, 4, "PRISM")
    grism = name(1022, visit, 2, 4, "GRISM")
    bad_wcs = name(1022, visit, 3, 5, "GRISM")
    off_source = name(1043, visit, 6, 7, "F146")
    rows = [
        row(templates[0], 61311.10, 60.0, ra, dec),
        row(templates[1], 61311.30, 60.0, ra, dec),
        *(row(o, 61320.0 + 2 * k, 60.0, ra, dec) for k, o in enumerate(science)),
        row(prism, 61318.16, 149.1, ra, dec),
        row(grism, 61318.08, 149.1, ra, dec),
        row(bad_wcs, 61304.39, 149.1, ra, dec),
        row(off_source, 61320.0, 60.0, ra, dec + 0.2),
    ]
    serve_mast(monkeypatch, rows)
    assert svc.poll_once(settings(svc), backfill=True, now_mjd=61345) == 0

    DBSession().add(
        RomanSlitlessExposure(
            obs_id=prism,
            obj_id=roman_source.id,
            element="PRISM",
            mjd=61318.17,
            status="refused",
            message="extract: doubled traces",
            attempts=0,
        )
    )
    DBSession().commit()
    status, _ = api(
        "POST",
        "photometry",
        data={
            "obj_id": roman_source.id,
            "instrument_id": roman_instrument.id,
            "mjd": [61320.0, 61321.0, 61311.1],
            "flux": [50.0, 1.0, 40.0],
            "fluxerr": [1.0, 1.0, 1.0],
            "zp": [23.9, 23.9, 23.9],
            "magsys": "ab",
            "filter": "f146",
            "origin": ["fp", "fp", None],
            "group_ids": [roman_source.group_id],
        },
        token=super_admin_token,
    )
    assert status == 200

    data = coverage(roman_source.id, super_admin_token)
    assert data["covered"] is True
    assert data["pointings"]["latest_mjd"] >= 61320.0
    elements = data["elements"]
    assert set(elements) == {"F146", "PRISM", "GRISM"}
    f146 = elements["F146"]
    assert f146["count"] == 5
    assert f146["detectors"] == ["WFI03", "WFI05"]
    assert f146["programs"] == [1043]
    assert [v["count"] for v in f146["visits"]] == [2, 1, 1, 1]
    assert [e["obs_id"] for e in f146["exposures"]] == templates + science
    first = f146["exposures"][0]
    assert first["data_url"].endswith(f"product_name={templates[0]}_cal.asdf")
    assert first["mjd"] == pytest.approx(61311.10 + 30 / 86400, abs=1e-6)
    assert off_source not in str(data)
    assert elements["GRISM"]["count"] == 1
    assert elements["GRISM"]["excluded"] == [
        {
            "obs_id": bad_wcs,
            "mjd": pytest.approx(61304.39, abs=1e-3),
            "reason": rc.EXCLUDED_REASON,
        }
    ]

    (refused,) = data["done"]["slitless"]["exposures"]
    assert (refused["obs_id"], refused["status"]) == (prism, "refused")
    assert refused["message"] == "extract: doubled traces"
    phot = data["done"]["imaging"]["photometry"]["f146"]
    assert (phot["count"], phot["detections"], phot["forced"]) == (3, 2, 2)
    assert (phot["mjd_min"], phot["mjd_max"]) == (61311.1, 61321.0)

    # Template and science frames for difference imaging.
    before = coverage(
        roman_source.id, super_admin_token, elements="imaging", before=61315
    )
    after = coverage(
        roman_source.id, super_admin_token, elements="imaging", after=61315
    )
    assert [e["obs_id"] for e in before["elements"]["F146"]["exposures"]] == templates
    assert [e["obs_id"] for e in after["elements"]["F146"]["exposures"]] == science
    assert set(before["elements"]) == {"F146"}
    assert before["done"]["slitless"]["exposures"] == []

    # Photometry is counted only where the caller may see it.
    outsider = coverage(roman_source.id, view_only_token)
    assert outsider["elements"]["F146"]["count"] == 5
    assert outsider["done"]["imaging"]["photometry"] == {}

    newest = coverage(
        roman_source.id, super_admin_token, elements="F146", maxExposuresPerElement=1
    )
    assert newest["elements"]["F146"]["count"] == 5
    assert [e["obs_id"] for e in newest["elements"]["F146"]["exposures"]] == science[
        -1:
    ]

    window = coverage(roman_source.id, super_admin_token, startMJD=61318, endMJD=61319)
    assert set(window["elements"]) == {"PRISM", "GRISM"}


def test_coverage_of_an_unknown_source(super_admin_token):
    status, data = api(
        "GET", "sources/not-a-source/roman_coverage", token=super_admin_token
    )
    assert status == 404, data


def test_coverage_rejects_bad_parameters(roman_source, super_admin_token):
    for params in (
        {"elements": "W146"},
        {"before": "soon"},
        {"maxExposuresPerElement": -1},
    ):
        status, data = api(
            "GET",
            f"sources/{roman_source.id}/roman_coverage",
            params=params,
            token=super_admin_token,
        )
        assert status == 400, params


def test_slitless_rows_are_read_with_their_source(roman_source, user):
    """Readable by whoever can read the Obj, not only by system admins."""
    DBSession().add(
        RomanSlitlessExposure(
            obs_id="r0102206124001002001_0001_wfi17_prism",
            obj_id=roman_source.id,
            element="PRISM",
            mjd=61318.17,
            status="pending",
            attempts=0,
        )
    )
    DBSession().commit()
    assert (
        DBSession().scalar(Obj.select(user).where(Obj.id == roman_source.id))
        is not None
    )
    rows = (
        DBSession()
        .scalars(
            RomanSlitlessExposure.select(user).where(
                RomanSlitlessExposure.obj_id == roman_source.id
            )
        )
        .all()
    )
    assert [r.obs_id for r in rows] == ["r0102206124001002001_0001_wfi17_prism"]
