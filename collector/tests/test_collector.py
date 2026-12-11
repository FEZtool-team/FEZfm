import json
from datetime import datetime, timedelta
from pathlib import Path

import httpx
import pytest

from fezfm import beachball, db, dedupe, export, faults, feed, pipeline
from fezfm.model import Cmt, Report
from fezfm.sources import emsc, irsc, usgs

FIX = Path(__file__).parent / "fixtures"


@pytest.fixture
def reports():
    return (
        irsc.parse_bulletin((FIX / "irsc_bulletin.txt").read_text())
        + usgs.parse(json.loads((FIX / "usgs_iran.geojson").read_text()))
        + emsc.parse(json.loads((FIX / "emsc_iran.json").read_text()))
    )


@pytest.fixture
def con(tmp_path):
    c = db.connect(tmp_path / "t.duckdb")
    yield c
    c.close()


def test_connect_read_only(tmp_path):
    # Export and the waveform commands read-only: two readers share the lock,
    # which is what keeps the site export working when a killed workflow step
    # leaves its python alive on the same database.
    path = tmp_path / "r.duckdb"
    ins = "INSERT INTO raw_events (source, source_id, time_utc, lat, lon, mag, mag_type, place, fetched_at) VALUES ('usgs', ?, '2026-01-01', 1, 2, 3, 'mb', 'x', '2026-01-01')"
    w = db.connect(path)
    w.execute(ins, ["a"])
    w.close()
    r1 = db.connect(path, read_only=True)
    r2 = db.connect(path, read_only=True)  # second reader coexists
    assert r2.execute("SELECT count(*) FROM raw_events").fetchone()[0] == 1
    import duckdb

    try:
        r2.execute(ins, ["b"])
        raised = False
    except duckdb.Error:
        raised = True
    assert raised
    r1.close()
    r2.close()


def test_irsc_bulletin_parse():
    rows = irsc.parse_bulletin((FIX / "irsc_bulletin.txt").read_text())
    assert len(rows) == 21
    first = rows[0]
    assert first.source_id == "213481"
    assert first.time_utc == datetime(2026, 10, 15, 5, 7, 30)
    assert (first.lat, first.lon, first.depth_km, first.mag) == (30.120, 54.624, 8.0, 2.8)
    assert first.place == "Harat, Yazd"
    assert "eventid=213481" in first.url


def test_irsc_link_from_search_page():
    html = (FIX / "irsc_search.html").read_text(errors="replace")
    assert irsc.find_bulletin_link(html) == "http://irsc.ut.ac.ir/tm/bul54100.txt"


def test_irsc_seconds_overflow():
    line = "    1  1 2026/01/01 23:59:60.0 35.0 51.0 10.0 3.0 0.3 4 9 169  Tehran,  tehran"
    (r,) = irsc.parse_bulletin(line)
    assert r.time_utc == datetime(2026, 1, 2, 0, 0, 0)


def test_usgs_and_emsc_parse():
    u = usgs.parse(json.loads((FIX / "usgs_iran.geojson").read_text()))
    e = emsc.parse(json.loads((FIX / "emsc_iran.json").read_text()))
    assert len(u) == 3 and len(e) == 4
    assert u[0].time_utc == datetime(2026, 10, 16, 21, 30, 26)
    assert u[0].place.endswith("Iran")
    assert e[0].time_utc == datetime(2026, 10, 16, 21, 30, 26)
    assert e[0].place == "Southern Iran"


def test_same_quake_from_three_sources_is_one_event(reports):
    events = dedupe.cluster(reports)
    minab = [ev for ev in events if any(r.source_id == "213507" for r in ev.reports)]
    assert len(minab) == 1
    ev = minab[0]
    assert sorted(r.source for r in ev.reports) == ["emsc", "irsc", "usgs"]
    assert ev.preferred.source == "irsc"  # Iran region prefers IRSC
    # 3 sources x 7 cross-reported quakes collapse; IRSC-only small events stay single.
    assert len(events) == 21


def test_close_but_distinct_events_stay_apart():
    # Two IRSC events 4 minutes apart near Nodej must not merge.
    a = Report("usgs", "a", datetime(2026, 1, 1, 0, 0, 0), 27.6, 57.4, 10, 4.0, "mb", None, None)
    b = Report("emsc", "b", datetime(2026, 1, 1, 0, 4, 0), 27.6, 57.4, 10, 4.0, "mb", None, None)
    assert len(dedupe.cluster([a, b])) == 2


def test_world_prefers_usgs():
    a = Report("emsc", "a", datetime(2026, 1, 1), -20.0, -70.0, 30, 5.2, "mb", "Chile", None)
    b = Report("usgs", "b", datetime(2026, 1, 1, 0, 0, 3), -20.1, -70.1, 33, 5.3, "mww", "Chile", None)
    (ev,) = dedupe.cluster([a, b])
    assert ev.preferred.source == "usgs"


def test_fault_tagging():
    # Central Tehran, close to the North Tehran fault trace.
    assert faults.tag(35.75, 51.40)[0] == "TEHRAN"
    # Middle of the Lut desert, far from every monitored trace.
    assert faults.tag(30.5, 59.0)[0] is None
    zones = faults.load_zones()
    assert len(zones) == 40
    by_name = {z.name: z for z in zones}
    assert by_name["AVAJ"].region == "Middle East" and by_name["AVAJ"].approximate
    assert by_name["NORTH-ANATOLIAN"].region == "Middle East"
    assert by_name["SAN-ANDREAS"].region == "America"
    assert by_name["HAIYUAN"].region == "East Asia"
    assert by_name["RHINE-GRABEN"].region == "Europe"
    assert by_name["JAPAN-TRENCH"].region == "East Asia" and not by_name["JAPAN-TRENCH"].approximate
    assert by_name["NANKAI"].region == "East Asia" and not by_name["NANKAI"].approximate
    assert by_name["SHENZHEN"].region == "East Asia" and by_name["SHENZHEN"].approximate
    assert "Wuhua-Shenzhen" in by_name["SHENZHEN"].source
    # A point on a regional zone trace tags that zone (tagging is no longer
    # limited to the Iran region).
    gj = json.loads(Path("fezfm/data/fault_zones.geojson").read_text())
    denali = next(f for f in gj["features"] if f["properties"]["name"] == "DENALI")
    x, y = denali["geometry"]["coordinates"][0]
    assert faults.tag(y, x, zones)[0] == "DENALI"


def test_swarm_flag():
    t0 = datetime(2026, 1, 1)
    rows = [
        {"time_utc": t0 + timedelta(minutes=30 * i), "lat": 27.6, "lon": 57.4 + 0.01 * i, "sequence": False}
        for i in range(5)
    ]
    dedupe.mark_sequences(rows)
    assert all(r["sequence"] for r in rows)
    rows = rows[:4]
    for r in rows:
        r["sequence"] = False
    dedupe.mark_sequences(rows)
    assert not any(r["sequence"] for r in rows)


def test_upsert_is_idempotent(con, reports):
    now = datetime(2026, 10, 17, 19)
    assert db.upsert_reports(con, reports, now) == len(reports)
    assert db.upsert_reports(con, reports, now) == 0
    assert con.execute("SELECT count(*) FROM raw_events").fetchone()[0] == len(reports)


def test_rebuild_and_export(con, reports, tmp_path, monkeypatch):
    db.upsert_reports(con, reports, datetime(2026, 10, 17, 19))
    assert pipeline.rebuild_events(con, None) == 21
    # Export relative to the fixture day so the 7-day window includes it.
    monkeypatch.setattr(export, "utcnow", lambda: datetime(2026, 10, 17, 19))
    db.log_run(con, "irsc", datetime(2026, 10, 17, 19), datetime(2026, 10, 17, 19), True, 21, 21, None)
    cmt = Cmt(
        "202610160000A", datetime(2026, 10, 16, 20, 35), 27.7, 57.3, 12.0,
        1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 25, 5.9, 182.78, 18.12, -35.78, 280.0, 75.0, -106.0,
    )
    assert db.update_event_cmts(con, [("irsc:213507", cmt)]) == 1
    out = tmp_path / "data"
    (out / "waveforms").mkdir(parents=True)
    (out / "waveforms" / "irsc_213507.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    res = export.export(con, out, "https://example.org/")
    assert res["events_7d"] == 21
    assert res["beachballs"] == 1
    latest = json.loads((out / "latest.json").read_text())
    minab = next(e for e in latest["events"] if e["id"] == "irsc:213507")
    assert [s["name"] for s in minab["sources"]] == ["irsc", "emsc", "usgs"]
    assert minab["sig"] is True  # M4.3 in the Iran region
    assert minab["headline"].startswith("M4.3 earthquake, Nodej, Kerman")
    assert minab["country"] == "Iran"
    assert minab["wf"] == "waveforms/irsc_213507.png"
    assert minab["cmt"] == {
        "name": "202610160000A",
        "source": "GCMT",
        "mw": 5.9,
        "strike": 182.8,
        "dip": 18.1,
        "rake": -35.8,
        "beachball": "beachballs/202610160000A.svg",
        "url": beachball.GCMT_URL.format(name="202610160000A"),
    }
    svg = (out / "beachballs" / "202610160000A.svg").read_text()
    assert svg.startswith("<svg") and 'fill="#1e293b"' in svg
    entries = (out / "feed.xml").read_text().count("<entry>")
    assert entries >= 4
    assert (out / "downloads" / "events_7d.parquet").exists()
    assert con.execute(f"SELECT count(*) FROM '{out / 'downloads' / 'events_7d.csv'}'").fetchone()[0] == 21
    assert "cmt_name" in (out / "downloads" / "events_7d.csv").read_text().splitlines()[0]
    index = json.loads((out / "archive" / "index.json").read_text())
    assert [m["month"] for m in index["months"]] == ["2026-10"]
    month = json.loads((out / "archive" / "2026-10.json").read_text())
    assert len(month["events"]) == index["months"][0]["events"] == 21
    assert (out / "archive" / "2026-10.csv").exists()
    assert res["news_months"] == 1
    nidx = json.loads((out / "news" / "index.json").read_text())
    assert [m["month"] for m in nidx["months"]] == ["2026-10"]
    report = json.loads((out / "news" / "2026-10.json").read_text())
    assert report["overview"]["events"] == 21
    # 4 of the 21 fixture events fall inside a monitored fault zone.
    assert report["overview"]["zone"] == 4
    assert sorted(report["overview"]["sources"]) == ["emsc", "irsc", "usgs"]
    assert report["largest"]["world"]["id"] == "irsc:213507"
    assert report["largest"]["zone"] is not None
    assert len(report["notable"]) == entries  # same events drive the Atom feed
    stats = json.loads((out / "stats.json").read_text())
    assert stats["n"] == 21
    assert stats["zones"]["n"] == 4
    assert stats["world"]["n"] == 21
    assert stats["sequences"] == []  # fixture maximum is below the M4.5 mainshock threshold
    assert res["zones"] == 40
    zjson = json.loads((out / "zones.json").read_text())
    assert len(zjson["zones"]) == 40
    assert zjson["zones"][0]["name"] == "AVAJ"
    assert zjson["zones"][0]["region"] == "Middle East"
    assert zjson["zones"][0]["approximate"] is True
    by_name = {z["name"]: z for z in zjson["zones"]}
    assert by_name["DENALI"]["region"] == "America"
    assert by_name["HAIYUAN"]["region"] == "East Asia"
    assert by_name["RHINE-GRABEN"]["region"] == "Europe"
    assert by_name["JAPAN-TRENCH"]["region"] == "East Asia" and not by_name["JAPAN-TRENCH"]["approximate"]
    assert by_name["NANKAI"]["region"] == "East Asia" and not by_name["NANKAI"]["approximate"]
    assert by_name["SHENZHEN"]["region"] == "East Asia" and by_name["SHENZHEN"]["approximate"]
    assert (out / "zones" / "AVAJ.csv").read_text().splitlines()[0] == "time_utc,lat,lon,depth_km,mag,along_km"


def test_archive_grid_and_cell_chunks(con, reports, tmp_path, monkeypatch):
    # The archive map loads a month by viewport: heatmap counts per level and
    # chunk files of light event records. Every event must appear exactly once,
    # under the chunk of the cell its coordinates fall in.
    db.upsert_reports(con, reports, datetime(2026, 10, 17, 19))
    assert pipeline.rebuild_events(con, None) == 21
    monkeypatch.setattr(export, "utcnow", lambda: datetime(2026, 10, 17, 19))
    out = tmp_path / "data"
    export.export(con, out, "https://example.org/")
    arc = out / "archive"
    grid = json.loads((arc / "2026-10.grid.json").read_text())
    assert set(grid["levels"]) == {str(z) for z in range(2, 8)}
    for z, rows in grid["levels"].items():
        nz = int(z)
        assert len(rows) == 2 ** (nz - 1)
        assert all(len(row) == 2**nz for row in rows)
        assert sum(sum(row) for row in rows) == 21  # every event in every level
    chunk_files = sorted((arc / "cells").glob("2026-10-*.json"))
    assert chunk_files
    ids: set[str] = set()
    for f in chunk_files:
        d = json.loads(f.read_text())
        assert d["month"] == "2026-10" and d["z"] == 8
        assert d["cells"]  # files are only written for non-empty cells
        for x, y, evs in d["cells"]:
            assert f.name == f"2026-10-{export._chunk_of(x, y)}.json"
            for e in evs:
                assert e["id"] not in ids
                ids.add(e["id"])
                assert export._cell_xy(e["lon"], e["lat"]) == (x, y)
                assert "country" not in e
                assert all(set(s) == {"name"} for s in e["sources"])
                assert "url" not in e["sources"][0]
                assert e["headline"] and e["t"] and e["mag"] is not None
    assert ids == {e["id"] for e in json.loads((arc / "2026-10.json").read_text())["events"]}


def test_headline_zone_label():
    assert feed.zone_label("NE-LUT") == "NE Lut"
    assert feed.zone_label("VAN-TABRIZ") == "Van-Tabriz"


def test_backfill_skips_a_source_after_it_fails(con, monkeypatch):
    calls = {"down": 0, "up": 0, "minmag": None}

    class Down:
        @staticmethod
        def fetch(client, start, end, minmag=0.0):
            calls["down"] += 1
            raise TimeoutError("connect timed out")

    class Up:
        @staticmethod
        def fetch(client, start, end, minmag=0.0):
            calls["up"] += 1
            calls["minmag"] = minmag
            return []

    monkeypatch.setattr(pipeline, "SOURCE_MODULES", {"down": Down, "up": Up})

    class NoSolutions:
        # The backfill also fetches moment tensors; this test is about source failures only.
        NAME = "none"

        @staticmethod
        def fetch(client, start, end, known=None):
            return []

    monkeypatch.setattr(pipeline, "gcmt", NoSolutions)
    monkeypatch.setattr(pipeline, "usgs_mt", NoSolutions)
    result = pipeline.backfill(con, days=21, sources=["down", "up"], minmag=4.5)
    assert calls == {"down": 3, "up": 3, "minmag": 4.5}  # dropped after 3 consecutive failures
    assert result["windows"][0]["down"]["ok"] is False


def _snapshot(path, reports, run_at, ok=True):
    snap = db.connect(path)
    db.upsert_reports(snap, reports, run_at)
    db.log_run(snap, "irsc", run_at, run_at, ok, len(reports), len(reports), None if ok else "ConnectTimeout")
    snap.close()


def test_snapshot_merge_is_idempotent(con, reports, tmp_path):
    irsc_reports = [r for r in reports if r.source == "irsc"]
    path = tmp_path / "irsc.duckdb"
    _snapshot(path, irsc_reports, datetime(2026, 10, 17, 19))
    first = pipeline.merge_snapshot(con, path)
    assert first["latest_run"] == {"irsc": datetime(2026, 10, 17, 19)}
    assert first["earliest"] is not None
    second = pipeline.merge_snapshot(con, path)
    assert second["earliest"] is None  # nothing added or updated
    assert con.execute("SELECT count(*) FROM raw_events").fetchone()[0] == len(irsc_reports)
    assert con.execute("SELECT count(*) FROM source_runs").fetchone()[0] == 1


def test_fresh_snapshot_replaces_fetching_that_source(con, reports, tmp_path, monkeypatch):
    calls = []

    class Fake:
        def __init__(self, name):
            self.name = name

        def fetch(self, client, start, end, minmag=0.0):
            calls.append(self.name)
            return []

    monkeypatch.setattr(pipeline, "SOURCE_MODULES", {n: Fake(n) for n in ("irsc", "usgs", "emsc")})

    class NoSolutions:
        NAME = "none"

        @staticmethod
        def fetch(client, start, end, known=None):
            return []

    # `run` also fetches moment tensors from the network; stub both mechanism sources.
    monkeypatch.setattr(pipeline, "gcmt", NoSolutions)
    monkeypatch.setattr(pipeline, "usgs_mt", NoSolutions)
    now = datetime(2026, 10, 17, 19)
    monkeypatch.setattr(pipeline, "utcnow", lambda: now)
    path = tmp_path / "irsc.duckdb"

    # Runner in Iran reported 30 minutes ago: IRSC comes from the snapshot only.
    _snapshot(path, [r for r in reports if r.source == "irsc"], now - timedelta(minutes=30))
    everything = ["irsc", "usgs", "emsc"]
    result = pipeline.run(con, everything, path)
    assert sorted(calls) == ["emsc", "usgs"]
    assert result["events_rebuilt"] > 0

    # Runner offline for 3 hours: IRSC is tried here again (and its failure shows on the site).
    calls.clear()
    path.unlink()
    _snapshot(path, [], now - timedelta(hours=3))
    pipeline.run(con, everything, path)
    assert sorted(calls) == ["emsc", "irsc", "usgs"]


def _stub_run(monkeypatch, names, now):
    """Replace the HTTP sources with fakes that record their fetch window."""
    starts = {}

    class Fake:
        def __init__(self, name):
            self.name = name

        def fetch(self, client, start, end, minmag=0.0):
            starts[self.name] = start
            return []

    class NoSolutions:
        NAME = "none"

        @staticmethod
        def fetch(client, start, end, known=None):
            return []

    monkeypatch.setattr(pipeline, "SOURCE_MODULES", {n: Fake(n) for n in names})
    monkeypatch.setattr(pipeline, "gcmt", NoSolutions)
    monkeypatch.setattr(pipeline, "usgs_mt", NoSolutions)
    monkeypatch.setattr(pipeline, "utcnow", lambda: now)
    return starts


def test_run_resumes_each_source_from_its_last_success(con, monkeypatch):
    now = datetime(2026, 12, 11, 12)
    starts = _stub_run(monkeypatch, ("usgs", "emsc", "isc"), now)
    # USGS was down for 3 days, EMSC reported an hour ago, ISC 2 days ago.
    db.log_run(con, "usgs", now - timedelta(days=3), now - timedelta(days=3), True, 1, 1, None)
    db.log_run(con, "emsc", now - timedelta(hours=1), now - timedelta(hours=1), True, 1, 1, None)
    db.log_run(con, "isc", now - timedelta(days=2), now - timedelta(days=2), True, 1, 1, None)

    pipeline.run(con, ["usgs", "emsc", "isc"])

    assert starts["usgs"] == now - timedelta(days=3, hours=6)  # last success minus overlap
    assert starts["emsc"] == now - timedelta(days=2)  # normal lookback is wider than the gap
    assert starts["isc"] == now - timedelta(days=30)  # the ISC window already covers a 2-day gap


def test_run_uses_the_lookback_without_history(con, monkeypatch):
    now = datetime(2026, 12, 11, 12)
    starts = _stub_run(monkeypatch, ("usgs",), now)
    pipeline.run(con, ["usgs"])
    assert starts["usgs"] == now - timedelta(days=2)


def test_run_caps_a_long_catch_up(con, monkeypatch):
    now = datetime(2026, 12, 11, 12)
    starts = _stub_run(monkeypatch, ("usgs",), now)
    db.log_run(con, "usgs", now - timedelta(days=90), now - timedelta(days=90), True, 1, 1, None)
    pipeline.run(con, ["usgs"])
    assert starts["usgs"] == now - timedelta(days=30)  # FEZFM_MAX_GAP_DAYS default


def test_monitoring_windows_come_from_the_environment(monkeypatch):
    from fezfm import config

    monkeypatch.setenv("FEZFM_LOOKBACK_HOURS", "12")
    monkeypatch.setenv("FEZFM_MAX_GAP_DAYS", "7")
    monkeypatch.setenv("FEZFM_OVERLAP_HOURS", "0")
    settings = config.load()
    assert settings.lookback == timedelta(hours=12)
    assert settings.max_gap == timedelta(days=7)
    assert settings.overlap == timedelta(0)


def test_invalid_monitoring_windows_fall_back(monkeypatch):
    from fezfm import config

    monkeypatch.setenv("FEZFM_MAX_GAP_DAYS", "not-a-number")
    monkeypatch.setenv("FEZFM_LOOKBACK_HOURS", "-5")
    settings = config.load()
    assert settings.max_gap == timedelta(days=30)
    assert settings.lookback == timedelta(hours=48)


def test_cap_never_shrinks_the_normal_window():
    from fezfm import config

    now = datetime(2026, 12, 11, 12)
    settings = config.Settings(lookback=timedelta(days=2), max_gap=timedelta(days=1))
    assert settings.resume_start(now, None, settings.lookback) == now - timedelta(days=2)


def test_country_tagging():
    from fezfm import countries

    assert countries.name(35.62, 51.88) == "Iran"  # Bomehen
    assert countries.name(38.3, 142.4) == "Japan"  # offshore, nearest coast
    assert countries.name(0.0, -30.0) is None  # mid-Atlantic


def test_irsc_is_off_by_default():
    from fezfm import model

    assert "irsc" not in model.SOURCES
    assert "irsc" in pipeline.SOURCE_MODULES


def test_gateway_errors_are_retried():
    from fezfm.sources import get

    statuses = iter([502, 504, 200])
    seen = []

    def handler(request):
        seen.append(request.url.params["q"])
        return httpx.Response(next(statuses))

    client = httpx.Client(transport=httpx.MockTransport(handler))
    assert get(client, "https://example.org/", {"q": "x"}, waits=(0, 0)).status_code == 200
    assert len(seen) == 3

    statuses = iter([502, 502, 502])
    assert get(client, "https://example.org/", {"q": "x"}, waits=(0, 0)).status_code == 502  # gives up after 3 tries

    statuses = iter([400])
    assert get(client, "https://example.org/", {"q": "x"}, waits=(0, 0)).status_code == 400  # not retried
