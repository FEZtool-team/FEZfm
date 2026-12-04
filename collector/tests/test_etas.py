"""ETAS fit and forecast: simulated-process recovery and closed-form checks."""

import math

import numpy as np
from scipy.integrate import quad

from fezfm import etas


def simulate(rng, mu, K, alpha, c, p, m0, b, T):
    """One ETAS realisation by inverse-CDF sampling of the offspring branches."""
    beta = b * math.log(10)
    g_inf = c ** (1 - p) / (p - 1)
    out: list[tuple[float, float]] = []
    queue: list[float] = list(rng.uniform(0.0, T, int(rng.poisson(mu * T))))
    while queue:
        t = queue.pop()
        m = m0 + rng.exponential(1.0 / beta)
        out.append((t, m))
        for _ in range(int(rng.poisson(K * math.exp(alpha * (m - m0)) * g_inf))):
            u = c * ((1.0 - rng.random()) ** (1.0 / (1.0 - p)) - 1.0)
            if t + u < T:
                queue.append(t + u)
    out.sort()
    return out


def test_simulation_recovery():
    # A three-year realisation with a branching ratio around 0.66. The MLE
    # must come back near the generating parameters (not exact: ETAS
    # parameters correlate, and c in particular needs a fair number of
    # short-lag aftershocks to be identifiable).
    rng = np.random.default_rng(7)
    truth = {"mu": 0.35, "k": 0.05, "alpha": 1.0, "c": 0.08, "p": 1.25}
    events = simulate(rng, truth["mu"], truth["k"], truth["alpha"], truth["c"], truth["p"], m0=4.0, b=1.0, T=1095.0)
    assert len(events) > 500
    times = [e[0] for e in events]
    mags = [e[1] for e in events]
    fit = etas.fit(times, mags, t1=times[-1], m0=4.0, fit_days=times[-1], seed=3)
    assert fit is not None
    assert fit["n_targets"] > 500
    tol = {"mu": 0.3, "k": 0.4, "alpha": 0.3, "c": 0.5, "p": 0.15}
    for key, frac in tol.items():
        bound = frac * max(truth[key], 1e-3)
        assert abs(fit["params"][key] - truth[key]) <= bound, (
            f"{key}: fitted {fit['params'][key]:.4f}, true {truth[key]:.4f}"
        )
    # The fitted standard errors exist and are finite.
    assert all(v is not None and math.isfinite(v) for v in fit["se"].values())


def test_simulation_recovery_p_fixed():
    # With p held at its true value the other four parameters must come back
    # tightly, and p itself carries no standard error.
    rng = np.random.default_rng(7)
    truth = {"mu": 0.35, "k": 0.05, "alpha": 1.0, "c": 0.08, "p": 1.25}
    events = simulate(rng, truth["mu"], truth["k"], truth["alpha"], truth["c"], truth["p"], m0=4.0, b=1.0, T=1095.0)
    times = [e[0] for e in events]
    mags = [e[1] for e in events]
    fit = etas.fit(times, mags, t1=times[-1], m0=4.0, fit_days=times[-1], seed=3, fixed={"p": 1.25})
    assert fit is not None
    assert fit["params"]["p"] == 1.25
    assert fit["se"]["p"] is None
    tol = {"mu": 0.25, "k": 0.35, "alpha": 0.25, "c": 0.5}
    for key, frac in tol.items():
        bound = frac * max(truth[key], 1e-3)
        assert abs(fit["params"][key] - truth[key]) <= bound, (
            f"{key}: fitted {fit['params'][key]:.4f}, true {truth[key]:.4f}"
        )
    assert all(v is not None and math.isfinite(v) for v in fit["se"].values() if v is not None)


def test_gradient_matches_finite_difference():
    rng = np.random.default_rng(5)
    t = np.sort(rng.uniform(0.0, 200.0, 150))
    m = rng.uniform(4.0, 6.0, 150)
    x = np.array([math.log(0.2), math.log(0.03), math.log(1.1), math.log(0.05), math.log(0.3)])
    nll, grad = etas._nll_grad(x, t, m, t, 0.0, 200.0, 4.0)
    assert math.isfinite(nll)
    for i in range(5):
        h = 1e-6 * max(abs(x[i]), 1.0)
        xp, xm = x.copy(), x.copy()
        xp[i] += h
        xm[i] -= h
        fd = (etas._nll(xp, t, m, t, 0.0, 200.0, 4.0) - etas._nll(xm, t, m, t, 0.0, 200.0, 4.0)) / (2.0 * h)
        assert abs(fd - grad[i]) <= 1e-4 * max(abs(fd), abs(grad[i]), 1.0), f"component {i}: {fd} vs {grad[i]}"


def test_expected_counts_match_quadrature():
    params = {"mu": 0.0, "k": 0.05, "alpha": 1.2, "c": 0.01, "p": 1.2}
    t_tr = np.array([0.5, 10.0, 120.0])
    m_tr = np.array([4.0, 4.5, 5.5])
    t_from, h = 150.0, 7.0
    n = etas.expected_counts(t_tr, m_tr, params, t_from, (h,), 4.0, mu=0.0)[h]

    def lam(t):
        return sum(
            params["k"] * math.exp(params["alpha"] * (m - 4.0)) * (t - ti + params["c"]) ** (-params["p"])
            for ti, m in zip(t_tr, m_tr)
            if ti < t
        )

    exact, _ = quad(lam, t_from, t_from + h)
    assert abs(n - exact) < 1e-6 * max(exact, 1.0)


def test_forecast_ci_sanity():
    params = {"mu": 0.0, "k": 0.05, "alpha": 1.2, "c": 0.01, "p": 1.2}
    t_tr = np.array([0.5, 10.0, 120.0])
    m_tr = np.array([4.0, 4.5, 5.5])
    fit = {"params": params, "cov": None, "m0": 4.0}
    n, lo, hi = etas.forecast_ci(t_tr, m_tr, fit, 150.0, 7.0, mu=0.0)
    assert lo == n == hi  # no covariance: the interval collapses to the estimate
    # A tiny covariance keeps the interval symmetric around the estimate.
    fit["cov"] = np.diag([0.0, 1e-6, 1e-6, 1e-6, 1e-6])
    n, lo, hi = etas.forecast_ci(t_tr, m_tr, fit, 150.0, 7.0, mu=0.0)
    assert lo <= n <= hi and hi > lo


def test_forecast_ci_uses_natural_unit_covariance():
    # No triggers: the forecast is mu * h and its variance must be
    # h^2 (mu * sd_ln_mu)^2, i.e. the log-parameter covariance converted by
    # the delta-method Jacobian, not used raw.
    params = {"mu": 0.5, "k": 0.05, "alpha": 1.2, "c": 0.01, "p": 1.2}
    fit = {"params": params, "cov": np.diag([0.04, 0.0, 0.0, 0.0, 0.0]), "m0": 4.0}
    n, lo, hi = etas.forecast_ci(np.array([]), np.array([]), fit, 100.0, 7.0)
    assert abs(n - 3.5) < 1e-12
    sd = 7.0 * 0.5 * 0.2
    assert abs(lo - (3.5 - 1.96 * sd)) < 1e-9
    assert abs(hi - (3.5 + 1.96 * sd)) < 1e-9


def test_fixed_path_matches_dense_evaluation():
    # With alpha, c and p fixed the blocked precomputation must reproduce
    # the dense likelihood and gradient, and the fit must honour the fixed
    # values (with no standard errors for them).
    rng = np.random.default_rng(11)
    t = np.sort(rng.uniform(0.0, 300.0, 400))
    m = rng.uniform(4.0, 6.5, 400)
    t1, t0 = t[-1], t[-1] - 45.0
    tr = t < t1 - 1e-12
    ta = (t > t0 + 1e-12) & (t <= t1 + 1e-12)
    t_tr, m_tr, t_ta = t[tr], m[tr], t[ta]
    fixed = {"alpha": 1.0, "c": 0.01, "p": 1.1}
    resp = etas._precompute_response(t_ta, t_tr, m_tr, t0, t1, 4.0, fixed["alpha"], fixed["c"], fixed["p"])
    full = np.array([math.log(0.2), math.log(0.03), math.log(fixed["alpha"]), math.log(fixed["c"]), math.log(fixed["p"] - 1.0)])
    nll_fast = etas._nll_fixed(full[[0, 1]], resp, t0, t1)
    nll_dense = etas._nll(full, t_tr, m_tr, t_ta, t0, t1, 4.0)
    assert abs(nll_fast - nll_dense) <= 1e-9 * max(abs(nll_dense), 1.0)
    nll2, grad2 = etas._nll_grad_fixed(full[[0, 1]], resp, t0, t1)
    nll3, grad5 = etas._nll_grad(full, t_tr, m_tr, t_ta, t0, t1, 4.0)
    assert abs(nll2 - nll3) <= 1e-9 * max(abs(nll3), 1.0)
    assert np.allclose(grad2, grad5[[0, 1]], rtol=1e-9, atol=1e-9)
    events = simulate(rng, 0.35, 0.05, 1.0, 0.01, 1.1, m0=4.0, b=1.0, T=1095.0)
    times = [e[0] for e in events]
    mags = [e[1] for e in events]
    fit = etas.fit(times, mags, t1=times[-1], m0=4.0, fit_days=times[-1], seed=3, fixed=fixed)
    assert fit is not None
    for key, val in fixed.items():
        assert math.isclose(fit["params"][key], val, rel_tol=1e-12)
        assert fit["se"][key] is None
    assert all(math.isfinite(v) for k, v in fit["se"].items() if v is not None)


def test_fit_needs_enough_events():
    assert etas.fit([1.0, 2.0], [4.1, 4.2], t1=3.0) is None
