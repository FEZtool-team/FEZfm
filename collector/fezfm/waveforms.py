"""Waveforms: IRIS station search, dataselect downloads, and small trace plots.

Two products:

* ``download`` fetches the miniSEED for one event into ``out/<event_id>/``
  (manual ``fezfm waveform`` command), with a manifest of every stream.
* ``plot_event`` draws one PNG for an event from the nearest broadband stations
  (EarthScope timeseriesplot) and ``collect_plots`` runs it for the notable
  events of a window, writing ``<out>/waveforms/<id>.png`` for the site.
  Nothing stores raw samples in the site build.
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

from .geo import haversine_km
from .model import utcnow
from .sources import get, iso, make_client

log = logging.getLogger(__name__)

STATION_URL = "https://service.iris.edu/fdsnws/station/1/query"
DATASELECT_URL = "https://service.iris.edu/fdsnws/dataselect/1/query"

# Trace plots: the nearest broadband stations within PLOT_RADIUS_KM.
PLOT_STATIONS = 3
PLOT_RADIUS_KM = 500.0
# Candidate stations tried when one of the nearest has no restricted-free plot (one per row).
PLOT_CANDIDATES = 6
PLOT_BEFORE = 60.0
PLOT_AFTER = 600.0
PLOT_MIN_MAG = 4.5
PLOT_VERTICAL = ("HHZ", "BHZ", "EHZ")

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
        # 404 means "no data for this stream"; retrying it only slows the download.
        r = get(client, DATASELECT_URL, params, waits=())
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


def _nearest(stations: list[dict], lat: float, lon: float, n: int) -> list[dict]:
    """The n stations closest to the epicentre."""
    return sorted(stations, key=lambda s: haversine_km(lat, lon, s["lat"], s["lon"]))[:n]


# The IRIS timeseries service was retired on 26 Aug 2026; the server-side plotter
# is the one irisws service still offered (EarthScope Consortium).
PLOT_URL = "https://service.earthscope.org/irisws/timeseriesplot/1/query"
PLOT_WIDTH = 900
PLOT_HEIGHT = 300


def plot_event(event: dict, client: httpx.Client | None = None) -> bytes | None:
    """One PNG plot per station (the nearest PLOT_STATIONS), merged into one image, or None when no data.

    ``event`` needs event_id, time_utc, lat, lon (the rows of ``event_from_db``).
    Uses the same station search as ``download`` and the EarthScope plotter for
    each vertical channel; the image is drawn on white so it reads on either theme.
    """
    own = client is None
    if own:
        client = make_client()
    try:
        start = event["time_utc"] - timedelta(seconds=PLOT_BEFORE)
        end = event["time_utc"] + timedelta(seconds=PLOT_AFTER)
        stations, streams, _ = fetch_stations(
            client, event["lat"], event["lon"], PLOT_RADIUS_KM, start, end, tuple(PLOT_VERTICAL)
        )
        if not streams:
            return None
        # Nearest stations first, one vertical channel each, in distance order.
        order = [(s["net"], s["sta"]) for s in _nearest(stations, event["lat"], event["lon"], PLOT_CANDIDATES)]
        by_station: dict[tuple[str, str], list[dict]] = {}
        for s in streams:
            by_station.setdefault((s["net"], s["sta"]), []).append(s)
        chosen = [min(by_station[k], key=lambda s: PLOT_VERTICAL.index(s["cha"])) for k in order if k in by_station]
        # Plot the candidates in distance order until PLOT_STATIONS have data; stations
        # without public data (404/403) are skipped without slowing the rest down.
        with ThreadPoolExecutor(max_workers=PLOT_STATIONS) as pool:
            results = list(pool.map(lambda s: _plot_stream(client, s, start, end), chosen))
        images = [img for img in results if img]
        if not images:
            return None
        return _stack_png(images[:PLOT_STATIONS])
    finally:
        if own:
            client.close()


def _plot_stream(client: httpx.Client, stream: dict, start: datetime, end: datetime) -> bytes | None:
    r = get(client, PLOT_URL, {
        "net": stream["net"], "sta": stream["sta"], "loc": stream["loc"], "cha": stream["cha"],
        "starttime": iso(start), "endtime": iso(end),
    }, waits=(5, 20))
    if r.status_code != 200 or not r.content.startswith(b"\x89PNG"):
        return None
    return r.content


def _stack_png(images: list[bytes]) -> bytes:
    """Stack PNG images vertically; needs Pillow, and falls back to the first image without it."""
    try:
        import io

        from PIL import Image
    except ImportError:  # the workflow installs Pillow; a manual run may not have it
        return images[0]
    out = Image.new("RGB", (PLOT_WIDTH, PLOT_HEIGHT * len(images)), "white")
    for i, data in enumerate(images):
        im = Image.open(io.BytesIO(data)).convert("RGB").resize((PLOT_WIDTH, PLOT_HEIGHT))
        out.paste(im, (0, i * PLOT_HEIGHT))
    buf = io.BytesIO()
    out.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def collect_plots(
    con: duckdb.DuckDBPyConnection,
    out_dir: Path,
    since: datetime,
    limit: int = 20,
    client: httpx.Client | None = None,
) -> int:
    """Write data/waveforms/<event_id>.png for notable events with no plot yet, newest first.

    Notable = significant or active sequence, M >= PLOT_MIN_MAG. The limit keeps
    a run within GitHub Actions' time budget; events skipped today are taken on
    a later run because the files are kept and re-checked.
    """
    rows = con.execute(
        """
        SELECT event_id, time_utc, lat, lon, depth_km, mag, place FROM events
        WHERE time_utc >= ? AND mag >= ? AND (significant OR sequence)
        ORDER BY time_utc DESC LIMIT ?
        """,
        [since, PLOT_MIN_MAG, limit * 5],
    ).fetchall()
    wf = out_dir / "waveforms"
    wf.mkdir(parents=True, exist_ok=True)
    written = 0
    for row in rows:
        if written >= limit:
            break
        ev = dict(zip(EVENT_FIELDS, row))
        target = wf / f"{ev['event_id'].replace(':', '_')}.png"
        if target.exists():
            continue
        png = plot_event(ev, client)
        if png:
            target.write_bytes(png)
            written += 1
    return written
