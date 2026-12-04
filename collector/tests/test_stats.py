import math
import random
from datetime import datetime, timedelta

import numpy as np
import pytest

from fezfm import stats
from fezfm.geo import haversine_km
from fezfm.stats import b_value, fmd, find_sequences, mc_maxcurv, omori_fit, utsu_window


def r1(x: float) -> float:
    """Round to 0.1 like an agency catalogue (half rounds up, no float drift)."""
    return math.floor(x * 10 + 0.5 + 1e-9) / 10


def gr_catalog(n: int, b: float, m0: float, rng: random.Random) -> list[float]:
    """n magnitudes from the Gutenberg-Richter law N(>=m) ~ 10^(-b m) above m0."""
    return [r1(m0 - math.log10(rng.random()) / b) for _ in range(n)]


def omori_catalog(n: int, K: float, c: float, p: float, T: float, rng: random.Random) -> list[float]:
    """n aftershock times in days from the modified Omori law, inverting the CDF."""
    lam1 = math.log((T + c) / c) if abs(p - 1.0) < 1e-9 else ((T + c) ** (1 - p) - c ** (1 - p)) / (1 - p)
    out = []
    for _ in range(n):
        F = rng.random() * lam1
        if abs(p - 1.0) < 1e-9:
            t = c * math.exp(F) - c
        else:
            t = (c ** (1 - p) + (1 - p) * F) ** (1 / (1 - p)) - c
        out.append(t)
    return sorted(out)


def test_fmd_bins():
    bins = fmd([3.0, 3.0, 3.1, 3.9])
    assert [(b["m"], b["n"], b["cum"]) for b in bins] == [
        (3.0, 2, 4), (3.1, 1, 2), (3.2, 0, 1), (3.3, 0, 1), (3.4, 0, 1), (3.5, 0, 1),
        (3.6, 0, 1), (3.7, 0, 1), (3.8, 0, 1), (3.9, 1, 1),
    ]
    assert fmd([]) == []


def test_gr_b_value_recovers_known_b():
    # A real catalogue "complete above Mc = 3.0" detects events whose true
    # magnitude is slightly below 3.0 and reports them as 3.0, so the 3.0
    # bin is full-width. Emulate that by sampling true magnitudes >= 2.95.
    rng = random.Random(42)
    mags = gr_catalog(3000, 1.0, 2.95, rng)
    fit = b_value(mags, days=365.25)
    assert fit is not None
    assert fit["mc"] == 3.05  # max-curvature bin centre
    assert abs(fit["b"] - 1.0) < 0.05
    assert 0.01 < fit["sb"] < 0.05  # sigma_b ~ 2.3 * sd / sqrt(n) ~ 0.018
    # a = log10 n + b floor; all 3000 events are reported >= 3.0.
    assert abs(fit["a"] - (math.log10(fit["n"]) + fit["b"] * 3.0)) < 0.01
    assert fit["mmin"] == 3.0


def test_gr_mc_detects_detection_rolloff():
    # Complete above 3.0; below it only 40% of events are detected (the usual
    # network roll-off). Max curvature must land on 3.0, and fitting above Mc
    # must recover b = 1 while fitting everything underestimates b: missing
    # small events raise the mean magnitude, and b ~ 1 / (mean - floor).
    rng = random.Random(7)
    complete = gr_catalog(2500, 1.0, 2.95, rng)  # reported >= 3.0, all detected
    below = [m for m in gr_catalog(2500, 1.0, 2.45, rng) if m < 3.0 and rng.random() < 0.4]
    mags = complete + below
    assert mc_maxcurv(mags) == 3.05
    assert abs(b_value(mags)["b"] - 1.0) < 0.06
    biased = b_value(mags, mc=2.55)
    assert biased["b"] < 0.9  # roll-off flattens the low-magnitude FMD


def test_gr_needs_data():
    assert b_value([]) is None
    assert b_value([3.0] * 5) is None


def test_mc_gft_sees_past_a_collection_floor():
    # World-like catalogue: complete above 4.0, but the network also catches
    # many smaller events with a detection probability that ramps up to 1 at
    # 4.0, and the M2.5 collection floor cuts the rest. The low-magnitude
    # FMD is denser than the complete part, so max curvature lands on the
    # floor while the goodness-of-fit Mc finds the true completeness at 4.0.
    rng = random.Random(19)
    complete = gr_catalog(3000, 1.0, 3.95, rng)  # reported >= 4.0, all detected
    below = []
    for m in gr_catalog(8000, 1.0, 2.45, rng):
        if m < 4.0 and rng.random() < 10 ** (-0.25 * (4.0 - m)):
            below.append(m)
    mags = complete + below
    assert mc_maxcurv(mags) == 2.55  # fooled by the dense incomplete part
    assert stats.mc_gft(mags) == 4.05
    fit = b_value(mags)
    assert fit["mc"] == 4.05 and fit["mc_method"] == "goodness of fit"
    assert abs(fit["b"] - 1.0) < 0.06


def test_mc_gft_matches_maxcurv_on_a_clean_rolloff():
    rng = random.Random(7)
    complete = gr_catalog(2500, 1.0, 2.95, rng)
    below = [m for m in gr_catalog(2500, 1.0, 2.45, rng) if m < 3.0 and rng.random() < 0.4]
    assert stats.mc_gft(complete + below) == 3.05


def test_utsu_window():
    r, t = utsu_window(5.0)
    assert abs(r - 10 ** 0.7) < 1e-9 and abs(t - 10 ** 1.77) < 1e-9
    r, t = utsu_window(7.0)
    assert abs(r - 10 ** 1.7) < 1e-9 and abs(t - 10 ** 2.41) < 1e-9


def test_omori_recovers_known_params():
    rng = random.Random(11)
    times = omori_catalog(140, K=25.0, c=0.05, p=1.1, T=10.0, rng=rng)
    fit = omori_fit(times, T=10.0)
    assert fit is not None
    assert abs(fit["p"] - 1.1) < 0.12
    assert abs(fit["k"] - 25.0) / 25.0 < 0.35
    assert 0.01 < fit["c"] < 0.3
    assert fit["sp"] is not None and 0.03 < fit["sp"] < 0.5


def test_omori_p1_case():
    rng = random.Random(3)
    times = omori_catalog(140, K=25.0, c=0.05, p=1.0, T=10.0, rng=rng)
    fit = omori_fit(times, T=10.0)
    assert fit is not None
    assert abs(fit["p"] - 1.0) < 0.15
    assert abs(fit["k"] - 25.0) / 25.0 < 0.35


def test_omori_rejects_bad_input():
    assert omori_fit([], T=10.0) is None
    assert omori_fit([1.0] * 5, T=10.0) is None  # too few events
    assert omori_fit([0.5] * 20 + [11.0], T=10.0) is None  # outside the window


def test_omori_flat_background_hits_the_p_lower_bound():
    # Uniform background over the window: there is no decay. With c capped at
    # 1 day the fit must sit at the p lower bound and say so, instead of
    # faking a decaying rate with a huge c (the pre-cap behaviour).
    rng = random.Random(5)
    times = sorted(rng.random() * 60.0 for _ in range(120))
    fit = omori_fit(times, T=60.0)
    assert fit is not None
    assert fit["p"] == 0.3
    assert fit["c"] <= 1.0
    assert fit["note"]


def ev(t: datetime, lat: float, lon: float, mag: float, place: str | None = None) -> dict:
    return {
        "event_id": f"x:{t.isoformat()}:{mag}",
        "time_utc": t,
        "lat": lat, "lon": lon,
        "mag": mag, "place": place,
        "in_iran_region": True,
    }


def test_find_sequences_declusters():
    t0 = datetime(2026, 1, 1)
    rows = [ev(t0, 27.6, 57.4, 5.5, "Nodej")]
    # 12 aftershocks inside the Utsu window (R ~ 8.9 km, T ~ 85 days).
    for i in range(12):
        rows.append(ev(t0 + timedelta(hours=1.9 ** i), 27.6 + 0.005 * i, 57.4 + 0.005 * i, 3.6))
    rows.append(ev(t0 + timedelta(hours=1), 30.0, 52.0, 3.9, "far away"))  # 300 km off
    rows.append(ev(t0 + timedelta(hours=2), 27.6, 57.4, 5.6))  # >= mainshock: not an aftershock
    seqs = find_sequences(rows)
    assert len(seqs) == 1
    s = seqs[0]
    assert s["id"] == rows[0]["event_id"]
    assert s["n"] == 12
    assert s["omori"] is not None and s["omori"]["n"] == 12
    assert len(s["t_hours"]) == 12 and s["t_hours"] == sorted(s["t_hours"])


def test_find_sequences_aftershocks_cannot_be_mainshocks():
    t0 = datetime(2026, 1, 1)
    rows = [ev(t0, 27.6, 57.4, 6.0)]
    # 8 small aftershocks for the M6.0, and one large "aftershock" of M5.0
    # that would qualify as a mainshock on its own: it must stay assigned.
    for i in range(8):
        rows.append(ev(t0 + timedelta(hours=i + 1), 27.6, 57.4, 3.5))
    rows.append(ev(t0 + timedelta(hours=3), 27.62, 57.42, 5.0))
    seqs = find_sequences(rows)
    assert len(seqs) == 1
    assert seqs[0]["mag"] == 6.0 and seqs[0]["n"] == 9


def test_find_sequences_skips_small_and_bare():
    assert find_sequences([ev(datetime(2026, 1, 1), 27.6, 57.4, 3.9)]) == []
    rows = [ev(datetime(2026, 1, 1), 27.6, 57.4, 5.0), ev(datetime(2026, 1, 2), 27.6, 57.4, 3.5)]
    assert find_sequences(rows) == []  # only one aftershock


def test_utsu_box_never_rejects_a_close_pair():
    # Property check of the bounding-box pre-filter against the haversine
    # distance itself: a pair the box rejects must really be farther than r.
    # Random pairs over the whole globe and r across the Utsu range.
    rng = np.random.default_rng(12)
    for _ in range(40000):
        lat1 = rng.uniform(-90.0, 90.0)
        lon1 = rng.uniform(-180.0, 180.0)
        lat2 = rng.uniform(-90.0, 90.0)
        lon2 = rng.uniform(-180.0, 180.0)
        r = float(rng.uniform(2.0, 600.0))
        l1 = np.radians([lat1, lat2])
        c1 = np.cos(np.abs(l1))
        d1 = np.radians([lon1, lon2])
        outside = stats._outside_utsu_box(l1[0], d1[0], c1[0], l1[1], d1[1], c1[1], r)
        if outside:
            assert haversine_km(lat1, lon1, lat2, lon2) > r
    # Near-threshold pairs: every pair within r must pass the box, at the
    # largest Utsu radius where the pi/2 margin is widest.
    r = 600.0
    for _ in range(40000):
        lat1 = rng.uniform(-90.0, 90.0)
        lon1 = rng.uniform(-180.0, 180.0)
        bearing = rng.uniform(0.0, 2.0 * np.pi)
        d = rng.uniform(0.0, r)
        lat2 = lat1 + np.degrees(d / 111.195) * np.cos(bearing)
        lon2 = lon1 + np.degrees(d / 111.195) * np.sin(bearing) / max(np.cos(np.radians(lat1)), 0.05)
        if not -90.0 <= lat2 <= 90.0 or not -180.0 <= lon2 <= 180.0:
            continue
        d_km = haversine_km(lat1, lon1, lat2, lon2)
        if d_km > r:
            continue
        l1 = np.radians([lat1, lat2])
        c1 = np.cos(np.abs(l1))
        d1 = np.radians([lon1, lon2])
        assert not stats._outside_utsu_box(l1[0], d1[0], c1[0], l1[1], d1[1], c1[1], r)
