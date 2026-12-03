"""AITA Defensive Strength Index (DSI).

The model-facing DSI is the opponent-adjusted defense rating D (+ league offset for
cross-league fixtures) from the fitted team model (higher = stronger defense).
This module adds the descriptive defensive profile (as-of, venue and recency splits)
that explains *why* a rating moved. Descriptive stats are NOT additional model
multipliers (avoids double counting what the rating already contains).
"""

from __future__ import annotations

import pandas as pd

from .historical import HistoricalData
from .team_strength import TeamModel, dsi_display


def defensive_profile(hist: HistoricalData, team_id: str, cutoff: pd.Timestamp) -> dict:
    h = hist.as_of(cutoff)
    m = h.matches
    rows = []
    for side, opp in (("home", "away"), ("away", "home")):
        sel = m[m[f"{side}_team_id"] == team_id]
        if sel.empty:
            continue
        d = pd.DataFrame({
            "kickoff_utc": sel["kickoff_utc"],
            "venue": side,
            "ga": sel[f"{opp}_goals"],
            "npxga": sel.get(f"{opp}_np_xg"),
            "shots_against": sel.get(f"{opp}_shots"),
            "big_chances_against": sel.get(f"{opp}_big_chances"),
            "set_piece_xga": sel.get(f"{opp}_set_piece_xg"),
            "counter_xga": sel.get(f"{opp}_counter_xg"),
        })
        rows.append(d)
    out: dict = {"team_id": team_id, "as_of": cutoff.isoformat(), "n_matches": 0}
    if not rows:
        out["available"] = False
        return out
    d = pd.concat(rows).sort_values("kickoff_utc", kind="mergesort")
    out["available"] = True
    out["n_matches"] = int(len(d))

    def mean(col: str, frame: pd.DataFrame) -> float | None:
        if col not in frame or frame[col].isna().all():
            return None
        return float(frame[col].astype(float).mean())

    out["ga_per_match"] = mean("ga", d)
    out["npxga_per_match"] = mean("npxga", d)
    out["shots_against_per_match"] = mean("shots_against", d)
    out["big_chances_against_per_match"] = mean("big_chances_against", d)
    out["clean_sheet_rate"] = float((d["ga"] == 0).mean())
    if out["npxga_per_match"] is not None and out["shots_against_per_match"]:
        out["xga_per_shot"] = out["npxga_per_match"] / out["shots_against_per_match"]
    else:
        out["xga_per_shot"] = None
    for n in (5, 10):
        out[f"npxga_last{n}"] = mean("npxga", d.tail(n))
        out[f"ga_last{n}"] = mean("ga", d.tail(n))
    for v in ("home", "away"):
        out[f"npxga_{v}"] = mean("npxga", d[d["venue"] == v])
    out["set_piece_xga_per_match"] = mean("set_piece_xga", d)
    out["counter_xga_per_match"] = mean("counter_xga", d)
    return out


def dsi_record(model: TeamModel, hist: HistoricalData, team_id: str, competition: str,
               cutoff: pd.Timestamp, cross_league: bool) -> dict:
    comp_teams = sorted(
        set(hist.matches.loc[hist.matches["competition"] == competition, "home_team_id"])
        | set(hist.matches.loc[hist.matches["competition"] == competition, "away_team_id"])
    )
    return {
        "dsi": model.dsi(team_id, cross_league) if model.known(team_id) else None,
        "dsi_display_0_100": dsi_display(model, comp_teams, team_id, cross_league),
        "profile": defensive_profile(hist, team_id, cutoff),
    }
