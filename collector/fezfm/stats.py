"""Statistical seismology: Gutenberg-Richter and modified Omori fits.

Gutenberg-Richter: b from the Aki (1965) maximum-likelihood estimator with
the Utsu binning correction, a from the count above Mc, sigma_b from Shi and
Bolt (1982), Mc by goodness of fit (Wiemer & Wyss 2000) with maximum
curvature as the fallback. Modified Omori: K, c, p from the Ogata (1983)
profile log-likelihood, with the standard error of p in closed form from the
observed Fisher information. Aftershocks are selected inside the Utsu
windows R = 10^(0.5M - 1.8) km and T = 10^(0.17 + 0.32M) days. Times are in
days for the Omori fit.

b = log10(e) / (m_mean - (Mc - dm/2))          [Aki 1965, Utsu 1965]
sigma_b = 2.30 b^2 sqrt( sum (m_i - m_mean)^2 / (n (n - 1)) )   [Shi & Bolt 1982]
a = log10(n) + b (Mc - dm/2)
Omori: n(t) = K / (t + c)^p,   Lambda(T) = K [(T+c)^(1-p) - c^(1-p)] / (1-p)
sigma_p = 1 / sqrt(n Var_p[ln(t + c)])   (profile Fisher information)
"""

from __future__ import annotations

import math
from datetime import datetime, timedelta

from .etas import HORIZONS, M0, fit as etas_fit_model, forecast_ci
from .geo import EARTH_RADIUS_KM, haversine_km

DM = 0.1  # magnitude bin width; magnitudes are reported to 0.1
LOG10E = math.log10(math.e)

MAIN_MIN_MAG = 4.5  # events at or above this magnitude are mainshock candidates
MIN_AFTERSHOCKS = 5  # events needed to list a sequence
OMORI_FIT_MIN = 10  # aftershocks needed for a stable Omori fit
AFTER_FLOOR = 2.5  # aftershock magnitude floor, also mainshock mag - 3.0
WORLD_FLOOR = 2.5  # collection floor outside the Iran region

# The extended catalogue (seeded back to 1990) is complete worldwide only
# above this magnitude, so the GR fits use the uniform subset instead of a
# catalogue that mixes completeness regimes over the decades.
UNIFORM_MC = 4.5
# The sequences section covers current activity only: the per-sequence ETAS
# forecasts start from now, so an old sequence would be meaningless there.
SEQUENCE_DAYS = 90


def fmd(mags: list[float]) -> list[dict]:
    """Incremental and cumulative counts per DM-wide bin, low to high."""
    if not mags:
        return []
    # Magnitudes are reported to 0.1, so x / DM is an integer up to float
    # noise; binning by rounded index avoids floating-point bin-edge drift.
    idx = sorted(round(x / DM) for x in mags)
    klo, khi = idx[0], idx[-1]
    counts: dict[int, int] = {}
    for k in idx:
        counts[k] = counts.get(k, 0) + 1
    cum = len(idx)
    bins = []
    for k in range(klo, khi + 1):
        n = counts.get(k, 0)
        bins.append({"m": round(k * DM, 2), "n": n, "cum": cum})
        cum -= n
    return bins


def mc_maxcurv(mags: list[float]) -> float | None:
    """Completeness magnitude: the most populated bin's centre (Wiemer & Wyss 2000)."""
    bins = fmd(mags)
    if not bins:
        return None
    top = max(bins, key=lambda b: b["n"])
    return round(top["m"] + DM / 2, 2)


def _aki(mags: list[float], mc: float) -> tuple[float, list[float]] | None:
    """Aki (1965) MLE of b above mc, and the selected magnitudes."""
    floor = mc - DM / 2
    above = [m for m in mags if m >= floor - 1e-9]
    n = len(above)
    if n < 10:
        return None
    mean = sum(above) / n
    return LOG10E / (mean - mc + DM), above


def mc_gft(mags: list[float], min_n: int = 50, target: float = 90.0) -> float | None:
    """Completeness by goodness of fit (Wiemer & Wyss 2000).

    For each candidate Mc the MLE of b above it predicts the incremental FMD;
    R is the percentage of the observed counts the prediction reproduces.
    The lowest Mc whose fit reaches ``target`` percent is returned. Unlike
    maximum curvature this is not fooled by an imposed collection floor with
    a long detection roll-off below it (the world catalogue is only complete
    above about M4, well above its M2.5 floor).
    """
    bins = fmd(mags)
    if len(bins) < 6:
        return None
    for k in range(len(bins) - 5):
        mc = bins[k]["m"] + DM / 2
        fit = _aki(mags, mc)
        if fit is None or len(fit[1]) < min_n:
            continue
        b, above = fit
        n_above = len(above)
        obs = [bin_["n"] for bin_ in bins[k:]]
        # Expected count in bin m: n_above times the survival difference
        # across the bin, evaluated at the bin centres.
        ratio = 1 - 10 ** (-b * DM)
        synth = [n_above * ratio * 10 ** (-b * (bin_["m"] + DM / 2 - mc)) for bin_ in bins[k:]]
        r = 100 - 100 * sum(abs(o - s) for o, s in zip(obs, synth)) / sum(obs)
        if r >= target:
            return round(mc, 2)
    return None


def b_value(mags: list[float], mc: float | None = None, days: float | None = None) -> dict | None:
    """Aki (1965) MLE of b above Mc, with Shi & Bolt (1982) sigma_b.

    Mc defaults to the goodness-of-fit estimate, falling back to maximum
    curvature. ``days`` is the catalogue time span, used to normalise a to
    one year.
    """
    method = "maximum curvature"
    if mc is None:
        mc = mc_gft(mags)
        if mc is not None:
            method = "goodness of fit"
        else:
            mc = mc_maxcurv(mags)
    fit = _aki(mags, mc) if mc is not None else None
    if fit is None:
        return None
    b, above = fit
    floor = mc - DM / 2  # selection threshold: the first complete bin's edge
    n = len(above)
    mean = sum(above) / n
    sb = 2.30 * b * b * math.sqrt(sum((m - mean) ** 2 for m in above) / (n * (n - 1)))
    a = math.log10(n) + b * floor
    out = {
        "b": round(b, 3),
        "sb": round(sb, 4),
        "a": round(a, 2),
        "mc": mc,
        "mc_method": method,
        "n": n,
        "mmin": round(floor, 2),
        "mmax": round(max(above), 2),
        "bins": fmd(mags),
    }
    if days and days > 0:
        out["a_annual"] = round(a - math.log10(days / 365.25), 2)
    return out


def utsu_window(mag: float) -> tuple[float, float]:
    """(radius_km, duration_days) of the Utsu aftershock window for a mainshock."""
    return 10 ** (0.5 * mag - 1.8), 10 ** (0.17 + 0.32 * mag)


def _lambda1(p: float, c: float, T: float) -> float:
    """Omori rate with K = 1 integrated over [0, T]."""
    if abs(p - 1.0) < 1e-9:
        return math.log((T + c) / c)
    return ((T + c) ** (1 - p) - c ** (1 - p)) / (1 - p)


def _lambda1_dp(p: float, c: float, T: float) -> float:
    """d Lambda1 / dp = -integral of ln(t + c) (t + c)^-p over [0, T]."""
    if abs(p - 1.0) < 1e-9:
        return -0.5 * (math.log(T + c) ** 2 - math.log(c) ** 2)

    def f(u: float) -> float:
        return u ** (1 - p) * ((1 - p) * math.log(u) - 1) / (1 - p) ** 2

    return -(f(T + c) - f(c))


def _lambda1_dp2(p: float, c: float, T: float) -> float:
    """d^2 Lambda1 / dp^2 = integral of ln(t + c)^2 (t + c)^-p over [0, T]."""
    if abs(p - 1.0) < 1e-9:
        return (math.log(T + c) ** 3 - math.log(c) ** 3) / 3.0

    def f(u: float) -> float:
        return u ** (1 - p) * (((1 - p) * math.log(u) - 1) ** 2 + 1) / (1 - p) ** 3

    return f(T + c) - f(c)


def _profile(p: float, c: float, times: list[float], T: float) -> float:
    """Profile negative log-likelihood (K profiled out, Ogata 1983)."""
    lam = _lambda1(p, c, T)
    if lam <= 0 or not math.isfinite(lam):
        return math.inf
    return len(times) * math.log(lam) + p * sum(math.log(t + c) for t in times)


def omori_fit(times: list[float], T: float) -> dict | None:
    """MLE of (p, c, K) in n(t) = K / (t + c)^p.

    ``times`` are aftershock times in days relative to the mainshock, all in
    (0, T]. The profile likelihood is minimised on an iteratively zooming
    grid, then sigma_p comes from the observed Fisher information with K
    profiled out: sigma_p = 1 / sqrt(n Var_p[ln(t + c)]).

    c is searched in [1e-4, min(1, T)] days: physical c values are hours to
    about a day, and letting c grow past that just lets a flat background
    rate masquerade as an Omori fit with a huge c. Data without a resolvable
    decay then push p to its 0.3 lower bound instead, and the fit is tagged
    with ``note``.
    """
    n = len(times)
    if n < OMORI_FIT_MIN or T <= 0 or any(t <= 0 or t > T + 1e-9 for t in times):
        return None
    c_max = min(1.0, T)
    p, c = 1.1, min(0.05, T / 10)
    p_step, c_step = 0.3, 1.0  # c grid in log10 units
    for _ in range(5):
        best: tuple[float, float, float] | None = None
        for i in range(11):
            pv = p + (i - 5) * p_step
            if not 0.3 <= pv <= 2.5:
                continue
            for j in range(11):
                cv = 10 ** (math.log10(c) + (j - 5) * c_step)
                if not 1e-4 <= cv <= c_max + 1e-9:
                    continue
                v = _profile(pv, cv, times, T)
                if best is None or v < best[0]:
                    best = (v, pv, cv)
        _, p, c = best  # type: ignore[misc]
        p_step /= 3
        c_step /= 3
    lam = _lambda1(p, c, T)
    var = _lambda1_dp2(p, c, T) / lam - (_lambda1_dp(p, c, T) / lam) ** 2
    sp = 1.0 / math.sqrt(n * var) if var > 0 and math.isfinite(var) else None
    out = {
        "p": round(p, 3),
        "c": round(c, 4),
        "k": round(n / lam, 2),
        "sp": None if sp is None else round(sp, 3),
        "n": n,
        "t_days": T,
    }
    if p <= 0.3 + 1e-9:
        out["note"] = "no resolvable decay in the window: the rate is flat and p sits at its lower bound"
    return out


def _outside_utsu_box(
    lat1: float, lon1: float, clat1: float, lat2: float, lon2: float, clat2: float, r_km: float
) -> bool:
    """True when two points are certainly farther than r_km apart.

    ``lat`` and ``lon`` are in radians, ``clat`` is cos(|lat|). The chord
    distance is a lower bound on the great-circle distance, and with
    sin x >= 2x/pi on [0, pi/2] the chord is at least 2/pi times the
    equirectangular bound sqrt((R dphi)^2 + (R cos(phi*) dlam)^2) with
    phi* = max(|lat1|, |lat2|) and dlam wrapped into [-pi, pi]. Rejecting
    on that bound inflated by pi/2 is therefore safe; the meridian part
    R|dphi| is exact on the sphere.
    """
    dy = (lat2 - lat1) * EARTH_RADIUS_KM
    if abs(dy) > r_km:
        return True
    dl = (lon2 - lon1 + math.pi) % (2.0 * math.pi) - math.pi
    dx = dl * EARTH_RADIUS_KM * min(clat1, clat2)
    return math.hypot(dy, dx) > (math.pi / 2.0) * r_km


def find_sequences(events: list[dict], main_min_mag: float = MAIN_MIN_MAG, min_n: int = MIN_AFTERSHOCKS) -> list[dict]:
    """Greedy mainshock-aftershock declustering with the Utsu windows.

    ``events`` are dicts with time_utc, lat, lon, mag, plus display fields.
    Aftershocks of an earlier mainshock cannot start their own sequence.
    """
    rows = [e for e in events if e.get("mag") is not None]
    rows.sort(key=lambda e: e["time_utc"])
    latr = [math.radians(e["lat"]) for e in rows]
    lonr = [math.radians(e["lon"]) for e in rows]
    clat = [math.cos(abs(x)) for x in latr]
    assigned: set[int] = set()
    seqs = []
    for i, main in enumerate(rows):
        if main["mag"] < main_min_mag or i in assigned:
            continue
        r_km, t_days = utsu_window(main["mag"])
        floor = max(AFTER_FLOOR, main["mag"] - 3.0)
        aft: list[dict] = []
        aft_idx: list[int] = []
        for j in range(i + 1, len(rows)):
            e = rows[j]
            if j in assigned:
                continue
            dt = e["time_utc"] - main["time_utc"]
            if dt > timedelta(days=t_days):
                break
            if dt.total_seconds() <= 0 or e["mag"] >= main["mag"] or e["mag"] < floor:
                continue
            if _outside_utsu_box(latr[i], lonr[i], clat[i], latr[j], lonr[j], clat[j], r_km):
                continue
            if haversine_km(main["lat"], main["lon"], e["lat"], e["lon"]) > r_km:
                continue
            aft.append(e)
            aft_idx.append(j)
        if len(aft) < min_n:
            continue
        assigned.update(aft_idx)
        times = sorted(
            (e["time_utc"] - main["time_utc"]).total_seconds() / 86400.0 for e in aft
        )
        seqs.append(
            {
                "id": main["event_id"],
                "time_utc": main["time_utc"],
                "lat": main["lat"],
                "lon": main["lon"],
                "mag": main["mag"],
                "place": main.get("place"),
                "region": main.get("in_iran_region", False),
                "n": len(aft),
                "r_km": round(r_km, 1),
                "t_days": round(t_days, 1),
                "floor": round(floor, 1),
                "omori": omori_fit(times, t_days),
                "t_hours": [round(t * 24, 2) for t in times[:500]],
                "aft_mags": [e["mag"] for e in aft],
            }
        )
    return seqs


def _sequence_etas(seq: dict, span: float, first_utc: datetime, fit: dict) -> dict | None:
    """The catalog-fitted ETAS model conditioned on one sequence's history.

    The forecast has no background term (the sequence is the source of its
    own aftershocks) and starts from ``span``, i.e. now. Aftershocks below M0
    still enter the history, with the model's productivity weight
    exp(alpha (M - M0)) so they trigger less.
    """
    t_main = (seq["time_utc"] - first_utc).total_seconds() / 86400.0
    t_tr = [t_main] + [t_main + th / 24.0 for th in seq["t_hours"]]
    m_tr = [seq["mag"]] + list(seq["aft_mags"])
    out = {}
    for h in HORIZONS:
        n, lo, hi = forecast_ci(t_tr, m_tr, fit, span, h, mu=0.0)
        out[str(int(h))] = {"n": round(n, 2), "lo": round(lo, 2), "hi": round(hi, 2)}
    return out


# ETAS parameters held at standard global values; a catalogue window of a
# few months cannot separate the background rate from long-memory
# triggering, so the fit resolves only mu and K.
ETAS_FIXED = {"alpha": 1.0, "c": 0.01, "p": 1.1}


def _catalog_etas(times: list[float], mags: list[float], span: float) -> tuple[dict | None, dict | None]:
    """ETAS MLE on the M >= M0 catalogue plus the 1/7/30-day forecast.

    Returns the JSON-ready payload and the raw fit (with the covariance
    matrix) for the per-sequence forecasts.
    """
    fit = etas_fit_model(times, mags, t1=span, m0=M0, fixed=ETAS_FIXED)
    if fit is None:
        return None, None
    sel = [i for i, mg in enumerate(mags) if mg >= M0 - 1e-9 and times[i] < span - 1e-12]
    forecast = {}
    for h in HORIZONS:
        n, lo, hi = forecast_ci([times[i] for i in sel], [mags[i] for i in sel], fit, span, h)
        forecast[str(int(h))] = {"n": round(n, 2), "lo": round(lo, 2), "hi": round(hi, 2)}
    return {
        "m0": M0,
        "fixed": ETAS_FIXED,
        "fit_days": round(span - fit["t0"], 1),
        "n_targets": fit["n_targets"],
        "n_triggers": fit["n_triggers"],
        "params": {k: round(v, 4) for k, v in fit["params"].items()},
        "se": {k: (None if v is None else round(v, 4)) for k, v in fit["se"].items()},
        "forecast": forecast,
        "note": (
            "alpha, c and p are held at standard global values (1.0, 0.01 days, 1.1): "
            "a window of this length cannot separate the background rate from "
            "long-memory triggering, so only mu and K are fitted."
        ),
    }, fit


def report(con, now: datetime) -> dict:
    """The whole stats payload (data/stats.json): GR fits worldwide and in the monitored zones, plus sequences.

    The two fits compare the world catalogue with the events that fall inside a
    monitored fault zone. Both fit the M >= UNIFORM_MC subset: the extended
    catalogue is uniformly complete worldwide only above that magnitude, while
    smaller events exist just for recent months and the Iran region.
    """
    total, first, _ = con.execute("SELECT count(*), min(time_utc), max(time_utc) FROM events").fetchone()
    span = (now - first).total_seconds() / 86400.0 if first else 0.0
    fit_rows = con.execute(
        "SELECT mag, fault_zone FROM events WHERE mag >= ?", [UNIFORM_MC - 1e-9]
    ).fetchall()
    world_gr = b_value([m for m, _ in fit_rows], days=span)
    zones_gr = b_value([m for m, z in fit_rows if z], days=span)
    for gr in (world_gr, zones_gr):
        if gr:
            gr["note"] = (
                "fitted on the M4.5+ subset: the catalogue is uniformly complete "
                "worldwide above M4.5 back to 1990, while smaller events exist "
                "only for recent months and the Iran region."
            )
    zone_n = con.execute(
        "SELECT count(*) FROM events WHERE fault_zone IS NOT NULL"
    ).fetchone()[0]
    seq_cols = (
        "event_id", "time_utc", "lat", "lon", "depth_km", "mag", "mag_type", "place",
        "preferred_source", "in_iran_region", "fault_zone", "significant",
    )
    seq_rows = con.execute(
        f"SELECT {', '.join(seq_cols)} FROM events WHERE time_utc >= ? ORDER BY time_utc",
        [now - timedelta(days=SEQUENCE_DAYS)],
    ).fetchall()
    sequences = find_sequences([dict(zip(seq_cols, r)) for r in seq_rows])
    etas_out = None
    t_rows = con.execute(
        "SELECT time_utc, mag FROM events WHERE mag IS NOT NULL ORDER BY time_utc"
    ).fetchall()
    if t_rows:
        first_utc = t_rows[0][0]
        times = [(t - first_utc).total_seconds() / 86400.0 for t, _ in t_rows]
        etas_out, etas_fit = _catalog_etas(times, [m for _, m in t_rows], span)
        if etas_fit is not None:
            for s in sequences:
                s["etas"] = _sequence_etas(s, span, first_utc, etas_fit)
    return {
        "n": total,
        "window_days": round(span, 1),
        "zones": {"n": zone_n, "gr": zones_gr},
        "world": {
            "n": total,
            "gr": world_gr,
            "collection_floor": WORLD_FLOOR,
        },
        "etas": etas_out,
        "sequences": sequences,
    }
