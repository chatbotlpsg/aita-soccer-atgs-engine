"""Expected-minutes / participation distribution (as-of, shrunk empirical).

Scenario list z = (weight, started, minutes); no-participation scenario carries
minutes 0 and contributes zero scoring probability. Confirmed lineup information
overrides projections (starters still carry minutes uncertainty).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from .schemas import StartStatus

START_BINS = [0, 30, 46, 61, 71, 81, 200]
SUB_BINS = [0, 11, 21, 31, 46, 200]


@dataclass
class MinutesDist:
    scenarios: list[tuple[float, bool, float]]
    p_start: float
    p_participate: float
    expected_minutes: float
    flags: list[str] = field(default_factory=list)

    def to_json(self) -> str:
        return json.dumps([[round(w, 6), s, round(m, 2)] for w, s, m in self.scenarios])

    def p_on_pitch(self, t_grid: np.ndarray) -> np.ndarray:
        """P(player on pitch at match minute t) - starters [0, m], subs [90-m, 90]."""
        out = np.zeros_like(t_grid, dtype=float)
        for w, started, m in self.scenarios:
            if m <= 0:
                continue
            if started:
                out += w * (t_grid < m)
            else:
                out += w * (t_grid >= 90.0 - m)
        return out


def _binned(values: np.ndarray, prior_values: np.ndarray, prior_weight: float, bins: list[int]) -> list[tuple[float, float]]:
    """Weighted histogram of player values blended with a pooled prior; returns [(prob, mean_minutes)]."""
    out = []
    pv = np.asarray(prior_values, float)
    v = np.asarray(values, float)
    n_p = len(pv)
    for lo, hi in zip(bins[:-1], bins[1:], strict=True):
        own = v[(v >= lo) & (v < hi)]
        pri = pv[(pv >= lo) & (pv < hi)]
        w_own = len(own)
        w_pri = prior_weight * (len(pri) / n_p) if n_p else 0.0
        w = w_own + w_pri
        if w <= 0:
            continue
        mean_parts = []
        if w_own:
            mean_parts.append((w_own, own.mean()))
        if w_pri and len(pri):
            mean_parts.append((w_pri, pri.mean()))
        mm = sum(a * b for a, b in mean_parts) / sum(a for a, _ in mean_parts)
        out.append((w, min(float(mm), 120.0)))
    tot = sum(w for w, _ in out)
    return [(w / tot, m) for w, m in out] if tot else []


def minutes_distribution(pmf: pd.DataFrame, team_matches: pd.DataFrame, player_id: str, team_id: str,
                         cutoff: pd.Timestamp, status: StartStatus = StartStatus.PROJECTED, *,
                         lookback: int = 10, prior_weight: float = 3.0, cache: dict | None = None) -> MinutesDist:
    """``cache`` (optional, built by pipeline.FeatureCache) holds pre-cutoff pooled minute arrays and
    per-team frames so repeated calls in one fold avoid re-filtering the full table."""
    flags: list[str] = []
    if status == StartStatus.CONFIRMED_OUT:
        return MinutesDist([(1.0, False, 0.0)], 0.0, 0.0, 0.0, ["CONFIRMED_OUT"])
    if cache is not None:
        tm = cache["team_recent"](team_id, lookback)
        d = cache["team_window"](team_id, lookback)
        pooled_start, pooled_sub = cache["pooled_start"], cache["pooled_sub"]
    else:
        tm = team_matches[(team_matches["team_id"] == team_id) & (team_matches["kickoff_utc"] < cutoff)]
        tm = tm.sort_values(["kickoff_utc", "match_id"], kind="mergesort").tail(lookback)
        d = pmf[(pmf["team_id"] == team_id) & (pmf["match_id"].isin(set(tm["match_id"])))]
        pre = pmf[(pmf["kickoff_utc"] < cutoff) & (pmf["minutes"] > 0)]
        pooled_start = pre.loc[pre["started"], "minutes"].to_numpy()[-5000:]
        pooled_sub = pre.loc[~pre["started"], "minutes"].to_numpy()[-5000:]
    team_ids = set(tm["match_id"])
    own = d[d["player_id"] == player_id]
    if len(own):
        first = own["kickoff_utc"].min()
        n_den = int((tm["kickoff_utc"] >= first).sum())
        flags.append("ROSTER_WINDOW_FROM_FIRST_APPEARANCE")
    else:
        n_den = 0
        flags.append("NO_RECENT_APPEARANCES")
    starts = int(own["started"].sum())
    subs = int(((~own["started"]) & (own["minutes"] > 0)).sum())
    # pooled base rates estimated from players appearing for this team in the window (no fixed constants)
    if len(d) and team_ids:
        n_players = d["player_id"].nunique()
        tot_starts = int(d["started"].sum())
        tot_subs = int(((~d["started"]) & (d["minutes"] > 0)).sum())
        base_start = float(np.clip(tot_starts / max(len(team_ids) * n_players, 1), 0.02, 0.98))
        base_sub = float(np.clip(tot_subs / max(len(team_ids) * n_players - tot_starts, 1), 0.02, 0.98))
    else:
        base_start, base_sub = 0.5, 0.5  # uninformative; row flagged and blocked downstream
        flags.append("MINUTES_PRIOR_UNINFORMATIVE")
    p_start_proj = (starts + prior_weight * base_start) / (n_den + prior_weight)
    p_sub_ns = (subs + prior_weight * base_sub) / (max(n_den - starts, 0) + prior_weight)

    if status == StartStatus.CONFIRMED_STARTER:
        p_start, p_sub = 1.0, 0.0
    elif status == StartStatus.CONFIRMED_BENCH:
        p_start, p_sub = 0.0, p_sub_ns
        flags.append("BENCH_SUB_PROB_FROM_APPEARANCES_ONLY")
    else:
        p_start, p_sub = p_start_proj, p_sub_ns
        flags.append("LINEUP_UNCONFIRMED")

    st_vals = own.loc[own["started"], "minutes"].to_numpy()
    sb_vals = own.loc[~own["started"] & (own["minutes"] > 0), "minutes"].to_numpy()
    st_bins = _binned(st_vals, pooled_start, prior_weight, START_BINS) or [(1.0, 80.0)]
    sb_bins = _binned(sb_vals, pooled_sub, prior_weight, SUB_BINS) or [(1.0, 20.0)]
    scen: list[tuple[float, bool, float]] = []
    if p_start > 0:
        scen += [(p_start * w, True, m) for w, m in st_bins]
    p_sub_total = (1.0 - p_start) * p_sub
    if p_sub_total > 0:
        scen += [(p_sub_total * w, False, m) for w, m in sb_bins]
    p_none = max(0.0, 1.0 - p_start - p_sub_total)
    if p_none > 1e-12:
        scen.append((p_none, False, 0.0))
    tot = sum(w for w, _, _ in scen)
    scen = [(w / tot, s, m) for w, s, m in scen]
    p_part = sum(w for w, _, m in scen if m > 0)
    exp_min = sum(w * m for w, _, m in scen)
    return MinutesDist(scen, p_start, p_part, exp_min, flags)


def team_match_table(matches: pd.DataFrame) -> pd.DataFrame:
    h = matches[["match_id", "kickoff_utc", "home_team_id"]].rename(columns={"home_team_id": "team_id"})
    a = matches[["match_id", "kickoff_utc", "away_team_id"]].rename(columns={"away_team_id": "team_id"})
    return pd.concat([h, a], ignore_index=True)
