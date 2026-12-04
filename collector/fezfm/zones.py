"""Per-zone seismicity profiles for the fault-zone pages.

Each event tagged with a zone (inside that zone's buffer, see faults.tag) is
projected onto the zone's trace: `x` is the distance from the trace's first
vertex in km. The web pages draw the FEZfm section figures from these profiles: a
plan map, a time section (time against x) and a depth section (depth against x).
"""

from __future__ import annotations

from collections.abc import Iterable

from . import faults, feed, geo


def zone_profiles(rows: Iterable[tuple], zones: tuple[faults.Zone, ...] | None = None) -> list[dict]:
    """One profile dict per zone, in fault_zones.geojson order.

    `rows` is an iterable of (time_utc, lat, lon, depth_km, mag, zone_name);
    rows whose zone is not in `zones` are ignored. Events are sorted oldest
    first, as the time sections need them.
    """
    zones = tuple(zones if zones is not None else faults.load_zones())
    by_name: dict[str, list[tuple]] = {z.name: [] for z in zones}
    for t, lat, lon, depth, mag, zname in rows:
        if zname in by_name:
            by_name[zname].append((t, lat, lon, depth, mag))

    out: list[dict] = []
    for z in zones:
        cum = geo.polyline_cum_km(list(z.line))
        events = []
        for t, lat, lon, depth, mag in by_name[z.name]:
            _, x = geo.project_to_polyline_km(lat, lon, list(z.line))
            events.append(
                {
                    "t": feed.z(t),
                    "lat": round(lat, 3),
                    "lon": round(lon, 3),
                    "d": depth,
                    "m": mag,
                    "x": round(x, 1),
                }
            )
        events.sort(key=lambda e: e["t"])
        mags = [e["m"] for e in events if e["m"] is not None]
        out.append(
            {
                "name": z.name,
                "region": z.region,
                "source": z.source,
                "width_km": z.width_km,
                "approximate": z.approximate,
                "trace": [[round(x, 4), round(y, 4)] for x, y in z.line],
                "seg_km": [round(v, 1) for v in cum],
                "length_km": round(cum[-1], 1),
                "n": len(events),
                "largest": round(max(mags), 2) if mags else None,
                "t_min": events[0]["t"] if events else None,
                "t_max": events[-1]["t"] if events else None,
                "d_max": round(max((e["d"] for e in events if e["d"] is not None), default=0.0), 1),
                "events": events,
            }
        )
    return out
