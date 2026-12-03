"""Add regional fault zones from GEM and EDSF13 to fezfm/data/fault_zones.geojson.

The 21 Faultiuo zones only cover Iran and its surroundings. This script adds
real published traces for the other regional sections of the site:

  East Asia:  Haiyuan, Longmen Shan, Xiangshuihe-Xiaojiang, Kunlun, Altyn Tagh
              from GEM Global Active Faults (HimaTibetMap catalog)
  Europe:     Central Apennines (Abruzzo Citeriore basal thrust), Hellenic Arc,
              Rhine Graben, North Maladeta (Pyrenees), Alhama de Murcia (Betic)
              from EDSF13, the European Database of Seismogenic Faults (SHARE)
  America:    San Andreas, Denali, Fairweather, Wasatch, Hayward from GEM
  Middle East: North Anatolian fault from EDSF13

Reference data (not committed):
  scripts/ref/gem_active_faults.geojson
    https://raw.githubusercontent.com/GEMScienceTools/gem-global-active-faults/master/geojson/gem_active_faults.geojson
  scripts/ref/edsf13/ and scripts/ref/edsf13_sbd/
    https://edsf13.ingv.it/sharedata/downloads/DB-CFS-ESRI-shapefile.zip
    https://edsf13.ingv.it/sharedata/downloads/DB-SBD-ESRI-shapefile.zip

Usage (pyshp only for the EDSF13 shapefiles):
  uv run --with pyshp python scripts/build_zones.py

Named segments of one system are joined into a single trace by greedily
chaining nearest endpoints (a join is rejected beyond `join_km`); traces are
simplified with Douglas-Peucker to at most MAX_POINTS vertices.
"""

import json
import math
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).parent
REF = HERE / "ref"
GEM_FILE = REF / "gem_active_faults.geojson"
EDSF_TOP = REF / "edsf13" / "DB-CFS-ESRI-shapefile" / "Crustal_fault_sources_TOP"
EDSF_SBD = REF / "edsf13_sbd" / "DB-SBD-ESRI-shapefile" / "Subduction_zones"
EDSF_CONTOURS = REF / "edsf13_sbd" / "DB-SBD-ESRI-shapefile" / "Subduction_contours"
ZONES_FILE = HERE.parent / "fezfm" / "data" / "fault_zones.geojson"

MAX_POINTS = 400
TOL = 0.01  # degrees, about 1 km, first pass
REGIONS = ("East Asia", "Europe", "America")

# zone name -> (region, width_km, GEM name patterns, GEM excludes, join_km, min part km, mid bbox)
# mid bbox keeps only parts whose midpoint falls inside (lon min/max, lat min/max)
GEM_ZONES = {
    "HAIYUAN": ("East Asia", 30, ["haiyuan fault"], [], 30, 0, None),
    # the GEM Longmen Shan pieces are overlapping belt strands that cannot
    # chain cleanly; the longest piece is the through-going Wenchuan front
    "LONGMENSHAN": ("East Asia", 40, ["longmen"], [], 0, 0, None),
    "XIANSHUIHE": ("East Asia", 30, ["xiangshuihe"], [], 60, 0, (95, 104, 27.5, 35)),
    "KUNLUN": ("East Asia", 30, ["kunlun fault"], [], 30, 0, None),
    "ALTYN-TAGH": ("East Asia", 30, ["altyn tagh"], [], 60, 0, None),
    "SAN-ANDREAS": ("America", 30, ["san andreas"], [], 80, 0, None),
    # mid bbox keeps only the main Alaska Range strand, not the low-seismicity
    # southwestern extension (Togiak-Tikchik, Boss Creek, Holitna, Farewell)
    "DENALI": ("America", 30, ["denali"], [], 80, 0, (-152.5, -134.0, 59.5, 64.0)),
    "FAIRWEATHER": ("America", 30, ["fairweather"], [], 50, 0, None),
    "WASATCH": ("America", 20, ["wasatch"], [], 60, 0, None),
    "HAYWARD": ("America", 20, ["hayward"], [], 30, 0, None),
}

# zone name -> (region, width_km, EDSF13 source names, join_km)
EDSF_ZONES = {
    "APENNINES": ("Europe", 30, ["Deep Abruzzo Citeriore Basal Thrust"], 30),
    "HELLENIC-ARC": ("Europe", 50, ["GRSD001 10km"], 30),
    "RHINE-GRABEN": ("Europe", 20, ["Northern Rhine River", "Southern Rhine River"], 30),
    "PYRENEES": ("Europe", 20, ["North Maladeta Fault (fault zone)"], 30),
    "BETIC": ("Europe", 20, ["Alhama de Murcia fault zone"], 30),
    "NORTH-ANATOLIAN": (
        "Middle East",
        30,
        # 1999 Duzce and 1967 Mudurnu duplicate the Abant piece and would
        # double the trace, so they are omitted; 1999 Izmit is kept because
        # it is the only coverage of the 29.3-31.0E gap
        [
            "NAF - Marmara-Saros",
            "NAF - Eastern Marmara",
            "NAF - 1999 Izmit Earthquake",
            "NAF - 1957 Bolu Abant Earthquake Rupture",
            "NAF - 1944 Bolu Gerede",
            "NAF - 1943 Tosya Ladik",
            "NAF - 1939 Earthquake",
        ],
        100,
    ),
}


def haversine_km(lat1, lon1, lat2, lon2):
    r = 6371.0088
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def polyline_km(pts):
    return sum(haversine_km(y1, x1, y2, x2) for (x1, y1), (x2, y2) in zip(pts, pts[1:]))


def simplify(pts, tol):
    if len(pts) < 3:
        return pts
    keep = [False] * len(pts)
    keep[0] = keep[-1] = True
    stack = [(0, len(pts) - 1)]
    while stack:
        a, b = stack.pop()
        (x0, y0), (x1, y1) = pts[a], pts[b]
        dx, dy = x1 - x0, y1 - y0
        norm = (dx * dx + dy * dy) ** 0.5
        far, idx = 0.0, -1
        for i in range(a + 1, b):
            x, y = pts[i]
            d = abs(dy * (x - x0) - dx * (y - y0)) / norm if norm else ((x - x0) ** 2 + (y - y0) ** 2) ** 0.5
            if d > far:
                far, idx = d, i
        if far > tol:
            keep[idx] = True
            stack += [(a, idx), (idx, b)]
    return [p for p, k in zip(pts, keep) if k]


def thin(pts):
    """Simplify and cap the vertex count, doubling the tolerance until it fits."""
    tol = TOL
    while len(simplify(pts, tol)) > MAX_POINTS and tol < 0.5:
        tol *= 2
    return simplify(pts, tol)


def chain(lines, join_km):
    """Join polylines into one trace by greedy nearest-endpoint chaining."""
    lines = [list(l) for l in lines if len(l) > 1]
    if not lines:
        return [], []
    start = max(range(len(lines)), key=lambda i: len(lines[i]))
    trace = lines.pop(start)
    while lines and join_km:
        best = (None, None, None, float("inf"))  # cand, cand_end, chain_end, dist
        for i, cand in enumerate(lines):
            for ce, (cx, cy) in enumerate((cand[0], cand[-1])):
                for te, (tx, ty) in enumerate((trace[0], trace[-1])):
                    d = haversine_km(cy, cx, ty, tx)
                    if d < best[3]:
                        best = (i, ce, te, d)
        i, ce, te, d = best
        if d > join_km:
            break
        cand = lines.pop(i)
        if te == 0:  # join at trace start
            trace = (list(reversed(cand)) if ce == 0 else cand) + trace
        else:  # join at trace end
            trace = trace + (list(reversed(cand)) if ce == 1 else cand)
    return trace, lines


def dedupe_parallel(lines, near_km=15.0):
    """Drop parts that run fully alongside a longer one (parallel strands of one system).

    Both endpoints must lie near the longer line: serial continuations touch
    at one end only and are kept for chaining.
    """
    out = list(lines)
    i = 0
    while i < len(out):
        for j in range(len(out)):
            if i == j or len(out[j]) <= len(out[i]):
                continue
            ends = [out[i][0], out[i][-1]]
            if all(
                min(haversine_km(p[1], p[0], q[1], q[0]) for q in out[j]) < near_km
                for p in ends
            ):
                out.pop(i)
                i -= 1
                break
        i += 1
    return out


def cut_backtracks(trace, snap_km=3.0):
    """Rewind loops: where the trace returns near an earlier point, drop the detour.

    Greedy endpoint chaining can wander through overlapping parallel sections
    of a heavily sectioned catalog; this cuts those detours back to the first
    visit, keeping the through-going path.
    """
    out = []
    for p in trace:
        back = None
        for i, q in enumerate(out):
            if haversine_km(p[1], p[0], q[1], q[0]) < snap_km:
                back = i
                break
        if back is not None:
            out = out[: back + 1]
        else:
            out.append(p)
    return out


def load_gem():
    data = json.loads(GEM_FILE.read_text())
    feats = defaultdict(list)
    for f in data["features"]:
        p = f["properties"]
        g = f.get("geometry")
        if not g:
            continue
        hay = " ".join(str(p.get(k) or "") for k in ("name", "fs_name")).lower()
        parts = [g["coordinates"]] if g["type"] == "LineString" else g["coordinates"]
        for line in parts:
            pts = [(c[0], c[1]) for c in line if len(c) > 1]
            if len(pts) > 1:
                feats[hay].append(pts)
    return feats


def load_edsf():
    try:
        import shapefile  # noqa: F401  (pyshp, for the EDSF13 shapefiles)
    except ImportError:
        sys.exit("pyshp is needed for the EDSF13 shapefiles: uv run --with pyshp python scripts/build_zones.py")
    import shapefile as shp

    out = {}
    for base in (EDSF_TOP, EDSF_SBD):
        r = shp.Reader(str(base), encoding="latin-1")
        for rec, shape in zip(r.records(), r.shapes()):
            name = (rec["SOURCENAME"] or "").strip()
            if name in out:
                name = f"{name} ({len(out)})"
            pts = shape.points
            if pts and pts[0] == pts[-1]:  # closed polygon ring
                pts = pts[:-1]
            out[name] = [(p[0], p[1]) for p in pts]
    contours = shp.Reader(str(EDSF_CONTOURS), encoding="latin-1")
    for rec, shape in zip(contours.records(), contours.shapes()):
        out[f"{rec['IDSOURCE']} {rec['DEPTH_KM']:g}km"] = [(p[0], p[1]) for p in shape.points]
    return out


def main():
    existing = json.loads(ZONES_FILE.read_text())
    for f in existing["features"]:
        f["properties"]["region"] = "Middle East"
    gem = load_gem()
    edsf = load_edsf()

    new_names = set(GEM_ZONES) | set(EDSF_ZONES)
    existing["features"] = [f for f in existing["features"] if f["properties"]["name"] not in new_names]

    new = []
    print(f"{'zone':16s} {'used':>4s} {'drop':>4s} {'pts':>5s} {'km':>7s}  lon/lat range")
    for name, (region, width, patterns, excludes, join_km, min_km, mid_box) in GEM_ZONES.items():
        lines = []
        for hay, pts in gem.items():
            if any(p in hay for p in patterns) and not any(e in hay for e in excludes):
                lines.extend(pts)
        lines = [l for l in lines if polyline_km(l) >= min_km]
        if mid_box:
            lon1, lon2, lat1, lat2 = mid_box
            lines = [
                l for l in lines
                if lon1 <= sum(p[0] for p in l) / len(l) <= lon2
                and lat1 <= sum(p[1] for p in l) / len(l) <= lat2
            ]
        lines = dedupe_parallel(lines)
        trace, dropped = chain([thin(l) for l in lines], join_km)
        trace = cut_backtracks(trace)
        trace = thin(trace)
        lons = [p[0] for p in trace]
        lats = [p[1] for p in trace]
        drop_km = " ".join(f"{polyline_km(l):.0f}[{min(p[0] for p in l):.1f}-{max(p[0] for p in l):.1f}E]" for l in dropped) or "-"
        print(
            f"{name:16s} {len(lines):4d} {len(dropped):4d} {len(trace):5d} {polyline_km(trace):7.0f}"
            f"  {min(lons):7.2f}..{max(lons):7.2f}E  {min(lats):6.2f}..{max(lats):6.2f}N"
            f"  dropped km: {drop_km}"
        )
        new.append(_feature(name, region, width, trace, f"GEM GAF-DB ({_gem_catalog(name)})"))

    for name, (region, width, source_names, join_km) in EDSF_ZONES.items():
        lines = [edsf[n] for n in source_names if n in edsf]
        missing = [n for n in source_names if n not in edsf]
        if missing:
            print(f"{name}: MISSING {missing}", file=sys.stderr)
        lines = dedupe_parallel(lines)
        trace, dropped = chain([thin(l) for l in lines], join_km)
        trace = cut_backtracks(trace)
        trace = thin(trace)
        lons = [p[0] for p in trace]
        lats = [p[1] for p in trace]
        drop_km = " ".join(f"{polyline_km(l):.0f}[{min(p[0] for p in l):.1f}-{max(p[0] for p in l):.1f}E]" for l in dropped) or "-"
        print(
            f"{name:16s} {len(lines):4d} {len(dropped):4d} {len(trace):5d} {polyline_km(trace):7.0f}"
            f"  {min(lons):7.2f}..{max(lons):7.2f}E  {min(lats):6.2f}..{max(lats):6.2f}N"
            f"  dropped km: {drop_km}"
        )
        new.append(_feature(name, region, width, trace, "EDSF13 (SHARE)"))

    existing["features"].extend(new)
    existing["description"] = (
        "The 21 Faultiuo zones (approximate=true until replaced from Faultiuo's KML with "
        "`fezfm import-kml`) plus regional zones from GEM Global Active Faults and EDSF13. "
        "width_km is the half-width of the monitoring buffer; region groups the zone index."
    )
    ZONES_FILE.write_text(json.dumps(existing, indent=1) + "\n")
    print(f"wrote {len(existing['features'])} zones to {ZONES_FILE}")


def _gem_catalog(name):
    return {"WASATCH": "USGS Hazfaults 2014"}.get(name, "HimaTibetMap" if name not in {
        "SAN-ANDREAS", "HAYWARD", "DENALI", "FAIRWEATHER",
    } else "UCERF3" if name in {"SAN-ANDREAS", "HAYWARD"} else "GEM Faulted Earth")


def _feature(name, region, width, trace, source):
    return {
        "type": "Feature",
        "properties": {
            "name": name,
            "width_km": width,
            "approximate": False,
            "source": source,
            "region": region,
        },
        "geometry": {
            "type": "LineString",
            "coordinates": [[round(x, 4), round(y, 4)] for x, y in trace],
        },
    }


if __name__ == "__main__":
    main()
