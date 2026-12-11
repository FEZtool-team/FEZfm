"""Write the static data files the FEZfm site reads (web/public/data)."""

from __future__ import annotations

import json
import shutil
from datetime import datetime, timedelta
from pathlib import Path
from xml.sax.saxutils import escape

import duckdb

from . import beachball, countries, db, faults, feed, stats, zones
from .model import IRAN_REGION, SOURCES, WORLD_MIN_MAG, utcnow

WINDOWS = {"2h": timedelta(hours=2), "24h": timedelta(hours=24), "7d": timedelta(days=7), "30d": timedelta(days=30)}
FEED_WINDOW = timedelta(days=7)
SCHEDULE_MINUTES = 120

EVENT_COLUMNS = [
    "event_id", "time_utc", "lat", "lon", "depth_km", "mag", "mag_type", "place", "preferred_source",
    "sources", "urls", "in_iran_region", "fault_zone", "fault_distance_km", "significant", "sequence",
    "cmt_name", "cmt_mw", "cmt_strike", "cmt_dip", "cmt_rake", "cmt_source", "cmt_url",
]


def _events(con: duckdb.DuckDBPyConnection, since: datetime) -> list[dict]:
    rows = con.execute(
        f"SELECT {', '.join(EVENT_COLUMNS)} FROM events WHERE time_utc >= ? ORDER BY time_utc DESC",
        [since],
    ).fetchall()
    return [_with_country(dict(zip(EVENT_COLUMNS, r))) for r in rows]


def _with_country(e: dict) -> dict:
    e["country"] = countries.name(e["lat"], e["lon"])
    return e


def _waveform_ids(out_dir: Path) -> set[str]:
    """Event ids that have a trace plot under data/waveforms/ (written by `fezfm waveforms`)."""
    return {p.stem.replace("_", ":", 1) for p in (out_dir / "waveforms").glob("*.png")}


def _items(events: list[dict], out_dir: Path) -> list[dict]:
    wf = _waveform_ids(out_dir)
    return [feed.item(e, wf) for e in events]


# The archive map loads events by viewport: heatmap counts per zoom level below
# 8, and chunk files of 32 cells (of 1.4 degrees) at level 8 above that.
CELL_Z = 8
CHUNK_CELLS = 32
GRID_LEVELS = range(2, 8)


def _cell_xy(lon: float, lat: float, z: int = CELL_Z) -> tuple[int, int]:
    nx, ny = 2**z, 2 ** (z - 1)
    x = min(nx - 1, max(0, int((lon + 180.0) / 360.0 * nx)))
    y = min(ny - 1, max(0, int((90.0 - lat) / 180.0 * ny)))
    return x, y


def _chunk_of(x: int, y: int) -> int:
    """Chunk file index for a cell: one latitude band of cells per 8 chunks."""
    return y * (2**CELL_Z // CHUNK_CELLS) + x // CHUNK_CELLS


def _grid_counts(events: list[dict], z: int) -> list[list[int]]:
    """Row-major counts of events per cell, for the archive heatmap."""
    nx, ny = 2**z, 2 ** (z - 1)
    counts = [[0] * nx for _ in range(ny)]
    for e in events:
        x, y = _cell_xy(e["lon"], e["lat"], z)
        counts[y][x] += 1
    return counts


def _light(e: dict, wf: set[str]) -> dict:
    """Archive-map record: everything the map needs, without country or source URLs."""
    it = feed.item(e, wf)
    it.pop("country", None)
    it["sources"] = [{"name": s["name"]} for s in it["sources"]]
    return it


def _write_cell_chunks(arc: Path, month: str, items: list[dict], wf: set[str]) -> None:
    """The month's events grouped into chunk files of 32 level-8 cells."""
    cells: dict[tuple[int, int], list[dict]] = {}
    for e in items:
        cells.setdefault(_cell_xy(e["lon"], e["lat"]), []).append(_light(e, wf))
    chunks: dict[int, list] = {}
    for (x, y), evs in cells.items():
        chunks.setdefault(_chunk_of(x, y), []).append([x, y, evs])
    cdir = arc / "cells"
    cdir.mkdir(exist_ok=True)
    for c, entries in chunks.items():
        (cdir / f"{month}-{c}.json").write_text(
            json.dumps({"month": month, "z": CELL_Z, "cells": entries}, separators=(",", ":")), encoding="utf-8"
        )


def _daily(con: duckdb.DuckDBPyConnection, now: datetime) -> list[dict]:
    rows = con.execute(
        """
        SELECT CAST(time_utc AS DATE) AS day,
               count(*) FILTER (WHERE fault_zone IS NOT NULL)    AS zone,
               count(*) FILTER (WHERE fault_zone IS NULL)        AS world,
               count(*) FILTER (WHERE significant)               AS significant
        FROM events WHERE time_utc >= ? GROUP BY day ORDER BY day
        """,
        [now - timedelta(days=30)],
    ).fetchall()
    return [{"day": str(d), "zone": z, "world": w, "significant": s} for d, z, w, s in rows]


def _archive(con: duckdb.DuckDBPyConnection, out_dir: Path, now: datetime) -> list[dict]:
    """One JSON and one CSV file per calendar month (UTC), plus an index, for the archive page.

    Each month also gets a heatmap grid (event counts per cell at zooms 2-7)
    and chunk files of light event records (32 cells of 1.4 degrees each), so
    the archive map can load events by viewport instead of the whole month.
    """
    arc = out_dir / "archive"
    arc.mkdir(exist_ok=True)
    months = con.execute(
        """
        SELECT strftime(time_utc, '%Y-%m') AS month, count(*) AS events,
               count(*) FILTER (WHERE fault_zone IS NOT NULL) AS zone, count(*) FILTER (WHERE significant) AS significant
        FROM events GROUP BY month ORDER BY month DESC
        """
    ).fetchall()
    index = []
    wf = _waveform_ids(out_dir)
    written_cells: set[str] = set()
    written_grids: set[str] = set()
    for month, n, zone, sig in months:
        start = datetime.strptime(month, "%Y-%m")
        end = (start + timedelta(days=32)).replace(day=1)
        rows = con.execute(
            f"SELECT {', '.join(EVENT_COLUMNS)} FROM events WHERE time_utc >= ? AND time_utc < ? ORDER BY time_utc DESC",
            [start, end],
        ).fetchall()
        items = [_with_country(dict(zip(EVENT_COLUMNS, r))) for r in rows]
        events = _items(items, out_dir)
        (arc / f"{month}.json").write_text(json.dumps({"month": month, "events": events}, separators=(",", ":")), encoding="utf-8")
        query = f"""{CSV_SELECT} WHERE time_utc >= TIMESTAMP '{start.isoformat(sep=' ')}'
                    AND time_utc < TIMESTAMP '{end.isoformat(sep=' ')}' ORDER BY time_utc DESC"""
        con.execute(f"COPY ({query}) TO '{arc / f'{month}.csv'}' (HEADER, DELIMITER ',')")
        grid = {str(z): _grid_counts(items, z) for z in GRID_LEVELS}
        (arc / f"{month}.grid.json").write_text(
            json.dumps({"month": month, "levels": grid}, separators=(",", ":")), encoding="utf-8"
        )
        _write_cell_chunks(arc, month, items, wf)
        written_cells |= {p.name for p in (arc / "cells").glob(f"{month}-*.json")}
        written_grids.add(f"{month}.grid.json")
        index.append({"month": month, "events": n, "zone": zone, "significant": sig})
    # Both directories are regenerated on every run, so drop files of months
    # that no longer exist.
    for old in (arc / "cells").glob("*.json"):
        if old.name not in written_cells:
            old.unlink()
    for old in arc.glob("*.grid.json"):
        if old.name not in written_grids:
            old.unlink()
    (arc / "index.json").write_text(json.dumps({"generated_at": feed.z(now), "months": index}, separators=(",", ":")), encoding="utf-8")
    return index


def _geojson(events: list[dict]) -> dict:
    return {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "id": e["event_id"],
                "geometry": {"type": "Point", "coordinates": [e["lon"], e["lat"], e["depth_km"]]},
                "properties": {
                    "time": feed.z(e["time_utc"]),
                    "mag": e["mag"],
                    "mag_type": e["mag_type"],
                    "depth_km": e["depth_km"],
                    "place": e["place"],
                    "country": e["country"],
                    "preferred_source": e["preferred_source"],
                    "sources": e["sources"],
                    "in_iran_region": e["in_iran_region"],
                    "fault_zone": e["fault_zone"],
                    "significant": e["significant"],
                    "sequence": e["sequence"],
                    "cmt_name": e["cmt_name"],
                    "cmt_mw": e["cmt_mw"],
                    "beachball": (
                        f"beachballs/{beachball.file_name(e['cmt_source'] or 'gcmt', e['cmt_name'])}"
                        if e["cmt_name"] and e["cmt_strike"] is not None else None
                    ),
                },
            }
            for e in events
        ],
    }


CSV_SELECT = """SELECT event_id, strftime(time_utc, '%Y-%m-%dT%H:%M:%SZ') AS time_utc, lat, lon, depth_km, mag,
    mag_type, place, preferred_source, array_to_string(sources, ';') AS sources, in_iran_region,
    fault_zone, fault_distance_km, significant, sequence, cmt_name, cmt_mw, cmt_strike, cmt_dip, cmt_rake,
    cmt_source
    FROM events"""


def _beachballs(con: duckdb.DuckDBPyConnection, out_dir: Path) -> int:
    """One SVG per mechanism, for the map markers and event cards."""
    bb = out_dir / "beachballs"
    bb.mkdir(exist_ok=True)
    rows = con.execute(
        "SELECT cmt_name, cmt_strike, cmt_dip, cmt_rake, coalesce(cmt_source, 'gcmt') FROM events "
        "WHERE cmt_name IS NOT NULL AND cmt_strike IS NOT NULL ORDER BY cmt_name"
    ).fetchall()
    written = set()
    for name, strike, dip, rake, source in rows:
        fname = beachball.file_name(source, name)
        (bb / fname).write_text(beachball.beachball_svg(strike, dip, rake), encoding="utf-8")
        written.add(fname)
    # The directory is regenerated on every run, so drop files of solutions
    # that are no longer attached.
    for old in bb.glob("*.svg"):
        if old.name not in written:
            old.unlink()
    return len(written)


def _stats(con: duckdb.DuckDBPyConnection, out_dir: Path, now: datetime) -> None:
    rep = stats.report(con, now)
    for s in rep["sequences"]:
        s["t"] = feed.z(s.pop("time_utc"))
    (out_dir / "stats.json").write_text(json.dumps(rep, separators=(",", ":")), encoding="utf-8")


def _zones(con: duckdb.DuckDBPyConnection, out_dir: Path, now: datetime) -> int:
    """data/zones.json (per-zone profiles) plus one CSV per zone, for the zone pages."""
    rows = con.execute(
        "SELECT time_utc, lat, lon, depth_km, mag, fault_zone FROM events WHERE fault_zone IS NOT NULL"
    ).fetchall()
    profiles = zones.zone_profiles(rows)
    zd = out_dir / "zones"
    zd.mkdir(exist_ok=True)
    for z in profiles:
        lines = ["time_utc,lat,lon,depth_km,mag,along_km"]
        for e in z["events"]:
            d = "" if e["d"] is None else e["d"]
            m = "" if e["m"] is None else e["m"]
            lines.append(f"{e['t']},{e['lat']},{e['lon']},{d},{m},{e['x']}")
        (zd / f"{z['name']}.csv").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (out_dir / "zones.json").write_text(
        json.dumps({"generated_at": feed.z(now), "zones": profiles}, separators=(",", ":")), encoding="utf-8"
    )
    return len(profiles)


def _news(con: duckdb.DuckDBPyConnection, out_dir: Path, now: datetime) -> int:
    """Monthly news reports: data/news/index.json plus one file per month."""
    news = out_dir / "news"
    news.mkdir(exist_ok=True)
    months = con.execute(
        """
        SELECT strftime(time_utc, '%Y-%m') AS month, count(*) AS events,
               count(*) FILTER (WHERE fault_zone IS NOT NULL) AS zone, count(*) FILTER (WHERE significant) AS significant
        FROM events GROUP BY month ORDER BY month DESC
        """
    ).fetchall()
    index = []
    for month, n, zone, sig in months:
        start = datetime.strptime(month, "%Y-%m")
        end = (start + timedelta(days=32)).replace(day=1)
        rows = con.execute(
            f"SELECT {', '.join(EVENT_COLUMNS)} FROM events WHERE time_utc >= ? AND time_utc < ? ORDER BY time_utc DESC",
            [start, end],
        ).fetchall()
        events = [_with_country(dict(zip(EVENT_COLUMNS, r))) for r in rows]
        in_zone = [e for e in events if e["fault_zone"]]
        world = [e for e in events if not e["fault_zone"]]

        def largest_of(evs: list[dict]) -> dict | None:
            evs = [e for e in evs if e["mag"] is not None]
            return feed.item(max(evs, key=lambda e: e["mag"])) if evs else None

        zones = {}
        for e in in_zone:
            z = zones.setdefault(e["fault_zone"], {"zone": e["fault_zone"], "n": 0, "largest": 0.0})
            z["n"] += 1
            z["largest"] = max(z["largest"], e["mag"] or 0.0)
        seqs = stats.find_sequences(events)
        for s in seqs:
            s["t"] = feed.z(s.pop("time_utc"))
        notable = _items([e for e in events if feed.notable(e)], out_dir)
        report = {
            "month": month,
            "generated_at": feed.z(now),
            "overview": {
                "events": n,
                "zone": zone,
                "outside": n - zone,
                "significant": sig,
                "sources": sorted({s for e in events for s in e["sources"]}),
            },
            "largest": {"world": largest_of(world), "zone": largest_of(in_zone)},
            "sequences": seqs,
            "zones": sorted(zones.values(), key=lambda z: (-z["n"], z["zone"])),
            "notable": notable,
        }
        (news / f"{month}.json").write_text(json.dumps(report, separators=(",", ":")), encoding="utf-8")
        index.append(
            {
                "month": month,
                "events": n,
                "zone": zone,
                "significant": sig,
                "sequences": len(seqs),
                "largest": report["largest"]["world"],
            }
        )
    (news / "index.json").write_text(
        json.dumps({"generated_at": feed.z(now), "months": index}, separators=(",", ":")), encoding="utf-8"
    )
    return len(index)


def _atom(events: list[dict], now: datetime, site_url: str) -> str:
    entries = []
    for e in events[:100]:
        link = next((u for u in e["urls"] if u), site_url)
        entries.append(
            f"""  <entry>
    <id>urn:fezfm:{escape(e['event_id'])}</id>
    <title>{escape(feed.headline(e))}</title>
    <updated>{feed.z(e['time_utc'])}</updated>
    <link href="{escape(link)}"/>
    <summary>{escape(feed.summary(e))}</summary>
    <georss:point xmlns:georss="http://www.georss.org/georss">{e['lat']:.3f} {e['lon']:.3f}</georss:point>
  </entry>"""
        )
    return f"""<?xml version="1.0" encoding="utf-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <id>{escape(site_url)}</id>
  <title>FEZfm fault monitoring</title>
  <subtitle>Significant earthquakes, active sequences and M3.5+ events in the monitored fault zones, from USGS, EMSC and ISC.</subtitle>
  <updated>{feed.z(now)}</updated>
  <link href="{escape(site_url)}"/>
  <author><name>FEZtool</name></author>
{chr(10).join(entries)}
</feed>
"""


def export(con: duckdb.DuckDBPyConnection, out_dir: Path, site_url: str, db_url: str | None = None) -> dict:
    now = utcnow()
    out_dir.mkdir(parents=True, exist_ok=True)
    dl = out_dir / "downloads"
    dl.mkdir(exist_ok=True)

    recent = _events(con, now - FEED_WINDOW)
    latest = {
        "generated_at": feed.z(now),
        "schedule_minutes": SCHEDULE_MINUTES,
        "region_box": IRAN_REGION,
        "world_min_mag": WORLD_MIN_MAG,
        "sources": [
            {
                "source": s["source"],
                "ok": s["ok"],
                "last_attempt": feed.z(s["last_attempt"]) if s["last_attempt"] else None,
                "last_ok": feed.z(s["last_ok"]) if s["last_ok"] else None,
                "error": s["error"],
            }
            for s in db.source_status(con)
            if s["source"] in SOURCES
        ],
        "zones_approximate": any(zn.approximate for zn in faults.load_zones()),
        "db_url": db_url,
        "daily": _daily(con, now),
        "events": _items(recent, out_dir),
    }
    (out_dir / "latest.json").write_text(json.dumps(latest, separators=(",", ":")), encoding="utf-8")

    (out_dir / "feed.xml").write_text(_atom([e for e in recent if feed.notable(e)], now, site_url), encoding="utf-8")
    shutil.copyfile(faults.ZONES_FILE, out_dir / "fault_zones.geojson")

    counts = {}
    for name, span in WINDOWS.items():
        since = now - span
        evs = _events(con, since)
        counts[name] = len(evs)
        # Same event records the site itself uses (feed items), one file per window.
        (dl / f"events_{name}.json").write_text(
            json.dumps({"window": name, "generated_at": feed.z(now), "events": _items(evs, out_dir)},
                       separators=(",", ":")),
            encoding="utf-8",
        )
        (dl / f"events_{name}.geojson").write_text(json.dumps(_geojson(evs), separators=(",", ":")), encoding="utf-8")
        query = f"{CSV_SELECT} WHERE time_utc >= TIMESTAMP '{since.isoformat(sep=' ')}' ORDER BY time_utc DESC"
        con.execute(f"COPY ({query}) TO '{dl / f'events_{name}.csv'}' (HEADER, DELIMITER ',')")
        con.execute(f"COPY ({query}) TO '{dl / f'events_{name}.parquet'}' (FORMAT PARQUET)")
    (out_dir / "downloads.json").write_text(json.dumps({"generated_at": feed.z(now), "counts": counts, "db_url": db_url}), encoding="utf-8")
    months = _archive(con, out_dir, now)
    news_months = _news(con, out_dir, now)
    _stats(con, out_dir, now)
    zone_count = _zones(con, out_dir, now)
    beachballs = _beachballs(con, out_dir)
    return {
        "events_7d": len(recent),
        "counts": counts,
        "archive_months": len(months),
        "news_months": news_months,
        "zones": zone_count,
        "beachballs": beachballs,
    }


