"""Add regional fault zones from GEM and EDSF13 to fezfm/data/fault_zones.geojson.

The 21 FEZfm core zones cover the Middle East only. This script adds
real published traces for the other regional sections of the site:

  East Asia:  Haiyuan, Longmen Shan, Xiangshuihe-Xiaojiang, Kunlun, Altyn Tagh
              from GEM Global Active Faults (HimaTibetMap catalog), the Japan
              Trench and Nankai Trough subduction interfaces from the Bird
              (2003) PB2002 plate boundaries, and the Shenzhen (Wuhua-Shenzhen)
              fault-zone segments mapped along the Hong Kong border
  Europe:     Central Apennines (Abruzzo Citeriore basal thrust), Hellenic Arc,
              Rhine Graben, North Maladeta (Pyrenees), Alhama de Murcia (Betic)
              from EDSF13, the European Database of Seismogenic Faults (SHARE)
  America:    San Andreas, Denali, Fairweather, Wasatch, Hayward from GEM
  Middle East: North Anatolian fault from EDSF13

Reference data (not committed):
  scripts/ref/gem_active_faults.geojson
    https://raw.githubusercontent.com/GEMScienceTools/gem-global-active-faults/master/geojson/gem_active_faults.geojson
  scripts/ref/pb2002_boundaries.geojson
    https://raw.githubusercontent.com/fraxen/tectonicplates/master/GeoJSON/PB2002_boundaries.json
  scripts/ref/hk_faults_100k.geojson
    Layer "Faults" of the HKGS 1:100,000 Geological Map feature service
    (https://services3.arcgis.com/6j1KwZfY2fZrfNMR/arcgis/rest/services/1_100_000_Geological_Map/FeatureServer/6)
  scripts/ref/edsf13/ and scripts/ref/edsf13_sbd/
    https://edsf13.ingv.it/sharedata/downloads/DB-CFS-ESRI-shapefile.zip
    https://edsf13.ingv.it/sharedata/downloads/DB-SBD-ESRI-shapefile.zip

Usage (pyshp only for the EDSF13 shapefiles):
  uv run --with pyshp python scripts/build_zones.py

Named segments of one system are joined into a single trace by greedily
chaining nearest endpoints (a join is rejected beyond `join_km`); traces are
simplified with Douglas-Peucker to at most MAX_POINTS vertices. The Shenzhen
corridor is the exception: its mapped strands overlap laterally, so the trace
is the median centreline through them (see `centerline`).
"""

import json
import math
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).parent
REF = HERE / "ref"
GEM_FILE = REF / "gem_active_faults.geojson"
PB_FILE = REF / "pb2002_boundaries.geojson"
HK_FAULTS_FILE = REF / "hk_faults_100k.geojson"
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

# zone name -> (region, width_km, PB2002 boundary names, join_km, max_lon)
# The Bird (2003) PB2002 plate-boundary model carries the trench axes of the
# northwest Pacific: PA\OK is the Japan Trench south of 40.85N, OK/PA its
# Kuril continuation (clipped so the zone stops off eastern Hokkaido), and
# AM/PS the Nankai Trough from off Kyushu to Suruga Bay.
PB_ZONES = {
    "JAPAN-TRENCH": ("East Asia", 60, ["PA\\OK", "OK/PA"], 30, 147.5),
    "NANKAI": ("East Asia", 45, ["AM/PS"], 30, None),
}

# The Wuhua-Shenzhen fault zone (GEERRI 2010, reproduced in CEDD GEO Report
# ER311) is the northern boundary of the Lianhuashan Fault Zone; its mapped
# Hong Kong segments are the NE-striking faults along the Shenzhen border on
# the HKGS 1:100,000 geological map. Latest activity is Middle Pleistocene
# (Q2): there are no known active faults in Hong Kong itself.
HK_ZONES = {
    "SHENZHEN": ("East Asia", 15, True),
}

_PB_SOURCES = {
    "JAPAN-TRENCH": "Bird (2003) PB2002 plate boundaries, Pacific-Okhotsk segment (G-cubed 4, 1027)",
    "NANKAI": "Bird (2003) PB2002 plate boundaries, Amurian-Philippine Sea segment (G-cubed 4, 1027)",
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


def centerline(lines, win_km=3.0, step_km=0.4):
    """Median centreline through overlapping near-parallel segments.

    The Shenzhen corridor is mapped as several en-echelon strands that overlap
    laterally, so endpoint chaining loops instead of progressing. This projects
    every vertex onto the principal axis of the segment cloud and takes the
    median perpendicular offset in sliding windows along that axis: the trace
    is the centre of the mapped corridor, anchored at the extreme vertices.
    """
    pts = [(x, y) for l in lines for (x, y) in l]
    if len(pts) < 3:
        return [pts[0], pts[-1]] if len(pts) == 2 else []
    x0 = sum(p[0] for p in pts) / len(pts)
    y0 = sum(p[1] for p in pts) / len(pts)
    cxx = sum((p[0] - x0) ** 2 for p in pts)
    cyy = sum((p[1] - y0) ** 2 for p in pts)
    cxy = sum((p[0] - x0) * (p[1] - y0) for p in pts)
    tr, det = cxx + cyy, cxx * cyy - cxy * cxy
    lam = tr / 2 + ((tr / 2) ** 2 - det) ** 0.5
    ux, uy = cxy, lam - cxx
    if ux == 0 and uy == 0:  # axis undefined for an isotropic cloud
        ux, uy = 1.0, 0.0
    n = (ux * ux + uy * uy) ** 0.5
    ux, uy = ux / n, uy / n
    nx, ny = -uy, ux
    s = [ux * (p[0] - x0) + uy * (p[1] - y0) for p in pts]
    o = [nx * (p[0] - x0) + ny * (p[1] - y0) for p in pts]
    lo, hi = min(s), max(s)
    if hi - lo < 1e-9:
        return [pts[0], pts[-1]]
    w, st = win_km / 111.0, step_km / 111.0
    start = pts[s.index(lo)]
    end = pts[s.index(hi)]
    out = [start]
    a = lo + st / 2
    while a < hi:
        b = a + w
        sel = sorted(o[i] for i, v in enumerate(s) if a <= v <= b)
        if len(sel) >= 2:
            med = sel[len(sel) // 2]
            m = min(a + w / 2, hi)
            out.append((x0 + m * ux + med * nx, y0 + m * uy + med * ny))
        a += st
    if not out or haversine_km(out[-1][1], out[-1][0], end[1], end[0]) > w * 55:
        out.append(end)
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


def load_pb():
    data = json.loads(PB_FILE.read_text())
    out = defaultdict(list)
    for f in data["features"]:
        g = f.get("geometry")
        if not g or g["type"] != "LineString":
            continue
        pts = [(c[0], c[1]) for c in g["coordinates"] if len(c) > 1]
        if len(pts) > 1:
            out[f["properties"].get("Name", "")].append(pts)
    return out


def load_hk_shenzhen():
    """HKGS 1:100k segments of the Wuhua-Shenzhen fault zone along the border.

    The published map has no fault names, so the zone's segments are selected
    by their documented position and strike (GEERRI 2010): NE-trending faults
    (azimuth 20-75 or 200-255) at the latitude of the Shenzhen border corridor.
    The lon cap drops the similar-looking Mirs Bay group, which lies south of
    the border corridor.
    """
    data = json.loads(HK_FAULTS_FILE.read_text())
    out = []
    for f in data["features"]:
        if f["properties"].get("F_Type") != "F":
            continue
        g = f["geometry"]
        if g["type"] != "LineString":
            continue
        pts = [(c[0], c[1]) for c in g["coordinates"] if len(c) > 1]
        if len(pts) < 2 or min(p[1] for p in pts) < 22.49 or max(p[0] for p in pts) > 114.25:
            continue
        x0, y0 = pts[0]
        x1, y1 = pts[-1]
        az = math.degrees(math.atan2((x1 - x0) * math.cos(math.radians(y0)), y1 - y0)) % 360
        if 20 <= az <= 75 or 200 <= az <= 255:
            out.append(pts)
    return out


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

    new_names = set(GEM_ZONES) | set(EDSF_ZONES) | set(PB_ZONES) | set(HK_ZONES)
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

    pb = load_pb()
    for name, (region, width, patterns, join_km, max_lon) in PB_ZONES.items():
        lines = []
        for pat in patterns:
            for pts in pb.get(pat, []):
                if max_lon:
                    pts = [p for p in pts if p[0] <= max_lon]
                if len(pts) > 1:
                    lines.append(pts)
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
        new.append(_feature(name, region, width, trace, _PB_SOURCES[name]))

    for name, (region, width, approximate) in HK_ZONES.items():
        lines = load_hk_shenzhen()
        lines = [l for l in lines if polyline_km(l) >= 0.3]
        trace = centerline(lines)
        trace = thin(trace)
        lons = [p[0] for p in trace]
        lats = [p[1] for p in trace]
        print(
            f"{name:16s} {len(lines):4d} {0:4d} {len(trace):5d} {polyline_km(trace):7.0f}"
            f"  {min(lons):7.2f}..{max(lons):7.2f}E  {min(lats):6.2f}..{max(lats):6.2f}N"
            f"  corridor centreline"
        )
        source = (
            "HKGS 1:100,000 geological map (CEDD): corridor centreline through the mapped "
            "NE-trending segments of the Wuhua-Shenzhen fault zone along the Shenzhen border "
            "(GEERRI 2010, CEDD GEO Report ER311); latest activity Middle Pleistocene (Q2), "
            "no known active faults in Hong Kong"
        )
        new.append(_feature(name, region, width, trace, source, approximate=approximate))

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
        "The 21 FEZfm core zones (approximate=true until replaced from the FEZfm KML with "
        "`fezfm import-kml`) plus regional zones from GEM Global Active Faults, EDSF13, the "
        "Bird (2003) PB2002 plate boundaries and the HKGS 1:100,000 geological map. "
        "width_km is the half-width of the monitoring buffer; region groups the zone index."
    )
    ZONES_FILE.write_text(json.dumps(existing, indent=1) + "\n")
    print(f"wrote {len(existing['features'])} zones to {ZONES_FILE}")


def _gem_catalog(name):
    return {"WASATCH": "USGS Hazfaults 2014"}.get(name, "HimaTibetMap" if name not in {
        "SAN-ANDREAS", "HAYWARD", "DENALI", "FAIRWEATHER",
    } else "UCERF3" if name in {"SAN-ANDREAS", "HAYWARD"} else "GEM Faulted Earth")


def _feature(name, region, width, trace, source, approximate=False):
    return {
        "type": "Feature",
        "properties": {
            "name": name,
            "width_km": width,
            "approximate": approximate,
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
