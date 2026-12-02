"""Goalkeeper shot-stopping rating and its (fitted) effect on goal conversion.

rating_k = sum(PSxG_faced - goals_conceded) / (sum(SoT_faced) + prior)  (goals prevented per SoT, shrunk)
The effect on scoring is NOT hand-set: ``fit_conversion`` estimates
    np_goals ~ Poisson( exp( log(np_xg) + c + gamma * opp_keeper_rating ) )
on historical team-matches before the cutoff. If PSxG data are unavailable the
keeper effect is reported unavailable and contributes nothing.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
import pandas as pd
from scipy.optimize import minimize

from .historical import HistoricalData


@dataclass
class KeeperRatings:
    ratings: dict[str, float]
    sot_faced: dict[str, float]
    available: bool
    flags: list[str] = field(default_factory=list)

    def get(self, keeper_id: str | None) -> tuple[float | None, list[str]]:
        if not self.available:
            return None, ["GK_DATA_UNAVAILABLE"]
        if keeper_id is None:
            return None, ["GK_UNKNOWN"]
        if keeper_id not in self.ratings:
            return 0.0, ["GK_UNRATED_PRIOR_MEAN"]  # prior mean = 0 goals prevented, high uncertainty
        flags = ["GK_SPARSE"] if self.sot_faced.get(keeper_id, 0) < 30 else []
        return self.ratings[keeper_id], flags


def keeper_ratings(hist: HistoricalData, cutoff: pd.Timestamp, prior_sot: float = 100.0) -> KeeperRatings:
    a = hist.as_of(cutoff).appearances
    need = {"is_goalkeeper", "sot_faced", "psxg_faced", "goals_conceded"}
    if not need.issubset(a.columns) or a[list(need)].dropna().empty:
        return KeeperRatings({}, {}, False, ["GK_DATA_UNAVAILABLE"])
    g = a[a["is_goalkeeper"].fillna(False).astype(bool)].dropna(subset=["sot_faced", "psxg_faced", "goals_conceded"])
    agg = g.groupby("player_id")[["sot_faced", "psxg_faced", "goals_conceded"]].sum()
    r = (agg["psxg_faced"] - agg["goals_conceded"]) / (agg["sot_faced"] + prior_sot)
    return KeeperRatings(r.to_dict(), agg["sot_faced"].to_dict(), True)


def starting_keeper_map(hist: HistoricalData) -> dict[tuple[str, str], str]:
    """(match_id, team_id) -> starting goalkeeper player_id (historical)."""
    a = hist.appearances
    if "is_goalkeeper" not in a.columns:
        return {}
    s = a[a["started"] & a["is_goalkeeper"].fillna(False).astype(bool)].drop_duplicates(["match_id", "team_id"])
    return {(str(m), str(t)): str(p) for m, t, p in zip(s["match_id"], s["team_id"], s["player_id"], strict=True)}


@dataclass
class ConversionModel:
    c: float
    gamma: float | None
    n: int
    flags: list[str]

    def multiplier(self, opp_keeper_rating: float | None) -> float:
        g = self.gamma if (self.gamma is not None and opp_keeper_rating is not None) else 0.0
        return math.exp(self.c + g * (opp_keeper_rating or 0.0))


def fit_conversion(hist: HistoricalData, cutoff: pd.Timestamp, kr: KeeperRatings | None,
                   l2: float = 1.0) -> ConversionModel:
    """Fit np-goal conversion relative to npxG, optionally with the opposing keeper rating.

    Keeper ratings used as covariates are themselves computed with data before ``cutoff``
    (slight in-sample reuse is flagged; walk-forward evaluation remains out-of-sample)."""
    h = hist.as_of(cutoff)
    m = h.matches
    need = ["home_np_xg", "away_np_xg", "home_pk_goals", "away_pk_goals"]
    if any(c not in m.columns for c in need) or m[need].isna().any().any() or len(m) < 30:
        return ConversionModel(0.0, None, 0, ["CONVERSION_UNFITTED"])
    rows = []
    for side, opp in (("home", "away"), ("away", "home")):
        y = (m[f"{side}_goals"] - m[f"{side}_pk_goals"]
             - (m[f"{side}_own_goals_for"] if f"{side}_own_goals_for" in m.columns else 0)).clip(lower=0)
        xg = m[f"{side}_np_xg"].astype(float)
        k = [None] * len(m)
        if kr is not None and kr.available:
            km = starting_keeper_map(h)
            k = [kr.ratings.get(km.get((str(mid), str(t)), "")) for mid, t in
                 zip(m["match_id"], m[f"{opp}_team_id"], strict=True)]
        rows.append(pd.DataFrame({"y": y.to_numpy(float), "xg": xg.to_numpy(), "k": k}))
    d = pd.concat(rows, ignore_index=True)
    d = d[d["xg"] > 0]
    use_k = d["k"].notna().mean() > 0.5
    flags = ["GK_RATING_IN_SAMPLE_REUSE"] if use_k else ["GK_EFFECT_UNFITTED"]
    kk = d["k"].astype(float).fillna(0.0).to_numpy() if use_k else np.zeros(len(d))
    off = np.log(d["xg"].to_numpy())
    y = d["y"].to_numpy()

    def f(b: np.ndarray) -> tuple[float, np.ndarray]:
        eta = off + b[0] + b[1] * kk
        mu = np.exp(eta)
        nll = float(np.sum(mu - y * eta)) + 0.5 * l2 * b[1] ** 2
        g = np.array([np.sum(mu - y), np.sum((mu - y) * kk) + l2 * b[1]])
        return nll, g

    res = minimize(f, np.zeros(2), jac=True, method="L-BFGS-B")
    return ConversionModel(float(res.x[0]), float(res.x[1]) if use_k else None, len(d), flags)
