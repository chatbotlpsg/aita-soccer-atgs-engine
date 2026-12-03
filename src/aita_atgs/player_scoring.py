"""Layer 2 - player share of team non-penalty scoring expectation.

s_i = player's share of team npxG *while on the pitch* (per-90 basis), empirical-Bayes
shrunk toward the role-group mean share estimated from data before the cutoff:

    s_i = (npxG_i + k * s_role) / (onpitch_team_npxG_i + k),
    onpitch_team_npxG_i ~= sum_m team_npxG_m * minutes_im / 90   (APPROX_ONPITCH flag)
    k = prior_minutes/90 * mean team npxG per match

lambda_i_np(z) = lambda_team_np * conv * s_i * minutes_i(z)/90 ; minutes enter once only.
If player npxG is unavailable, np goals replace npxG and the row is flagged.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from .historical import HistoricalData

ROLE_GROUPS = {
    "ST": "FORWARD", "CF": "FORWARD", "F": "FORWARD", "FW": "FORWARD", "SS": "FORWARD", "FALSE9": "FORWARD",
    "LW": "WINGER", "RW": "WINGER", "LM": "WINGER", "RM": "WINGER", "W": "WINGER",
    "AM": "ATT_MID", "CAM": "ATT_MID", "LAM": "ATT_MID", "RAM": "ATT_MID",
    "CM": "MID", "LCM": "MID", "RCM": "MID", "M": "MID", "DM": "MID", "CDM": "MID", "MF": "MID",
    "CB": "DEF", "LCB": "DEF", "RCB": "DEF", "LB": "DEF", "RB": "DEF", "LWB": "DEF", "RWB": "DEF", "D": "DEF", "DF": "DEF",
    "GK": "GK", "G": "GK",
}


def role_group(position: str | None) -> str:
    if position is None or (isinstance(position, float) and np.isnan(position)):
        return "UNKNOWN"
    p = str(position).upper().replace(" ", "").replace("-", "")
    return ROLE_GROUPS.get(p, "UNKNOWN")


def player_match_frame(hist: HistoricalData) -> pd.DataFrame:
    """Appearances joined with match context (team npxG, opponent, kickoff)."""
    m = hist.matches
    a = hist.appearances.copy()
    home = m[["match_id", "home_team_id", "away_team_id", "kickoff_utc", "competition", "lane"]].copy()
    a = a.merge(home, on="match_id", how="left")
    a["is_home"] = a["team_id"] == a["home_team_id"]
    a["opp_id"] = np.where(a["is_home"], a["away_team_id"], a["home_team_id"])
    if "home_np_xg" in m.columns:
        x = m.set_index("match_id")
        a["team_np_xg"] = np.where(a["is_home"], a["match_id"].map(x["home_np_xg"]), a["match_id"].map(x["away_np_xg"]))
    else:
        a["team_np_xg"] = np.nan
    a["team_goals"] = np.where(
        a["is_home"], a["match_id"].map(m.set_index("match_id")["home_goals"]),
        a["match_id"].map(m.set_index("match_id")["away_goals"]))
    if "pk_goals" not in a.columns:
        a["pk_goals"] = np.nan
    a["np_goals"] = a["goals"] - a["pk_goals"].fillna(0)
    a["role_group"] = [role_group(p) for p in (a["position"] if "position" in a.columns else [None] * len(a))]
    return a.sort_values(["kickoff_utc", "match_id"], kind="mergesort").reset_index(drop=True)


@dataclass
class ShareModel:
    shares: dict[str, float]
    share_sd: dict[str, float]
    minutes: dict[str, float]
    role: dict[str, str]
    role_mean: dict[str, float]
    npxg90: dict[str, float]
    basis: str  # "np_xg" | "np_goals"
    flags: list[str] = field(default_factory=list)

    def get(self, player_id: str, role: str | None = None) -> tuple[float, float, list[str]]:
        if player_id in self.shares:
            fl = ["SHARE_SPARSE"] if self.minutes.get(player_id, 0) < 450 else []
            return self.shares[player_id], self.share_sd[player_id], fl
        r = role or "UNKNOWN"
        prior = self.role_mean.get(r, self.role_mean.get("UNKNOWN", 0.0))
        return prior, max(prior, 0.02), ["SHARE_NO_HISTORY_ROLE_PRIOR"]


def fit_shares(pmf: pd.DataFrame, cutoff: pd.Timestamp, *, prior_minutes: float = 900.0,
               max_share: float = 0.6, lookback_days: int = 730) -> ShareModel:
    d = pmf[(pmf["kickoff_utc"] < cutoff) & (pmf["kickoff_utc"] >= cutoff - pd.Timedelta(days=lookback_days))]
    d = d[d["minutes"] > 0]
    flags = ["APPROX_ONPITCH_TEAM_XG", "SHRINKAGE_HYPERPARAMETER_UNVALIDATED"]
    use_xg = "np_xg" in d.columns and d["np_xg"].notna().mean() > 0.95 and d["team_np_xg"].notna().mean() > 0.95
    if use_xg:
        num_col, team_col, basis = "np_xg", "team_np_xg", "np_xg"
    else:
        num_col, team_col, basis = "np_goals", "team_goals", "np_goals"
        flags.append("SHARE_BASIS_NP_GOALS_FALLBACK")
    d = d.assign(_num=d[num_col].astype(float).fillna(0.0),
                 _onp=d[team_col].astype(float).fillna(0.0) * d["minutes"] / 90.0)
    g = d.groupby("player_id").agg(num=("_num", "sum"), onp=("_onp", "sum"), minutes=("minutes", "sum"),
                                    role=("role_group", lambda s: s.mode().iat[0] if len(s.mode()) else "UNKNOWN"))
    if g.empty:
        return ShareModel({}, {}, {}, {}, {"UNKNOWN": 0.0}, {}, basis, flags + ["NO_PLAYER_HISTORY"])
    team_pm = float(d.groupby("match_id")[team_col].first().astype(float).mean()) if len(d) else 1.0
    k = prior_minutes / 90.0 * max(team_pm, 1e-6)
    role_mean = (g.groupby("role")["num"].sum() / g.groupby("role")["onp"].sum().clip(lower=1e-9)).to_dict()
    role_mean["UNKNOWN"] = float(g["num"].sum() / max(g["onp"].sum(), 1e-9))
    prior = g["role"].map(lambda r: role_mean.get(r, role_mean["UNKNOWN"]))
    s = ((g["num"] + k * prior) / (g["onp"] + k)).clip(lower=0.0, upper=max_share)
    # approximate posterior sd (Gamma-Poisson style): s / sqrt(effective team-xG exposure in units of 1 goal)
    sd = s / np.sqrt(np.maximum(g["onp"] + k, 1e-6) * np.maximum(s, 1e-6) + 1.0)
    npxg90 = (g["num"] / g["minutes"].clip(lower=1) * 90.0).to_dict()
    return ShareModel(s.to_dict(), sd.to_dict(), g["minutes"].to_dict(), g["role"].to_dict(), role_mean,
                      npxg90, basis, flags)


def finishing_residual(pmf: pd.DataFrame, cutoff: pd.Timestamp, prior_shots: float = 150.0) -> dict[str, float]:
    """Shrunk (np goals - npxG) per shot; a candidate calibration feature only (never a fixed multiplier)."""
    d = pmf[pmf["kickoff_utc"] < cutoff]
    if "np_xg" not in d.columns or "shots" not in d.columns:
        return {}
    g = d.groupby("player_id").agg(g=("np_goals", "sum"), x=("np_xg", "sum"), s=("shots", "sum"))
    return ((g["g"] - g["x"]) / (g["s"] + prior_shots)).to_dict()
