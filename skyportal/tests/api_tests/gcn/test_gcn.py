import os
import time
import uuid
from datetime import datetime, timedelta

import numpy as np
import pytest
import sqlalchemy as sa
from astropy.table import Table
from astropy.time import Time

from skyportal.handlers.api.gcn import _summary_context, add_default_gcn_tags
from skyportal.models import DBSession, DefaultGcnTag, User
from skyportal.tests import (
    api,
    post_gcn_event_if_missing,
    retry_until,
    tach_is_online,
)
from skyportal.tests.external.test_moving_objects import (
    add_telescope_and_instrument,
    remove_telescope_and_instrument,
)
from skyportal.utils.gcn import from_url
from skyportal.utils.naive_datetime import utcnow_naive

tach_isonline = tach_is_online()


@pytest.mark.flaky(reruns=2)
def test_gcn_GW(super_admin_token, view_only_token):
    datafile = f"{os.path.dirname(__file__)}/../../data/GW190425_initial.xml"

    dateobs = "2019-04-25 08:18:05"
    post_gcn_event_if_missing(dateobs, super_admin_token, xml_file=datafile)

    dateobs = "2019-04-25 08:18:05"
    status, data = api("GET", f"gcn_event/{dateobs}", token=super_admin_token)
    assert status == 200
    data = data["data"]
    assert data["dateobs"] == "2019-04-25T08:18:05"
    assert "GW" in data["tags"]
    property_dict = {
        "BBH": 0.0,
        "BNS": 0.999402567114,
        "FAR": 4.53764787126e-13,
        "NSBH": 0.0,
        "HasNS": 1.0,
        "MassGap": 0.0,
        "HasRemnant": 1.0,
        "Terrestrial": 0.00059743288626,
        "num_instruments": 2,
    }
    assert data["properties"][0]["data"] == property_dict

    params = {
        "startDate": "2019-04-25T00:00:00",
        "endDate": "2019-04-26T00:00:00",
        "gcnTagKeep": "GW",
    }

    status, data = api("GET", "gcn_event", token=super_admin_token, params=params)
    assert status == 200
    data = data["data"]
    assert len(data["events"]) > 0
    data = data["events"][0]
    assert data["dateobs"] == "2019-04-25T08:18:05"
    assert "GW" in data["tags"]

    params = {
        "startDate": "2019-04-25T00:00:00",
        "endDate": "2019-04-26T00:00:00",
        "gcnTagKeep": "Fermi",
    }

    status, data = api("GET", "gcn_event", token=super_admin_token, params=params)
    assert status == 200
    data = data["data"]
    assert len(data["events"]) == 0

    params = {"include2DMap": True}
    skymap = "bayestar.fits.gz"
    status, data = api(
        "GET",
        f"localization/{dateobs}/name/{skymap}",
        token=super_admin_token,
        params=params,
    )

    data = data["data"]
    assert data["dateobs"] == "2019-04-25T08:18:05"
    assert data["localization_name"] == "bayestar.fits.gz"
    assert np.isclose(np.sum(data["flat_2d"]), 1)

    status, data = api(
        "DELETE",
        f"localization/{dateobs}/name/{skymap}",
        token=view_only_token,
    )
    assert status == 404

    status, data = api(
        "DELETE",
        f"localization/{dateobs}/name/{skymap}",
        token=super_admin_token,
    )
    assert status == 200

    # delete the event
    status, data = api(
        "DELETE", "gcn_event/2019-04-25T08:18:05", token=super_admin_token
    )
    assert status == 200


def test_gcn_Fermi(super_admin_token, view_only_token):
    datafile = (
        f"{os.path.dirname(__file__)}/../../data/GRB180116A_Fermi_GBM_Gnd_Pos.xml"
    )

    dateobs = "2018-01-16 00:36:53"
    post_gcn_event_if_missing(dateobs, super_admin_token, xml_file=datafile)

    params = {"include2DMap": True}
    status, data = api("GET", f"gcn_event/{dateobs}", token=super_admin_token)
    if status != 200:
        print(data)
    assert status == 200
    data = data["data"]
    assert data["dateobs"] == "2018-01-16T00:36:53"
    assert "GRB" in data["tags"]

    skymap = "214.74000_28.14000_11.19000"
    status, data = api(
        "GET",
        f"localization/{dateobs}/name/{skymap}",
        token=super_admin_token,
        params=params,
    )

    data = data["data"]
    assert data["dateobs"] == "2018-01-16T00:36:53"
    assert data["localization_name"] == "214.74000_28.14000_11.19000"
    assert np.isclose(np.sum(data["flat_2d"]), 1)

    status, data = api(
        "DELETE",
        f"localization/{dateobs}/name/{skymap}",
        token=view_only_token,
    )
    assert status == 404

    status, data = api(
        "DELETE",
        f"localization/{dateobs}/name/{skymap}",
        token=super_admin_token,
    )
    assert status == 200


def test_gcn_Fermi_final_position_keeps_its_cone_until_the_map(super_admin_token):
    datafile = (
        f"{os.path.dirname(__file__)}/../../data/GRB180116A_Fermi_GBM_Gnd_Pos.xml"
    )
    with open(datafile) as fid:
        payload = fid.read()
    for old, new in [
        ('value="112"', 'value="115"'),
        (
            "http://gcn.gsfc.nasa.gov/notices_f/gbm_gnd_loc_map_537755817.fits",
            "/nonexistent/glg_locplot_all_bn180119133_v00.png",
        ),
        ("537755817", "538024366"),
        ("2018-01-16T00:36:52.81", "2018-01-19T03:12:41.27"),
    ]:
        payload = payload.replace(old, new)

    dateobs = "2018-01-19 03:12:41"
    post_gcn_event_if_missing(dateobs, super_admin_token, event_data={"xml": payload})

    status, data = api(
        "GET",
        f"localization/{dateobs}/name/214.74000_28.14000_11.19000",
        token=super_admin_token,
    )
    assert status == 200, data

    status, data = api("GET", f"gcn_event/{dateobs}", token=super_admin_token)
    assert status == 200, data
    [notice] = data["data"]["gcn_notices"]
    assert notice["notice_type"] == "FERMI_GBM_FIN_POS"
    assert notice["localization_ingested"] is False

    status, data = api(
        "POST", f"localization/{dateobs}/notice/{notice['id']}", token=super_admin_token
    )
    assert status == 404
    assert "available (yet)" in data["message"]


def test_gcn_from_moc(super_admin_token):
    name = str(uuid.uuid4())
    post_data = {
        "name": name,
        "nickname": name,
        "type": "gravitational-wave",
        "fixed_location": True,
        "lat": 0.0,
        "lon": 0.0,
    }

    status, data = api("POST", "mmadetector", data=post_data, token=super_admin_token)
    assert status == 200
    assert data["status"] == "success"
    mmadetector_id = data["data"]["id"]

    skymap = f"{os.path.dirname(__file__)}/../../data/GRB220617A_IPN_map_hpx.fits.gz"
    dateobs = "2022-06-18T18:31:12"
    tags = ["IPN", "GRB", name]
    skymap, _, _ = from_url(skymap)
    properties = {"BNS": 0.9, "NSBH": 0.1}

    event_data = {
        "dateobs": dateobs,
        "skymap": skymap,
        "tags": tags,
        "properties": properties,
    }

    dateobs = "2022-06-18 18:31:12"
    post_gcn_event_if_missing(dateobs, super_admin_token, event_data=event_data)

    status, data = api("GET", f"gcn_event/{dateobs}", token=super_admin_token)
    assert status == 200
    data = data["data"]
    assert data["dateobs"] == "2022-06-18T18:31:12"
    assert "IPN" in data["tags"]
    assert name in [detector["name"] for detector in data["detectors"]]
    properties_dict = data["properties"][0]
    assert properties_dict["data"] == properties

    status, data = api("GET", f"mmadetector/{mmadetector_id}", token=super_admin_token)
    assert status == 200
    assert data["status"] == "success"
    data = data["data"]
    assert "2022-06-18T18:31:12" in [event["dateobs"] for event in data["events"]]

    params = {"gcnPropertiesFilter": "BNS: 0.5: gt, NSBH: 0.5: lt"}
    status, data = api("GET", "gcn_event", token=super_admin_token, params=params)
    assert status == 200
    data = data["data"]
    assert "2022-06-18T18:31:12" in [event["dateobs"] for event in data["events"]]

    params = {"gcnPropertiesFilter": "BNS: 0.5: lt, NSBH: 0.5: lt"}
    status, data = api("GET", "gcn_event", token=super_admin_token, params=params)
    assert status == 200
    data = data["data"]
    assert "2022-06-18T18:31:12" not in [event["dateobs"] for event in data["events"]]


def test_gcn_from_json(super_admin_token):
    datafile = f"{os.path.dirname(__file__)}/../../data/EP240508.json"
    with open(datafile, "rb") as fid:
        payload = fid.read()
    event_data = {"json": payload}

    dateobs = "2024-05-08T07:38:01"
    post_gcn_event_if_missing(dateobs, super_admin_token, event_data=event_data)

    dateobs = "2024-05-08T07:38:01"
    status, data = api("GET", f"gcn_event/{dateobs}", token=super_admin_token)
    assert status == 200
    data = data["data"]
    assert data["dateobs"] == "2024-05-08T07:38:01"
    assert "Einstein Probe" in data["tags"]

    params = {"include2DMap": True}
    skymap = "229.83800_-29.74700_0.05090"
    n_retries = 0
    while True:
        try:
            status, data = api(
                "GET",
                f"localization/{dateobs}/name/{skymap}",
                token=super_admin_token,
                params=params,
            )

            data = data["data"]
            assert data.get("dateobs") == "2024-05-08T07:38:01"
            assert data.get("localization_name") == skymap
            assert np.isclose(np.sum(data.get("flat_2d", [])), 1)
            break
        except AssertionError as e:
            if n_retries == 5:
                raise e
            n_retries += 1
            time.sleep(2)

    status, data = api(
        "DELETE",
        f"localization/{dateobs}/name/{skymap}",
        token=super_admin_token,
    )
    assert status == 200

    # delete the event
    status, data = api(
        "DELETE", "gcn_event/2024-05-08T07:38:01", token=super_admin_token
    )


def test_gcn_from_igwn_json(super_admin_token):
    # LVK IGWN gwalert JSON (replaces the retired GCN Classic LVC VOEvents). The
    # skymap is embedded in the alert as base64 and ingested directly.
    datafile = f"{os.path.dirname(__file__)}/../../data/igwn_gwalert_preliminary.json"
    with open(datafile, "rb") as fid:
        payload = fid.read()

    dateobs = "2026-06-05T11:57:26"
    post_gcn_event_if_missing(dateobs, super_admin_token, event_data={"json": payload})

    status, data = api("GET", f"gcn_event/{dateobs}", token=super_admin_token)
    assert status == 200
    data = data["data"]
    assert data["dateobs"] == dateobs
    for tag in ("GW", "BNS", "Significant"):
        assert tag in data["tags"]
    assert "IGWN#MS260605l" in data["aliases"]

    skymap = "MS260605l-PRELIMINARY-c3986815.multiorder.fits"
    params = {"include2DMap": True}
    n_retries = 0
    while True:
        try:
            status, data = api(
                "GET",
                f"localization/{dateobs}/name/{skymap}",
                token=super_admin_token,
                params=params,
            )
            data = data["data"]
            assert data.get("localization_name") == skymap
            assert np.isclose(np.sum(data.get("flat_2d", [])), 1)
            break
        except AssertionError as e:
            if n_retries == 10:
                raise e
            n_retries += 1
            time.sleep(2)

    # a retraction of the same superevent adds the "retracted" tag
    datafile = f"{os.path.dirname(__file__)}/../../data/igwn_gwalert_retraction.json"
    with open(datafile, "rb") as fid:
        retraction = fid.read()
    status, data = api(
        "POST", "gcn_event", data={"json": retraction}, token=super_admin_token
    )
    assert status == 200, data

    n_retries = 0
    while True:
        status, data = api("GET", f"gcn_event/{dateobs}", token=super_admin_token)
        assert status == 200
        if "retracted" in data["data"]["tags"] or n_retries == 5:
            break
        n_retries += 1
        time.sleep(2)
    assert "retracted" in data["data"]["tags"]

    api("DELETE", f"localization/{dateobs}/name/{skymap}", token=super_admin_token)
    api("DELETE", f"gcn_event/{dateobs}", token=super_admin_token)


def test_gcn_igwn_json_superevent_id_prefix_of_another(super_admin_token):
    # e.g. S240422e and S240422ed: the shorter id must not match the longer one
    superevent_id = f"MS{uuid.uuid4().hex[:8]}"
    trigger = datetime(2019, 1, 1) + timedelta(seconds=uuid.uuid4().int % 31_536_000)
    events = {}
    for offset, sid in enumerate((f"{superevent_id}b", superevent_id)):
        when = (trigger + timedelta(hours=offset)).strftime("%Y-%m-%dT%H:%M:%S")
        events[sid] = when
        alert = {
            "alert_type": "PRELIMINARY",
            "time_created": f"{when}Z",
            "superevent_id": sid,
            "event": {"time": f"{when}Z", "significant": True},
        }
        status, data = api(
            "POST", "gcn_event", data={"json": alert}, token=super_admin_token
        )
        assert status == 200, data

    for sid, when in events.items():
        status, data = api("GET", f"gcn_event/{when}", token=super_admin_token)
        assert status == 200, data
        assert data["data"]["aliases"] == [f"IGWN#{sid}"]
        assert len(data["data"]["gcn_notices"]) == 1

    for when in events.values():
        api("DELETE", f"gcn_event/{when}", token=super_admin_token)


def test_gcn_json_update_with_the_same_trigger_time(super_admin_token):
    trigger = datetime(2019, 1, 1) + timedelta(seconds=uuid.uuid4().int % 31_536_000)
    dateobs = trigger.strftime("%Y-%m-%dT%H:%M:%S")
    initial = {
        "notice_type": "chime.frb",
        "alert_type": "initial",
        "trigger_time": f"{dateobs}.000000",
        "id": str(uuid.uuid4().int)[:10],
        "ra": 120.0,
        "dec": 30.0,
        "ra_dec_error": [0.5, 0.5, 0],
        "dm": 300.0,
        "snr": 15.0,
    }
    update = {**initial, "alert_type": "update", "ra_dec_error": [0.1, 0.1, 0]}

    for notice in (initial, update):
        status, data = api(
            "POST", "gcn_event", data={"json": notice}, token=super_admin_token
        )
        assert status == 200, data

    status, data = api(
        "POST", "gcn_event", data={"json": update}, token=super_admin_token
    )
    assert status == 400
    assert "already ingested" in data["message"]

    status, data = api("GET", f"gcn_event/{dateobs}", token=super_admin_token)
    assert status == 200, data
    assert len(data["data"]["gcn_notices"]) == 2

    api("DELETE", f"gcn_event/{dateobs}", token=super_admin_token)


def test_gcn_from_polygon(super_admin_token):
    localization_name = str(uuid.uuid4())
    dateobs = "2022-09-03T14:44:12"
    polygon = [(30.0, 60.0), (40.0, 60.0), (40.0, 70.0), (30.0, 70.0)]
    tags = ["IPN", "GRB"]
    skymap = {"polygon": polygon, "localization_name": localization_name}

    event_data = {"dateobs": dateobs, "skymap": skymap, "tags": tags}

    status, data = api("POST", "gcn_event", data=event_data, token=super_admin_token)
    assert status == 200
    assert data["status"] == "success"

    dateobs = "2022-09-03 14:44:12"
    status, data = api("GET", f"gcn_event/{dateobs}", token=super_admin_token)
    assert status == 200
    data = data["data"]
    assert data["dateobs"] == "2022-09-03T14:44:12"
    assert "IPN" in data["tags"]


def test_gcn_Swift(super_admin_token):
    datafile = f"{os.path.dirname(__file__)}/../../data/SWIFT_1125809-092.xml"
    with open(datafile, "rb") as fid:
        payload = fid.read()
    event_data_1 = {"xml": payload}

    datafile = f"{os.path.dirname(__file__)}/../../data/SWIFT_1125809-104.xml"
    with open(datafile, "rb") as fid:
        payload = fid.read()
    event_data_2 = {"xml": payload}

    dateobs = "2022-09-30 11:11:52"
    status, data = api("GET", f"gcn_event/{dateobs}", token=super_admin_token)

    if status == 404:
        status, data = api(
            "POST", "gcn_event", data=event_data_1, token=super_admin_token
        )
        assert status == 200
        assert data["status"] == "success"

        status, data = api(
            "POST", "gcn_event", data=event_data_2, token=super_admin_token
        )
        assert status == 200
        assert data["status"] == "success"

    status, data = api("GET", f"gcn_event/{dateobs}", token=super_admin_token)
    assert status == 200
    data = data["data"]
    assert data["dateobs"] == "2022-09-30T11:11:52"
    assert "SWIFT#1125809" in data["aliases"]
    assert any(
        loc["localization_name"] == "64.71490_13.35000_0.00130"
        for loc in data["localizations"]
    )
    assert any(
        loc["localization_name"] == "64.73730_13.35170_0.05000"
        for loc in data["localizations"]
    )

    # wait for the async tasks to finish before finishing the tests, which will delete the user
    # from the db, causing failures in the session.commit() in the async tasks (because the user is not in the db anymore)
    time.sleep(5)


def test_gcn_summary_sources(
    super_admin_user,
    super_admin_token,
    view_only_token,
    public_group,
    ztf_camera,
    upload_data_token,
    gcn_GW190814,
):
    dateobs = gcn_GW190814.dateobs.strftime("%Y-%m-%dT%H:%M:%S")

    obj_id = str(uuid.uuid4())
    status, data = api(
        "POST",
        "sources",
        data={
            "id": obj_id,
            "ra": 24.6258,
            "dec": -32.9024,
            "redshift": 3,
        },
        token=upload_data_token,
    )
    assert status == 200

    status, data = api("GET", f"sources/{obj_id}", token=view_only_token)
    assert status == 200

    status, data = api(
        "POST",
        "photometry",
        data={
            "obj_id": obj_id,
            "mjd": 58709 + 1,
            "instrument_id": ztf_camera.id,
            "flux": 12.24,
            "fluxerr": 0.031,
            "zp": 25.0,
            "magsys": "ab",
            "filter": "ztfg",
            "ra": 24.6258,
            "dec": -32.9024,
            "ra_unc": 0.01,
            "dec_unc": 0.01,
        },
        token=upload_data_token,
    )
    assert status == 200
    assert data["status"] == "success"

    # get the gcn event summary
    data = {
        "title": "gcn summary",
        "subject": "follow-up",
        "userIds": super_admin_user.id,
        "groupId": public_group.id,
        "startDate": "2019-08-13 08:18:05",
        "endDate": "2019-08-19 08:18:05",
        "localizationCumprob": 0.99,
        "numberDetections": 1,
        "showSources": True,
        "showGalaxies": False,
        "showObservations": False,
        "noText": False,
    }

    status, data = api(
        "POST",
        f"gcn_event/{dateobs}/summary",
        data=data,
        token=super_admin_token,
    )
    assert status == 200
    summary_id = data["data"]["id"]

    def summary_ready():
        status, data = api(
            "GET",
            f"gcn_event/{dateobs}/summary/{summary_id}",
            token=view_only_token,
        )
        assert status == 200
        assert data["data"]["text"] != "pending"
        return data["data"]["text"]

    text = retry_until(summary_ready, timeout=200)
    lines = list(filter(None, text.split("\n")))

    def _find(*substrings):
        # index of the first line containing all of `substrings`; asserts presence
        for i, line in enumerate(lines):
            if all(s in line for s in substrings):
                return i
        raise AssertionError(f"no summary line contains all of {substrings}")

    def _section_has_header(start, end, columns):
        # one line within lines[start:end] carries every expected column header
        assert any(all(col in line for col in columns) for line in lines[start:end]), (
            lines[start:end]
        )

    # Locate sections by content rather than fixed line offsets, so these
    # assertions survive harmless reformatting of the summary builder.

    # header block
    _find("TITLE: GCN SUMMARY")
    _find("SUBJECT: Follow-up")
    _find("DATE")
    _find(
        f"FROM: {super_admin_user.first_name} {super_admin_user.last_name} at ... <{super_admin_user.contact_email}>"
    )
    _find(f"reports on behalf of the {public_group.name} group:")

    # sources section, then a "Photometry of <id>" subsection
    found_idx = _find("Found", "in the event's localization")
    phot_idx = _find("Photometry of")
    assert found_idx < phot_idx

    _section_has_header(found_idx, phot_idx, ("id", "tns", "ra", "dec", "redshift"))
    _section_has_header(
        phot_idx, len(lines), ("mjd", "mag±err (ab)", "filter", "origin", "instrument")
    )

    # the source we posted is actually present in the summary
    assert obj_id in text


def test_gcn_summary_galaxies(
    super_admin_user,
    super_admin_token,
    view_only_token,
    public_group,
    gcn_GW190814,
):
    dateobs = gcn_GW190814.dateobs.strftime("%Y-%m-%dT%H:%M:%S")

    catalog_name = "test_galaxy_catalog"
    # in case the catalog already exists, delete it.
    status, data = api(
        "DELETE", f"galaxy_catalog/{catalog_name}", token=super_admin_token
    )

    datafile = f"{os.path.dirname(__file__)}/../../../../data/CLU_mini.hdf5"
    data = {
        "catalog_name": catalog_name,
        "catalog_data": Table.read(datafile)
        .to_pandas()
        .replace({np.nan: None})
        .to_dict(orient="list"),
    }

    status, data = api("POST", "galaxy_catalog", data=data, token=super_admin_token)
    assert status == 200
    assert data["status"] == "success"

    params = {"catalog_name": catalog_name}

    def galaxies_loaded():
        status, data = api(
            "GET", "galaxy_catalog", token=view_only_token, params=params
        )
        assert status == 200
        galaxies = data["data"]["galaxies"]
        assert len(galaxies) == 92
        assert any(
            d["name"] == "6dFgs gJ0001313-055904" and d["mstar"] == 336.60756522868667
            for d in galaxies
        )

    retry_until(galaxies_loaded, timeout=80)

    # get the gcn event summary
    data = {
        "title": "gcn summary",
        "subject": "follow-up",
        "userIds": super_admin_user.id,
        "groupId": public_group.id,
        "startDate": "2019-08-13 08:18:05",
        "endDate": "2019-08-19 08:18:05",
        "localizationCumprob": 0.99,
        "showSources": False,
        "showGalaxies": True,
        "showObservations": False,
        "noText": False,
    }

    status, data = api(
        "POST",
        f"gcn_event/{dateobs}/summary",
        data=data,
        token=super_admin_token,
    )
    assert status == 200
    summary_id = data["data"]["id"]

    def summary_ready():
        status, data = api(
            "GET",
            f"gcn_event/{dateobs}/summary/{summary_id}",
            token=view_only_token,
            params=params,
        )
        assert status == 200
        assert data["data"]["text"] != "pending"
        return data["data"]["text"]

    lines = list(filter(None, retry_until(summary_ready, timeout=200).split("\n")))

    def _find(*substrings):
        # index of the first line containing all of `substrings`; asserts presence
        for i, line in enumerate(lines):
            if all(s in line for s in substrings):
                return i
        raise AssertionError(f"no summary line contains all of {substrings}")

    # Locate sections by content rather than fixed line offsets.

    # header block
    _find("TITLE: GCN SUMMARY")
    _find("SUBJECT: Follow-up")
    _find("DATE")
    _find(
        f"FROM: {super_admin_user.first_name} {super_admin_user.last_name} at ... <{super_admin_user.contact_email}>"
    )
    _find(f"reports on behalf of the {public_group.name} group:")

    # galaxies section: the count claim plus a table header carrying every column
    galaxy_idx = _find("Found **82 galaxies** in the event's localization:")
    assert any(
        all(
            col in line
            for col in (
                "Galaxy",
                "RA [deg]",
                "Dec [deg]",
                "Distance [Mpc]",
                "m_Ks [mag]",
                "m_NUV [mag]",
                "m_W1 [mag]",
                "dP_dV",
            )
        )
        for line in lines[galaxy_idx:]
    ), lines[galaxy_idx:]

    status, data = api(
        "DELETE", f"galaxy_catalog/{catalog_name}", token=super_admin_token
    )


def test_gcn_instrument_field(
    super_admin_token,
    gcn_GW190814,
):
    dateobs = gcn_GW190814.dateobs.strftime("%Y-%m-%dT%H:%M:%S")

    telescope_id, instrument_id, _, _ = add_telescope_and_instrument(
        "ZTF", super_admin_token, list(range(200, 250))
    )

    status, data = api(
        "GET",
        f"gcn_event/{dateobs}/instrument/{instrument_id}",
        token=super_admin_token,
    )
    assert status == 200
    assert data["status"] == "success"

    assert "field_ids" in data["data"]
    assert "probabilities" in data["data"]

    assert set(data["data"]["field_ids"]) == {201, 202, 246, 247}

    remove_telescope_and_instrument(telescope_id, instrument_id, super_admin_token)


def test_confirm_reject_source_in_gcn(
    super_admin_token,
    view_only_token,
    ztf_camera,
    upload_data_token,
    gcn_GW190814,
):
    dateobs = gcn_GW190814.dateobs.strftime("%Y-%m-%dT%H:%M:%S")

    obj_id = str(uuid.uuid4())
    status, data = api(
        "POST",
        "sources",
        data={
            "id": obj_id,
            "ra": 24.6258,
            "dec": -32.9024,
            "redshift": 3,
        },
        token=upload_data_token,
    )
    assert status == 200

    status, data = api("GET", f"sources/{obj_id}", token=view_only_token)
    assert status == 200

    status, data = api(
        "POST",
        "photometry",
        data={
            "obj_id": obj_id,
            "mjd": 58709 + 1,
            "instrument_id": ztf_camera.id,
            "flux": 12.24,
            "fluxerr": 0.031,
            "zp": 25.0,
            "magsys": "ab",
            "filter": "ztfg",
            "ra": 24.6258,
            "dec": -32.9024,
            "ra_unc": 0.01,
            "dec_unc": 0.01,
        },
        token=upload_data_token,
    )
    assert status == 200
    assert data["status"] == "success"

    params = {
        "sourcesIDList": obj_id,
    }
    status, data = api(
        "GET",
        f"sources_in_gcn/{dateobs}",
        params=params,
        token=upload_data_token,
    )
    assert status == 200
    assert len(data["data"]) == 0

    # confirm source
    params = {
        "source_id": obj_id,
        "localization_name": "LALInference.v1.fits.gz",
        "localization_cumprob": 0.95,
        "status": "confirmed",
        "start_date": "2019-08-13 08:18:05",
        "end_date": "2019-08-19 08:18:05",
    }

    # vetting needs no GCN-specific ACL, just the ability to write data
    status, data = api(
        "POST",
        f"sources_in_gcn/{dateobs}",
        data=params,
        token=upload_data_token,
    )
    assert status == 200, data

    params = {
        "sourcesIDList": obj_id,
    }
    status, data = api(
        "GET",
        f"sources_in_gcn/{dateobs}",
        params=params,
        token=upload_data_token,
    )
    assert status == 200
    data = data["data"]
    assert len(data) == 1
    assert data[0]["obj_id"] == obj_id
    assert data[0]["dateobs"] == dateobs
    assert data[0]["status"] == "confirmed"

    # find gcns associated to source
    status, data = api(
        "GET",
        f"associated_gcns/{obj_id}",
        token=upload_data_token,
    )
    assert status == 200
    data = data["data"]
    assert dateobs in data["gcns"]

    # reject source
    params = {
        "status": "rejected",
    }

    status, data = api(
        "PATCH",
        f"sources_in_gcn/{dateobs}/{obj_id}",
        data=params,
        token=upload_data_token,
    )
    assert status == 200, data

    params = {
        "sourcesIDList": obj_id,
    }
    status, data = api(
        "GET",
        f"sources_in_gcn/{dateobs}",
        params=params,
        token=upload_data_token,
    )
    assert status == 200
    data = data["data"]
    assert len(data) == 1
    assert data[0]["obj_id"] == obj_id
    assert data[0]["dateobs"] == dateobs
    assert data[0]["status"] == "rejected"

    # verify that no gcns are associated to source

    # find no gcns associated to source
    status, data = api(
        "GET",
        f"associated_gcns/{obj_id}",
        token=upload_data_token,
    )
    assert status == 200
    data = data["data"]
    assert len(data["gcns"]) == 0

    # mark source as unknow (delete it from the table)
    status, data = api(
        "DELETE",
        f"sources_in_gcn/{dateobs}/{obj_id}",
        token=upload_data_token,
    )
    assert status == 200, data

    params = {
        "sourcesIDList": obj_id,
    }
    status, data = api(
        "GET",
        f"sources_in_gcn/{dateobs}",
        params=params,
        token=upload_data_token,
    )
    assert status == 200
    data = data["data"]
    assert len(data) == 0


@pytest.mark.skipif(not tach_isonline, reason="GCN TACH is not online")
def test_gcn_tach(
    super_admin_token,
    view_only_token,
    gcn_GRB180116A,
):
    dateobs = gcn_GRB180116A.dateobs.strftime("%Y-%m-%dT%H:%M:%S")
    status, data = api("GET", f"gcn_event/{dateobs}", token=super_admin_token)
    assert status == 200

    data = data["data"]
    assert "aliases" in data
    assert "GRB180116A" not in data["aliases"]
    aliases_len = len(data["aliases"])

    status, data = api("POST", f"gcn_event/{dateobs}/tach", token=view_only_token)
    assert status == 403

    status, data = api("POST", f"gcn_event/{dateobs}/tach", token=super_admin_token)
    assert status == 200
    assert data["status"] == "success"

    for n_times in range(30):
        status, data = api("GET", f"gcn_event/{dateobs}", token=super_admin_token)
        if data["status"] == "success":
            if len(data["data"]["aliases"]) > 1:
                aliases = data["data"]["aliases"]
                break
            time.sleep(1)

    assert n_times < 29
    assert len(aliases) == aliases_len + 1
    assert "GRB180116A" in aliases

    status, data = api("GET", f"gcn_event/{dateobs}/tach", token=super_admin_token)

    assert status == 200
    assert data["status"] == "success"
    data = data["data"]
    assert len(data["aliases"]) == 2
    assert len(data["circulars"]) == 3
    assert data["tach_id"] is not None


def test_post_gcn_circular(super_admin_token):
    """A streamed circular is recorded on the event whose trigger id it cites."""
    import asyncio
    import threading

    from baselayer.app import models
    from skyportal.handlers.api.gcn import post_gcn_circular

    dateobs = (
        Time.now() - timedelta(seconds=int(np.random.randint(10**4, 10**5)))
    ).datetime.replace(microsecond=0)
    trigger_id = str(np.random.randint(10**8, 10**9))
    status, data = api(
        "POST",
        "gcn_event",
        data={
            "dateobs": dateobs.isoformat(),
            "trigger_id": trigger_id,
            "skymap": {"ra": 10.0, "dec": 20.0, "error": 1.0},
        },
        token=super_admin_token,
    )
    assert status == 200, data

    designation = f"GRB {uuid.uuid4().hex[:8]}"
    circular = {
        "circularId": 99999,
        "eventId": designation,
        "subject": "Test circular",
        "body": f"Trigger {trigger_id}",
        "submitter": "A. Observer at Somewhere",
        "createdOn": 1765099730768,
        "format": "text/markdown",
    }
    result = {}

    def post(record):
        async def run():
            async with models.async_plain_session_factory() as session:
                user = await session.scalar(sa.select(User).where(User.id == 1))
                session.user_or_token = user
                result["dateobs"] = await post_gcn_circular(record, session)

        thread = threading.Thread(target=lambda: asyncio.run(run()))
        thread.start()
        thread.join()

    post(circular)
    assert result.get("dateobs") == dateobs, result

    status, data = api(
        "GET", f"gcn_event/{dateobs.isoformat()}/tach", token=super_admin_token
    )
    assert status == 200, data
    assert data["data"]["circulars"] == {"99999": "Test circular"}
    assert designation in data["data"]["aliases"]

    status, data = api("GET", "gcn_circulars/99999", token=super_admin_token)
    assert status == 200, data
    stored = data["data"]
    assert stored["body"] == f"Trigger {trigger_id}"
    assert stored["event_id"] == designation
    assert stored["dateobs"] == dateobs.isoformat()
    assert stored["published_at"] == "2025-12-07T09:28:50.768000"
    assert stored["url"] == "https://gcn.nasa.gov/circulars/99999"

    # A corrected circular replaces the stored text rather than adding a row.
    post({**circular, "body": f"Trigger {trigger_id}, corrected"})
    status, data = api("GET", "gcn_circulars/99999", token=super_admin_token)
    assert status == 200, data
    assert data["data"]["body"] == f"Trigger {trigger_id}, corrected"

    status, data = api("GET", "gcn_circulars/99998", token=super_admin_token)
    assert status == 404, data


def test_gcn_allocation_triggers(
    public_group,
    super_admin_token,
    view_only_token,
    gcn_GRB180116A,
):
    dateobs = gcn_GRB180116A.dateobs.strftime("%Y-%m-%dT%H:%M:%S")

    status, data = api("GET", f"gcn_event/{dateobs}", token=super_admin_token)
    assert status == 200

    name = str(uuid.uuid4())
    status, data = api(
        "POST",
        "telescope",
        data={
            "name": name,
            "nickname": name,
            "lat": 0.0,
            "lon": 0.0,
            "elevation": 0.0,
            "diameter": 10.0,
        },
        token=super_admin_token,
    )
    assert status == 200
    assert data["status"] == "success"
    telescope_id = data["data"]["id"]

    instrument_name = str(uuid.uuid4())
    status, data = api(
        "POST",
        "instrument",
        data={
            "name": instrument_name,
            "type": "imager",
            "band": "Optical",
            "filters": ["ztfr"],
            "telescope_id": telescope_id,
            "api_classname": "ZTFAPI",
            "api_classname_obsplan": "ZTFMMAAPI",
            "field_fov_type": "circle",
            "field_fov_attributes": 3.0,
            "sensitivity_data": {
                "ztfr": {
                    "limiting_magnitude": 20.3,
                    "magsys": "ab",
                    "exposure_time": 30,
                    "zeropoint": 26.3,
                }
            },
        },
        token=super_admin_token,
    )
    assert status == 200
    assert data["status"] == "success"
    instrument_id = data["data"]["id"]

    request_data = {
        "group_id": public_group.id,
        "instrument_id": instrument_id,
        "pi": "Shri Kulkarni",
        "hours_allocated": 200,
        "validity_ranges": [
            {
                "start_date": "2021-02-27T00:00:00.000Z",
                "end_date": "3021-07-20T00:00:00.000Z",
            }
        ],
        "proposal_id": "COO-2020A-P01",
        "default_share_group_ids": [public_group.id],
    }

    status, data = api("POST", "allocation", data=request_data, token=super_admin_token)
    assert status == 200
    assert data["status"] == "success"
    allocation_id = data["data"]["id"]

    status, data = api("GET", f"allocation/{allocation_id}", token=super_admin_token)
    assert status == 200
    assert data["status"] == "success"

    status, data = api(
        "PUT",
        f"gcn_event/{dateobs}/triggered/{allocation_id}",
        data={"triggered": True},
        token=super_admin_token,
    )
    assert status == 200
    assert data["status"] == "success"

    status, data = api(
        "PUT",
        f"gcn_event/{dateobs}/triggered/{allocation_id}",
        data={"triggered": False},
        token=super_admin_token,
    )
    assert status == 200
    assert data["status"] == "success"

    # now we verify that the view_only_token can't change the triggered status
    status, data = api(
        "PUT",
        f"gcn_event/{dateobs}/triggered/{allocation_id}",
        data={"triggered": True},
        token=view_only_token,
    )
    assert status == 403

    status, data = api("GET", f"gcn_event/{dateobs}", token=super_admin_token)
    assert status == 200
    assert data["status"] == "success"
    assert data["data"]["gcn_triggers"][0]["allocation_id"] == allocation_id
    assert data["data"]["gcn_triggers"][0]["triggered"] is False


def test_gcn_autogenerated_source_has_t0(super_admin_token):
    """A source auto-created from a tight localization carries the event time as t0."""
    dateobs = (utcnow_naive() - timedelta(days=3)).replace(microsecond=0)
    payload = {
        "dateobs": dateobs.isoformat(),
        # error well under SOURCE_RADIUS_THRESHOLD, so post_gcn_source fires
        "skymap": {"ra": 42.0, "dec": 12.0, "error": 0.04},
        # no group_ids -> sitewide public group, which post_gcn_source requires
    }
    status, data = api("POST", "gcn_event", data=payload, token=super_admin_token)
    assert status == 200, data

    obj_id = f"GCN-{dateobs.strftime('%y%m%d_%H%M%S')}"
    for _ in range(30):
        status, data = api("GET", f"sources/{obj_id}", token=super_admin_token)
        if status == 200:
            break
        time.sleep(1)
    assert status == 200, f"source {obj_id} was never created: {data}"
    assert data["data"]["t0"] == pytest.approx(Time(dateobs.isoformat()).mjd)


def test_default_gcn_tag_matches_on_notice_type(super_admin_token, user):
    """A DefaultGcnTag scoped by notice_types matches an event with that notice.

    The filter key was read as "notice_type" while the presence check used
    "notice_types", so every notice-type-scoped default raised KeyError and was
    silently skipped by the surrounding except. The positive case below is what
    distinguishes the bug: before the fix no such tag was ever returned.

    Calls add_default_gcn_tags directly -- the handler only runs the default-tag
    pass when it ingests a new skymap, so re-posting an existing event does not
    exercise it.
    """
    datafile = (
        f"{os.path.dirname(__file__)}/../../data/GRB180116A_Fermi_GBM_Gnd_Pos.xml"
    )
    with open(datafile, "rb") as fid:
        payload = fid.read()
    dateobs = "2018-01-16 00:36:53"

    status, data = api(
        "POST", "gcn_event", data={"xml": payload}, token=super_admin_token
    )
    assert status in (200, 400), data  # 400 if an earlier test already posted it

    status, data = api("GET", f"gcn_event/{dateobs}", token=super_admin_token)
    assert status == 200, data
    notice_types = [n["notice_type"] for n in data["data"]["gcn_notices"]]
    assert notice_types, "event has no notices to match on"

    matching, nonmatching = str(uuid.uuid4()), str(uuid.uuid4())
    user_id = user.id
    with DBSession() as session:
        session.add_all(
            [
                DefaultGcnTag(
                    requester_id=user.id,
                    default_tag_name=matching,
                    filters={"notice_types": [notice_types[0]]},
                ),
                DefaultGcnTag(
                    requester_id=user.id,
                    default_tag_name=nonmatching,
                    filters={"notice_types": ["NOT_A_REAL_NOTICE_TYPE"]},
                ),
            ]
        )
        session.commit()

    try:
        with DBSession() as session:
            # re-fetch: the fixture instance is detached, and the
            # access-controlled select lazy-loads user.acls
            u = session.get(User, user_id)
            session.user_or_token = u
            produced = {
                tag.text
                for tag in add_default_gcn_tags(
                    u, session, dateobs=Time(dateobs).datetime
                )
            }
        assert matching in produced, (
            f"notice-type-scoped default was not applied; produced={produced}"
        )
        assert nonmatching not in produced, "a non-matching notice type was applied"
    finally:
        with DBSession() as session:
            for name in (matching, nonmatching):
                row = session.scalar(
                    sa.select(DefaultGcnTag).where(
                        DefaultGcnTag.default_tag_name == name
                    )
                )
                if row is not None:
                    session.delete(row)
            session.commit()


def test_gcn_events_reject_unparseable_date_range(super_admin_token):
    for param in ["startDate", "endDate"]:
        status, data = api(
            "GET", "gcn_event", token=super_admin_token, params={param: "yesterday"}
        )
        assert status == 400, data
        assert f"Invalid {param}" in data["message"]


def test_gcn_events_filtered_by_mmadetector(super_admin_token):
    """The detector page links to the events a detector contributed to."""

    def make_detector():
        name = str(uuid.uuid4())
        status, data = api(
            "POST",
            "mmadetector",
            data={
                "name": name,
                "nickname": name,
                "type": "gravitational-wave",
                "fixed_location": False,
            },
            token=super_admin_token,
        )
        assert status == 200, data
        return name, data["data"]["id"]

    def make_event(tag):
        # a cone event is enough; the link comes from the tag matching a nickname
        dateobs = (
            Time.now() - timedelta(seconds=int(np.random.randint(10**5, 10**7)))
        ).datetime.replace(microsecond=0)
        status, data = api(
            "POST",
            "gcn_event",
            data={
                "dateobs": dateobs.isoformat(),
                "trigger_id": str(np.random.randint(10**8, 10**9)),
                "skymap": {"ra": 42.0, "dec": 12.0, "error": 0.1},
                "tags": [tag],
            },
            token=super_admin_token,
        )
        assert status == 200, data
        return dateobs.isoformat()

    mine_name, mine_id = make_detector()
    other_name, other_id = make_detector()
    mine_dateobs = make_event(mine_name)
    other_dateobs = make_event(other_name)

    status, data = api(
        "GET",
        "gcn_event",
        params={"mmadetectorIds": str(mine_id)},
        token=super_admin_token,
    )
    assert status == 200, data
    dateobs_list = [event["dateobs"] for event in data["data"]["events"]]
    assert any(d.startswith(mine_dateobs) for d in dateobs_list), dateobs_list
    assert not any(d.startswith(other_dateobs) for d in dateobs_list), (
        "an event from another detector leaked into the filter"
    )

    # both detectors at once
    status, data = api(
        "GET",
        "gcn_event",
        params={"mmadetectorIds": f"{mine_id},{other_id}"},
        token=super_admin_token,
    )
    assert status == 200, data
    dateobs_list = [event["dateobs"] for event in data["data"]["events"]]
    assert any(d.startswith(mine_dateobs) for d in dateobs_list)
    assert any(d.startswith(other_dateobs) for d in dateobs_list)


def test_gcn_xml_links_mmadetectors(super_admin_token):
    """The VOEvent path links detectors named by the notice's tags.

    GW190425_initial.xml is tagged L1 and V1, so a detector nicknamed L1 must
    come back attached to the event.
    """
    status, _ = api(
        "POST",
        "mmadetector",
        data={
            "name": f"LIGO Livingston {uuid.uuid4().hex[:6]}",
            "nickname": "L1",
            "type": "gravitational-wave",
            "fixed_location": False,
        },
        token=super_admin_token,
    )
    assert status in (200, 400), "detector could not be created"

    dateobs = "2019-04-25 08:18:05"
    # the event is shared with test_gcn_GW, which re-posts it when absent, so
    # dropping it here keeps this test independent of ordering
    api("DELETE", f"gcn_event/{dateobs}", token=super_admin_token)

    datafile = f"{os.path.dirname(__file__)}/../../data/GW190425_initial.xml"
    with open(datafile, "rb") as fid:
        payload = fid.read()
    status, data = api(
        "POST", "gcn_event", data={"xml": payload}, token=super_admin_token
    )
    assert status == 200, data

    status, data = api("GET", f"gcn_event/{dateobs}", token=super_admin_token)
    assert status == 200, data
    nicknames = [d["nickname"] for d in data["data"].get("detectors", [])]
    assert "L1" in nicknames, f"the VOEvent path did not link L1: {nicknames}"


def test_gcn_links_mmadetector_by_alias(super_admin_token):
    """A notice naming a detector by an alias still links it."""
    alias = f"XA{uuid.uuid4().hex[:6]}"
    nickname = f"XN{uuid.uuid4().hex[:6]}"
    status, data = api(
        "POST",
        "mmadetector",
        data={
            "name": nickname,
            "nickname": nickname,
            "aliases": [alias],
            "type": "gamma-ray-burst",
            "fixed_location": False,
        },
        token=super_admin_token,
    )
    assert status == 200, data

    dateobs = (
        Time.now() - timedelta(seconds=int(np.random.randint(10**5, 10**7)))
    ).datetime.replace(microsecond=0)
    status, data = api(
        "POST",
        "gcn_event",
        data={
            "dateobs": dateobs.isoformat(),
            "trigger_id": str(np.random.randint(10**8, 10**9)),
            "skymap": {"ra": 42.0, "dec": 12.0, "error": 0.1},
            # the alias, never the nickname
            "tags": [alias],
        },
        token=super_admin_token,
    )
    assert status == 200, data

    status, data = api(
        "GET", f"gcn_event/{dateobs.isoformat()}", token=super_admin_token
    )
    assert status == 200, data
    assert nickname in [d["nickname"] for d in data["data"]["detectors"]]


def test_gcn_tags_are_not_duplicated_by_repeat_notices(super_admin_token):
    """Every notice re-emits the event's tags; they must be stored once."""
    dateobs = (
        Time.now() - timedelta(seconds=int(np.random.randint(10**5, 10**7)))
    ).datetime.replace(microsecond=0)
    trigger_id = str(np.random.randint(10**8, 10**9))
    payload = {
        "dateobs": dateobs.isoformat(),
        "trigger_id": trigger_id,
        "skymap": {"ra": 42.0, "dec": 12.0, "error": 0.1},
        "tags": ["GRB", "TESTDUP"],
    }

    for _ in range(3):
        status, data = api("POST", "gcn_event", data=payload, token=super_admin_token)
        assert status == 200, data

    status, data = api(
        "GET", f"gcn_event/{dateobs.isoformat()}", token=super_admin_token
    )
    assert status == 200, data
    tags = data["data"]["tags"]
    assert tags.count("TESTDUP") == 1, tags


def test_gcn_detector_links_are_additive(super_admin_token):
    """A later notice naming one detector must not unlink the other."""
    first = f"XF{uuid.uuid4().hex[:6]}"
    second = f"XS{uuid.uuid4().hex[:6]}"
    for nickname in (first, second):
        status, data = api(
            "POST",
            "mmadetector",
            data={
                "name": nickname,
                "nickname": nickname,
                "type": "gravitational-wave",
                "fixed_location": False,
            },
            token=super_admin_token,
        )
        assert status == 200, data

    dateobs = (
        Time.now() - timedelta(seconds=int(np.random.randint(10**5, 10**7)))
    ).datetime.replace(microsecond=0)
    trigger_id = str(np.random.randint(10**8, 10**9))
    base = {
        "dateobs": dateobs.isoformat(),
        "trigger_id": trigger_id,
        "skymap": {"ra": 42.0, "dec": 12.0, "error": 0.1},
    }

    status, data = api(
        "POST", "gcn_event", data={**base, "tags": [first]}, token=super_admin_token
    )
    assert status == 200, data
    status, data = api(
        "POST", "gcn_event", data={**base, "tags": [second]}, token=super_admin_token
    )
    assert status == 200, data

    status, data = api(
        "GET", f"gcn_event/{dateobs.isoformat()}", token=super_admin_token
    )
    assert status == 200, data
    nicknames = [d["nickname"] for d in data["data"]["detectors"]]
    assert first in nicknames and second in nicknames, nicknames


def test_gcn_event_associations(super_admin_token):
    """An event lists the associations the service recorded, and they can be ruled on."""
    import asyncio
    import threading

    from baselayer.app import models
    from skyportal.models import GcnAssociationRule, Group, User
    from skyportal.utils.gcn_crossmatch import associate_events

    with models.DBSession() as session:
        group_id = session.scalar(sa.select(Group.id).order_by(Group.id).limit(1))
        if not session.scalar(sa.select(GcnAssociationRule)):
            session.add(
                GcnAssociationRule(
                    group_id=group_id,
                    detector_type_1="gravitational-wave",
                    detector_type_2="gravitational-wave",
                    days=1.0,
                    min_consistency=0.5,
                )
            )
            session.commit()

    ra, dec = float(np.random.uniform(0, 360)), float(np.random.uniform(-20, 20))
    # inside the pass's max_event_age window, or nothing is associated
    base = (
        Time.now() - timedelta(seconds=int(np.random.randint(10**4, 10**5)))
    ).datetime.replace(microsecond=0)
    coincident = base + timedelta(hours=1)

    def post(dateobs, ra, dec):
        status, data = api(
            "POST",
            "gcn_event",
            data={
                "dateobs": dateobs.isoformat(),
                "trigger_id": str(np.random.randint(10**8, 10**9)),
                "skymap": {"ra": ra, "dec": dec, "error": 1.0},
                "tags": ["TEST"],
            },
            token=super_admin_token,
        )
        assert status == 200, data

    post(base, ra, dec)
    post(coincident, ra, dec)

    async def run():
        async with models.async_plain_session_factory() as session:
            user = await session.scalar(sa.select(User).where(User.id == 1))
            session.user_or_token = user
            await associate_events(session, user)

    # in its own thread: a Playwright test earlier in the session leaves an
    # event loop running, and asyncio.run refuses to nest inside one
    thread = threading.Thread(target=lambda: asyncio.run(run()))
    thread.start()
    thread.join()

    status, data = api(
        "GET", f"gcn_event/{base.isoformat()}/associations", token=super_admin_token
    )
    assert status == 200, data
    found = [a for a in data["data"] if a["dateobs"].startswith(coincident.isoformat())]
    assert found, data["data"]
    association = found[0]
    assert association["overlap"] > 1.0
    assert association["status"] == "pending"

    # a tighter cut than this pair's separation hides it
    status, data = api(
        "GET",
        f"gcn_event/{base.isoformat()}/associations",
        params={"maxDays": 0.001},
        token=super_admin_token,
    )
    assert status == 200, data
    assert not [
        a for a in data["data"] if a["dateobs"].startswith(coincident.isoformat())
    ], "a pair outside the requested window was returned"

    # rule on it, and it drops out of the default (non-rejected) listing
    status, data = api(
        "PATCH",
        f"gcn_event/{base.isoformat()}/associations/{association['id']}",
        data={"status": "rejected", "explanation": "unrelated"},
        token=super_admin_token,
    )
    assert status == 200, data

    status, data = api(
        "GET", f"gcn_event/{base.isoformat()}/associations", token=super_admin_token
    )
    assert status == 200, data
    assert not [a for a in data["data"] if a["id"] == association["id"]]

    status, data = api(
        "GET",
        f"gcn_event/{base.isoformat()}/associations",
        params={"includeRejected": True},
        token=super_admin_token,
    )
    assert status == 200, data
    ruled = [a for a in data["data"] if a["id"] == association["id"]]
    assert ruled and ruled[0]["status"] == "rejected", data["data"]


def test_association_rules_cut_per_group(
    super_admin_token, view_only_token, public_group, public_group2
):
    """A group's tighter window hides a pair another group still sees.

    The overlap is measured once for the pair; the cut belongs to the group
    reading it.
    """
    import asyncio
    import threading

    from baselayer.app import models
    from skyportal.models import GcnAssociationRule, User
    from skyportal.utils.gcn_crossmatch import associate_events

    nickname = f"XN{uuid.uuid4().hex[:6]}"
    status, data = api(
        "POST",
        "mmadetector",
        data={
            "name": nickname,
            "nickname": nickname,
            "type": "neutrino",
            "fixed_location": False,
        },
        token=super_admin_token,
    )
    assert status == 200, data

    # a generous rule on the group the view-only user belongs to, so the pass
    # records the pair and that user can see it
    status, data = api(
        "POST",
        "gcn_association_rules",
        data={
            "group_id": public_group.id,
            "detector_type_1": "neutrino",
            "detector_type_2": "neutrino",
            "days": 1.0,
            "min_consistency": 0.5,
        },
        token=view_only_token,
    )
    assert status == 200, data

    ra, dec = float(np.random.uniform(0, 360)), float(np.random.uniform(-20, 20))
    base = (
        Time.now() - timedelta(seconds=int(np.random.randint(10**4, 10**5)))
    ).datetime.replace(microsecond=0)
    later = base + timedelta(hours=1)
    for dateobs in (base, later):
        status, data = api(
            "POST",
            "gcn_event",
            data={
                "dateobs": dateobs.isoformat(),
                "trigger_id": str(np.random.randint(10**8, 10**9)),
                "skymap": {"ra": ra, "dec": dec, "error": 1.0},
                "tags": [nickname],
            },
            token=super_admin_token,
        )
        assert status == 200, data

    async def run():
        async with models.async_plain_session_factory() as session:
            user = await session.scalar(sa.select(User).where(User.id == 1))
            session.user_or_token = user
            await associate_events(session, user)

    thread = threading.Thread(target=lambda: asyncio.run(run()))
    thread.start()
    thread.join()

    def sees_it(token):
        status, data = api(
            "GET", f"gcn_event/{base.isoformat()}/associations", token=token
        )
        assert status == 200, data
        return bool(
            [a for a in data["data"] if a["dateobs"].startswith(later.isoformat())]
        )

    assert sees_it(view_only_token), "the rule's owner cannot see the pair"

    # a second group judges neutrino pairs on seconds
    status, data = api(
        "POST",
        "gcn_association_rules",
        data={
            "group_id": public_group2.id,
            "detector_type_1": "neutrino",
            "detector_type_2": "neutrino",
            "days": 0.0001,
            "min_consistency": 0.5,
        },
        token=super_admin_token,
    )
    assert status == 200, data

    assert sees_it(view_only_token), "another group's rule narrowed this one's view"

    with models.DBSession() as session:
        assert session.query(GcnAssociationRule).count() >= 2


def test_search_for_associations_on_demand(super_admin_token, public_group):
    """POSTing to the endpoint finds pairs without waiting for the service."""
    nickname = f"XP{uuid.uuid4().hex[:6]}"
    status, data = api(
        "POST",
        "mmadetector",
        data={
            "name": nickname,
            "nickname": nickname,
            "type": "x-ray",
            "fixed_location": False,
        },
        token=super_admin_token,
    )
    assert status == 200, data

    status, data = api(
        "POST",
        "gcn_association_rules",
        data={
            "group_id": public_group.id,
            "detector_type_1": "x-ray",
            "detector_type_2": "x-ray",
            "days": 1.0,
            "min_consistency": 0.5,
        },
        token=super_admin_token,
    )
    assert status == 200, data

    ra, dec = float(np.random.uniform(0, 360)), float(np.random.uniform(-20, 20))
    base = (
        Time.now() - timedelta(seconds=int(np.random.randint(10**4, 10**5)))
    ).datetime.replace(microsecond=0)
    partner = base + timedelta(minutes=40)
    for dateobs, offset in ((base, 0.0), (partner, 0.01)):
        status, data = api(
            "POST",
            "gcn_event",
            data={
                "dateobs": dateobs.isoformat(),
                "trigger_id": str(np.random.randint(10**8, 10**9)),
                "skymap": {"ra": ra + offset, "dec": dec + offset, "error": 0.05},
                "tags": [nickname],
            },
            token=super_admin_token,
        )
        assert status == 200, data

    status, data = api(
        "POST", f"gcn_event/{base.isoformat()}/associations", token=super_admin_token
    )
    assert status == 200, data

    status, data = api(
        "GET", f"gcn_event/{base.isoformat()}/associations", token=super_admin_token
    )
    assert status == 200, data
    found = [a for a in data["data"] if a["dateobs"].startswith(partner.isoformat())]
    assert found, data["data"]
    assert found[0]["overlap"] > 1.0, found[0]


def test_unmeasured_consistency_is_not_treated_as_zero(super_admin_token, public_group):
    """A pair recorded before consistency existed must not be cut as disjoint.

    NULL means not yet measured; scoring it 0 hid such rows behind every rule.
    """
    from baselayer.app import models
    from skyportal.models import GcnEventAssociation

    nickname = f"XU{uuid.uuid4().hex[:6]}"
    status, data = api(
        "POST",
        "mmadetector",
        data={
            "name": nickname,
            "nickname": nickname,
            "type": "x-ray",
            "fixed_location": False,
        },
        token=super_admin_token,
    )
    assert status == 200, data

    status, data = api(
        "POST",
        "gcn_association_rules",
        data={
            "group_id": public_group.id,
            "detector_type_1": "x-ray",
            "detector_type_2": "x-ray",
            "days": 1.0,
            "min_consistency": 0.9,
        },
        token=super_admin_token,
    )
    assert status == 200, data

    ra, dec = float(np.random.uniform(0, 360)), float(np.random.uniform(-20, 20))
    base = (
        Time.now() - timedelta(seconds=int(np.random.randint(10**4, 10**5)))
    ).datetime.replace(microsecond=0)
    partner = base + timedelta(hours=1)
    for dateobs in (base, partner):
        status, data = api(
            "POST",
            "gcn_event",
            data={
                "dateobs": dateobs.isoformat(),
                "trigger_id": str(np.random.randint(10**8, 10**9)),
                "skymap": {"ra": ra, "dec": dec, "error": 1.0},
                "tags": [nickname],
            },
            token=super_admin_token,
        )
        assert status == 200, data

    with models.DBSession() as session:
        session.add(
            GcnEventAssociation(
                dateobs_1=base,
                dateobs_2=partner,
                overlap=42.0,
                consistency=None,
                dt_days=1 / 24,
                confirmer_id=1,
            )
        )
        session.commit()

    status, data = api(
        "GET", f"gcn_event/{base.isoformat()}/associations", token=super_admin_token
    )
    assert status == 200, data
    found = [a for a in data["data"] if a["dateobs"].startswith(partner.isoformat())]
    assert found, "an unmeasured association was cut by the consistency rule"
    assert found[0]["consistency"] is None


def test_association_rule_tags_narrow_which_pairs_count(
    super_admin_token, public_group
):
    """ "GW with GRB" can be narrowed to the GW events tagged BNS or NSBH."""
    import asyncio
    import threading

    from baselayer.app import models
    from skyportal.models import User
    from skyportal.utils.gcn_crossmatch import associate_events

    gw = f"XW{uuid.uuid4().hex[:6]}"
    grb = f"XB{uuid.uuid4().hex[:6]}"
    for nickname, kind in ((gw, "gravitational-wave"), (grb, "gamma-ray-burst")):
        status, data = api(
            "POST",
            "mmadetector",
            data={
                "name": nickname,
                "nickname": nickname,
                "type": kind,
                "fixed_location": False,
            },
            token=super_admin_token,
        )
        assert status == 200, data

    status, data = api(
        "POST",
        "gcn_association_rules",
        data={
            "group_id": public_group.id,
            "detector_type_1": "gravitational-wave",
            "detector_type_2": "gamma-ray-burst",
            "tags_1": ["BNS", "NSBH"],
            "days": 1.0,
            "min_consistency": 0.1,
        },
        token=super_admin_token,
    )
    assert status == 200, data

    ra, dec = float(np.random.uniform(0, 360)), float(np.random.uniform(-20, 20))
    base = (
        Time.now() - timedelta(seconds=int(np.random.randint(10**4, 10**5)))
    ).datetime.replace(microsecond=0)
    partner = base + timedelta(hours=1)

    def post(dateobs, tags):
        status, data = api(
            "POST",
            "gcn_event",
            data={
                "dateobs": dateobs.isoformat(),
                "trigger_id": str(np.random.randint(10**8, 10**9)),
                "skymap": {"ra": ra, "dec": dec, "error": 1.0},
                "tags": tags,
            },
            token=super_admin_token,
        )
        assert status == 200, data

    # a BBH gravitational wave: the rule wants BNS or NSBH
    post(base, [gw, "BBH"])
    post(partner, [grb, "GRB"])

    async def run():
        async with models.async_plain_session_factory() as session:
            user = await session.scalar(sa.select(User).where(User.id == 1))
            session.user_or_token = user
            await associate_events(session, user)

    thread = threading.Thread(target=lambda: asyncio.run(run()))
    thread.start()
    thread.join()

    def visible():
        status, data = api(
            "GET", f"gcn_event/{base.isoformat()}/associations", token=super_admin_token
        )
        assert status == 200, data
        return [a for a in data["data"] if a["dateobs"].startswith(partner.isoformat())]

    assert not visible(), "a BBH event matched a rule asking for BNS or NSBH"

    # tag it BNS and the same pair now qualifies
    from skyportal.models import GcnTag

    with models.DBSession() as session:
        session.add(GcnTag(dateobs=base, text="BNS", sent_by_id=1))
        session.commit()

    assert visible(), "the pair did not qualify once the GW was tagged BNS"


def test_gcn_tags_can_be_filtered_by_messenger(super_admin_token):
    """The rule form offers a messenger's own tags, not every tag in the database."""
    gw = f"XT{uuid.uuid4().hex[:6]}"
    status, data = api(
        "POST",
        "mmadetector",
        data={
            "name": gw,
            "nickname": gw,
            "type": "gravitational-wave",
            "fixed_location": False,
        },
        token=super_admin_token,
    )
    assert status == 200, data

    gw_tag = f"BNSISH{uuid.uuid4().hex[:6]}"
    other_tag = f"XRAYISH{uuid.uuid4().hex[:6]}"
    for tags in ([gw, gw_tag], [other_tag]):
        dateobs = (
            Time.now() - timedelta(seconds=int(np.random.randint(10**4, 10**5)))
        ).datetime.replace(microsecond=0)
        status, data = api(
            "POST",
            "gcn_event",
            data={
                "dateobs": dateobs.isoformat(),
                "trigger_id": str(np.random.randint(10**8, 10**9)),
                "skymap": {"ra": 42.0, "dec": 12.0, "error": 1.0},
                "tags": tags,
            },
            token=super_admin_token,
        )
        assert status == 200, data

    status, data = api("GET", "gcn_event/tags", token=super_admin_token)
    assert status == 200, data
    assert gw_tag in data["data"] and other_tag in data["data"], "unfiltered list"

    status, data = api(
        "GET",
        "gcn_event/tags",
        params={"detectorType": "gravitational-wave"},
        token=super_admin_token,
    )
    assert status == 200, data
    assert gw_tag in data["data"], data["data"]
    assert other_tag not in data["data"], (
        "a tag from an event of another messenger was offered"
    )


@pytest.mark.flaky(reruns=2)
def test_gcn_event_summary(super_admin_token, view_only_token):
    """The summary round-trips, keeps a history, and clears."""
    datafile = f"{os.path.dirname(__file__)}/../../data/GW190425_initial.xml"

    dateobs = "2019-04-25 08:18:05"
    post_gcn_event_if_missing(dateobs, super_admin_token, xml_file=datafile)

    status, data = api(
        "PATCH",
        f"gcn_event/{dateobs}",
        data={"summary": "A binary neutron star merger."},
        token=super_admin_token,
    )
    assert status == 200

    status, data = api("GET", f"gcn_event/{dateobs}", token=super_admin_token)
    assert status == 200
    assert data["data"]["summary"] == "A binary neutron star merger."
    history = data["data"]["summary_history"]
    assert history[0]["summary"] == "A binary neutron star merger."
    assert history[0]["is_bot"] is False

    # A second summary is prepended, leaving the first readable.
    status, _ = api(
        "PATCH",
        f"gcn_event/{dateobs}",
        data={"summary": "Now with an optical counterpart."},
        token=super_admin_token,
    )
    assert status == 200
    status, data = api("GET", f"gcn_event/{dateobs}", token=super_admin_token)
    history = data["data"]["summary_history"]
    assert [entry["summary"] for entry in history[:2]] == [
        "Now with an optical counterpart.",
        "A binary neutron star merger.",
    ]

    # Clearing empties the summary but keeps the record of what was there.
    status, _ = api(
        "PATCH", f"gcn_event/{dateobs}", data={"summary": None}, token=super_admin_token
    )
    assert status == 200
    status, data = api("GET", f"gcn_event/{dateobs}", token=super_admin_token)
    assert data["data"]["summary"] is None
    assert len(data["data"]["summary_history"]) == 3

    # A read-only token has no "Manage GCNs" ACL, so the decorator answers 403.
    status, _ = api(
        "PATCH",
        f"gcn_event/{dateobs}",
        data={"summary": "Not allowed."},
        token=view_only_token,
    )
    assert status == 403


def test_gcn_event_patch_without_a_summary(super_admin_token):
    status, data = api(
        "PATCH", "gcn_event/2019-04-25 08:18:05", data={}, token=super_admin_token
    )
    assert status == 400
    assert "Nothing to update" in data["message"]


def test_summary_context_states_the_measurements():
    """The model is handed parsed values, not the circular prose."""
    from types import SimpleNamespace

    event = SimpleNamespace(
        dateobs="2026-09-03T12:36:47",
        aliases=["GRB 260903A"],
        tags=["SVOM"],
    )
    extractions = [
        SimpleNamespace(
            circular_id=45517,
            data={
                "classification": {"classification": "GRB", "subtype": "XRF candidate"}
            },
        ),
        SimpleNamespace(
            circular_id=45516,
            data={
                "telescope_name": "Liverpool Telescope",
                "photometry": [
                    {
                        "filter": "r",
                        "mag": 22.73,
                        "mag_error": 0.26,
                        "obs_mjd": 61287.04889,
                    },
                    {"filter": "g", "limiting_mag": 22.37, "obs_mjd": 61287.03369},
                ],
            },
        ),
        SimpleNamespace(circular_id=45503, data={"retraction": True}),
    ]
    context = _summary_context(event, extractions)
    assert "GRB 260903A" in context
    assert "classified GRB (XRF candidate)" in context
    assert "r = 22.73 +/- 0.26 at MJD 61287.04889" in context
    assert "g > 22.37" in context
    assert "RETRACTION" in context


def test_summary_context_caps_the_photometry():
    """A long light curve is truncated rather than flooding the prompt."""
    from types import SimpleNamespace

    from skyportal.handlers.api.gcn import _SUMMARY_MAX_ROWS

    rows = [
        {"filter": "r", "mag": 20.0 + i / 100} for i in range(_SUMMARY_MAX_ROWS + 5)
    ]
    context = _summary_context(
        SimpleNamespace(dateobs="2026-01-01T00:00:00", aliases=[], tags=[]),
        [SimpleNamespace(circular_id=1, data={"photometry": rows})],
    )
    assert "and 5 further rows" in context
