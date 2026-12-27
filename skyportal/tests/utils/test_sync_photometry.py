"""Unit tests for photometry group sync payload building, enqueueing, and delivery."""

import asyncio
import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import numpy as np
import pytest
import sqlalchemy as sa

from skyportal.models.photometry import PHOT_SYS, PHOT_ZP
from skyportal.models.sync_queue import SyncQueue
from skyportal.utils.sync_enqueue import enqueue_sync_many
from skyportal.utils.sync_marker import assert_marker_scoped_to_link


def _load_group_sync_module():
    """Import services/group_sync/group_sync.py without connecting to PostgreSQL."""
    mod_name = "_test_group_sync_photometry_unit"
    if mod_name in sys.modules:
        return sys.modules[mod_name]

    path = (
        Path(__file__).resolve().parents[3]
        / "services"
        / "group_sync"
        / "group_sync.py"
    )
    spec = importlib.util.spec_from_file_location(mod_name, path)
    mod = importlib.util.module_from_spec(spec)
    with patch("baselayer.app.models.init_db", return_value=None):
        spec.loader.exec_module(mod)
    sys.modules[mod_name] = mod
    return mod


def _fake_photometry(**overrides):
    defaults = {
        "id": 5_000_000_123,  # > 32-bit INT_MAX to exercise BigInteger PKs
        "obj_id": "ZTF26abcde",
        "mjd": 60500.25,
        "filter": "ztfg",
        "flux": 12.5,
        "fluxerr": 0.4,
        "origin": "sedm_pipe",
        "ra": 180.123,
        "dec": -12.456,
        "ra_unc": 0.05,
        "dec_unc": 0.06,
        "ref_flux": None,
        "ref_fluxerr": None,
        "original_user_data": {"limiting_mag": 20.7, "magsys": "ab"},
        "altdata": {"flags": [1, 2], "seeing": 1.4},
        "owner": SimpleNamespace(username="alice"),
        "instrument": SimpleNamespace(name="ZTF"),
        "streams": [],
    }
    defaults.update(overrides)
    return SimpleNamespace(**defaults)


def test_sync_queue_local_id_is_biginteger():
    assert isinstance(SyncQueue.__table__.c.local_id.type, sa.BigInteger)


def test_source_marker_allowed_for_photometry_only_link():
    link = SimpleNamespace(
        peer_instance=SimpleNamespace(url="https://fritz.science"),
        data_types=["photometry"],
    )
    # Photometry delivery saves the source on the partner first; must be permitted.
    assert_marker_scoped_to_link("https://fritz.science|alice|source|42", link)
    assert_marker_scoped_to_link(
        "https://fritz.science|alice|photometry|5000000123", link
    )


def test_build_photometry_payload_detection_and_altdata():
    gs = _load_group_sync_module()
    phot = _fake_photometry(ref_flux=100.0, ref_fluxerr=2.0)

    body = gs._build_photometry_payload(
        phot,
        partner_instrument_id=77,
        partner_group_id=9,
        sender_url="https://fritz.science",
    )

    assert body["obj_id"] == "ZTF26abcde"
    assert body["instrument_id"] == 77
    assert body["mjd"] == 60500.25
    assert body["filter"] == "ztfg"
    assert body["flux"] == 12.5
    assert body["fluxerr"] == 0.4
    assert body["zp"] == PHOT_ZP
    assert body["magsys"] == PHOT_SYS
    assert body["group_ids"] == [9]
    assert body["sync_marker"] == "https://fritz.science|alice|photometry|5000000123"
    assert body["origin"] == "sedm_pipe"
    assert body["ra"] == 180.123
    assert body["dec"] == -12.456
    assert body["ra_unc"] == 0.05
    assert body["dec_unc"] == 0.06
    assert body["ref_flux"] == 100.0
    assert body["ref_fluxerr"] == 2.0
    assert body["ref_zp"] == PHOT_ZP
    assert body["limiting_mag"] == 20.7
    # Wrapped in a 1-element list so list-valued altdata keys survive broadcast logic.
    assert body["altdata"] == [{"flags": [1, 2], "seeing": 1.4}]


def test_build_photometry_payload_upper_limit_keeps_explicit_null_flux():
    gs = _load_group_sync_module()
    phot = _fake_photometry(
        flux=float("nan"),
        ra=None,
        dec=None,
        ra_unc=None,
        dec_unc=None,
        altdata="{}",
        original_user_data={"limiting_mag": 21.3, "magsys": "ab"},
    )

    body = gs._build_photometry_payload(
        phot,
        partner_instrument_id=77,
        partner_group_id=9,
        sender_url="https://fritz.science",
    )

    assert "flux" in body and body["flux"] is None
    assert body["fluxerr"] == 0.4
    assert body["limiting_mag"] == 21.3
    assert "altdata" not in body
    assert "ra" not in body


def test_build_photometry_payload_parses_json_string_altdata():
    gs = _load_group_sync_module()
    phot = _fake_photometry(altdata='{"source": "forced"}')

    body = gs._build_photometry_payload(
        phot,
        partner_instrument_id=12,
        partner_group_id=3,
        sender_url="https://icare.example",
    )

    assert body["altdata"] == [{"source": "forced"}]


def test_deliver_photometry_happy_path_and_guards(monkeypatch):
    gs = _load_group_sync_module()
    monkeypatch.setattr(gs, "_partner_instrument_ids", {})
    assert "photometry" in gs.DELIVERERS

    phot = _fake_photometry()
    row = SimpleNamespace(id=11, link_id=22, local_id=phot.id)
    link = SimpleNamespace(
        id=22,
        group_id=5,
        partner_group_id=8,
        peer_instance_id=3,
        state="active",
        direction="outgoing",
        bot_token="secret-token",
    )
    peer = SimpleNamespace(id=3, url="https://partner.example")
    source_row = SimpleNamespace(id=99, obj_id=phot.obj_id)

    deleted = []
    monkeypatch.setattr(gs, "_delete_row", lambda session, rid: deleted.append(rid))
    monkeypatch.setattr(gs, "_this_instance_url", lambda: "https://fritz.science")
    monkeypatch.setattr(
        gs,
        "peer_get",
        lambda p, path, params, token: (
            [{"id": 505}] if params == {"name": "ZTF"} else []
        ),
    )
    posted = []
    monkeypatch.setattr(
        gs,
        "peer_post",
        lambda p, path, body, token: (
            posted.append((path, body, token)) or {"active": True}
        ),
    )

    # Sequence of session.scalar calls inside _deliver_photometry:
    # 1. Photometry, 2. PhotometrySyncCopy, 3. GroupSyncLink, 4. PeerInstance,
    # 5. Source, 6. Obj (inside _save_source_on_partner)
    obj = SimpleNamespace(id=phot.obj_id, ra=180.0, dec=-12.0)
    session = MagicMock()
    session.scalar.side_effect = [phot, None, link, peer, source_row, obj]

    gs._deliver_photometry(session, row)

    assert deleted == [11]
    assert [p[0] for p in posted] == ["/api/sources", "/api/photometry"]
    assert posted[0][1]["group_ids"] == [8]
    assert posted[1][1]["instrument_id"] == 505
    assert posted[1][1]["sync_marker"] == (
        f"https://fritz.science|alice|photometry|{phot.id}"
    )


def test_deliver_photometry_drops_copy_and_stream_restricted(monkeypatch):
    gs = _load_group_sync_module()
    row = SimpleNamespace(id=12, link_id=22, local_id=55)
    deleted = []
    monkeypatch.setattr(gs, "_delete_row", lambda session, rid: deleted.append(rid))
    peer_called = []
    monkeypatch.setattr(gs, "peer_post", lambda *a, **kw: peer_called.append(True))

    # 1. Existing PhotometrySyncCopy -> dropped without calling peer
    session = MagicMock()
    session.scalar.side_effect = [_fake_photometry(id=55), 999]
    gs._deliver_photometry(session, row)
    assert deleted == [12]
    assert peer_called == []

    # 2. Stream-restricted photometry -> dropped without calling peer
    deleted.clear()
    session = MagicMock()
    session.scalar.side_effect = [
        _fake_photometry(id=55, streams=[SimpleNamespace(id=1)]),
        None,
    ]
    gs._deliver_photometry(session, row)
    assert deleted == [12]
    assert peer_called == []


def test_deliver_photometry_raises_when_partner_missing_instrument(monkeypatch):
    gs = _load_group_sync_module()
    phot = _fake_photometry()
    row = SimpleNamespace(id=13, link_id=22, local_id=phot.id)
    link = SimpleNamespace(
        id=22,
        group_id=5,
        partner_group_id=8,
        peer_instance_id=3,
        state="active",
        direction="outgoing",
        bot_token="secret-token",
    )
    peer = SimpleNamespace(id=3, url="https://partner.example")
    source_row = SimpleNamespace(id=99, obj_id=phot.obj_id)

    monkeypatch.setattr(gs, "_partner_instrument_ids", {})
    monkeypatch.setattr(gs, "peer_get", lambda *a, **kw: [])
    session = MagicMock()
    session.scalar.side_effect = [phot, None, link, peer, source_row]

    with pytest.raises(RuntimeError, match="has no instrument named 'ZTF'"):
        gs._deliver_photometry(session, row)


def test_enqueue_sync_many_batches_bigint_ids():
    session = AsyncMock()
    link_result = MagicMock()
    link_result.scalars.return_value.all.return_value = [10, 20]
    insert_result = MagicMock(rowcount=4)
    session.execute.side_effect = [link_result, insert_result]

    big_ids = [5_000_000_001, 5_000_000_002]
    count = asyncio.run(enqueue_sync_many(session, "photometry", big_ids, [7]))

    assert count == 4
    assert session.execute.call_count == 2
    insert_stmt = session.execute.call_args_list[1].args[0]
    compiled_params = insert_stmt.compile().params
    local_id_values = [
        v for k, v in compiled_params.items() if k.startswith("local_id")
    ]
    assert sorted(local_id_values) == [
        5_000_000_001,
        5_000_000_001,
        5_000_000_002,
        5_000_000_002,
    ]
    assert np.all([v > 2**31 - 1 for v in local_id_values])
