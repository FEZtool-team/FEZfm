from datetime import datetime, timedelta

import httpx
import pytest

from fezfm import db, waveforms
from fezfm.sources import iso

STATION_TEXT = """#Network | Station | Location | Channel | Latitude | Longitude | Elevation | Depth | Azimuth | Dip | SensorDescription | Scale | ScaleFreq | ScaleUnits | SampleRate | StartTime | EndTime
GE|MALT||BHZ|38.3134|38.4273|1120.0|0.0|0.0|-90.0|Streckeisen STS-2|5.9619E8|0.02|M/S|20.0|2000-05-26T00:00:00.0000|
GE|MALT||BHN|38.3134|38.4273|1120.0|0.0|0.0|0.0|Streckeisen STS-2|6.4482E8|0.02|M/S|20.0|2000-05-26T00:00:00.0000||
GE|MALT|10|HHE|38.3134|38.4273|1120.0|0.0|90.0|0.0|Streckeisen STS-2|6.0309E8|0.02|M/S|100.0|2000-05-26T00:00:00.0000||
IU|ANTO||BHZ|39.8689|32.7934|883.0|0.0|0.0|-90.0|Streckeisen STS-1|1.0E9|0.02|M/S|20.0|1990-01-01T00:00:00.0000|
"""

EVENT = {
    "event_id": "usgs:test1",
    "time_utc": datetime(2026, 11, 30, 13, 36, 1),
    "lat": 38.0,
    "lon": 37.5,
    "depth_km": 10.0,
    "mag": 6.0,
    "mag_type": "mww",
    "place": "Test place",
    "preferred_source": "usgs",
    "sources": ["usgs"],
    "urls": [None],
    "in_iran_region": False,
    "fault_zone": None,
    "fault_distance_km": None,
    "significant": True,
    "sequence": False,
    "cmt_name": None,
    "cmt_mw": None,
    "cmt_strike": None,
    "cmt_dip": None,
    "cmt_rake": None,
}


@pytest.fixture
def con(tmp_path):
    c = db.connect(tmp_path / "t.duckdb")
    db.insert_events(c, [EVENT])
    yield c
    c.close()


def test_parse_stations():
    stations, streams = waveforms.parse_stations(STATION_TEXT)
    assert [(s["net"], s["sta"]) for s in stations] == [("GE", "MALT"), ("IU", "ANTO")]
    assert stations[0]["lat"] == 38.3134 and stations[0]["elev_m"] == 1120.0
    assert [(s["net"], s["sta"], s["loc"], s["cha"]) for s in streams] == [
        ("GE", "MALT", "--", "BHZ"),  # empty location code becomes '--'
        ("GE", "MALT", "--", "BHN"),
        ("GE", "MALT", "10", "HHE"),
        ("IU", "ANTO", "--", "BHZ"),
    ]
    # Comment lines and malformed rows are skipped, channels are deduplicated.
    text = STATION_TEXT + "GE|MALT||BHZ|38.3134|38.4273|1120.0|0.0|0.0|-90.0|x|1|0|M/S|20|2000-01-01|\n#GE|BAD|\n"
    stations2, streams2 = waveforms.parse_stations(text)
    assert len(stations2) == 2 and len(streams2) == 4


def test_event_lookup(con):
    ev = waveforms.event_from_db(con, "usgs:test1")
    assert ev["time_utc"] == datetime(2026, 11, 30, 13, 36, 1)
    assert ev["lat"] == 38.0 and ev["mag"] == 6.0
    with pytest.raises(ValueError, match="usgs:nope"):
        waveforms.event_from_db(con, "usgs:nope")


def _client():
    seen = {}

    # The document only: `get()` retries gateway errors (404 included) with a 5 s and 20 s wait.
    def handler(request: httpx.Request) -> httpx.Response:
        if "/station/" in request.url.path:
            seen["station"] = dict(request.url.params)
            return httpx.Response(200, text=STATION_TEXT)
        p = dict(request.url.params)
        key = (p["net"], p["sta"], p["loc"], p["cha"])
        if key not in seen.setdefault("keys", set()):
            seen["keys"].add(key)
            seen.setdefault("dataselect", []).append(dict(request.url.params))
        if key == ("GE", "MALT", "--", "BHZ"):
            return httpx.Response(200, content=b"\x00" * 8)
        if key == ("GE", "MALT", "--", "BHN"):
            return httpx.Response(204)  # no data at this station
        if key == ("IU", "ANTO", "--", "BHZ"):
            raise httpx.ConnectError("connection reset")
        return httpx.Response(404, text="No data available")

    return httpx.Client(transport=httpx.MockTransport(handler)), seen


def test_download_writes_files_and_manifest(con, tmp_path):
    client, seen = _client()
    manifest = waveforms.download(
        con, "usgs:test1", tmp_path, before=60, after=600, radius_km=300, client=client
    )
    # Station query used the event location and the requested window.
    assert seen["station"]["latitude"] == "38.0000"
    assert seen["station"]["maxradius"] == f"{300 / waveforms.KM_PER_DEG:.3f}"
    assert seen["station"]["starttime"] == iso(EVENT["time_utc"] - timedelta(seconds=60))
    assert seen["station"]["endtime"] == iso(EVENT["time_utc"] + timedelta(seconds=600))
    assert seen["station"]["channel"] == "BH?,HH?"
    assert len(seen["dataselect"]) == 4
    # One stream has data, one is 204-missing, one is 404-missing, one errors.
    assert manifest["ok"] == 1 and manifest["missing"] == 2 and manifest["streams"] == 4
    assert manifest["stations"] == 2
    event_dir = tmp_path / "usgs_test1"  # ':' is not valid in Windows file names
    assert (event_dir / "GE.MALT.--.BHZ.mseed").read_bytes() == b"\x00" * 8
    assert (event_dir / "stations.txt").read_text() == STATION_TEXT
    assert manifest["dir"] == str(event_dir)
    files = {r["file"]: r for r in manifest["files"]}
    assert files["GE.MALT.--.BHZ.mseed"]["status"] == "ok"
    assert files["GE.MALT.--.BHN.mseed"]["status"] == "missing"
    assert files["GE.MALT.10.HHE.mseed"]["status"] == "missing"
    assert files["IU.ANTO.--.BHZ.mseed"]["status"] == "connection reset"
    assert "dataselect" in files["GE.MALT.--.BHZ.mseed"]["url"]
    assert manifest["event"]["event_id"] == "usgs:test1"
    assert manifest["event"]["time_utc"] == iso(EVENT["time_utc"])


def test_no_stations(con, tmp_path):
    def handler(request):
        return httpx.Response(204)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    manifest = waveforms.download(con, "usgs:test1", tmp_path, client=client)
    assert manifest["stations"] == 0 and manifest["streams"] == 0 and manifest["ok"] == 0
    assert (tmp_path / "usgs_test1" / "manifest.json").exists()


def test_max_stations_cap(con, tmp_path):
    client, _ = _client()
    manifest = waveforms.download(con, "usgs:test1", tmp_path, max_stations=1, client=client)
    assert manifest["streams"] == 3  # only the first station's channels are fetched
    assert all(r["sta"] == "MALT" for r in manifest["files"])


def test_plot_event_stacks_station_plots(monkeypatch):
    png = b"\x89PNG\r\n\x1a\n" + b"x" * 10
    calls = []

    def fake_get(client, url, params, waits=None):
        calls.append(params)

        class R:
            status_code = 200
            content = png
        return R()

    stations = [{"net": "GE", "sta": "MALT", "lat": 38.3, "lon": 38.4, "elev_m": 0.0}]
    streams = [{"net": "GE", "sta": "MALT", "loc": "--", "cha": "BHZ"}]
    monkeypatch.setattr(waveforms, "fetch_stations", lambda *a, **k: (stations, streams, ""))
    monkeypatch.setattr(waveforms, "get", fake_get)
    monkeypatch.setattr(waveforms, "_stack_png", lambda imgs: imgs[0])
    out = waveforms.plot_event(EVENT)
    assert out == png
    assert calls == [{"net": "GE", "sta": "MALT", "loc": "--", "cha": "BHZ",
                      "starttime": "2026-11-30T13:35:01", "endtime": "2026-11-30T13:46:01"}]


def test_plot_event_without_stations_is_none(monkeypatch):
    def no_stations(*a, **k):
        return [], [], ""

    monkeypatch.setattr(waveforms, "fetch_stations", no_stations)
    assert waveforms.plot_event(EVENT) is None
