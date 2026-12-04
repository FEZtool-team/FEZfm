"""Command line: fezfm collect | backfill | mechanisms | waveforms | export | import-kml | waveform."""

from __future__ import annotations

import argparse
import json
import logging
from datetime import datetime, timedelta
from pathlib import Path

from . import db, export, faults, pipeline, waveforms
from .model import WORLD_MIN_MAG, utcnow

DEFAULT_DB = "fezfm.duckdb"
DEFAULT_OUT = "../web/public/data"
DEFAULT_SITE = "https://fezfm.feztool.com/"


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="fezfm", description="FEZfm earthquake collector")
    # --db on the main parser and on every subparser, so it works before or
    # after the command. argparse would otherwise ignore it after the
    # subcommand and silently open the default database.
    ap.add_argument("--db", default=argparse.SUPPRESS, help=f"DuckDB file (default: {DEFAULT_DB})")
    sub = ap.add_subparsers(dest="cmd", required=True)

    c = sub.add_parser("collect", help="fetch the last 2 days from every source and rebuild events")
    c.add_argument("--db", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    c.add_argument("--source", action="append", choices=list(pipeline.SOURCE_MODULES), help="limit to a source")
    c.add_argument(
        "--snapshot",
        type=Path,
        help="first merge this database from another collector (the IRSC runner); "
        "sources it ran in the last 2 hours are not fetched again",
    )

    b = sub.add_parser("backfill", help="seed history")
    b.add_argument("--db", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    b.add_argument("--days", type=int, default=30, help="days to look back (default: %(default)s)")
    b.add_argument("--start", default=None, help="absolute start date instead of --days, e.g. 1990-01-01")
    b.add_argument(
        "--minmag",
        type=float,
        default=WORLD_MIN_MAG,
        help="worldwide magnitude floor outside the Iran region "
        "(default: %(default)s; use 4.5 for a historical seed)",
    )
    b.add_argument("--source", action="append", choices=list(pipeline.SOURCE_MODULES))

    e = sub.add_parser("export", help="write site data files")
    e.add_argument("--db", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    e.add_argument("--out", default=DEFAULT_OUT)
    e.add_argument("--site-url", default=DEFAULT_SITE)
    e.add_argument("--db-url", default=None, help="public URL of the full DuckDB file")

    k = sub.add_parser("import-kml", help="replace approximate zone traces with the FEZfm KML files")
    k.add_argument("--db", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    k.add_argument("kml_dir", type=Path, help="e.g. ~/GMTdata/KML/Time_Section")

    w = sub.add_parser("waveform", help="download waveform data for one event from IRIS FDSN")
    w.add_argument("--db", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    w.add_argument("event_id", help="e.g. usgs:us6000uei4")
    w.add_argument("--out", type=Path, default="waveforms", help="output directory (default: %(default)s)")
    w.add_argument("--before", type=float, default=waveforms.DEFAULT_BEFORE, help="seconds before the origin")
    w.add_argument("--after", type=float, default=waveforms.DEFAULT_AFTER, help="seconds after the origin")
    w.add_argument("--radius", type=float, default=waveforms.DEFAULT_RADIUS, help="station search radius in km")
    w.add_argument("--channel", action="append", default=list(waveforms.DEFAULT_CHANNELS), help="channel wildcard, repeatable (default: %(default)s)")
    w.add_argument("--max-stations", type=int, default=waveforms.DEFAULT_MAX_STATIONS, help="cap on stations fetched (default: %(default)s)")

    p = sub.add_parser("waveforms", help="write trace plots for recent significant events into the site's data dir")
    p.add_argument("--db", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--out", type=Path, default=Path(DEFAULT_OUT), help="site data directory (default: %(default)s)")
    p.add_argument("--days", type=int, default=7, help="look back this many days (default: %(default)s)")
    p.add_argument("--limit", type=int, default=20, help="plots to write in this run (default: %(default)s)")

    m = sub.add_parser("mechanisms", help="fetch USGS moment tensors for a period and attach them to stored events")
    m.add_argument("--db", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    m.add_argument("--days", type=int, default=90, help="look back this many days (default: %(default)s)")

    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    if args.cmd == "import-kml":
        print("replaced:", ", ".join(faults.import_kml(args.kml_dir.expanduser())) or "none")
        return

    # export, waveform and waveforms only read the database, so they open it
    # read-only: a shared lock cannot be blocked by another reader lingering
    # after its workflow step was killed.
    con = db.connect(getattr(args, "db", DEFAULT_DB), read_only=args.cmd in ("export", "waveform", "waveforms"))
    try:
        if args.cmd == "collect":
            result = pipeline.run(con, args.source, args.snapshot)
        elif args.cmd == "backfill":
            start = datetime.fromisoformat(args.start) if args.start else None
            result = pipeline.backfill(con, args.days, args.source, args.minmag, start)
        elif args.cmd == "mechanisms":
            end = utcnow()
            result = {"attached": pipeline.backfill_mechanisms(con, end - timedelta(days=args.days), end)}
        elif args.cmd == "waveforms":
            end = utcnow()
            result = {"plots": waveforms.collect_plots(con, Path(args.out), end - timedelta(days=args.days), args.limit)}
        elif args.cmd == "waveform":
            result = waveforms.download(
                con,
                args.event_id,
                args.out,
                before=args.before,
                after=args.after,
                radius_km=args.radius,
                channels=tuple(args.channel),
                max_stations=args.max_stations,
            )
            result = {k: v for k, v in result.items() if k != "files"}  # full list is in manifest.json
        else:
            result = export.export(con, Path(args.out), args.site_url, args.db_url)
    finally:
        con.close()
    print(json.dumps(result, default=str, indent=1))


if __name__ == "__main__":
    main()
