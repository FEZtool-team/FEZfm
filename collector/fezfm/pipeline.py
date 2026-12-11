"""Collect from every source, then rebuild merged events."""

from __future__ import annotations

import logging
import time
from datetime import datetime, timedelta
from pathlib import Path

import duckdb
import httpx

from . import config, db, dedupe
from .model import SOURCES, WORLD_MIN_MAG, Cmt, utcnow
from .sources import emsc, gcmt, irsc, isc, make_client, usgs, usgs_mt

log = logging.getLogger("fezfm")

SOURCE_MODULES = {"irsc": irsc, "usgs": usgs, "emsc": emsc, "isc": isc}

# A snapshot from another collector (the IRSC runner in Iran) counts as current
# for this long. While it is current, its sources are not fetched again here.
SNAPSHOT_FRESH = timedelta(hours=2)
# EMSC's real-time catalogue starts in 1998; a historical seed must not burn
# requests on windows before it existed.
SOURCE_EARLIEST = {"emsc": datetime(1998, 1, 1)}
# A source is dropped from a long backfill after this many consecutive failed
# windows; one gateway blip or 429 storm must not cost 36 years of data.
MAX_STREAK_FAILS = 3
# GCMT's search form is queried in chunks no wider than this: the form answers
# at most 999 rows, oldest first, and a busy year holds about 1,100 solutions,
# so four months stays well under the cap.
GCMT_CHUNK = timedelta(days=122)


def collect(
    con: duckdb.DuckDBPyConnection,
    start: datetime,
    end: datetime,
    sources: list[str] | None = None,
    client: httpx.Client | None = None,
    minmag: float = WORLD_MIN_MAG,
) -> dict[str, dict]:
    """Fetch every source independently. One failing source never stops the others."""
    client = client or make_client()
    summary = {}
    for name in sources or list(SOURCES):
        mod = SOURCE_MODULES[name]
        started = utcnow()
        try:
            reports = [r for r in mod.fetch(client, start, end, minmag=minmag) if r.keep()]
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
    cmts = db.cmts_since(con, (context - dedupe.CMT_MAX_DT_DAY) if context else None)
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
    cmts = db.cmts_since(con, since - dedupe.CMT_MAX_DT_DAY)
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


def _resume_start(now: datetime, last_ok: datetime | None, source: str, settings: config.Settings) -> datetime:
    """Start of a source's re-read window, widened to cover a missed run."""
    minimum = settings.isc_lookback if source == "isc" else settings.lookback
    start = settings.resume_start(now, last_ok, minimum)
    if last_ok is not None and now - last_ok > settings.max_gap:
        log.warning(
            "%s last succeeded at %s, beyond the %d-day cap; re-reading the last %d days only "
            "(use the Backfill workflow for the rest)",
            source,
            last_ok,
            settings.max_gap.days,
            settings.max_gap.days,
        )
    return start


def run(
    con: duckdb.DuckDBPyConnection,
    sources: list[str] | None = None,
    snapshot: Path | None = None,
) -> dict:
    settings = config.load()
    now = utcnow()
    todo = list(sources or SOURCES)
    rebuild_from = now - settings.rebuild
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
        # Each source resumes from its own last success, so a source that was
        # unreachable (or a run GitHub skipped) is caught up without a manual
        # backfill. ISC normally runs over a wider window than the others.
        last_ok = db.last_successes(con)
        starts = {name: _resume_start(now, last_ok.get(name), name, settings) for name in todo}
        result["windows"] = {name: start.strftime("%Y-%m-%dT%H:%M:%S") for name, start in starts.items()}
        client = make_client()
        try:
            for name in todo:
                result["sources"].update(collect(con, starts[name], now, [name], client=client))
        finally:
            client.close()
        # Rebuild far enough back that every re-fetched report becomes an event.
        rebuild_from = min(rebuild_from, min(starts.values()) - settings.overlap)
    result["cmt"] = collect_cmts(con, now - settings.cmt_lookback, now)
    result["events_rebuilt"] = rebuild_events(con, rebuild_from)
    result["cmt_attached"] = attach_cmts(con, now - settings.cmt_attach)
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


def _collect_gcmt(con: duckdb.DuckDBPyConnection, start: datetime, end: datetime) -> dict:
    """GCMT solutions over a possibly long span, in bounded chunks."""
    client = make_client()
    try:
        fetched = new = 0
        t = start
        while t < end:
            t2 = min(t + GCMT_CHUNK, end)
            cmts = _fetch_gcmt_chunk(client, t, t2)
            fetched += len(cmts)
            new += db.upsert_cmts(con, cmts, utcnow())
            log.info("gcmt chunk %s to %s: %d solutions", t.date(), t2.date(), len(cmts))
            t = t2
        return {"ok": True, "fetched": fetched, "new": new}
    finally:
        client.close()


def _fetch_gcmt_chunk(client: httpx.Client, start: datetime, end: datetime) -> list[Cmt]:
    # globalcmt.org drops connections mid-response often enough that a long
    # seed would die without retries; a dropped chunk is retried, not skipped.
    for attempt in range(5):
        try:
            return gcmt.fetch(client, start, end)
        except httpx.HTTPError:
            if attempt == 4:
                raise
            time.sleep(10)


def backfill(
    con: duckdb.DuckDBPyConnection,
    days: int,
    sources: list[str] | None = None,
    minmag: float = WORLD_MIN_MAG,
    start: datetime | None = None,
) -> dict:
    """Seed history in 7-day windows (keeps each request well under source limits).

    ``minmag`` is the worldwide magnitude floor outside the Iran region; a
    historical seed passes the catalogue's uniform completeness threshold
    (M4.5 back to 1990) instead of the live M2.5 floor. A source that fails
    MAX_STREAK_FAILS windows in a row is skipped for the rest, so an
    unreachable server costs a few timeouts instead of one per window.
    """
    end = utcnow()
    start = start or end - timedelta(days=days)
    active = list(sources or SOURCES)
    earliest = {name: max(start, SOURCE_EARLIEST[name]) for name in active if name in SOURCE_EARLIEST}
    out = []
    streak = {name: 0 for name in active}
    windows_total = max(1, int((end - start).total_seconds() / (7 * 86400)) + 1)
    done = 0
    t = start
    while t < end and active:
        t2 = min(t + timedelta(days=7), end)
        todo = [name for name in active if earliest.get(name, start) < t2]
        if todo:
            summary = collect(con, t, t2, todo, minmag=minmag)
            out.append(summary)
            for name in todo:
                s = summary.get(name, {})
                streak[name] = 0 if s.get("ok") else streak[name] + 1
                if streak[name] >= MAX_STREAK_FAILS:
                    log.warning("dropping %s after %d consecutive failed windows", name, streak[name])
                    active.remove(name)
        done += 1
        log.info("backfill window %d/%d (%s to %s)", done, windows_total, t, t2)
        t = t2
    if (end - start).days > 30:
        # A long span is a historical seed: GCMT is the complete reviewed
        # catalog, while the USGS moment-tensor source fetches per-event
        # detail pages and is only useful for recent windows. Recent
        # solutions keep arriving through `fezfm mechanisms`.
        cmt_summary = {"gcmt": _collect_gcmt(con, start, end)}
    else:
        cmt_summary = collect_cmts(con, start, end)
    n = rebuild_events(con, None)
    return {"windows": out, "cmt": cmt_summary, "events_rebuilt": n}
