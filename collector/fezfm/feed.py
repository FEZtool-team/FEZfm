"""Turn merged events into feed items (headline plus flags) for the site and Atom feed."""

from __future__ import annotations

from datetime import datetime

from . import beachball

SOURCE_LABELS = {"irsc": "IRSC", "usgs": "USGS", "emsc": "EMSC", "isc": "ISC"}

# Mechanism source -> the label shown on the site.
CMT_LABELS = {"gcmt": "GCMT", "usgs_mt": "USGS"}


def z(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def headline(ev: dict) -> str:
    mag = f"M{ev['mag']:.1f} earthquake" if ev.get("mag") is not None else "Earthquake"
    place = ev.get("place")
    text = f"{mag}, {place}" if place else mag
    if ev.get("fault_zone"):
        text += f", {zone_label(ev['fault_zone'])} fault zone"
    return text


def zone_label(name: str) -> str:
    return "-".join(p.capitalize() for p in name.split("-")).replace("Ne-", "NE ")


def summary(ev: dict) -> str:
    parts = []
    if ev.get("depth_km") is not None:
        parts.append(f"Depth {ev['depth_km']:.0f} km")
    parts.append(ev["time_utc"].strftime("%Y-%m-%d %H:%M UTC"))
    parts.append("Reported by " + ", ".join(SOURCE_LABELS.get(s, s) for s in ev["sources"]))
    return ". ".join(parts) + "."


def item(ev: dict, waveforms: set[str] | None = None) -> dict:
    """Compact JSON record consumed by the web app.

    ``wf`` is set when the event has a trace plot under data/waveforms/.
    """
    out = {
        "id": ev["event_id"],
        "t": z(ev["time_utc"]),
        "lat": round(ev["lat"], 3),
        "lon": round(ev["lon"], 3),
        "depth": None if ev["depth_km"] is None else round(ev["depth_km"], 1),
        "mag": None if ev["mag"] is None else round(ev["mag"], 1),
        "magType": ev["mag_type"],
        "place": ev["place"],
        "country": ev.get("country"),
        "headline": headline(ev),
        "src": ev["preferred_source"],
        "sources": [{"name": s, "url": u or None} for s, u in zip(ev["sources"], ev["urls"])],
        "region": ev["in_iran_region"],
        "zone": ev["fault_zone"],
        "zoneKm": ev["fault_distance_km"],
        "sig": ev["significant"],
        "sequence": ev["sequence"],
    }
    if ev.get("cmt_name"):
        source = ev.get("cmt_source") or "gcmt"
        out["cmt"] = {
            "name": ev["cmt_name"],
            "source": CMT_LABELS.get(source, source),
            "mw": None if ev["cmt_mw"] is None else round(ev["cmt_mw"], 2),
            "strike": None if ev["cmt_strike"] is None else round(ev["cmt_strike"], 1),
            "dip": None if ev["cmt_dip"] is None else round(ev["cmt_dip"], 1),
            "rake": None if ev["cmt_rake"] is None else round(ev["cmt_rake"], 1),
            "beachball": f"beachballs/{beachball.file_name(source, ev['cmt_name'])}",
            "url": ev.get("cmt_url") or beachball.GCMT_URL.format(name=ev["cmt_name"]),
        }
    if waveforms and ev["event_id"] in waveforms:
        out["wf"] = f"waveforms/{ev['event_id'].replace(':', '_')}.png"
    return out


def notable(ev: dict) -> bool:
    """Events that go into the Atom feed."""
    if ev["significant"] or ev["sequence"]:
        return True
    return ev["in_iran_region"] and ev["mag"] is not None and ev["mag"] >= 3.5
