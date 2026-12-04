"""USGS moment-tensor products: parsing, choice of product, conjugate plane."""

from datetime import datetime
from pathlib import Path

from fezfm.sources import usgs_mt

FIX = Path(__file__).parent / "fixtures"


def _feature(event_id="us7000abcd"):
    return {
        "id": event_id,
        "geometry": {"type": "Point", "coordinates": [142.37, 38.32, 35.0]},
        "properties": {
            "mag": 7.0,
            "products": {
                "moment-tensor": [
            {
                "code": "mww",
                "productcode": f"{event_id}-mww",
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


def test_parse_feature():
    (cmt,) = usgs_mt.parse({"features": [_feature()]})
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


class _Response:
    def __init__(self, status_code, payload):
        self.status_code = status_code
        self._payload = payload

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


class _Client:
    """Records detail calls; the summary query always returns `ids`."""

    def __init__(self, ids, details):
        self.ids = ids
        self.details = details
        self.params = {}
        self.detail_calls: list[str] = []

    def get(self, url, params=None):
        if url == usgs_mt.URL:
            self.params = dict(params or {})
            return _Response(200, {"features": [{"id": i} for i in self.ids]})
        eid = url.rsplit("/detail/", 1)[-1].removesuffix(".geojson")
        self.detail_calls.append(eid)
        status, payload = self.details[eid]
        return _Response(status, payload)


def test_fetch_queries_products_and_skips_known_ids(monkeypatch):
    monkeypatch.setattr(usgs_mt, "DETAIL_PAUSE", 0.0)
    client = _Client(
        ["a", "b", "c"],
        {"a": (200, _feature("a")), "b": (200, _feature("b")), "c": (200, _feature("c"))},
    )
    cmts = usgs_mt.fetch(client, datetime(2026, 11, 1), datetime(2026, 11, 30), known={"a"})
    assert client.params["producttype"] == "moment-tensor"
    assert [c.name for c in cmts] == ["c", "b"]  # newest first, "a" skipped
    assert client.detail_calls == ["c", "b"]


def test_fetch_stops_on_rate_limit(monkeypatch):
    monkeypatch.setattr(usgs_mt, "DETAIL_PAUSE", 0.0)
    client = _Client(
        ["a", "b", "c"],
        {"a": (200, _feature("a")), "b": (429, None), "c": (200, _feature("c"))},
    )
    cmts = usgs_mt.fetch(client, datetime(2026, 11, 1), datetime(2026, 11, 30))
    assert [c.name for c in cmts] == ["c"]  # detail loop stopped at the 429
    assert client.detail_calls == ["c", "b"]


def test_fetch_respects_cap_newest_first(monkeypatch):
    monkeypatch.setattr(usgs_mt, "DETAIL_PAUSE", 0.0)
    monkeypatch.setattr(usgs_mt, "MAX_DETAILS", 2)
    client = _Client(
        ["a", "b", "c", "d"],
        {i: (200, _feature(i)) for i in "abcd"},
    )
    cmts = usgs_mt.fetch(client, datetime(2026, 11, 1), datetime(2026, 11, 30))
    assert [c.name for c in cmts] == ["d", "c"]
    assert client.detail_calls == ["d", "c"]


def test_fetch_skips_events_without_a_moment_tensor(monkeypatch):
    monkeypatch.setattr(usgs_mt, "DETAIL_PAUSE", 0.0)
    plain = _feature("a")
    del plain["properties"]["products"]["moment-tensor"]
    client = _Client(["a", "b"], {"a": (200, plain), "b": (404, None)})
    cmts = usgs_mt.fetch(client, datetime(2026, 11, 1), datetime(2026, 11, 30))
    assert cmts == []
    assert client.detail_calls == ["b", "a"]
