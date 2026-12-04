"""ETAS model (Ogata 1988): maximum-likelihood fit and aftershock forecasts.

The temporal ETAS conditional intensity for events at times t_i (days) with
magnitudes M_i is

    lambda(t | H_t) = mu + sum_{i: t_i < t} K e^{alpha (M_i - M0)} (t - t_i + c)^(-p)

with the background rate mu (events/day), productivity K (events/day),
magnitude productivity exponent alpha, and the Omori-Utsu decay parameters
c (days) and p. Only events at or above the reference magnitude M0 trigger;
the world catalogue is complete above about M4, which is M0 here.

The parameters maximise the log-likelihood over a fitting window [t0, t1],
conditioned on every earlier stored event as triggering history:

    log L = sum_{j: t0 < t_j <= t1} ln lambda(t_j) - int_{t0}^{t1} lambda(t) dt

and the integral is closed form:

    int_{t0}^{t1} lambda(t) dt = mu (t1 - t0)
        + sum_{i: t_i < t1} K e^{alpha (M_i - M0)} [ G(t1 - t_i) - G(max(t0 - t_i, 0)) ]

with G(u) = ((u + c)^(1-p) - c^(1-p)) / (1 - p). The expected number of
events over a forecast horizon h from t1 is the same integral moved forward,

    E[N(t1, t1 + h)] = mu h + sum_{i: t_i < t1} K e^{alpha (M_i - M0)} [ G(t1 + h - t_i) - G(t1 - t_i) ].

A sequence forecast drops the background term (mu = 0) and conditions on the
sequence's own history.

Parameters are optimised as x = (ln mu, ln K, ln alpha, ln c, ln(p - 1)) with
L-BFGS-B from several starts; standard errors come from the observed Fisher
information (numerical Hessian of the negative log-likelihood), and forecast
uncertainties use the delta method with the parameter covariance. Parameters
listed in ``fixed`` are held at their given values and the rest are fitted
(a short catalogue window cannot resolve p against the background rate, so
the catalogue fit fixes alpha, c and p to standard values).

Ogata, Y. (1988), JASA 83, 9-27. Zhuang, Ogata and Vere-Jones (2002), JASA 97.
"""

from __future__ import annotations

import math

import numpy as np
from scipy.optimize import minimize

M0 = 4.0  # reference magnitude of the model; the world catalogue is complete above about M4
FIT_DAYS = 45.0  # fitting window (targets), with the full stored history as triggers
STARTS = 3  # optimisation restarts, one from a prior, the rest random
HORIZONS = (1.0, 7.0, 30.0)  # forecast horizons in days
MIN_TARGETS = 50  # events needed in the fitting window for a stable fit

# Bounds on x = (ln mu, ln K, ln alpha, ln c, ln(p - 1)).
_BOUNDS = (
    (-15.0, math.log(300.0)),  # mu: 3e-7 .. 300 events/day (the world M4+ background is tens per day)
    (-15.0, 2.0),  # K: 3e-7 .. 7.4 events/day
    (-3.0, math.log(3.0)),  # alpha: 0.05 .. 3
    (math.log(1e-4), math.log(2.0)),  # c: 1e-4 .. 2 days
    (math.log(1e-3), math.log(1.5)),  # p: 1.001 .. 2.5
)


def _g(u: np.ndarray, c: float, p: float) -> np.ndarray:
    """Integral of (t + c)^-p over [0, u]; p is bounded away from 1."""
    if abs(p - 1.0) < 1e-9:
        return np.log((u + c) / c)
    return ((u + c) ** (1.0 - p) - c ** (1.0 - p)) / (1.0 - p)


def _g_dc(u: np.ndarray, c: float, p: float) -> np.ndarray:
    """dG/dc = (u + c)^-p - c^-p, which vanishes at u = 0."""
    return (u + c) ** (-p) - c ** (-p)


def _g_dp(u: np.ndarray, c: float, p: float) -> np.ndarray:
    """dG/dp with G written in q = p - 1: G = (c^-q - (u + c)^-q) / q."""
    q = p - 1.0
    if abs(q) < 1e-9:
        return 0.5 * (np.log(c) ** 2 - np.log(u + c) ** 2)
    e_c = c ** (-q)
    e_u = (u + c) ** (-q)
    n = e_c - e_u
    nd = e_u * np.log(u + c) - e_c * np.log(c)
    return (q * nd - n) / q**2


def _unpack(x: np.ndarray) -> tuple[float, float, float, float, float]:
    mu, K, alpha, c, p = np.exp(x[0]), np.exp(x[1]), np.exp(x[2]), np.exp(x[3]), 1.0 + np.exp(x[4])
    return float(mu), float(K), float(alpha), float(c), float(p)


def _nll(x: np.ndarray, t_tr: np.ndarray, m_tr: np.ndarray, t_ta: np.ndarray, t0: float, t1: float, m0: float) -> float:
    """Negative log-likelihood of the temporal ETAS model (events in days)."""
    mu, K, alpha, c, p = _unpack(x)
    w = K * np.exp(alpha * (m_tr - m0))
    integ = mu * (t1 - t0) + float(np.sum(w * (_g(t1 - t_tr, c, p) - _g(np.maximum(t0 - t_tr, 0.0), c, p))))
    dt = t_ta[:, None] - t_tr[None, :]
    kern = w[None, :] * np.where(dt > 0.0, np.power(np.maximum(dt, 0.0) + c, -p), 0.0)
    lam = mu + kern.sum(axis=1)
    if np.any(lam <= 0.0) or not math.isfinite(integ):
        return math.inf
    return integ - float(np.sum(np.log(lam)))


def _nll_grad(
    x: np.ndarray, t_tr: np.ndarray, m_tr: np.ndarray, t_ta: np.ndarray, t0: float, t1: float, m0: float
) -> tuple[float, np.ndarray]:
    """Negative log-likelihood and its gradient wrt x = (ln mu, ln K, ln alpha, ln c, ln(p - 1)).

    The gradient is closed form: with lambda_j = mu + S_j and the trigger
    integral Integ = mu T + sum_i w_i dG_i,

        d logL / dmu   = sum_j 1/lambda_j - T
        d logL / dK    = (sum_j S_j/lambda_j - sum_i w_i dG_i) / K
        d logL / dtheta = sum_j (dS_j/dtheta)/lambda_j - sum_i w_i d(dG_i)/dtheta

    for theta in (alpha, c, p), then the chain rule to the log parameters.
    """
    mu, K, alpha, c, p = _unpack(x)
    w = K * np.exp(alpha * (m_tr - m0))
    U = t1 - t_tr
    V = np.maximum(t0 - t_tr, 0.0)
    dG = _g(U, c, p) - _g(V, c, p)
    integ_trig = float(np.sum(w * dG))
    integ = mu * (t1 - t0) + integ_trig
    dt = t_ta[:, None] - t_tr[None, :]
    u = np.maximum(dt, 0.0) + c
    phi = np.where(dt > 0.0, np.power(u, -p), 0.0)
    wphi = w[None, :] * phi
    S = wphi.sum(axis=1)
    lam = mu + S
    if np.any(lam <= 0.0) or not math.isfinite(integ):
        return math.inf, np.zeros_like(x)
    inv = 1.0 / lam
    dS_a = (wphi * (m_tr[None, :] - m0)).sum(axis=1)
    dS_c = -p * (wphi / u).sum(axis=1)
    dS_p = -(wphi * np.log(u)).sum(axis=1)
    d_mu = float(np.sum(inv)) - (t1 - t0)
    d_K = (float(np.sum(S * inv)) - integ_trig) / K
    d_a = float(np.sum(dS_a * inv)) - float(np.sum(w * (m_tr - m0) * dG))
    d_c = float(np.sum(dS_c * inv)) - float(np.sum(w * (_g_dc(U, c, p) - _g_dc(V, c, p))))
    d_p = float(np.sum(dS_p * inv)) - float(np.sum(w * (_g_dp(U, c, p) - _g_dp(V, c, p))))
    nll = integ - float(np.sum(np.log(lam)))
    # gradient of the negative log-likelihood (sign-flip of d logL / d theta)
    grad = -np.array([mu * d_mu, K * d_K, alpha * d_a, c * d_c, (p - 1.0) * d_p])
    return nll, grad


def _precompute_response(
    t_ta: np.ndarray,
    t_tr: np.ndarray,
    m_tr: np.ndarray,
    t0: float,
    t1: float,
    m0: float,
    alpha: float,
    c: float,
    p: float,
    block: int = 1024,
) -> dict:
    """Per-target trigger sums for fixed alpha, c and p.

    With alpha, c and p fixed, the trigger response at each target,

        S_j = sum_{i: t_i < t_j} w_i (t_j - t_i + c)^-p,   w_i = e^{alpha (m_i - m0)},

    and the trigger part of the integrated intensity,

        g0 = sum_{i: t_i < t1} w_i [ G(t1 - t_i) - G(max(t0 - t_i, 0)) ],

    depend only on the data, so the dense target-by-trigger kernel is built
    once in blocks and every likelihood evaluation afterwards is O(n_targets).
    """
    n_ta = len(t_ta)
    w0 = np.exp(alpha * (m_tr - m0))
    s = np.zeros(n_ta)
    negp = -p
    for i0 in range(0, len(t_tr), block):
        i1 = min(i0 + block, len(t_tr))
        dt = t_ta[None, :] - t_tr[i0:i1, None]
        u = np.maximum(dt, 0.0) + c
        # exp(-p ln u) is the same kernel as u^-p to 1 ulp and much faster
        # than the libm pow path numpy takes for a float exponent.
        phi = np.where(dt > 0.0, np.exp(negp * np.log(u)), 0.0)
        s += w0[i0:i1] @ phi
    U = t1 - t_tr
    V = np.maximum(t0 - t_tr, 0.0)
    g0 = float(np.sum(w0 * (_g(U, c, p) - _g(V, c, p))))
    return {"s": s, "g0": g0}


def _nll_fixed(x: np.ndarray, resp: dict, t0: float, t1: float) -> float:
    """Negative log-likelihood for x = (ln mu, ln K) against a precomputed response."""
    mu, K = math.exp(x[0]), math.exp(x[1])
    lam = mu + K * resp["s"]
    if np.any(lam <= 0.0):
        return math.inf
    integ = mu * (t1 - t0) + K * resp["g0"]
    if not math.isfinite(integ):
        return math.inf
    return integ - float(np.sum(np.log(lam)))


def _nll_grad_fixed(x: np.ndarray, resp: dict, t0: float, t1: float) -> tuple[float, np.ndarray]:
    """Negative log-likelihood and gradient for x = (ln mu, ln K).

    d logL / dmu = sum_j 1/lambda_j - T and d logL / dK = sum_j S_j/lambda_j - g0,
    where the trigger sums S and g0 are the precomputed response.
    """
    mu, K = math.exp(x[0]), math.exp(x[1])
    lam = mu + K * resp["s"]
    if np.any(lam <= 0.0):
        return math.inf, np.zeros(2)
    inv = 1.0 / lam
    nll = mu * (t1 - t0) + K * resp["g0"] - float(np.sum(np.log(lam)))
    if not math.isfinite(nll):
        return math.inf, np.zeros(2)
    grad = np.array(
        [
            mu * ((t1 - t0) - float(np.sum(inv))),
            K * (resp["g0"] - float(np.sum(resp["s"] * inv))),
        ]
    )
    return nll, grad


ORDER = ("mu", "k", "alpha", "c", "p")


def _starts(n_targets: int, t0: float, t1: float, seed: int, free_idx: list[int]) -> list[np.ndarray]:
    prior = np.array(
        [math.log(0.3 * n_targets / (t1 - t0)), math.log(0.02), math.log(1.0), math.log(0.02), math.log(0.1)]
    )[free_idx]
    bounds = tuple(_BOUNDS[i] for i in free_idx)
    rng = np.random.default_rng(seed)
    out = [prior]
    for _ in range(STARTS - 1):
        out.append(prior + rng.uniform(-1.5, 1.5, size=prior.shape))
    return [np.clip(x, *zip(*bounds)) for x in out]


def _hessian(f, x: np.ndarray) -> np.ndarray | None:
    """Numerical Hessian of a scalar function by central differences."""
    n = len(x)
    h = 1e-4 * np.maximum(np.abs(x), 1.0)
    H = np.zeros((n, n))
    fx = f(x)
    for i in range(n):
        ei = np.zeros(n)
        ei[i] = h[i]
        H[i, i] = (f(x + ei) - 2.0 * fx + f(x - ei)) / h[i] ** 2
        for j in range(i + 1, n):
            ej = np.zeros(n)
            ej[j] = h[j]
            H[i, j] = (f(x + ei + ej) - f(x + ei - ej) - f(x - ei + ej) + f(x - ei - ej)) / (4.0 * h[i] * h[j])
            H[j, i] = H[i, j]
    return H


def fit(
    times: list[float],
    mags: list[float],
    t1: float,
    m0: float = M0,
    fit_days: float = FIT_DAYS,
    seed: int = 0,
    fixed: dict[str, float] | None = None,
) -> dict | None:
    """ETAS MLE on the events ``(times, mags)`` (times in days, sorted by time).

    ``t1`` is the end of the fitting window; targets are the events in
    (t1 - fit_days, t1] and every event before t1 is a trigger. Returns the
    parameters and their standard errors in natural units, or None when the
    window holds too few events.

    ``fixed`` holds parameters at fixed values (natural units) and fits the
    rest. A catalogue window of a few months cannot separate the background
    rate from long-memory triggering, so the catalogue fit fixes alpha, c
    and p to standard global values and fits mu and K. When all three of
    alpha, c and p are fixed, the per-target trigger sums depend only on the
    data and are precomputed once in blocks, so a 300k-trigger catalogue
    still fits in seconds.
    """
    fixed = fixed or {}
    free_idx = [i for i, name in enumerate(ORDER) if name not in fixed]
    n_free = len(free_idx)
    idx = np.argsort(times)
    t = np.asarray(times, dtype=float)[idx]
    m = np.asarray(mags, dtype=float)[idx]
    # The world catalogue is only complete above m0, so both targets and
    # triggers are restricted to M >= m0; sub-m0 events are not modelled.
    sel = m >= m0 - 1e-9
    t, m = t[sel], m[sel]
    t0 = t1 - fit_days
    tr = t < t1 - 1e-12
    ta = (t > t0 + 1e-12) & (t <= t1 + 1e-12)
    t_tr, m_tr = t[tr], m[tr]
    t_ta = t[ta]
    if len(t_ta) < MIN_TARGETS or len(t_tr) < 10:
        return None

    def pack(x: np.ndarray) -> np.ndarray:
        full = np.empty(5)
        xi = 0
        for i, name in enumerate(ORDER):
            if name in fixed:
                v = fixed[name]
                full[i] = math.log(v - 1.0) if name == "p" else math.log(v)
            else:
                full[i] = x[xi]
                xi += 1
        return full

    fast = "alpha" in fixed and "c" in fixed and "p" in fixed
    if fast:
        resp = _precompute_response(t_ta, t_tr, m_tr, t0, t1, m0, fixed["alpha"], fixed["c"], fixed["p"])

        def f(x):
            return _nll_fixed(x, resp, t0, t1)

        def fg(x):
            return _nll_grad_fixed(x, resp, t0, t1)
    else:

        def f(x):
            return _nll(pack(x), t_tr, m_tr, t_ta, t0, t1, m0)

        def fg(x):
            nll, g = _nll_grad(pack(x), t_tr, m_tr, t_ta, t0, t1, m0)
            return nll, g[free_idx]

    bounds = tuple(_BOUNDS[i] for i in free_idx)
    best = None
    for x0 in _starts(len(t_ta), t0, t1, seed, free_idx):
        res = minimize(fg, x0, jac=True, method="L-BFGS-B", bounds=bounds, options={"maxiter": 200, "ftol": 1e-10})
        if math.isfinite(res.fun) and (best is None or res.fun < best.fun):
            best = res
    if best is None:
        return None
    mu, K, alpha, c, p = _unpack(pack(best.x))
    H = _hessian(f, best.x)
    cov = None
    if H is not None and np.all(np.linalg.eigvalsh(H) > 1e-10):
        try:
            cov = np.linalg.inv(H)
        except np.linalg.LinAlgError:
            cov = None
    se: dict[str, float | None] = {name: None for name in ORDER}
    if cov is not None:
        # delta method from the log parameters: dtheta/dx = theta (and p - 1 for p).
        d = np.array([mu, K, alpha, c, p - 1.0])[free_idx]
        for name, sd in zip([ORDER[i] for i in free_idx], np.sqrt(np.diag(cov)) * d):
            se[name] = float(sd)
    # A 5x5 covariance with zero rows and columns for the fixed parameters,
    # so the delta-method forecast intervals stay correct.
    cov5 = np.zeros((5, 5))
    if cov is not None:
        for ii, i in enumerate(free_idx):
            for jj, j in enumerate(free_idx):
                cov5[i, j] = cov[ii, jj]
    return {
        "params": {"mu": mu, "k": K, "alpha": alpha, "c": c, "p": p},
        "se": se,
        "cov": cov5,
        "n_targets": int(len(t_ta)),
        "n_triggers": int(len(t_tr)),
        "t0": t0,
        "t1": t1,
        "m0": m0,
        "nll": float(best.fun),
    }


def expected_counts(
    t_tr: np.ndarray,
    m_tr: np.ndarray,
    params: dict[str, float],
    t_from: float,
    horizons: tuple[float, ...] = HORIZONS,
    m0: float = M0,
    mu: float | None = None,
) -> dict[float, float]:
    """Expected number of triggered events per horizon, from ``t_from``.

    Triggers must all be before ``t_from``. ``mu`` is the background rate;
    None uses ``params["mu"]``, 0.0 gives the pure aftershock forecast of one
    sequence.
    """
    t_tr = np.asarray(t_tr, dtype=float)
    m_tr = np.asarray(m_tr, dtype=float)
    w = params["k"] * np.exp(params["alpha"] * (m_tr - m0))
    bg = params["mu"] if mu is None else mu
    out = {}
    for h in horizons:
        n = bg * h + float(np.sum(w * (_g(t_from + h - t_tr, params["c"], params["p"]) - _g(t_from - t_tr, params["c"], params["p"]))))
        out[h] = n
    return out


def forecast_ci(
    t_tr: np.ndarray,
    m_tr: np.ndarray,
    fit: dict,
    t_from: float,
    horizon: float,
    mu: float | None = None,
) -> tuple[float, float, float]:
    """Expected count over ``horizon`` days with a delta-method 95% interval.

    The gradient of the count with respect to the natural parameters is taken
    by central differences and combined with the fitted covariance.
    """
    cov = fit.get("cov")
    params = fit["params"]
    m0 = fit.get("m0", M0)
    n = expected_counts(t_tr, m_tr, params, t_from, (horizon,), m0, mu)[horizon]
    if cov is None or not math.isfinite(n):
        return n, max(n, 0.0), n
    theta = np.array([params["mu"], params["k"], params["alpha"], params["c"], params["p"]])
    # The covariance is in log-parameter units; the delta-method Jacobian
    # dtheta/dx = theta (and p - 1 for p) converts it to natural units.
    d = np.array([theta[0], theta[1], theta[2], theta[3], theta[4] - 1.0])
    cov_nat = d[:, None] * cov * d[None, :]
    step = 1e-4 * np.maximum(theta, 1e-6)
    grad = np.zeros(5)
    for i in range(5):
        hi = theta.copy()
        lo = theta.copy()
        hi[i] += step[i]
        lo[i] -= step[i]

        def ev(v):
            return expected_counts(t_tr, m_tr, _params(v), t_from, (horizon,), m0, mu)[horizon]

        grad[i] = (ev(hi) - ev(lo)) / (2.0 * step[i])
    var = float(grad @ cov_nat @ grad)
    if var <= 0.0 or not math.isfinite(var):
        return n, max(n, 0.0), n
    sd = math.sqrt(var)
    return n, max(n - 1.96 * sd, 0.0), n + 1.96 * sd


def _params(v: np.ndarray) -> dict[str, float]:
    return {"mu": float(v[0]), "k": float(v[1]), "alpha": float(v[2]), "c": float(v[3]), "p": float(v[4])}
