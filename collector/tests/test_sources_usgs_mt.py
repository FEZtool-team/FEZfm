"""USGS moment-tensor products: parsing, choice of product, conjugate plane."""

from datetime import datetime
from pathlib import Path

from fezfm.sources import usgs_mt

FIX = Path(__file__).parent / "fixtures"


def test_parse_feature():
    feature = {
        "id": "us7000abcd",
        "geometry": {"type": "Point", "coordinates": [142.37, 38.32, 35.0]},
        "properties": {
            "mag": 7.0,
            "products": {
                "moment-tensor": [
            {
                "code": "mww",
                "productcode": "us7000abcd-mww",
                "properties": {
                            "eventtime": "2026-11-09T10:15:00.000Z",
                            "derived-magnitude": "7.0",
                            "derived-depth": "35",
                            "nodal-plane-1-strike": "212",
                            "nodal-plane-1-dip": "21",
                            "nodal-plane-1-rake": "86",
                            "mrr": "-2.4e+27",
                            "mtt": "2.1e+27",
                            "mpp": "0.3e+27",
                            "mrt": "-0.1e+27",
                            "mrp": "0.4e+27",
                            "mtp": "-0.2e+27",
                            "moment-exponent": "27",
                        },
                    }
                ]
            },
        },
    }
    (cmt,) = usgs_mt.parse({"features": [feature]})
    assert cmt.name == "us7000abcd"
    assert cmt.source == "usgs_mt"
    assert cmt.time_utc == datetime(2026, 11, 9, 10, 15)
    assert (cmt.lat, cmt.lon, cmt.depth_km) == (38.32, 142.37, 35.0)
    assert (cmt.strike1, cmt.dip1, cmt.rake1) == (212.0, 21.0, 86.0)
    assert cmt.mw == 7.0
    assert cmt.url == "https://earthquake.usgs.gov/earthquakes/eventpage/us7000abcd/moment-tensor/us7000abcd-mww"


def test_best_product_prefers_official_and_rejects_non_double_couple():
    def prod(code, dip, rake):
        return {"code": code, "properties": {"nodal-plane-1-strike": "10", "nodal-plane-1-dip": dip, "nodal-plane-1-rake": rake}}

    feature = {"properties": {"products": {"moment-tensor": [prod("mww", 30, 30), prod("official", 45, 90)]}}}
    assert usgs_mt.best_product(feature)["code"] == "official"
    # An isotropic solution (dip 0) carries no fault plane.
    assert usgs_mt.best_product({"properties": {"products": {"moment-tensor": [prod("mww", 0, 0)]}}}) is None
    assert usgs_mt.best_product({"properties": {"products": {}}}) is None


def test_dual_plane_is_conjugate():
    # Strike-slip on a north-south plane: the other plane runs east-west.
    s2, d2, r2 = usgs_mt._dual(0, 90, 0)
    assert round(s2) % 180 == 90
    assert round(d2) == 90
    assert round(abs(r2)) == 180
    # Thrust dipping 45: the conjugate plane dips the other way, same rake.
    s2, d2, r2 = usgs_mt._dual(0, 45, 90)
    assert round(s2) == 180 and round(d2) == 45 and round(r2) == 90


def test_parse_empty_collection():
    assert usgs_mt.parse({"type": "FeatureCollection", "features": []}) == []
