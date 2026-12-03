"""Waveform downloader: IRIS station search plus dataselect fetch for one event.

One directory per event (``out/<event_id>/``) holding one miniSEED file per
channel that had data, the raw station text response, and a manifest.json
recording every requested stream and what happened to it.
"""

from __future__ import annotations

import json
import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlencode

import duckdb
import httpx

from .model import utcnow
from .sources import get, iso, make_client

log = logging.getLogger(__name__)

STATION_URL = "https://service.iris.edu/fdsnws/station/1/query"
DATASELECT_URL = "https://service.iris.edu/fdsnws/dataselect/1/query"

DEFAULT_BEFORE = 60.0
DEFAULT_AFTER = 600.0
DEFAULT_RADIUS = 300.0
DEFAULT_CHANNELS = ("BH?", "HH?")
DEFAULT_MAX_STATIONS = 200
WORKERS = 8
KM_PER_DEG = 111.19

EVENT_SELECT = "SELECT event_id, time_utc, lat, lon, depth_km, mag, place FROM events WHERE event_id = ?"
EVENT_FIELDS = ("event_id", "time_utc", "lat", "lon", "depth_km", "mag", "place")


def event_from_db(con: duckdb.DuckDBPyConnection, event_id: str) -> dict:
    row = con.execute(EVENT_SELECT, [event_id]).fetchone()
    if row is None:
        raise ValueError(f"no event {event_id!r} in the database (ids look like 'usgs:us6000uei4')")
    return dict(zip(EVENT_FIELDS, row))


def parse_stations(text: str) -> tuple[list[dict], list[dict]]:
    """Channel rows of an FDSN station text response: unique stations and streams.

    Column order (level=channel): Network | Station | Location | Channel |
    Latitude | Longitude | Elevation | ...  Empty location codes become '--'.
    """
    stations: dict[tuple[str, str], dict] = {}
    streams: dict[tuple[str, str, str, str], dict] = {}
    for line in text.splitlines():
        if not line or line.startswith("#"):
            continue
        f = [c.strip() for c in line.split("|")]
        if len(f) < 7 or not f[0] or not f[1]:
            continue
        net, sta, loc, cha = f[0], f[1], (f[2] or "--"), f[3]
        stations[(net, sta)] = {
            "net": net,
            "sta": sta,
            "lat": float(f[4]),
            "lon": float(f[5]),
            "elev_m": float(f[6]),
        }
        if cha:
            streams[(net, sta, loc, cha)] = {"net": net, "sta": sta, "loc": loc, "cha": cha}
    return list(stations.values()), list(streams.values())


def fetch_stations(
    client: httpx.Client,
    lat: float,
    lon: float,
    radius_km: float,
    start: datetime,
    end: datetime,
    channels: tuple[str, ...],
) -> tuple[list[dict], list[dict], str]:
    r = get(
        client,
        STATION_URL,
        {
            "level": "channel",
            "format": "text",
            "latitude": f"{lat:.4f}",
            "longitude": f"{lon:.4f}",
            "maxradius": f"{radius_km / KM_PER_DEG:.3f}",  # FDSN wants degrees, not km
            "starttime": iso(start),
            "endtime": iso(end),
            "channel": ",".join(channels),
        },
    )
    if r.status_code == 204:
        return [], [], ""
    r.raise_for_status()
    stations, streams = parse_stations(r.text)
    return stations, streams, r.text


def _fetch_stream(
    client: httpx.Client, stream: dict, start: datetime, end: datetime
) -> tuple[dict, bytes | None]:
    params = {
        "net": stream["net"],
        "sta": stream["sta"],
        "loc": stream["loc"],
        "cha": stream["cha"],
        "start": iso(start),
        "end": iso(end),
    }
    rec = {
        **stream,
        "start": iso(start),
        "end": iso(end),
        "url": f"{DATASELECT_URL}?{urlencode(params)}",
        "status": "error",
        "file": f"{stream['net']}.{stream['sta']}.{stream['loc']}.{stream['cha']}.mseed",
        "bytes": 0,
    }
    try:
        r = get(client, DATASELECT_URL, params)
        if r.status_code == 200 and r.content:
            rec["bytes"] = len(r.content)
            rec["status"] = "ok"
            return rec, r.content
        rec["status"] = "missing" if r.status_code in (204, 404) else f"http {r.status_code}"
    except httpx.HTTPError as exc:
        rec["status"] = str(exc)[:120]
    return rec, None


def download(
    con: duckdb.DuckDBPyConnection,
    event_id: str,
    out_dir: Path,
    before: float = DEFAULT_BEFORE,
    after: float = DEFAULT_AFTER,
    radius_km: float = DEFAULT_RADIUS,
    channels: tuple[str, ...] = DEFAULT_CHANNELS,
    max_stations: int = DEFAULT_MAX_STATIONS,
    client: httpx.Client | None = None,
) -> dict:
    ev = event_from_db(con, event_id)
    start = ev["time_utc"] - timedelta(seconds=before)
    end = ev["time_utc"] + timedelta(seconds=after)
    own = client is None
    if own:
        client = make_client()
    try:
        stations, streams, station_text = fetch_stations(
            client, ev["lat"], ev["lon"], radius_km, start, end, channels
        )
        log.info("%s: %d stations, %d channels within %.0f km", event_id, len(stations), len(streams), radius_km)
        allowed = {(s["net"], s["sta"]) for s in stations[:max_stations]}
        streams = [s for s in streams if (s["net"], s["sta"]) in allowed]
        event_dir = out_dir / event_id.replace(":", "_")
        event_dir.mkdir(parents=True, exist_ok=True)
        records: list[dict] = []
        with ThreadPoolExecutor(max_workers=WORKERS) as pool:
            futures = [pool.submit(_fetch_stream, client, s, start, end) for s in streams]
            for f in as_completed(futures):
                rec, data = f.result()
                if data:
                    (event_dir / rec["file"]).write_bytes(data)
                records.append(rec)
        records.sort(key=lambda r: (r["net"], r["sta"], r["cha"]))
        (event_dir / "stations.txt").write_text(station_text, encoding="utf-8")
        ok = sum(r["status"] == "ok" for r in records)
        missing = sum(r["status"] == "missing" for r in records)
        manifest = {
            "generated_at": f"{iso(utcnow())}Z",
            "event": {k: (iso(v) if isinstance(v, datetime) else v) for k, v in ev.items()},
            "request": {
                "before_s": before,
                "after_s": after,
                "radius_km": radius_km,
                "channels": list(channels),
                "station_service": STATION_URL,
                "dataselect_service": DATASELECT_URL,
            },
            "dir": str(event_dir),
            "stations": len(stations),
            "streams": len(records),
            "ok": ok,
            "missing": missing,
            "files": records,
        }
        (event_dir / "manifest.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
        return manifest
    finally:
        if own:
            client.close()
