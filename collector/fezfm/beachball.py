"""Beach ball SVGs from strike/dip/rake (the double-couple part of a CMT).

The ball is a lower-hemisphere, equal-area projection (like GMT psmeca):
rays leaving the source downward are plotted as-is, upward rays are flipped
to their antipode. Compressional first motions (u . M . u > 0, the quadrants
around the tension axis) are filled. The fill region is built from polar
annulus sectors sampled on the focal sphere, so degenerate cases (vertical
nodal planes, strike-slip balls) need no special handling.
"""

from __future__ import annotations

import math

N_RINGS = 16
N_SECTORS = 48

GCMT_URL = "https://www.globalcmt.org/cgi-bin/globalcmt-cgi-bin/CMT5/form?eventname={name}"


def file_name(source: str, name: str) -> str:
    """SVG file name for a solution. GCMT names stay bare; other sources get a prefix."""
    return f"{name}.svg" if source == "gcmt" else f"{source}-{name}.svg"


def _plane_vectors(strike: float, dip: float, rake: float) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
    """Normal and slip vectors of the fault plane (Aki & Richards; z down)."""
    s, d, r = map(math.radians, (strike, dip, rake))
    n = (-math.sin(d) * math.sin(s), math.sin(d) * math.cos(s), -math.cos(d))
    slip = (
        math.cos(r) * math.cos(s) + math.sin(r) * math.cos(d) * math.sin(s),
        math.cos(r) * math.sin(s) - math.sin(r) * math.cos(d) * math.cos(s),
        -math.sin(r) * math.sin(d),
    )
    return n, slip


def _polarity(n, slip, theta: float, psi: float) -> bool:
    """True where the first motion is compressional: u . M . u > 0."""
    u = (math.sin(theta) * math.cos(psi), math.sin(theta) * math.sin(psi), math.cos(theta))
    return (u[0] * n[0] + u[1] * n[1] + u[2] * n[2]) * (
        u[0] * slip[0] + u[1] * slip[1] + u[2] * slip[2]
    ) > 0


def _xy(rho: float, psi: float, r: float) -> tuple[float, float]:
    """Polar (rho, psi from north) to SVG coordinates in a 2r x 2r box."""
    return r + r * rho * math.sin(psi), r - r * rho * math.cos(psi)


def _arcs(rho: float, psi0: float, psi1: float, r: float, sweep: int) -> str:
    """Arc along radius rho from psi0 to psi1, split into <=90-degree spans.

    SVG arcs are ambiguous at exactly 180 degrees and degenerate at 360, so
    every span is kept short and end points never coincide.
    """
    out = []
    step = math.pi / 2
    a = psi0
    while a < psi1 - 1e-9:
        b = min(psi1, a + step)
        x1, y1 = _xy(rho, b, r)
        out.append(f"A{r * rho:.2f},{r * rho:.2f} 0 0 {sweep} {x1:.2f},{y1:.2f}")
        a = b
    while a > psi1 + 1e-9:  # backwards span (inner rim)
        b = max(psi1, a - step)
        x1, y1 = _xy(rho, b, r)
        out.append(f"A{r * rho:.2f},{r * rho:.2f} 0 0 {sweep} {x1:.2f},{y1:.2f}")
        a = b
    return "".join(out)


def _annulus(rho_lo: float, rho_hi: float, psi0: float, psi1: float, r: float) -> str:
    """Closed annulus-sector path; the inner rim is the centre when rho_lo = 0."""
    x0, y0 = _xy(rho_hi, psi0, r)
    d = f"M{x0:.2f},{y0:.2f}" + _arcs(rho_hi, psi0, psi1, r, 1)
    if rho_lo > 0:
        x1, y1 = _xy(rho_lo, psi1, r)
        d += f"L{x1:.2f},{y1:.2f}" + _arcs(rho_lo, psi1, psi0, r, 0)
    else:
        d += f"L{r:.2f},{r:.2f}"
    return d + "Z"


def beachball_svg(
    strike: float, dip: float, rake: float, size: int = 32, fill: str = "#1e293b", bg: str = "#f8fafc"
) -> str:
    """One beach ball as an SVG string, ``size`` px square."""
    n, slip = _plane_vectors(strike, dip, rake)
    r = size / 2
    paths = []
    for i in range(N_RINGS):
        t_lo = i * math.pi / 2 / N_RINGS
        t_hi = (i + 1) * math.pi / 2 / N_RINGS
        rho_lo = math.sqrt(2) * math.sin(t_lo / 2)
        rho_hi = math.sqrt(2) * math.sin(t_hi / 2)
        signs = [
            _polarity(n, slip, (i + 0.5) * math.pi / 2 / N_RINGS, (j + 0.5) * 2 * math.pi / N_SECTORS)
            for j in range(N_SECTORS)
        ]
        if all(signs):
            paths.append(_annulus(rho_lo, rho_hi, 0, 2 * math.pi, r))
            continue
        # Runs of positive sectors; a run split by the 0/360 seam is merged
        # by extending its end past one full turn.
        runs: list[tuple[int, int]] = []
        j = 0
        while j < N_SECTORS:
            if not signs[j]:
                j += 1
                continue
            start = j
            while j < N_SECTORS and signs[j]:
                j += 1
            runs.append((start, j))
        if len(runs) > 1 and runs[0][0] == 0 and runs[-1][1] == N_SECTORS:
            first = runs.pop(0)
            last = runs.pop()
            runs.insert(0, (last[0], first[1] + N_SECTORS))
        for psi_start, psi_end in runs:
            psi0 = psi_start * 2 * math.pi / N_SECTORS
            psi1 = psi_end * 2 * math.pi / N_SECTORS
            paths.append(_annulus(rho_lo, rho_hi, psi0, psi1, r))
    fill_paths = "".join(f'<path d="{d}"/>' for d in paths)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {size} {size}" '
        f'width="{size}" height="{size}" role="img" aria-label="focal mechanism">'
        f'<circle cx="{r}" cy="{r}" r="{r - 0.5}" fill="{bg}"/>'
        f'<g fill="{fill}">{fill_paths}</g></svg>'
    )
