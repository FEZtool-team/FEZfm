"""ISC Bulletin FDSN event service (isc.ac.uk).

https://www.isc.ac.uk/fdsnws/event/1/query
The ISC Bulletin is the reviewed world catalog; data since late 2024 is
unreviewed (REB events) but present. ISC returns QuakeML (format=xml), one
event with a preferred origin and magnitude. Depth is in metres.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from datetime import datetime

import httpx

from ..model import IRAN_REGION, WORLD_MIN_MAG, Report
from . import get, iso

NAME = "isc"
URL = "https://www.isc.ac.uk/fdsnws/event/1/query"
EVENT_URL = "https://www.isc.ac.uk/cgi-bin/web-db-v4?event_id={}&out_format=ISF&request=COMPREHENSIVE"

# The ISC response puts every element in the BED default namespace.
BED = "{http://quakeml.org/xmlns/bed/1.2}"


def _text(el: ET.Element | None) -> str | None:
    if el is None:
        return None
    v = el.find(f"{BED}value")
    return v.text if v is not None and v.text else None


def _parse_time(s: str) -> datetime:
    s = s.rstrip("Z")
    if "." in s:
        head, frac = s.split(".", 1)
        s = f"{head}.{frac[:6]}"
    return datetime.fromisoformat(s).replace(microsecond=0)


def parse(payload: str) -> list[Report]:
    root = ET.fromstring(payload)
    out = []
    for ev in root.findall(f"{BED}eventParameters/{BED}event"):
        if ev.findtext(f"{BED}type") != "earthquake":
            continue
        public_id = ev.get("publicID") or ""
        evid = public_id.rsplit("evid=", 1)[-1]
        origins = {o.get("publicID"): o for o in ev.findall(f"{BED}origin")}
        mags = {m.get("publicID"): m for m in ev.findall(f"{BED}magnitude")}
        origin = origins.get(ev.findtext(f"{BED}preferredOriginID") or "") or next(iter(origins.values()), None)
        if origin is None:
            continue
        t = _text(origin.find(f"{BED}time"))
        lat = _text(origin.find(f"{BED}latitude"))
        lon = _text(origin.find(f"{BED}longitude"))
        depth = _text(origin.find(f"{BED}depth"))
        if not t or lat is None or lon is None:
            continue
        mag_el = mags.get(ev.findtext(f"{BED}preferredMagnitudeID") or "")
        mag = _text(mag_el.find(f"{BED}mag")) if mag_el is not None else None
        place = None
        for d in ev.findall(f"{BED}description"):
            if d.findtext(f"{BED}type") == "Flinn-Engdahl region" and d.findtext(f"{BED}text"):
                place = d.findtext(f"{BED}text")
        out.append(
            Report(
                source=NAME,
                source_id=evid,
                time_utc=_parse_time(t),
                lat=float(lat),
                lon=float(lon),
                depth_km=float(depth) / 1000.0 if depth is not None else None,
                mag=float(mag) if mag is not None else None,
                mag_type=mag_el.findtext(f"{BED}type") if mag_el is not None else None,
                place=place,
                url=EVENT_URL.format(evid),
            )
        )
    return out


def _query(client: httpx.Client, params: dict) -> list[Report]:
    r = get(client, URL, {"format": "xml", **params})
    if r.status_code == 204:
        return []
    r.raise_for_status()
    return parse(r.text)


def fetch(client: httpx.Client, start: datetime, end: datetime, minmag: float = WORLD_MIN_MAG) -> list[Report]:
    window = {"starttime": iso(start), "endtime": iso(end)}
    region = {
        "minlatitude": IRAN_REGION["min_lat"],
        "maxlatitude": IRAN_REGION["max_lat"],
        "minlongitude": IRAN_REGION["min_lon"],
        "maxlongitude": IRAN_REGION["max_lon"],
    }
    reports = _query(client, {**window, **region})
    reports += _query(client, {**window, "minmagnitude": minmag})
    return reports
