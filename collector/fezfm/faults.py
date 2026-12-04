"""The monitored fault zones, and event-to-zone tagging.

21 zones make up the FEZfm core set. Each trace is read from a KML file
``~/GMTdata/KML/Time_Section/<Name>.kml`` (first <coordinates> block) and
buffered by 20, 40 or 50 km. Those KML files ship with the FEZfm field kit,
not with this repository, so ``data/fault_zones.geojson`` contains
*approximate* traces drawn from the published locations of each fault system,
with the FEZfm buffer widths. Every core-zone feature carries
``approximate: true`` until it is replaced from the KML with
``fezfm import-kml <dir>``.

The remaining zones are published regional faults (GEM Global Active Faults,
EDSF13/SHARE) added by ``scripts/build_zones.py``, grouped by ``region``.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from .geo import point_to_polyline_km

ZONES_FILE = Path(__file__).parent / "data" / "fault_zones.geojson"

# name -> (KML file name, half-width km), the FEZfm core zone set.
FEZFM_ZONES = {
    "AVAJ": ("Avaj.kml", 20),
    "BAM-RAVAR": ("Bam-Ravar.kml", 20),
    "DAMAVAND": ("Damavand.kml", 20),
    "DEHSHIR": ("Dehshir.kml", 20),
    "IPAK": ("Ipak.kml", 20),
    "KAZEROON": ("Kazeroon.kml", 20),
    "KERMAN": ("Kerman.kml", 20),
    "KOPEDAGH": ("Kopedagh.kml", 40),
    "KUHBANAN": ("Kuhbanan.kml", 20),
    "NE-LUT": ("NE_Lut.kml", 20),
    "NEYSHABUR": ("Neyshabur.kml", 20),
    "QOM": ("Qom.kml", 20),
    "SEMNAN": ("Semnan.kml", 20),
    "SEIMARE": ("Seimare.kml", 50),
    "SHAHRUD": ("Shahrud.kml", 20),
    "SABZVAR": ("Sabzvar.kml", 20),
    "TEHRAN": ("Tehran.kml", 20),
    "TURKMANCHAY": ("Turkmanchay.kml", 20),
    "VAN-TABRIZ": ("Van_Tabriz.kml", 20),
    "WEST-LUT": ("West_Lut.kml", 20),
    "ZAGROS": ("Zagros.kml", 50),
}


@dataclass(frozen=True)
class Zone:
    name: str
    width_km: float
    line: tuple[tuple[float, float], ...]  # (lon, lat)
    approximate: bool
    region: str = "Middle East"
    source: str | None = None
    # lon/lat bbox expanded by the buffer, for the tag() pre-filter
    bounds: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0)


@lru_cache(maxsize=1)
def load_zones(path: Path = ZONES_FILE) -> tuple[Zone, ...]:
    data = json.loads(path.read_text())
    zones = []
    for f in data["features"]:
        p = f["properties"]
        line = tuple((float(x), float(y)) for x, y, *_ in f["geometry"]["coordinates"])
        pad = float(p["width_km"]) / 111.0
        lons = [x for x, _ in line]
        lats = [y for _, y in line]
        zones.append(
            Zone(
                name=p["name"],
                width_km=float(p["width_km"]),
                line=line,
                approximate=bool(p.get("approximate", False)),
                region=str(p.get("region", "Middle East")),
                source=p.get("source"),
                bounds=(min(lons) - pad, max(lons) + pad, min(lats) - pad, max(lats) + pad),
            )
        )
    return tuple(zones)


def tag(lat: float, lon: float, zones: tuple[Zone, ...] | None = None) -> tuple[str | None, float | None]:
    """Return (zone name, distance km) of the nearest zone whose buffer holds the point."""
    best: tuple[str | None, float | None] = (None, None)
    for z in zones if zones is not None else load_zones():
        x1, x2, y1, y2 = z.bounds
        if not (x1 <= lon <= x2 and y1 <= lat <= y2):
            continue
        d = point_to_polyline_km(lat, lon, list(z.line))
        if d <= z.width_km and (best[1] is None or d < best[1]):
            best = (z.name, round(d, 1))
    return best


_COORDS = re.compile(r"<coordinates>(.*?)</coordinates>", re.S)


def kml_first_trace(text: str) -> list[tuple[float, float]]:
    """First <coordinates> block of a KML file, as lon/lat pairs."""
    m = _COORDS.search(text)
    if not m:
        raise ValueError("no <coordinates> in KML")
    pts = []
    for xyz in m.group(1).split():
        parts = xyz.split(",")
        if len(parts) > 1:
            pts.append((float(parts[0]), float(parts[1])))
    return pts


def import_kml(kml_dir: Path, path: Path = ZONES_FILE) -> list[str]:
    """Replace approximate traces with the FEZfm KML traces where files exist.

    Zones outside the core set (GEM/EDSF13) are left untouched.
    """
    data = json.loads(path.read_text())
    by_name = {f["properties"]["name"]: f for f in data["features"]}
    replaced = []
    for name, (fname, width) in FEZFM_ZONES.items():
        kml = kml_dir / fname
        if not kml.exists():
            continue
        line = kml_first_trace(kml.read_text())
        by_name[name] = {
            "type": "Feature",
            "properties": {
                "name": name,
                "width_km": width,
                "approximate": False,
                "source": f"FEZfm {fname}",
                "region": "Middle East",
            },
            "geometry": {"type": "LineString", "coordinates": [[round(x, 4), round(y, 4)] for x, y in line]},
        }
        replaced.append(name)
    data["features"] = list(by_name.values())
    path.write_text(json.dumps(data, indent=1) + "\n")
    load_zones.cache_clear()
    return replaced
