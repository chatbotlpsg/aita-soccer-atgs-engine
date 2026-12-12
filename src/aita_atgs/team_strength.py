"""Layer 1 - team non-penalty scoring model (fitted, never hand-set).

log(lambda_team_np) = mu[competition] + H*home + A[team] - D[opp]
                      + 1{cross-league row} * (LA[league(team)] - LD[league(opp)]) + beta^T X

* A, D: ridge-penalised (partial pooling to 0) -> identifiable ratings. Positive D = stronger defense.
* mu, H: unpenalised. LA/LD (league-level attack/defense offsets) are only identified by
  cross-league (UCL) rows; they are penalised and flagged if linkage is thin.
* Quasi-Poisson likelihood (works for non-negative continuous targets such as npxG).
* Exponential time decay weights; parameter covariance from penalised Fisher information.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
import pandas as pd
from scipy.optimize import minimize

from .errors import DataBlockedError
from .historical import HistoricalData, team_match_long


@dataclass
class TeamModel:
    teams: list[str]
    competitions: list[str]
    leagues: list[str]
    covariates: list[str]
    params: np.ndarray
    cov: np.ndarray
    cutoff: pd.Timestamp
    n_obs: int
    team_matches: dict[str, int]
    team_league: dict[str, str]
    target: str
    flags: list[str] = field(default_factory=list)
    _ix: dict = field(default_factory=dict)

    # ---- parameter access -------------------------------------------------
    def _slot(self, kind: str, key: str) -> int | None:
        return self._ix.get((kind, key))

    def attack(self, team: str) -> float:
        i = self._slot("A", team)
        return float(self.params[i]) if i is not None else 0.0

    def defense(self, team: str) -> float:
        i = self._slot("D", team)
        return float(self.params[i]) if i is not None else 0.0

    def league_attack(self, league: str) -> float:
        i = self._slot("LA", league)
        return float(self.params[i]) if i is not None else 0.0

    def league_defense(self, league: str) -> float:
        i = self._slot("LD", league)
        return float(self.params[i]) if i is not None else 0.0

    @property
    def home_effect(self) -> float:
        return float(self.params[self._ix[("H", "")]])

    def baseline(self, competition: str) -> float:
        i = self._slot("MU", competition)
        if i is None:
            raise DataBlockedError(f"No fitted baseline for competition {competition}")
        return float(self.params[i])

    def known(self, team: str) -> bool:
        return team in self.team_matches

    def dsi(self, team: str, cross_league: bool) -> float:
        """Opponent-adjusted defensive strength (log-scale; higher = stronger)."""
        d = self.defense(team)
        if cross_league:
            d += self.league_defense(self.team_league.get(team, "UNMAPPED"))
        return d

    # ---- prediction -------------------------------------------------------
    def design_row(self, competition: str, team: str, opp: str, home: bool, x: dict | None = None) -> np.ndarray:
        v = np.zeros(len(self.params))
        if ("MU", competition) not in self._ix:  # fail closed: no history for this competition in the fitted data
            raise DataBlockedError(f"No historical data for competition {competition} in the fitted team model")
        v[self._ix[("MU", competition)]] = 1.0
        v[self._ix[("H", "")]] = 1.0 if home else 0.0
        if (i := self._slot("A", team)) is not None:
            v[i] = 1.0
        if (i := self._slot("D", opp)) is not None:
            v[i] = -1.0
        if _is_cross(competition, team, opp, self.team_league):
            if (i := self._slot("LA", self.team_league.get(team, "UNMAPPED"))) is not None:
                v[i] += 1.0
            if (i := self._slot("LD", self.team_league.get(opp, "UNMAPPED"))) is not None:
                v[i] -= 1.0
        for c in self.covariates:
            val = (x or {}).get(c)
            if val is None or (isinstance(val, float) and math.isnan(val)):
                continue  # covariate unavailable -> contributes 0 (centered), flagged by caller
            v[self._ix[("B", c)]] = float(val)
        return v

    def predict(self, competition: str, team: str, opp: str, home: bool, x: dict | None = None
                ) -> tuple[float, float, list[str]]:
        """Return (lambda_team_np, sd of log-lambda, flags)."""
        flags = []
        for t in (team, opp):
            if not self.known(t):
                flags.append(f"TEAM_UNRATED:{t}")
            elif self.team_matches[t] < 5:
                flags.append(f"TEAM_SPARSE:{t}")
        if _is_cross(competition, team, opp, self.team_league):
            for t in (team, opp):
                if self.team_league.get(t, "UNMAPPED") not in self.leagues:
                    flags.append(f"LEAGUE_UNLINKED:{t}")
        v = self.design_row(competition, team, opp, home, x)
        eta = float(v @ self.params)
        sd = float(math.sqrt(max(0.0, v @ self.cov @ v)))
        return math.exp(eta), sd, flags


def _is_cross(competition: str, team: str, opp: str, team_league: dict) -> bool:
    lt, lo = team_league.get(team), team_league.get(opp)
    return competition == "UCL" or (lt is not None and lo is not None and lt != lo)


def fit_team_model(
    hist: HistoricalData,
    cutoff: pd.Timestamp,
    *,
    target: str = "np_xg",
    l2_ad: float = 2.0,
    l2_league: float = 4.0,
    l2_beta: float = 1.0,
    half_life_days: float | None = 365.0,
    covariates: list[str] | None = None,
    covariate_frame: pd.DataFrame | None = None,
) -> TeamModel:
    """Fit on matches strictly before ``cutoff``."""
    h = hist.as_of(cutoff)
    if len(h.matches) < 20:
        raise DataBlockedError(f"Only {len(h.matches)} historical matches before cutoff; team model blocked")
    df = team_match_long(h.matches, target)
    covariates = list(covariates or [])
    if covariates:
        if covariate_frame is None:
            raise DataBlockedError("covariates requested without covariate_frame")
        df = df.merge(covariate_frame[["match_id", "team_id", *covariates]], on=["match_id", "team_id"], how="left")
    teams = sorted(set(df["team_id"]) | set(df["opp_id"]))
    comps = sorted(df["competition"].unique())
    tl = h.team_league
    df["cross"] = [
        _is_cross(c, t, o, tl) for c, t, o in zip(df["competition"], df["team_id"], df["opp_id"], strict=True)
    ]
    leagues = sorted({tl.get(t, "UNMAPPED") for t in teams}) if df["cross"].any() else []

    ix: dict = {}
    k = 0
    for c in comps:
        ix[("MU", c)] = k
        k += 1
    ix[("H", "")] = k
    k += 1
    for t in teams:
        ix[("A", t)] = k
        k += 1
    for t in teams:
        ix[("D", t)] = k
        k += 1
    for lg in leagues:
        ix[("LA", lg)] = k
        k += 1
    for lg in leagues:
        ix[("LD", lg)] = k
        k += 1
    for c in covariates:
        ix[("B", c)] = k
        k += 1

    n = len(df)
    X = np.zeros((n, k))
    ci = df["competition"].map(lambda c: ix[("MU", c)]).to_numpy()
    X[np.arange(n), ci] = 1.0
    X[:, ix[("H", "")]] = df["home"].to_numpy(dtype=float)
    X[np.arange(n), df["team_id"].map(lambda t: ix[("A", t)]).to_numpy()] = 1.0
    X[np.arange(n), df["opp_id"].map(lambda t: ix[("D", t)]).to_numpy()] = -1.0
    cross = df["cross"].to_numpy()
    for r in np.where(cross)[0]:
        X[r, ix[("LA", tl.get(df["team_id"].iat[r], "UNMAPPED"))]] += 1.0
        X[r, ix[("LD", tl.get(df["opp_id"].iat[r], "UNMAPPED"))]] -= 1.0
    for c in covariates:
        col = df[c].astype(float).fillna(0.0).to_numpy()
        X[:, ix[("B", c)]] = col
    y = df["y"].to_numpy(dtype=float)
    if (y < 0).any() or not np.isfinite(y).all():
        raise DataBlockedError("team target contains negative or non-finite values")

    if half_life_days:
        age = (cutoff - df["kickoff_utc"]).dt.total_seconds().to_numpy() / 86400.0
        w = np.power(0.5, age / float(half_life_days))
    else:
        w = np.ones(n)

    pen = np.zeros(k)
    for (kind, _), j in ix.items():
        if kind in ("A", "D"):
            pen[j] = l2_ad
        elif kind in ("LA", "LD"):
            pen[j] = l2_league
        elif kind == "B":
            pen[j] = l2_beta

    x0 = np.zeros(k)
    ybar = max(1e-6, float(np.average(y, weights=w)))
    for c in comps:
        x0[ix[("MU", c)]] = math.log(ybar)

    def f(beta: np.ndarray) -> tuple[float, np.ndarray]:
        eta = np.clip(X @ beta, -20, 20)
        mu = np.exp(eta)
        nll = float(np.sum(w * (mu - y * eta))) + 0.5 * float(np.sum(pen * beta * beta))
        grad = X.T @ (w * (mu - y)) + pen * beta
        return nll, grad

    res = minimize(f, x0, jac=True, method="L-BFGS-B", options={"maxiter": 5000, "gtol": 1e-8})
    flags = []
    if not res.success:
        flags.append(f"OPTIMIZER_WARNING:{res.message}")
    beta = res.x
    mu = np.exp(np.clip(X @ beta, -20, 20))
    # quasi-Poisson dispersion
    dof = max(1, n - k)
    phi = float(np.sum(w * (y - mu) ** 2 / np.maximum(mu, 1e-9)) / np.sum(w) * n / dof)
    H = X.T @ (X * (w * mu)[:, None]) + np.diag(pen)
    try:
        cov = np.linalg.inv(H) * max(phi, 1e-6)
    except np.linalg.LinAlgError:
        cov = np.linalg.pinv(H) * max(phi, 1e-6)
        flags.append("COVARIANCE_PSEUDOINVERSE")
    counts = pd.concat([df["team_id"], df["opp_id"]]).value_counts() // 2
    team_matches = {t: int(counts.get(t, 0)) for t in teams}
    n_cross = int(cross.sum() // 2)
    if leagues and n_cross < 30:
        flags.append(f"CROSS_LEAGUE_LINKAGE_THIN:n_cross_matches={n_cross}")
    if "UNMAPPED" in leagues:
        flags.append("TEAM_LEAGUE_UNMAPPED_PRESENT")
    return TeamModel(teams, comps, leagues, covariates, beta, cov, cutoff, n, team_matches, dict(tl), target, flags, ix)


def dsi_display(model: TeamModel, teams_in_competition: list[str], team: str, cross_league: bool = False) -> float | None:
    """Descriptive 0-100 percentile of the opponent-adjusted DSI within a competition.

    Display only - never used as a model adjustment (spec section 1)."""
    vals = sorted(model.dsi(t, cross_league) for t in teams_in_competition if model.known(t))
    if not vals or not model.known(team):
        return None
    d = model.dsi(team, cross_league)
    below = sum(v < d for v in vals)
    equal = sum(v == d for v in vals)
    return 100.0 * (below + 0.5 * equal) / len(vals)
