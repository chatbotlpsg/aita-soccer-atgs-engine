"""Penalty responsibility and conversion (Layer 3).

lambda_i_pk(z) = team_pk_rate * P(i is the highest-priority taker on the pitch at the attempt) * conv_i
Attempt time ~ Uniform(0, 90); priority from historical attempt shares (or official/verified
intelligence override). Penalty goals are removed from the non-penalty input (no double count).
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

T_GRID = np.arange(0.5, 90.0, 1.0)  # minute mid-points


@dataclass
class PenaltyModel:
    team_rate: dict[str, float]
    league_rate: float
    league_conv: float
    takers: dict[str, list[str]]           # team -> priority list
    conv: dict[str, float]
    flags: list[str] = field(default_factory=list)

    def rate(self, team_id: str) -> float:
        return self.team_rate.get(team_id, self.league_rate)

    def conversion(self, player_id: str) -> float:
        return float(np.clip(self.conv.get(player_id, self.league_conv), 0.0, 1.0))


def fit_penalties(pmf: pd.DataFrame, matches: pd.DataFrame, cutoff: pd.Timestamp, *,
                  team_prior_matches: float = 20.0, conv_prior_attempts: float = 20.0,
                  lookback_days: int = 730) -> PenaltyModel:
    m = matches[(matches["kickoff_utc"] < cutoff) & (matches["kickoff_utc"] >= cutoff - pd.Timedelta(days=lookback_days))]
    flags = []
    if "home_pk_att" not in m.columns or m["home_pk_att"].isna().all():
        return PenaltyModel({}, 0.0, 0.0, {}, {}, ["PENALTY_DATA_UNAVAILABLE"])
    att = pd.concat([
        pd.DataFrame({"team_id": m["home_team_id"], "att": m["home_pk_att"]}),
        pd.DataFrame({"team_id": m["away_team_id"], "att": m["away_pk_att"]}),
    ]).dropna()
    league_rate = float(att["att"].mean()) if len(att) else 0.0
    g = att.groupby("team_id")["att"].agg(["sum", "count"])
    team_rate = ((g["sum"] + team_prior_matches * league_rate) / (g["count"] + team_prior_matches)).to_dict()
    d = pmf[(pmf["kickoff_utc"] < cutoff) & (pmf["kickoff_utc"] >= cutoff - pd.Timedelta(days=lookback_days))]
    takers: dict[str, list[str]] = {}
    conv: dict[str, float] = {}
    if "pk_att" in d.columns and d["pk_att"].notna().any():
        pk = d.groupby(["team_id", "player_id"])[["pk_att", "pk_goals"]].sum()
        tot_att = float(pk["pk_att"].sum())
        league_conv = float(pk["pk_goals"].sum() / tot_att) if tot_att > 0 else 0.0
        for team, sub in pk.groupby(level=0):
            sub = sub[sub["pk_att"] > 0].sort_values("pk_att", ascending=False)
            takers[team] = [p for _, p in sub.index]
        pp = d.groupby("player_id")[["pk_att", "pk_goals"]].sum()
        conv = ((pp["pk_goals"] + conv_prior_attempts * league_conv) / (pp["pk_att"] + conv_prior_attempts)).to_dict()
        flags.append("TAKER_ORDER_FROM_HISTORICAL_ATTEMPTS")
    else:
        league_conv = 0.0
        flags.append("PENALTY_TAKER_DATA_UNAVAILABLE")
    return PenaltyModel(team_rate, league_rate, league_conv, takers, conv, flags)


def taker_time_share(priority: list[str], p_on: dict[str, np.ndarray], player_id: str,
                     own_on: np.ndarray | None = None) -> float:
    """Fraction of uniformly-timed attempts that player takes, given others' on-pitch probability curves.

    own_on: the player's own on-pitch indicator/probability curve (scenario-specific); defaults to p_on."""
    if player_id not in priority:
        return 0.0
    mine = own_on if own_on is not None else p_on.get(player_id, np.zeros_like(T_GRID))
    block = np.ones_like(T_GRID)
    for q in priority:
        if q == player_id:
            break
        block *= 1.0 - p_on.get(q, np.zeros_like(T_GRID))
    return float(np.mean(mine * block))
