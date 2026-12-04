"""Global CMT catalog (globalcmt.org), as GMT psmeca lines.

Every run fetches the catalog for a window and upserts solutions; the merge
step then attaches a solution to each event it matches. GCMT publishes quick
solutions for large events within days and reviewed ones over the following
months, so the fetch window is much wider than the report sources' window.
"""

from __future__ import annotations

import math
import re
from datetime import datetime

import httpx

from ..model import Cmt
from . import get

NAME = "gcmt"
URL = "https://www.globalcmt.org/cgi-bin/globalcmt-cgi-bin/CMT5/form"
EVENT_URL = "https://www.globalcmt.org/cgi-bin/globalcmt-cgi-bin/CMT5/form?eventname={name}"

# list=6: "GMT psmeca input" -- lon lat depth mrr mtt mpp mrt mrp mtp iexp name,
# with the tensor in 10**iexp dyne-cm (r=up, t=south, p=east). Names are
# YYYYMMDDHHMM+letter since 2004 and MMDDYY+letter before. The search form
# answers at most 999 rows, oldest first, so fetch windows must stay below that.
PSMECA = re.compile(
    r"^\s*"
    r"(?P<lon>-?\d+(?:\.\d+)?)\s+(?P<lat>-?\d+(?:\.\d+)?)\s+(?P<depth>-?\d+(?:\.\d+)?)\s+"
    r"(?P<mrr>-?\d+(?:\.\d+)?)\s+(?P<mtt>-?\d+(?:\.\d+)?)\s+(?P<mpp>-?\d+(?:\.\d+)?)\s+"
    r"(?P<mrt>-?\d+(?:\.\d+)?)\s+(?P<mrp>-?\d+(?:\.\d+)?)\s+(?P<mtp>-?\d+(?:\.\d+)?)\s+"
    r"(?P<exp>-?\d+)\s+X\s+Y\s+(?P<name>\d{12}[A-Z]|\d{6}[A-Z])\s*$"
)


def _name_time(name: str) -> datetime:
    if len(name) == 13:
        return datetime.strptime(name[:12], "%Y%m%d%H%M")
    return datetime.strptime(name[:6], "%m%d%y")


def parse(payload: str) -> list[Cmt]:
    """Extract psmeca lines from the search-results page and turn them into Cmt records."""
    out = []
    for line in payload.splitlines():
        m = PSMECA.match(line)
        if not m:
            continue
        name = m["name"]
        time_utc = _name_time(name)
        mrr, mtt, mpp = float(m["mrr"]), float(m["mtt"]), float(m["mpp"])
        mrt, mrp, mtp = float(m["mrt"]), float(m["mrp"]), float(m["mtp"])
        exp = int(m["exp"])
        strike1, dip1, rake1, strike2, dip2, rake2 = tensor_to_sdr(mrr, mtt, mpp, mrt, mrp, mtp)
        out.append(
            Cmt(
                name=name,
                time_utc=time_utc,
                lat=float(m["lat"]),
                lon=float(m["lon"]),
                depth_km=float(m["depth"]),
                mrr=mrr,
                mtt=mtt,
                mpp=mpp,
                mrt=mrt,
                mrp=mrp,
                mtp=mtp,
                exp=exp,
                mw=scalar_moment_mw(mrr, mtt, mpp, mrt, mrp, mtp, exp),
                strike1=strike1,
                dip1=dip1,
                rake1=rake1,
                strike2=strike2,
                dip2=dip2,
                rake2=rake2,
                source=NAME,
                url=EVENT_URL.format(name=name),
            )
        )
    return out


def scalar_moment_mw(mrr: float, mtt: float, mpp: float, mrt: float, mrp: float, mtp: float, exp: int) -> float:
    """Mw from the psmeca components: M0 = sqrt(sum(m_ij^2)/2), Mw = (2/3)(log10 M0 - 16.1)."""
    m0 = math.sqrt((mrr**2 + mtt**2 + mpp**2 + 2 * (mrt**2 + mrp**2 + mtp**2)) / 2) * 10.0**exp
    if m0 <= 0:
        return 0.0
    return (2.0 / 3.0) * (math.log10(m0) - 16.1)


def _eigh3(m: list[list[float]]) -> tuple[list[float], list[list[float]]]:
    """Eigenvalues and eigenvectors of a symmetric 3x3 matrix (Jacobi rotations)."""
    a = [row[:] for row in m]
    v = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]
    for _ in range(50):
        off = a[0][1] ** 2 + a[0][2] ** 2 + a[1][2] ** 2
        if off < 1e-24:
            break
        p, q = max(((0, 1), (0, 2), (1, 2)), key=lambda pq: abs(a[pq[0]][pq[1]]))
        if abs(a[p][q]) < 1e-15:
            break
        phi = 0.5 * math.atan2(2 * a[p][q], a[q][q] - a[p][p])
        c, s = math.cos(phi), math.sin(phi)
        for k in range(3):
            if k not in (p, q):
                akp, akq = a[k][p], a[k][q]
                a[k][p] = a[p][k] = c * akp - s * akq
                a[k][q] = a[q][k] = s * akp + c * akq
        app, aqq, apq = a[p][p], a[q][q], a[p][q]
        a[p][p] = c * c * app - 2 * s * c * apq + s * s * aqq
        a[q][q] = s * s * app + 2 * s * c * apq + c * c * aqq
        a[p][q] = a[q][p] = 0.0
        for k in range(3):
            vkp, vkq = v[k][p], v[k][q]
            v[k][p] = c * vkp - s * vkq
            v[k][q] = s * vkp + c * vkq
    order = sorted(range(3), key=lambda i: a[i][i])
    return [a[i][i] for i in order], [[v[k][i] for k in range(3)] for i in order]


def _sdr(n: list[float], d: list[float]) -> tuple[float, float, float]:
    """Strike, dip, rake of the plane with normal n and slip vector d (unit, n_z >= 0).

    Frame: x=north, y=east, z=up. Strike is measured clockwise from north so the
    plane dips to the right of the strike direction; rake is measured in the plane
    from the strike direction, positive for hanging-wall-up slip (Aki & Richards).
    """
    nx, ny, nz = n
    if nz < 0:
        nx, ny, nz = -nx, -ny, -nz
        d = [-x for x in d]
    if nz > 0.999999:
        return 0.0, 0.0, 0.0  # horizontal plane: strike and rake are undefined
    dip = math.degrees(math.acos(nz))
    strike = math.degrees(math.atan2(-nx, ny)) % 360.0
    # d = cos(rake) * s - sin(rake) * t_down, so rake = atan2(d_z / sin(dip), d . s)
    sd = math.sin(math.radians(dip))
    sx, sy = ny / sd, -nx / sd
    rake = math.degrees(math.atan2(d[2] / sd, d[0] * sx + d[1] * sy))
    return strike, dip, rake


def tensor_to_sdr(mrr: float, mtt: float, mpp: float, mrt: float, mrp: float, mtp: float) -> tuple[float, float, float, float, float, float]:
    """Both nodal planes of the deviatoric tensor, from the T and P eigenvectors.

    psmeca components are r=up, t=south, p=east. In the x=north, y=east, z=up
    frame they map to: mxx=mtt, myy=mpp, mzz=mrr, mxz=-mrt, myz=mrp, mxy=-mtp.
    For a double couple with fault normal n and slip vector d: T=(n+d)/sqrt(2),
    P=(n-d)/sqrt(2), so n=(T+P)/sqrt(2) and d=(T-P)/sqrt(2). The two nodal
    planes are (n, d) and (d, n).
    """
    m = [[mtt, -mtp, -mrt], [-mtp, mpp, mrp], [-mrt, mrp, mrr]]
    evals, evecs = _eigh3(m)
    t, p = evecs[2], evecs[0]  # largest and smallest eigenvalue vectors
    n = [(t[i] + p[i]) / math.sqrt(2) for i in range(3)]
    d = [(t[i] - p[i]) / math.sqrt(2) for i in range(3)]
    n = [x / math.hypot(*n) for x in n]
    d = [x / math.hypot(*d) for x in d]
    if n[2] < 0:
        n = [-x for x in n]
        d = [-x for x in d]
    s1, d1, r1 = _sdr(n, d)
    s2, d2, r2 = _sdr(d, n)
    return s1, d1, r1, s2, d2, r2


def fetch(client: httpx.Client, start: datetime, end: datetime) -> list[Cmt]:
    params = {
        "itype": "ymd",
        "yr": start.year,
        "mo": start.month,
        "day": start.day,
        "otype": "ymd",
        "oyr": end.year,
        "omo": end.month,
        "oday": end.day,
        "lmw": 0,
        "umw": 10,
        "lms": 0,
        "ums": 10,
        "lmb": 0,
        "umb": 10,
        "llat": -90,
        "ulat": 90,
        "llon": -180,
        "ulon": 180,
        "lhd": 0,
        "uhd": 1000,
        "lts": -9999,
        "uts": 9999,
        "lpe1": 0,
        "upe1": 90,
        "lpe2": 0,
        "upe2": 90,
        "list": 6,
    }
    r = get(client, URL, params)
    r.raise_for_status()
    return parse(r.text)
