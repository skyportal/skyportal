import asyncio
import types

import pytest
from lxml import etree

from skyportal.facility_apis import salt

SN_RA, SN_DEC = 70.5224583, 6.1602361


def _star(name, dra, ddec, pa):
    return {
        "name": name,
        "ra": SN_RA - dra / 3600,
        "dec": SN_DEC - ddec / 3600,
        "dras": f'{dra}" E',
        "ddecs": f'{abs(ddec)}" S',
        "dra_arcsec": dra,
        "ddec_arcsec": ddec,
        "mag": 15.9,
        "pa": pa,
    }


K1 = _star("ZTF26acfbavh_k1", 27.36, -28.33, 136.0)
K2 = _star("ZTF26acfbavh_k2", 44.0, -7.5, 99.7)


def _request(**payload):
    schema = salt.SALTAPI.custom_json_schema(None, None)
    defaults = {
        key: value["default"]
        for key, value in schema["properties"].items()
        if "default" in value
    }
    obj = types.SimpleNamespace(id="ZTF26acfbavh", ra=SN_RA, dec=SN_DEC, photstats=[])
    return types.SimpleNamespace(
        id=1, obj=obj, payload={**defaults, "use_offset_star": True, **payload}
    )


def _slit(blocks):
    angle = etree.fromstring(blocks).find(".//OnSkyPositionAngle")
    return float(angle.findtext("Value")), angle.findtext("Fixed")


def test_slit_through_star_and_transient_by_default():
    blocks = salt.build_block_submission(_request(), K1)
    assert _slit(blocks) == (136.0, "true")
    assert b"<Name>ZTF26acfbavh_k1</Name>" in blocks


def test_opposite_angle_is_kept():
    blocks = salt.build_block_submission(_request(position_angle=316), K1)
    assert _slit(blocks) == (-44.0, "true")


def test_angle_off_the_transient_is_refused():
    with pytest.raises(
        ValueError, match="misses the transient by 27.4 arcsec: use 136.0 or 316.0"
    ):
        salt.build_block_submission(_request(position_angle=0), K1)


def test_archive_uses_chosen_star(monkeypatch):
    starlist = [{"name": "ZTF26acfbavh", "ra": SN_RA, "dec": SN_DEC}, K1, K2]
    monkeypatch.setattr(
        salt,
        "get_finding_chart",
        lambda **kwargs: {"success": True, "data": b"generated", "starlist": starlist},
    )
    request = _request(offset_star="k2")

    _, blocks = asyncio.run(salt.build_archive(request))
    assert "<Name>ZTF26acfbavh_k2</Name>" in blocks

    request.payload["offset_star"] = "k3"
    with pytest.raises(ValueError, match="No offset star k3"):
        asyncio.run(salt.build_archive(request))
