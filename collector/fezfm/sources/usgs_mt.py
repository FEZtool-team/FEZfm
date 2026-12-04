"""USGS moment-tensor products, the fast half of the beach balls.

USGS publishes a centroid moment tensor for most events around M4.5+ within
hours (quakeml, mww/mwr/mwc/mwb/mwc, and the quick CMT), while Global CMT
solutions arrive over weeks to months. Both are stored in cmt_solutions and
matched to events the same way; GCMT wins when both are available.

https://earthquake.usgs.gov/fdsnws/event/1/ (ProductType=moment-tensor)
"""

from __future__ import annotations

import math
import time
from datetime import datetime, timezone

import httpx

from ..model import Cmt
from . import get, iso
from .gcmt import _sdr

NAME = "usgs_mt"
URL = "https://earthquake.usgs.gov/fdsnws/event/1/query"

# Lower rank = preferred. GCMT is reviewed and stays ahead of every USGS
# product, so it is not listed here.
RANK = {
    "official": 0,
    "us": 1,
    "mww": 2,
    "mwr": 3,
    "mwc": 4,
    "mwb": 5,
    "mwc_far_field": 6,
    "mww_far_field": 7,
}

# Nodal-plane-1 values allow both the short USGS/Aki-Richards names and the
# QuakeML dipole names.
_PLANE = {
    "strike": ("nodal-plane-1-strike", "nodal-plane-1-dip", "nodal-plane-1-slip"),
    "rake": ("nodal-plane-1-rake", "nodal-plane-1-slip"),
    "dip": ("nodal-plane-1-dip",),
}

# Tensor components: (USGS hhh name, QuakeML dipole name).
_TENSOR = (("mrr", "tensor-mrr"), ("mtt", "tensor-mtt"), ("mpp", "tensor-mpp"),
           ("mrt", "tensor-mrt"), ("mrp", "tensor-mrp"), ("mtp", "tensor-mtp"))


def _num(p: dict, names: tuple[str, ...]) -> float | None:
    for n in names:
        v = p.get(n)
        if v is not None and v != "":
            try:
                return float(v)
            except (TypeError, ValueError):
                return None
    return None


def _time(s: str) -> datetime:
    """USGS eventtime, ISO 8601 with milliseconds and Z."""
    return datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone(timezone.utc).replace(tzinfo=None)


def _worst_plane(strike: float, dip: float, rake: float) -> float:
    return max(abs(dip - 90.0), abs(rake), abs(rake - 180.0), abs(rake + 180.0))


def best_product(feature: dict) -> dict | None:
    """The product to use for a feature: official review, else a quick CMT, else the best double couple.

    Picks the product whose largest uncertainty (dip away from 90, rake away
    from 0 or 180) is smallest; an unconstrained mechanism (no dip, zero
    moment) is rejected.
    """
    prods = (feature.get("properties") or {}).get("products", {}).get("moment-tensor") or []
    usable = [p for p in prods if _num(p.get("properties") or {}, _PLANE["dip"]) not in (None, 0.0)]
    if not usable:
        return None

    def score(p: dict) -> tuple[int, float]:
        pr = p.get("properties") or {}
        dip = _num(pr, _PLANE["dip"]) or 0.0
        rake = _num(pr, _PLANE["rake"]) or 0.0
        return (RANK.get(p.get("code", ""), 99), _worst_plane(0.0, dip, rake))

    return min(usable, key=score)


def parse(payload: dict) -> list[Cmt]:
    out: list[Cmt] = []
    for f in payload.get("features", []):
        prod = best_product(f)
        if prod is None:
            continue
        pr = prod["properties"]
        coords = (f.get("geometry") or {}).get("coordinates") or []
        origin_ms = (pr.get("eventtime") or "").strip()
        if not origin_ms or len(coords) < 2:
            continue
        s1, d1, r1 = _num(pr, _PLANE["strike"]), _num(pr, _PLANE["dip"]), _num(pr, _PLANE["rake"])
        if None in (s1, d1, r1):
            continue
        mrr, mtt, mpp, mrt, mrp, mtp = (v or 0.0 for v in (_num(pr, names) for names in _TENSOR))
        exp = int(_num(pr, ("moment-exponent",)) or 0)
        # USGS prints plane 1 only; the conjugate plane follows from it.
        s2, d2, r2 = (round(v, 2) for v in _dual(s1, d1, r1))
        mw = _num(pr, ("derived-magnitude", "moment-magnitude", "mw"))
        if mw is None:
            mw = (f.get("properties") or {}).get("mag")
        # productcode (if given) is the product page slug; otherwise the reviewer and code, as in product ids.
        detail = prod.get("productcode") or prod.get("code") or f.get("id")
        out.append(
            Cmt(
                name=str(f.get("id")),
                time_utc=_time(origin_ms).replace(microsecond=0),
                lat=float(coords[1]),
                lon=float(coords[0]),
                depth_km=float(coords[2]) if len(coords) > 2 and coords[2] is not None else 10.0,
                mrr=mrr, mtt=mtt, mpp=mpp, mrt=mrt, mrp=mrp, mtp=mtp,
                exp=int(exp),
                mw=float(mw) if mw is not None else 0.0,
                strike1=round(s1, 2), dip1=round(d1, 2), rake1=round(r1, 2),
                strike2=s2, dip2=d2, rake2=r2,
                source=NAME,
                url=f"https://earthquake.usgs.gov/earthquakes/eventpage/{f.get('id')}/moment-tensor/{detail}",
            )
        )
    return out


def _dual(strike: float, dip: float, rake: float) -> tuple[float, float, float]:
    """The conjugate nodal plane from plane 1 (Aki & Richards, 1980, Eq. 4.85).

    The two planes swap their normal and slip vectors, so plane 2 is (slip, n).
    """
    s, d, r = map(math.radians, (strike, dip, rake))
    # x=north, y=east, z=up, as in gcmt._sdr.
    n = (-math.sin(d) * math.sin(s), math.sin(d) * math.cos(s), math.cos(d))
    slip = (
        math.cos(r) * math.cos(s) + math.sin(r) * math.cos(d) * math.sin(s),
        math.cos(r) * math.sin(s) - math.sin(r) * math.cos(d) * math.cos(s),
        math.sin(r) * math.sin(d),
    )
    return _sdr(list(slip), list(n))


# The FDSN summary query carries no products, so the events that have a
# moment-tensor product are found there first and the product itself is read
# from each event's detail page.
# Moment tensors are published for events of about this magnitude and above.
MIN_MAG = 4.0
# Event details with their products, one id per request.
DETAIL_URL = "https://earthquake.usgs.gov/earthquakes/feed/v1.0/detail/{id}.geojson"
# A run reads details for at most this many events, newest first; the rest are
# picked up by later runs. Together with the pause this keeps every run short
# and inside USGS's rate limits.
MAX_DETAILS = 150
DETAIL_PAUSE = 0.25


def fetch(client: httpx.Client, start: datetime, end: datetime, known: set[str] | None = None) -> list[Cmt]:
    """Moment-tensor solutions for the window.

    ``known`` lists USGS event ids whose solution is already stored; their
    detail pages are skipped. Detail requests are paced and stop for the run
    when USGS answers 429 (the next scheduled run resumes where this one
    stopped). An id is stored only once its solution parses, so an event whose
    product was still being posted (404) is simply tried again next run.
    """
    r = get(client, URL, {
        "format": "geojson",
        "starttime": iso(start),
        "endtime": iso(end),
        "minmagnitude": MIN_MAG,
        "producttype": "moment-tensor",
        "orderby": "time-asc",
        "limit": 20000,
    })
    if r.status_code == 204:
        return []
    r.raise_for_status()
    ids = [f["id"] for f in r.json().get("features", []) if f["id"] not in (known or set())]
    out: list[Cmt] = []
    for i, eid in enumerate(reversed(ids)):  # newest first, so a cap keeps the latest solutions
        if i >= MAX_DETAILS:
            break
        time.sleep(DETAIL_PAUSE)
        r = get(client, DETAIL_URL.format(id=eid), {}, waits=())
        if r.status_code == 429:
            break
        if r.status_code != 200:
            continue
        f = r.json()
        feature = {
            "type": "Feature",
            "id": f.get("id", eid),
            "geometry": f.get("geometry"),
            "properties": f.get("properties") or {},
        }
        if "moment-tensor" in (feature.get("properties") or {}).get("products", {}):
            out.extend(parse({"features": [feature]}))
    return out
