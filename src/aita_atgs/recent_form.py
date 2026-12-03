"""Recent scoring and underlying form (as-of). Raw streaks are REPORTED separately from
underlying xG; whether they add predictive value is tested via walk-forward ablation
(calibration covariates), never assumed (no hot-hand or rebound multipliers)."""

from __future__ import annotations

import math

import pandas as pd


def form_features(pmf: pd.DataFrame, player_id: str, cutoff: pd.Timestamp,
                  windows: tuple[int, ...] = (3, 5, 10), team_model=None) -> dict:
    d = pmf[(pmf["player_id"] == player_id) & (pmf["kickoff_utc"] < cutoff) & (pmf["minutes"] > 0)]
    d = d.sort_values(["kickoff_utc", "match_id"], kind="mergesort")
    out: dict = {"n_apps": int(len(d))}
    has_xg = "np_xg" in d.columns and d["np_xg"].notna().all() and len(d) > 0
    for n in windows:
        t = d.tail(n)
        out[f"goals_last{n}"] = float(t["goals"].sum()) if len(t) else None
        out[f"npxg_last{n}"] = float(t["np_xg"].sum()) if has_xg and len(t) else None
        out[f"minutes_last{n}"] = float(t["minutes"].sum()) if len(t) else None
        out[f"starts_last{n}"] = int(t["started"].sum()) if len(t) else None
        for c in ("shots", "shots_on_target", "big_chances"):
            if c in t.columns and len(t) and t[c].notna().all():
                out[f"{c}_last{n}"] = float(t[c].sum())
    streak = 0
    for g in reversed(d["goals"].tolist()):
        if g > 0:
            streak += 1
        else:
            break
    out["scoring_streak_apps"] = streak
    if has_xg and len(d):
        out["goals_minus_npxg_last5"] = float(d.tail(5)["np_goals"].sum() - d.tail(5)["np_xg"].sum())
        season_start = cutoff - pd.Timedelta(days=330)
        s = d[d["kickoff_utc"] >= season_start]
        out["goals_minus_npxg_season"] = float(s["np_goals"].sum() - s["np_xg"].sum()) if len(s) else None
        if team_model is not None:
            # opponent-adjusted npxG: undo opponent defensive suppression (stronger D => more credit)
            adj = [x * math.exp(team_model.defense(o)) for x, o in zip(d.tail(5)["np_xg"], d.tail(5)["opp_id"], strict=True)]
            out["opp_adj_npxg_last5"] = float(sum(adj))
    return out


def form_covariates(f: dict) -> dict:
    """Numeric per-90 covariates offered to the (fitted) calibration layer for ablation."""
    mins5 = f.get("minutes_last5") or 0.0
    def per90(v):
        return ((v / mins5 * 90.0) if (v is not None and mins5 > 0) else 0.0)
    return {
        "form_goals90_l5": per90(f.get("goals_last5")),
        "form_npxg90_l5": per90(f.get("npxg_last5")),
        "form_streak": float(min(f.get("scoring_streak_apps", 0), 5)),
        "form_gmx_l5": float(f.get("goals_minus_npxg_last5") or 0.0),
    }
