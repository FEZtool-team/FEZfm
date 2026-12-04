"""Merge reports from several sources into one event per earthquake.

Two reports describe the same earthquake when their origin times are within
MAX_DT, epicentres within MAX_KM, and magnitudes within MAX_DMAG. Agencies
locate the same event a few seconds and a few tens of km apart (IRSC vs
USGS/EMSC for the 16 Oct 2026 Minab events: 1-2 s, 5-25 km, 0.1-0.3 mag).

The preferred report supplies the event's location and magnitude. Inside the
IRSC region box (24-41 N, 42-64 E) IRSC is preferred, because it is the local
network there; elsewhere USGS, then EMSC, then ISC.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from . import faults
from .geo import haversine_km
from .model import Cmt, Report, in_iran_region

MAX_DT = timedelta(seconds=45)
MAX_KM = 80.0
MAX_DMAG = 1.0

PRIORITY_REGION = ("irsc", "usgs", "emsc", "isc")
PRIORITY_WORLD = ("usgs", "emsc", "isc", "irsc")

# "Significant": M5+ anywhere, or M4+ in the Iran region.
SIG_WORLD = 5.0
SIG_REGION = 4.0

# "Sequence": at least SEQ_N events within SEQ_KM over the SEQ_WINDOW
# ending at an event (that event included). This covers aftershock sequences
# and swarms alike; the flag does not try to tell them apart.
SEQ_N = 5
SEQ_KM = 25.0
SEQ_WINDOW = timedelta(hours=6)

# A CMT solution matches an event when the centroid (its time and location)
# and Mw are consistent with the preferred report. Centroid time lags the
# origin by seconds to minutes, and for the largest events the centroid can
# sit well away from the epicentre, so the distance cap grows 50 km per
# magnitude unit above 6.5 (Sumatra 2004: about 190 km).
CMT_MAX_DT = timedelta(seconds=150)
CMT_BASE_KM = 80.0
# GCMT names before 2005 carry only the day (MMDDYY+letter), stored as
# midnight; the origin can be up to a day away (and the day itself can be
# the local one, one ahead of UTC). Such solutions match within two days.
CMT_MAX_DT_DAY = timedelta(days=2)
DAY_PRECISION_END = datetime(2005, 7, 1)


@dataclass
class Event:
    reports: list[Report] = field(default_factory=list)

    @property
    def anchor(self) -> Report:
        return self.reports[0]

    @property
    def preferred(self) -> Report:
        a = self.anchor
        order = PRIORITY_REGION if in_iran_region(a.lat, a.lon) else PRIORITY_WORLD
        return min(self.reports, key=lambda r: (order.index(r.source) if r.source in order else 99))

    def matches(self, r: Report) -> bool:
        if any(x.source == r.source for x in self.reports):
            return False
        for x in self.reports:
            if abs(x.time_utc - r.time_utc) > MAX_DT:
                continue
            if haversine_km(x.lat, x.lon, r.lat, r.lon) > MAX_KM:
                continue
            if x.mag is not None and r.mag is not None and abs(x.mag - r.mag) > MAX_DMAG:
                continue
            return True
        return False


def cluster(reports: list[Report]) -> list[Event]:
    """Greedy time-ordered clustering; each source contributes at most one report per event."""
    events: list[Event] = []
    active: list[Event] = []
    for r in sorted(reports, key=lambda r: r.time_utc):
        active = [e for e in active if r.time_utc - e.reports[-1].time_utc <= MAX_DT]
        candidates = [e for e in active if e.matches(r)]
        if candidates:
            best = min(
                candidates,
                key=lambda e: min(
                    haversine_km(x.lat, x.lon, r.lat, r.lon) + abs((x.time_utc - r.time_utc).total_seconds())
                    for x in e.reports
                ),
            )
            best.reports.append(r)
        else:
            e = Event([r])
            events.append(e)
            active.append(e)
    return events


def _display_place(e: Event) -> str | None:
    p = e.preferred
    if p.place:
        return p.place
    for r in e.reports:
        if r.place:
            return r.place
    return None


def match_cmts_by(keys: list[tuple[datetime, float, float, float | None]], cmts: list[Cmt]) -> list[tuple[int, Cmt]]:
    """Best CMT per (time, lat, lon, mag) key, one-to-one, within the centroid windows.

    Keys and CMTs are both walked in time order, so each key only looks at the
    few solutions near its origin time. The score is the time offset plus the
    epicentre-centroid distance, each normalised by its cap.
    """
    pairs: list[tuple[int, Cmt]] = []
    cmts = sorted(cmts, key=lambda c: c.time_utc)
    if not cmts:
        return pairs
    # When a window is wide enough that a key can see several solutions, the
    # reviewed Global CMT one is preferred; normally only one exists per event.
    cmts = sorted(cmts, key=lambda c: (c.time_utc, c.source != "gcmt"))
    order = sorted(range(len(keys)), key=lambda i: keys[i][0])
    used: set[tuple[str, str]] = set()
    lo = 0
    for i in order:
        t, lat, lon, mag = keys[i]
        # Keys before mid-2005 can pair with day-precision solutions, so the
        # search window is wide there; later keys only see minute-precision
        # names and keep the narrow window (the bulk of the catalogue).
        max_dt = CMT_MAX_DT_DAY if t < DAY_PRECISION_END else CMT_MAX_DT
        while lo < len(cmts) and cmts[lo].time_utc < t - max_dt:
            lo += 1
        best: tuple[float, Cmt] | None = None
        hi = lo
        while hi < len(cmts) and cmts[hi].time_utc <= t + max_dt:
            c = cmts[hi]
            hi += 1
            c_dt = CMT_MAX_DT_DAY if c.day_precision else CMT_MAX_DT
            if abs(c.time_utc - t) > c_dt:
                continue
            if c.key() in used:
                continue
            km = haversine_km(lat, lon, c.lat, c.lon)
            # Megathrust centroids sit far from the epicentre (Sumatra 2004:
            # about 190 km), so the cap grows 50 km per magnitude unit above 6.5.
            cap = CMT_BASE_KM + max(0.0, (mag or 6.5) - 6.5) * 50.0
            if km > cap:
                continue
            if mag is not None and abs(c.mw - mag) > MAX_DMAG:
                continue
            score = abs((c.time_utc - t).total_seconds()) / c_dt.total_seconds() + km / cap
            if best is None or score < best[0]:
                best = (score, c)
        if best is not None:
            used.add(best[1].key())
            pairs.append((i, best[1]))
    return pairs


def match_cmts(events: list[Event], cmts: list[Cmt]) -> list[tuple[int, Cmt]]:
    keys = [(e.preferred.time_utc, e.preferred.lat, e.preferred.lon, e.preferred.mag) for e in events]
    return match_cmts_by(keys, cmts)


def to_rows(events: list[Event], cmts: list[Cmt] | None = None) -> list[dict]:
    zones = faults.load_zones()
    matched = dict(match_cmts(events, cmts or []))
    rows = []
    for i, e in enumerate(events):
        p = e.preferred
        region = in_iran_region(p.lat, p.lon)
        zone, dist = faults.tag(p.lat, p.lon, zones)
        ordered = sorted(e.reports, key=lambda r: (r is not p, r.source))
        c = matched.get(i)
        rows.append(
            {
                "event_id": f"{p.source}:{p.source_id}",
                "time_utc": p.time_utc,
                "lat": p.lat,
                "lon": p.lon,
                "depth_km": p.depth_km,
                "mag": p.mag,
                "mag_type": p.mag_type,
                "place": _display_place(e),
                "preferred_source": p.source,
                "sources": [r.source for r in ordered],
                "urls": [r.url or "" for r in ordered],
                "in_iran_region": region,
                "fault_zone": zone,
                "fault_distance_km": dist,
                "significant": p.mag is not None and p.mag >= (SIG_REGION if region else SIG_WORLD),
                "sequence": False,
                "cmt_name": c.name if c else None,
                "cmt_mw": c.mw if c else None,
                "cmt_strike": c.strike1 if c else None,
                "cmt_dip": c.dip1 if c else None,
                "cmt_rake": c.rake1 if c else None,
                "cmt_source": c.source if c else None,
                "cmt_url": c.url if c else None,
            }
        )
    mark_sequences(rows)
    return rows


def mark_sequences(rows: list[dict]) -> None:
    rows.sort(key=lambda r: r["time_utc"])
    start = 0
    for i, r in enumerate(rows):
        t: datetime = r["time_utc"]
        while rows[start]["time_utc"] < t - SEQ_WINDOW:
            start += 1
        near = [
            j
            for j in range(start, i + 1)
            if haversine_km(rows[j]["lat"], rows[j]["lon"], r["lat"], r["lon"]) <= SEQ_KM
        ]
        if len(near) >= SEQ_N:
            for j in near:
                rows[j]["sequence"] = True
