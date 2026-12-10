"""Unit tests for broker provenance credits (`BrokerAPI.found_by` / `collect_found_by`)."""

from types import SimpleNamespace

from skyportal.broker_apis import (
    ALERCEBROKER,
    ANTARESBROKER,
    BOOMBROKER,
    FINKBROKER,
    LASAIRBROKER,
)
from skyportal.broker_apis.interface import BrokerAPI, collect_found_by


def _broker(broker_id, name, broker_class, altdata=None):
    return SimpleNamespace(
        id=broker_id,
        name=name,
        broker_class=broker_class,
        altdata=altdata or {},
    )


def _filter(filter_id, name, broker_id=None, altdata=None):
    return SimpleNamespace(
        id=filter_id,
        name=name,
        broker_id=broker_id,
        altdata=altdata or {},
    )


def test_base_found_by_returns_broker_and_filter_without_url():
    broker = _broker(1, "BOOM", BOOMBROKER)
    filt = _filter(10, "RCF Deep", broker_id=1)

    credit = BOOMBROKER.found_by(broker, filt, "ZTF26aaaaaaa")
    assert credit == {
        "broker": "BOOM",
        "filter": "RCF Deep",
        "url": None,
        "filter_id": 10,
        "broker_id": 1,
    }


def test_lasair_found_by_uses_published_name_and_site_url():
    broker = _broker(
        2,
        "Lasair LSST",
        LASAIRBROKER,
        altdata={"endpoint": "https://api.lasair.lsst.ac.uk/api"},
    )
    filt = _filter(
        20,
        "Local Filter",
        broker_id=2,
        altdata={"lasair": {"published": {"name": "bright_sne"}}},
    )

    credit = LASAIRBROKER.found_by(broker, filt, "170000123456")
    assert credit == {
        "broker": "Lasair",
        "filter": "bright_sne",
        "url": "https://lasair.lsst.ac.uk/objects/170000123456/",
        "filter_id": 20,
        "broker_id": 2,
    }


def test_fink_found_by_selects_survey_portal_url():
    ztf_broker = _broker(3, "Fink ZTF", FINKBROKER, altdata={"survey": "ZTF"})
    lsst_broker = _broker(4, "Fink LSST", FINKBROKER, altdata={"survey": "LSST"})
    filt = _filter(30, "kn_candidates", broker_id=3)

    assert FINKBROKER.found_by(ztf_broker, filt, "ZTF26abc")["url"] == (
        "https://fink-portal.org/ZTF26abc"
    )
    assert FINKBROKER.found_by(lsst_broker, filt, "987654321")["url"] == (
        "https://lsst.fink-portal.org/987654321"
    )


def test_alerce_and_antares_found_by_include_object_urls():
    alerce = _broker(5, "ALeRCE", ALERCEBROKER)
    antares = _broker(6, "ANTARES", ANTARESBROKER)
    f5 = _filter(50, "sn_classifier", broker_id=5)
    f6 = _filter(60, "high_amplitude", broker_id=6)

    assert ALERCEBROKER.found_by(alerce, f5, "ZTF26xyz")["url"] == (
        "https://alerce.online/object/ZTF26xyz"
    )
    assert ANTARESBROKER.found_by(antares, f6, "ZTF26xyz")["url"] == (
        "https://antares.noirlab.edu/loci/lookup/ZTF26xyz"
    )


def test_collect_found_by_deduplicates_and_skips_unattached_filters():
    boom = _broker(1, "BOOM", BOOMBROKER)
    fink = _broker(2, "Fink", FINKBROKER, altdata={"survey": "ZTF"})
    brokers_by_id = {1: boom, 2: fink}

    f_boom = _filter(10, "RCF Deep", broker_id=1)
    f_fink = _filter(11, "kn_candidates", broker_id=2)
    f_stream_only = _filter(12, "Legacy Filter", broker_id=None)
    f_missing_broker = _filter(13, "Orphan Filter", broker_id=999)

    credits = collect_found_by(
        [f_boom, f_stream_only, f_boom, f_fink, f_missing_broker, None],
        brokers_by_id,
        "ZTF26test",
    )

    assert [c["broker"] for c in credits] == ["BOOM", "Fink"]
    assert [c["filter"] for c in credits] == ["RCF Deep", "kn_candidates"]
    assert credits[0]["url"] is None
    assert credits[1]["url"] == "https://fink-portal.org/ZTF26test"
    assert BrokerAPI.object_url(boom, "ZTF26test") is None
