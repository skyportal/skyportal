import sys
import time
import types
import uuid

import numpy as np
import pytest
import sqlalchemy as sa
from astropy.coordinates import SkyCoord
from astropy.time import Time

from skyportal.models import (
    AnalysisService,
    Comment,
    DBSession,
    Obj,
    ObjAnalysis,
    RomanSlitlessExposure,
    Spectrum,
    init_db,
)
from skyportal.tests import api, cfg
from skyportal.utils import roman_slitless as rs

# A MAST CAOM TAP response, trimmed to the columns the service asks for.
MAST_HEADER = """<?xml version="1.0" encoding="utf-8"?>
<!-- Produced with MAST VOTable encoder version 1.0 -->
<VOTABLE version="1.4" xmlns="http://www.ivoa.net/xml/VOTable/v1.3" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" xsi:schemaLocation="http://www.ivoa.net/xml/VOTable/v1.3 http://www.ivoa.net/xml/VOTable/v1.3">
<RESOURCE type="results">
<INFO name="QUERY_STATUS" value="OK"/>
<INFO name="QUERY" value="SELECT obs_id, filters, t_min, t_exptime, s_ra, s_dec, s_region FROM dbo.ObsPointing"/>
<TABLE>
<FIELD name="obs_id" datatype="char" arraysize="*" unit="n.n" ucd="meta.id;meta.main"/>
<FIELD name="filters" datatype="char" arraysize="*" unit="n.n" ucd="instr.bandpass"/>
<FIELD name="t_min" datatype="double" unit="d" ucd="time.start;obs.exposure"/>
<FIELD name="t_exptime" datatype="double" unit="s" ucd="time.duration;obs.exposure"/>
<FIELD name="s_ra" datatype="double" unit="deg" ucd="pos.eq.ra;meta.main"/>
<FIELD name="s_dec" datatype="double" unit="deg" ucd="pos.eq.dec;meta.main"/>
<FIELD name="s_region" datatype="char" arraysize="*" unit="n.n" ucd="pos.outline;obs.field"/>
<DATA>
<TABLEDATA>
"""
MAST_FOOTER = """</TABLEDATA>
</DATA>
</TABLE>
{status}</RESOURCE>
</VOTABLE>
"""
# r0102206124001002001_0001_wfi17_prism as MAST lists it.
WFI17 = (
    "POLYGON 242.966384072 57.856373203 242.982361825 57.735237931 "
    "242.752709272 57.722959653 242.737363184 57.843681001"
)
PNG = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
DOUBLED = (
    "extract: doubled traces: a second image +5 px across the dispersion at about 62% "
    "of the first (median of 14 stars), from a pointing jump during the exposure"
)


def footprint(ra, dec, half=0.06):
    """A detector-sized square about (ra, dec), as a CAOM s_region."""
    dra = half / np.cos(np.radians(dec))
    corners = [
        (ra + dra, dec + half),
        (ra + dra, dec - half),
        (ra - dra, dec - half),
        (ra - dra, dec + half),
    ]
    return "POLYGON " + " ".join(f"{(r % 360):.9f} {d:.9f}" for r, d in corners)


def mast_votable(rows, status="OVERFLOW"):
    """rows: (obs_id, element, t_min, exptime, ra, dec, s_region).

    MAST closes every answer with QUERY_STATUS=OVERFLOW, complete or not.
    """
    body = "".join(
        "<TR>" + "".join(f"<TD>{value}</TD>" for value in row) + "</TR>\n"
        for row in rows
    )
    trailer = f'<INFO name="QUERY_STATUS" value="{status}"/>\n'
    return (MAST_HEADER + body + MAST_FOOTER.format(status=trailer)).encode()


def obs_id(visit, exposure, detector, element):
    return f"r0102206{visit:03d}001002001_{exposure:04d}_wfi{detector:02d}_{element.lower()}"


def exposure_row(name, t_min, exptime, ra, dec, region=None):
    element = name.rsplit("_", 1)[-1].upper()
    return (name, element, t_min, exptime, ra, dec, region or footprint(ra, dec))


def bridge_spectrum(obj_id, element, obs_ids, mjd):
    """One entry of the bridge's results.data.spectra."""
    wavelengths = (
        np.linspace(7600, 18000, 40)
        if element == "PRISM"
        else np.linspace(10000, 19000, 36)
    )
    return {
        "obj_id": obj_id,
        "observed_at": f"{Time(mjd, format='mjd').isot}",
        "wavelengths": wavelengths.round(3).tolist(),
        "fluxes": (np.ones_like(wavelengths) * 1e-17).tolist(),
        "errors": (np.ones_like(wavelengths) * 1e-18).tolist(),
        "units": "erg/s/cm/cm/AA",
        "type": "source",
        "origin": "roman-slitless",
        "label": f"Roman WFI {element.lower()}",
        "altdata": {
            "element": element,
            "exposures": [
                {"obs_id": o, "detector": "WFI04", "mjd_mid": mjd} for o in obs_ids
            ],
        },
        "summary": {
            "element": element,
            "mjd": mjd,
            "nframes": len(obs_ids),
            "obs_ids": obs_ids,
            "synth_J_AB": 21.01,
            "synth_H_AB": 21.4,
            "median_snr_per_bin": 12.0,
            "flux_tie": ["2mass"],
        },
    }


def bridge_bundle(obj_id, obs_ids, mjd, failed=None):
    """The wrapper's callback bundle for the exposures not in ``failed``."""
    failed = failed or {}
    spectra = []
    for element in rs.ELEMENTS:
        used = [o for o in obs_ids if o.endswith(element.lower()) and o not in failed]
        if used:
            spectra.append(bridge_spectrum(obj_id, element, used, mjd))
    if not spectra:
        reasons = "; ".join(f"{k}: {v}" for k, v in failed.items())
        return {
            "status": "failure",
            "message": f"No exposure could be extracted ({len(obs_ids)} tried). {reasons}",
            "analysis": {},
        }
    return {
        "status": "success",
        "message": f"Extracted {len(obs_ids) - len(failed)} of {len(obs_ids)} Roman exposure(s)",
        "analysis": {
            "results": {
                "format": "json",
                "data": {"spectra": spectra, "failed": failed, "skipped_exposures": []},
            },
            "plots": [{"format": "png", "data": PNG} for _ in spectra],
        },
    }


def test_parse_exposures_reads_a_mast_response():
    name = "r0102206124001002001_0001_wfi17_prism"
    content = mast_votable(
        [
            (
                name,
                "PRISM",
                61318.164574710645,
                149.0936,
                242.8592044565842,
                57.78994217171798,
                WFI17,
            )
        ]
    )
    (exposure,) = rs.parse_exposures(content)
    assert exposure["obs_id"] == name
    assert exposure["element"] == "PRISM"
    assert exposure["mjd"] == pytest.approx(61318.164574710645 + 149.0936 / 2 / 86400)
    assert exposure["vertices"].shape == (4, 2)
    assert rs.contains(exposure["vertices"], exposure["ra"], exposure["dec"])
    assert not rs.contains(exposure["vertices"], 242.86, 57.95)


def test_a_truncated_mast_response_is_an_error():
    rows = [
        exposure_row(obs_id(124, k, 4, "PRISM"), 61318.1, 149.1, 10.0, 20.0)
        for k in (1, 2)
    ]
    assert len(rs.parse_exposures(mast_votable(rows), maxrec=3)) == 2
    with pytest.raises(ValueError, match="truncated at 2 rows"):
        rs.parse_exposures(mast_votable(rows), maxrec=2)
    with pytest.raises(ValueError, match="failed"):
        rs.parse_exposures(mast_votable([], status="ERROR"))


def test_recent_exposures_asks_for_public_l2_slitless(monkeypatch):
    sent = {}

    def post(url, data, timeout):
        sent.update(url=url, **data)
        return types.SimpleNamespace(
            content=mast_votable([]), raise_for_status=lambda: None
        )

    monkeypatch.setattr(rs, "requests", types.SimpleNamespace(post=post))
    assert rs.recent_exposures(60) == []
    assert sent["url"] == rs.TAP_URL
    assert int(sent["MAXREC"]) >= 1_000_000
    query = sent["QUERY"]
    assert "FROM dbo.ObsPointing" in query
    assert "obs_collection = 'ROMAN'" in query
    assert "filters IN ('PRISM', 'GRISM')" in query
    assert "calib_level = 2" in query
    since = float(query.rsplit("t_min > ", 1)[1])
    assert since == pytest.approx(rs.Time.now().mjd - 60, abs=0.01)


def test_footprints_across_ra_zero():
    vertices = rs.parse_polygon(footprint(359.99, 10.0))
    assert rs.contains(vertices, 0.02, 10.0)
    assert rs.contains(vertices, 359.95, 10.0)
    assert not rs.contains(vertices, 0.2, 10.0)


def test_cone_groups_hold_every_footprint():
    rng = np.random.default_rng(3)
    exposures = []
    for ra, dec in zip(rng.uniform(0, 360, 50), rng.uniform(-80, 80, 50)):
        for k in range(4):
            r, d = (ra + 0.3 * k / np.cos(np.radians(dec))) % 360, dec + 0.05 * k
            exposures.append(
                {"ra": r, "dec": d, "vertices": rs.parse_polygon(footprint(r, d))}
            )
    cones = rs.cone_groups(exposures)
    assert sum(len(members) for *_, members in cones) == len(exposures)
    for ra, dec, radius, members in cones:
        centre = SkyCoord(ra, dec, unit="deg")
        for member in members:
            corners = SkyCoord(
                member["vertices"][:, 0], member["vertices"][:, 1], unit="deg"
            )
            assert centre.separation(corners).deg.max() <= radius


def test_the_1022_visit_with_a_bad_wcs_is_excluded():
    ranges = cfg["roman_slitless.exclude_mjd_ranges"]
    assert rs.excluded({"t_min": 61304.39}, ranges)
    # The visit's last grism exposure, r0102203082*.
    assert rs.excluded({"t_min": 61304.4200}, ranges)
    assert not rs.excluded({"t_min": 61318.16}, ranges)


def test_epochs_split_by_element_and_visit():
    exposures = [
        {"obs_id": "a", "element": "PRISM", "mjd": 61318.10},
        {"obs_id": "b", "element": "PRISM", "mjd": 61318.20},
        {"obs_id": "c", "element": "PRISM", "mjd": 61330.00},
        {"obs_id": "d", "element": "GRISM", "mjd": 61318.15},
    ]
    assert [[e["obs_id"] for e in epoch] for epoch in rs.epochs(exposures)] == [
        ["d"],
        ["a", "b"],
        ["c"],
    ]


def test_outcomes_of_a_successful_extraction():
    a, b, c, d = (obs_id(124, k, 4, "PRISM") for k in (1, 2, 3, 4))
    bundle = bridge_bundle(
        "obj", [a, b, c], 61318.1, failed={b: DOUBLED, c: "cutout: ranged read failed"}
    )
    result = rs.outcomes(
        [a, b, c, d], bundle["status"], bundle["message"], bundle["analysis"]
    )
    assert result[a] == ("posted", None, 0)
    assert result[b] == ("refused", DOUBLED, None)
    assert result[c][0] == "retry"
    assert result[d][0] == "no_spectrum"


def test_outcomes_of_a_failed_extraction_are_read_from_its_message():
    a, b, c = (
        obs_id(124, 1, 4, "PRISM"),
        obs_id(85, 1, 4, "GRISM"),
        obs_id(85, 2, 4, "GRISM"),
    )
    bundle = bridge_bundle(
        "obj",
        [a, b],
        61318.1,
        failed={a: DOUBLED, b: "cutout: ranged read of x failed (bytes=0-9)"},
    )
    result = rs.outcomes(
        [a, b, c], bundle["status"], bundle["message"], bundle["analysis"]
    )
    assert result[a] == ("refused", DOUBLED, None)
    assert result[b] == ("retry", "cutout: ranged read of x failed (bytes=0-9)", None)
    assert result[c][0] == "retry"


def test_no_coverage_is_not_retried():
    a = obs_id(124, 1, 4, "PRISM")
    assert rs.outcomes([a], "failure", rs.NO_COVERAGE, {})[a][0] == "no_spectrum"


def test_run_command_reads_the_wrappers_bundle(tmp_path):
    wrapper = tmp_path / "wrapper.py"
    wrapper.write_text(
        "import json\n"
        "inputs = json.load(open('inputs.json'))\n"
        "print('progress noise')\n"
        "print(json.dumps({'status': 'success', 'message': inputs['analysis_parameters']['obs_ids'],"
        " 'analysis': {'obj': inputs['obj']}}))\n"
    )
    a = obs_id(124, 1, 4, "PRISM")
    bundle = rs.run_command(
        f"{sys.executable} {wrapper}",
        {"id": "obj", "ra": 1.0, "dec": 2.0},
        rs.analysis_parameters([a]),
        timeout=60,
    )
    assert bundle["message"] == a
    assert bundle["analysis"]["obj"] == {"id": "obj", "ra": 1.0, "dec": 2.0}

    wrapper.write_text("import sys\nsys.exit('no bundle')\n")
    with pytest.raises(RuntimeError, match="no bundle"):
        rs.run_command(f"{sys.executable} {wrapper}", {"id": "obj"}, {}, timeout=60)


def test_comment_names_the_spectrum_and_the_refused_frames():
    a, b = obs_id(124, 1, 4, "PRISM"), obs_id(124, 2, 4, "PRISM")
    summary = bridge_spectrum("obj", "PRISM", [a], 61318.16)["summary"]
    text = rs.comment_text(7, summary, {b: DOUBLED})
    assert text.startswith(
        "Roman WFI prism spectrum 7 extracted with roman-slitless from 1 public MAST exposure at MJD 61318.16 (2026-10-05)"
    )
    assert "J 21.01, H 21.40 AB" in text
    assert a in text and f"{b} (extract: doubled traces" in text
    assert "re-extracted" in rs.comment_text(7, summary, {}, updated=True)


def import_service():
    """The service's import-time init_db() rebinds the session; undo it."""
    from services.roman_slitless import roman_slitless

    init_db(**cfg["database"])
    return roman_slitless


@pytest.fixture()
def watched_source(super_admin_token):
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
    # The obj, not just the source: its spectra and photometry hold the instrument fixture.
    DBSession().execute(sa.delete(Obj).where(Obj.id == obj_id))
    DBSession().commit()
    api("DELETE", f"groups/{group_id}", token=super_admin_token)


def service_settings(svc, source, user_id, instrument_id, **extra):
    return svc.load_settings(
        {
            "roman_slitless": {
                "runner": "command",
                "command": "unused",
                "watch_group_ids": [source.group_id],
                "group_ids": [source.group_id],
                "bot_user_id": user_id,
                "instrument_id": instrument_id,
                "max_attempts": 2,
                "exclude_mjd_ranges": [[61304.37, 61304.41]],
                **extra,
            }
        }
    )


def serve_mast(monkeypatch, rows):
    def post(url, data, timeout):
        return types.SimpleNamespace(
            content=mast_votable(rows), raise_for_status=lambda: None
        )

    monkeypatch.setattr(rs, "requests", types.SimpleNamespace(post=post))


def rows_of(obj_id):
    DBSession().expire_all()
    return {
        row.obs_id: row
        for row in DBSession().scalars(
            sa.select(RomanSlitlessExposure).where(
                RomanSlitlessExposure.obj_id == obj_id
            )
        )
    }


def spectra_of(obj_id):
    DBSession().expire_all()
    return (
        DBSession().scalars(sa.select(Spectrum).where(Spectrum.obj_id == obj_id)).all()
    )


def comments_of(obj_id):
    DBSession().expire_all()
    return (
        DBSession()
        .scalars(
            sa.select(Comment).where(Comment.obj_id == obj_id).order_by(Comment.id)
        )
        .all()
    )


def test_service_posts_one_spectrum_per_element_and_visit(
    monkeypatch, watched_source, super_admin_user, lris
):
    svc = import_service()
    source = watched_source
    settings = service_settings(svc, source, super_admin_user.id, lris.id)

    prism = obs_id(124, 1, 4, "PRISM")
    doubled = obs_id(124, 2, 4, "PRISM")
    grism = obs_id(85, 1, 4, "GRISM")
    bad_wcs = obs_id(73, 1, 5, "PRISM")
    elsewhere = obs_id(124, 1, 5, "PRISM")
    mast = [
        exposure_row(prism, 61318.1646, 149.09, source.ra, source.dec),
        exposure_row(doubled, 61318.1600, 98.0, source.ra, source.dec),
        exposure_row(grism, 61318.0800, 149.09, source.ra, source.dec),
        exposure_row(bad_wcs, 61304.3900, 149.09, source.ra, source.dec),
        exposure_row(elsewhere, 61318.1646, 149.09, source.ra, source.dec + 0.2),
    ]
    serve_mast(monkeypatch, mast)

    calls = []

    def run_command(command, obj, params, timeout):
        obs_ids = params["obs_ids"].split(",")
        calls.append((obj, sorted(obs_ids)))
        return bridge_bundle(
            obj["id"],
            obs_ids,
            61318.16,
            failed={doubled: DOUBLED} if doubled in obs_ids else {},
        )

    monkeypatch.setattr(rs, "run_command", run_command)

    svc.poll_once(settings)

    assert calls == [
        (
            {"id": source.id, "ra": source.ra, "dec": source.dec},
            sorted([prism, doubled, grism]),
        )
    ]
    rows = rows_of(source.id)
    assert set(rows) == {prism, doubled, grism}
    assert rows[prism].status == "posted" and rows[grism].status == "posted"
    assert rows[doubled].status == "refused" and rows[doubled].message == DOUBLED

    spectra = spectra_of(source.id)
    assert sorted(s.altdata["element"] for s in spectra) == ["GRISM", "PRISM"]
    by_element = {s.altdata["element"]: s for s in spectra}
    assert rows[prism].spectrum_id == by_element["PRISM"].id
    for spectrum in spectra:
        assert spectrum.owner_id == super_admin_user.id
        assert spectrum.instrument_id == lris.id
        assert spectrum.origin == svc.ORIGIN
        assert [g.id for g in spectrum.groups] == [source.group_id]

    comments = comments_of(source.id)
    assert len(comments) == 2
    prism_comment = next(c for c in comments if "prism" in c.text)
    assert f"spectrum {by_element['PRISM'].id} extracted" in prism_comment.text
    assert doubled in prism_comment.text
    assert all(c.attachment_name.endswith(".png") and c.bot for c in comments)

    # A second pass over the same MAST answer has nothing to do.
    svc.poll_once(settings)
    assert len(calls) == 1
    assert len(spectra_of(source.id)) == 2

    # A late exposure of the posted prism visit replaces that visit's spectrum.
    late = obs_id(124, 3, 4, "PRISM")
    serve_mast(
        monkeypatch,
        mast + [exposure_row(late, 61318.1700, 149.09, source.ra, source.dec)],
    )
    svc.poll_once(settings)
    assert calls[-1][1] == sorted([prism, late])
    spectra = spectra_of(source.id)
    assert len(spectra) == 2
    replaced = next(s for s in spectra if s.altdata["element"] == "PRISM")
    assert replaced.id == by_element["PRISM"].id
    assert {e["obs_id"] for e in replaced.altdata["exposures"]} == {prism, late}
    assert rows_of(source.id)[late].spectrum_id == replaced.id
    assert "re-extracted" in comments_of(source.id)[-1].text


def test_service_retries_unreadable_exposures_then_gives_up(
    monkeypatch, watched_source, super_admin_user, lris
):
    svc = import_service()
    source = watched_source
    settings = service_settings(svc, source, super_admin_user.id, lris.id)
    grism = obs_id(85, 1, 4, "GRISM")
    serve_mast(
        monkeypatch, [exposure_row(grism, 61330.0, 149.09, source.ra, source.dec)]
    )

    calls = []

    def run_command(command, obj, params, timeout):
        calls.append(params["obs_ids"])
        return bridge_bundle(
            obj["id"], [grism], 61330.0, failed={grism: "cutout: ranged read failed"}
        )

    monkeypatch.setattr(rs, "run_command", run_command)

    svc.poll_once(settings)
    row = rows_of(source.id)[grism]
    assert (row.status, row.attempts) == ("pending", 1)
    svc.poll_once(settings)
    row = rows_of(source.id)[grism]
    assert (row.status, row.attempts) == ("failed", 2)
    assert row.message == "cutout: ranged read failed"
    svc.poll_once(settings)
    assert len(calls) == 2
    assert spectra_of(source.id) == []


def test_service_skips_sources_long_after_their_first_detection(
    monkeypatch, watched_source, super_admin_user, lris, super_admin_token
):
    svc = import_service()
    source = watched_source
    status, _ = api(
        "POST",
        "photometry",
        data={
            "obj_id": source.id,
            "mjd": 60000.0,
            "instrument_id": lris.id,
            "flux": 100.0,
            "fluxerr": 1.0,
            "zp": 23.9,
            "magsys": "ab",
            "filter": "sdssr",
            "group_ids": [source.group_id],
        },
        token=super_admin_token,
    )
    assert status == 200
    settings = service_settings(svc, source, super_admin_user.id, lris.id)
    serve_mast(
        monkeypatch,
        [
            exposure_row(
                obs_id(124, 1, 4, "PRISM"), 61318.16, 149.09, source.ra, source.dec
            )
        ],
    )
    monkeypatch.setattr(
        rs, "run_command", lambda *args: pytest.fail("nothing to extract")
    )
    svc.poll_once(settings)
    assert rows_of(source.id) == {}


def test_service_runs_the_analysis_service_and_posts_its_spectra(
    monkeypatch, watched_source, super_admin_user, lris
):
    import skyportal.handlers.api.analysis as analysis_handlers

    svc = import_service()
    source = watched_source
    service = AnalysisService(
        name=f"roman_slitless_{uuid.uuid4().hex[:8]}",
        display_name="Roman slitless",
        url="http://localhost:5000/analysis/roman_slitless",
        authentication_type="none",
        analysis_type="spectrum_fitting",
        input_data_types=[],
        timeout=3600,
    )
    DBSession().add(service)
    DBSession().commit()
    service_id = service.id

    settings = service_settings(
        svc,
        source,
        super_admin_user.id,
        lris.id,
        runner="analysis_service",
        analysis_service_id=service_id,
    )
    prism = obs_id(124, 1, 4, "PRISM")
    serve_mast(
        monkeypatch, [exposure_row(prism, 61318.1646, 149.09, source.ra, source.dec)]
    )
    started = []

    def call_service(url, callback_url, **kwargs):
        started.append(kwargs["inputs"])
        return types.SimpleNamespace(status_code=200, text="submitted")

    monkeypatch.setattr(
        analysis_handlers, "call_external_analysis_service", call_service
    )
    monkeypatch.setattr(
        rs, "run_command", lambda *args: pytest.fail("the command runner is off")
    )

    try:
        svc.poll_once(settings)
        row = rows_of(source.id)[prism]
        assert row.status == "queued"
        analysis_id = row.analysis_id

        # The start request is answered in a thread; wait for it before calling back.
        for _ in range(50):
            DBSession().expire_all()
            analysis = DBSession().get(ObjAnalysis, analysis_id)
            if analysis.status == "pending":
                break
            time.sleep(0.1)
        assert analysis.status == "pending"
        assert started[0]["analysis_parameters"]["obs_ids"] == prism
        assert started[0]["obj"] == {
            "id": source.id,
            "ra": source.ra,
            "dec": source.dec,
        }

        # Nothing has called back yet.
        svc.poll_once(settings)
        assert spectra_of(source.id) == []

        for status, message in (
            ("completed", ""),
            (
                "failure",
                analysis_handlers.start_request_timeout_message(service.url),
            ),
        ):
            analysis.status, analysis.status_message = status, message
            DBSession().commit()
            svc.collect_once(settings)
            row = rows_of(source.id)[prism]
            assert (row.status, row.attempts) == ("queued", 0)

        bundle = bridge_bundle(source.id, [prism], 61318.16)
        status, data = api(
            "POST", f"webhook/obj_analysis/{analysis.token}", data=bundle
        )
        assert status == 200, data

        # Posted without waiting for the next MAST poll.
        svc.collect_once(settings)
        (spectrum,) = spectra_of(source.id)
        assert DBSession().get(ObjAnalysis, analysis_id) is None
        row = rows_of(source.id)[prism]
        assert (row.status, row.spectrum_id) == ("posted", spectrum.id)
        assert len(comments_of(source.id)) == 1
    finally:
        DBSession().expire_all()
        DBSession().execute(
            sa.delete(ObjAnalysis).where(ObjAnalysis.analysis_service_id == service_id)
        )
        DBSession().execute(
            sa.delete(AnalysisService).where(AnalysisService.id == service_id)
        )
        DBSession().commit()
