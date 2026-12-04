"""Collect from every source, then rebuild merged events."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from pathlib import Path

import duckdb
import httpx

from . import db, dedupe
from .model import SOURCES, utcnow
from .sources import emsc, gcmt, irsc, isc, make_client, usgs, usgs_mt

log = logging.getLogger("fezfm")

SOURCE_MODULES = {"irsc": irsc, "usgs": usgs, "emsc": emsc, "isc": isc}

# Each scheduled run re-reads this much history so late and revised reports
# (agencies update magnitudes and locations for hours) are picked up.
LOOKBACK = timedelta(days=2)
# ISC bulletin entries trickle in over weeks, so its lookback is wider.
ISC_LOOKBACK = timedelta(days=30)
# Events are rebuilt over this window each run; older events are frozen.
REBUILD_WINDOW = timedelta(days=30)
# GCMT solutions appear over weeks (quick CMTs) to months (reviewed), so the
# fetch window is wider still. CMT columns are re-attached to events over
# CMT_ATTACH_WINDOW each run, so a late solution lands on a frozen event too.
CMT_LOOKBACK = timedelta(days=60)
CMT_ATTACH_WINDOW = timedelta(days=120)
# A snapshot from another collector (the IRSC runner in Iran) counts as current
# for this long. While it is current, its sources are not fetched again here.
SNAPSHOT_FRESH = timedelta(hours=2)


def collect(
    con: duckdb.DuckDBPyConnection,
    start: datetime,
    end: datetime,
    sources: list[str] | None = None,
    client: httpx.Client | None = None,
) -> dict[str, dict]:
    """Fetch every source independently. One failing source never stops the others."""
    client = client or make_client()
    summary = {}
    for name in sources or list(SOURCES):
        mod = SOURCE_MODULES[name]
        started = utcnow()
        try:
            reports = [r for r in mod.fetch(client, start, end) if r.keep()]
            n_new = db.upsert_reports(con, reports, started)
            db.log_run(con, name, started, utcnow(), True, len(reports), n_new, None)
            summary[name] = {"ok": True, "fetched": len(reports), "new": n_new}
            log.info("%s: %d reports, %d new", name, len(reports), n_new)
        except Exception as exc:  # noqa: BLE001 - any failure is logged per source
            msg = f"{type(exc).__name__}: {exc}"[:500]
            db.log_run(con, name, started, utcnow(), False, 0, 0, msg)
            summary[name] = {"ok": False, "error": msg}
            log.warning("%s failed: %s", name, msg)
    return summary


def collect_cmts(
    con: duckdb.DuckDBPyConnection,
    start: datetime,
    end: datetime,
    client: httpx.Client | None = None,
) -> dict:
    """Fetch moment-tensor solutions for the window into cmt_solutions.

    GCMT is reviewed but months behind; the USGS moment-tensor products are
    quick and cover the same M4.5+ range, so the live feed gets beach balls.
    """
    client = client or make_client()
    out = {}
    for mod in (gcmt, usgs_mt):
        started = utcnow()
        try:
            if mod is usgs_mt:
                known = set(db.cmt_names(con, usgs_mt.NAME))
                cmts = mod.fetch(client, start, end, known)
            else:
                cmts = mod.fetch(client, start, end)
            n_new = db.upsert_cmts(con, cmts, started)
            db.log_run(con, mod.NAME, started, utcnow(), True, len(cmts), n_new, None)
            log.info("%s: %d solutions, %d new", mod.NAME, len(cmts), n_new)
            out[mod.NAME] = {"ok": True, "fetched": len(cmts), "new": n_new}
        except Exception as exc:  # noqa: BLE001
            msg = f"{type(exc).__name__}: {exc}"[:500]
            db.log_run(con, mod.NAME, started, utcnow(), False, 0, 0, msg)
            log.warning("%s failed: %s", mod.NAME, msg)
            out[mod.NAME] = {"ok": False, "error": msg}
    return out


def rebuild_events(con: duckdb.DuckDBPyConnection, since: datetime | None) -> int:
    """Re-merge raw reports from ``since`` (None = everything) into ``events``."""
    context = since - dedupe.SEQ_WINDOW if since else None
    reports = db.raw_since(con, context)
    cmts = db.cmts_since(con, (context - dedupe.CMT_MAX_DT) if context else None)
    rows = dedupe.to_rows(dedupe.cluster(reports), cmts)
    if since is not None:
        rows = [r for r in rows if r["time_utc"] >= since]
        con.execute("DELETE FROM events WHERE time_utc >= ?", [since])
    else:
        con.execute("DELETE FROM events")
    db.insert_events(con, rows)
    return len(rows)


def attach_cmts(con: duckdb.DuckDBPyConnection, since: datetime) -> int:
    """Match stored CMT solutions to existing events in the window, updating cmt columns.

    Rows older than the rebuild window are frozen, so a CMT solution that
    arrives late is attached here instead of waiting for a rebuild.
    """
    cmts = db.cmts_since(con, since - dedupe.CMT_MAX_DT)
    rows = con.execute(
        """
        SELECT event_id, time_utc, lat, lon, mag FROM events
        WHERE time_utc >= ? ORDER BY time_utc
        """,
        [since],
    ).fetchall()
    keys = [(t, lat, lon, mag) for _, t, lat, lon, mag in rows]
    pairs = dedupe.match_cmts_by(keys, cmts)
    matches = [(rows[i][0], c) for i, c in pairs]
    return db.update_event_cmts(con, matches)


def merge_snapshot(con: duckdb.DuckDBPyConnection, path: Path) -> dict:
    """Merge raw reports and the run log from another collector's database.

    GitHub's hosted runners cannot reach IRSC, so a self-hosted runner in Iran
    collects IRSC into a small database of its own. Merging the same snapshot
    twice changes nothing. Returns each source's latest run in the snapshot and
    the earliest report time that was added or updated.
    """
    quoted = str(path).replace("'", "''")
    con.execute(f"ATTACH '{quoted}' AS snap (READ_ONLY)")
    try:
        con.execute(
            """
            CREATE OR REPLACE TEMP TABLE incoming AS
            SELECT s.* FROM snap.raw_events s LEFT JOIN raw_events r USING (source, source_id)
            WHERE r.fetched_at IS NULL OR s.fetched_at > r.fetched_at
            """
        )
        earliest = con.execute("SELECT min(time_utc) FROM incoming").fetchone()[0]
        con.execute("INSERT OR REPLACE INTO raw_events BY NAME SELECT * FROM incoming")
        con.execute("DROP TABLE incoming")
        con.execute(
            """
            INSERT INTO source_runs SELECT * FROM snap.source_runs s
            WHERE NOT EXISTS (
                SELECT 1 FROM source_runs r WHERE r.source = s.source AND r.started_at = s.started_at
            )
            """
        )
        latest = dict(con.execute("SELECT source, max(finished_at) FROM snap.source_runs GROUP BY source").fetchall())
    finally:
        con.execute("DETACH snap")
    return {"latest_run": latest, "earliest": earliest}


def run(
    con: duckdb.DuckDBPyConnection,
    sources: list[str] | None = None,
    snapshot: Path | None = None,
) -> dict:
    now = utcnow()
    todo = list(sources or SOURCES)
    rebuild_from = now - REBUILD_WINDOW
    result: dict = {}
    if snapshot is not None:
        merged = merge_snapshot(con, snapshot)
        fresh = [s for s, t in merged["latest_run"].items() if now - t <= SNAPSHOT_FRESH]
        if fresh:
            log.info("snapshot is current for %s, not fetching it here", ", ".join(fresh))
        todo = [s for s in todo if s not in fresh]
        if merged["earliest"] is not None:
            rebuild_from = min(rebuild_from, merged["earliest"])
        result["snapshot"] = {s: str(t) for s, t in merged["latest_run"].items()}
    result["sources"] = {}
    if todo:
        # ISC entries arrive over weeks, so it is fetched over a wider window
        # than the other sources (and only once).
        first = [s for s in todo if s != "isc"]
        if first:
            result["sources"] = collect(con, now - LOOKBACK, now, first)
        if "isc" in todo:
            result["sources"].update(collect(con, now - ISC_LOOKBACK, now, ["isc"]))
    result["cmt"] = collect_cmts(con, now - CMT_LOOKBACK, now)
    result["events_rebuilt"] = rebuild_events(con, rebuild_from)
    result["cmt_attached"] = attach_cmts(con, now - CMT_ATTACH_WINDOW)
    return result


def backfill_mechanisms(con: duckdb.DuckDBPyConnection, start: datetime, end: datetime) -> int:
    """Collect USGS moment tensors over a long window, then attach them to stored events.

    Used when a database already has history (its first backfill ran before
    the moment-tensor source existed), so old M4.5+ events get a beach ball too.
    The attach pass is re-run by every later scheduled run.
    """
    client = make_client()
    known = set(db.cmt_names(con, usgs_mt.NAME))
    rows: list = []
    t = start
    try:
        while t < end:
            t2 = min(t + timedelta(days=30), end)
            batch = usgs_mt.fetch(client, t, t2, known)
            rows.extend(batch)
            known |= {c.name for c in batch}
            t = t2
    finally:
        client.close()
    db.upsert_cmts(con, rows, utcnow())
    return attach_cmts(con, start)


def backfill(con: duckdb.DuckDBPyConnection, days: int, sources: list[str] | None = None) -> dict:
    """Seed history in 7-day windows (keeps each request well under source limits).

    A source that fails in one window is skipped in the later ones, so an
    unreachable server (IRSC from GitHub's runners, for example) costs one
    timeout instead of one per window.
    """
    end = utcnow()
    start = end - timedelta(days=days)
    active = list(sources or SOURCES)
    out = []
    t = start
    while t < end and active:
        t2 = min(t + timedelta(days=7), end)
        summary = collect(con, t, t2, active)
        out.append(summary)
        failed = [name for name, s in summary.items() if not s["ok"]]
        if failed:
            log.warning("skipping %s for the rest of the backfill", ", ".join(failed))
            active = [name for name in active if name not in failed]
        t = t2
    cmt_summary = collect_cmts(con, start, end)
    n = rebuild_events(con, None)
    return {"windows": out, "cmt": cmt_summary, "events_rebuilt": n}
