"""Out-of-sample calibration and probability scoring.

Calibrator: logistic on [logit(p_raw), covariates...] fitted on PAST predictions only.
Lane-specific coefficients are partially pooled (L2 toward the pooled fit). Isotonic is
only allowed with >= isotonic_min_n observations. Raw and calibrated p are both kept.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
from scipy.optimize import minimize

EPS = 1e-15


def logit(p: np.ndarray) -> np.ndarray:
    p = np.clip(np.asarray(p, float), 1e-6, 1 - 1e-6)
    return np.log(p / (1 - p))


def brier(p, y) -> float:
    p, y = np.asarray(p, float), np.asarray(y, float)
    return float(np.mean((p - y) ** 2))


def log_loss(p, y, eps: float = EPS) -> float:
    p = np.clip(np.asarray(p, float), eps, 1 - eps)
    y = np.asarray(y, float)
    return float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))


def reliability_table(p, y, bins: int = 10) -> list[dict]:
    p, y = np.asarray(p, float), np.asarray(y, float)
    edges = np.linspace(0, 1, bins + 1)
    out = []
    for lo, hi in zip(edges[:-1], edges[1:], strict=True):
        m = (p >= lo) & ((p < hi) if hi < 1 else (p <= hi))
        if m.sum() == 0:
            continue
        out.append({"bin": f"{lo:.1f}-{hi:.1f}", "n": int(m.sum()), "mean_p": float(p[m].mean()),
                    "obs_rate": float(y[m].mean())})
    return out


def ece(p, y, bins: int = 10) -> float:
    tab = reliability_table(p, y, bins)
    n = sum(r["n"] for r in tab)
    return float(sum(r["n"] * abs(r["mean_p"] - r["obs_rate"]) for r in tab) / n) if n else float("nan")


def calibration_slope_intercept(p, y, iters: int = 50) -> dict:
    """Unpenalized logistic recalibration y ~ a + b*logit(p) (Newton). Perfect calibration: a=0, b=1.

    Also returns calibration-in-the-large (intercept with slope fixed at 1)."""
    x, y = logit(p), np.asarray(y, float)
    out = {"n": int(len(y)), "slope": float("nan"), "intercept": float("nan"), "citl": float("nan")}
    if len(y) < 30 or y.min() == y.max():
        return out
    X = np.column_stack([np.ones_like(x), x])
    b = np.array([0.0, 1.0])
    for _ in range(iters):
        q = 1 / (1 + np.exp(-(X @ b)))
        H = X.T @ (X * (q * (1 - q))[:, None]) + 1e-9 * np.eye(2)
        step = np.linalg.solve(H, X.T @ (y - q))
        b = b + step
        if np.max(np.abs(step)) < 1e-10:
            break
    a = 0.0
    for _ in range(iters):
        q = 1 / (1 + np.exp(-(x + a)))
        step = float(np.sum(y - q) / max(np.sum(q * (1 - q)), 1e-12))
        a += step
        if abs(step) < 1e-12:
            break
    out.update(intercept=float(b[0]), slope=float(b[1]), citl=float(a))
    return out


def cluster_bootstrap_diff(p_a, p_b, y, clusters, reps: int = 500, seed: int = 0, metric=brier) -> dict:
    """Paired metric difference (metric(a) - metric(b)); resampling whole matches (clusters)."""
    p_a, p_b, y = np.asarray(p_a, float), np.asarray(p_b, float), np.asarray(y, float)
    cl = np.asarray(clusters)
    uniq, inv = np.unique(cl, return_inverse=True)
    groups = [np.where(inv == g)[0] for g in range(len(uniq))]
    rng = np.random.default_rng(seed)
    point = metric(p_a, y) - metric(p_b, y)
    diffs = []
    for _ in range(reps):
        pick = rng.integers(0, len(groups), size=len(groups))
        idx = np.concatenate([groups[g] for g in pick])
        diffs.append(metric(p_a[idx], y[idx]) - metric(p_b[idx], y[idx]))
    lo, hi = np.quantile(diffs, [0.025, 0.975])
    return {"diff": float(point), "ci95": [float(lo), float(hi)], "n_clusters": len(groups), "n": len(y)}


def _fit_logistic(X: np.ndarray, y: np.ndarray, prior: np.ndarray, l2: np.ndarray) -> np.ndarray:
    def f(b):
        z = X @ b
        p = 1 / (1 + np.exp(-z))
        nll = -np.sum(y * np.log(np.clip(p, EPS, 1)) + (1 - y) * np.log(np.clip(1 - p, EPS, 1)))
        nll += 0.5 * np.sum(l2 * (b - prior) ** 2)
        g = X.T @ (p - y) + l2 * (b - prior)
        return nll, g

    return minimize(f, prior.copy(), jac=True, method="L-BFGS-B").x


@dataclass
class Calibrator:
    covariates: list[str]
    pooled: np.ndarray | None = None
    by_lane: dict[str, np.ndarray] = field(default_factory=dict)
    n_fit: int = 0
    method: str = "logistic"
    flags: list[str] = field(default_factory=list)

    def _X(self, p_raw, cov: dict[str, np.ndarray] | None) -> np.ndarray:
        cols = [np.ones(len(p_raw)), logit(p_raw)]
        for c in self.covariates:
            cols.append(np.asarray((cov or {}).get(c, np.zeros(len(p_raw))), float))
        return np.column_stack(cols)

    def fit(self, p_raw, y, lanes, cov: dict | None = None, lane_l2: float = 5.0, min_n: int = 200) -> Calibrator:
        p_raw, y = np.asarray(p_raw, float), np.asarray(y, float)
        lanes = np.asarray(lanes)
        if len(y) < min_n or y.sum() < 10:
            self.flags.append(f"CALIBRATION_INSUFFICIENT_N:{len(y)}")
            self.method = "none"
            return self
        X = self._X(p_raw, cov)
        k = X.shape[1]
        prior = np.zeros(k)
        prior[1] = 1.0  # identity map as weak prior
        self.pooled = _fit_logistic(X, y, prior, np.full(k, 1e-3))
        for lane in np.unique(lanes):
            m = lanes == lane
            if m.sum() >= min_n // 2:
                self.by_lane[str(lane)] = _fit_logistic(X[m], y[m], self.pooled, np.full(k, lane_l2))
        self.n_fit = int(len(y))
        return self

    def predict(self, p_raw, lanes, cov: dict | None = None) -> np.ndarray:
        p_raw = np.asarray(p_raw, float)
        if self.method == "none" or self.pooled is None:
            return p_raw.copy()
        X = self._X(p_raw, cov)
        out = np.empty(len(p_raw))
        for i, lane in enumerate(np.asarray(lanes)):
            b = self.by_lane.get(str(lane), self.pooled)
            out[i] = 1 / (1 + math.exp(-float(X[i] @ b)))
        # a player who cannot participate cannot score: keep exact zeros
        out[p_raw <= 0] = 0.0
        return out
