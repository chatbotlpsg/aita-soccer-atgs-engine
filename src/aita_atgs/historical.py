"""Canonical historical data contract + as-of filtering.

All adapters (StatsBomb open data, licensed providers, owner CSV exports) must
produce these tables. Required columns missing -> DataBlockedError. Optional
columns missing -> explicit availability flag False (never imputed).
"""

from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

from .errors import DataBlockedError

MATCH_REQUIRED = [
    "match_id", "lane", "competition", "season", "kickoff_utc",
    "home_team_id", "away_team_id", "home_goals", "away_goals",
]
MATCH_OPTIONAL = [
    "home_np_xg", "away_np_xg", "home_pk_att", "away_pk_att", "home_pk_goals", "away_pk_goals",
    "home_own_goals_for", "away_own_goals_for", "home_shots", "away_shots",
    "home_big_chances", "away_big_chances", "home_set_piece_xg", "away_set_piece_xg",
    "home_counter_xg", "away_counter_xg", "source", "source_kind",
]
APP_REQUIRED = ["match_id", "player_id", "team_id", "started", "minutes", "goals"]
APP_OPTIONAL = [
    "player_name", "position", "role", "pk_att", "pk_goals", "np_xg", "shots", "shots_on_target",
    "box_shots", "big_chances", "is_goalkeeper", "sot_faced", "psxg_faced", "goals_conceded",
    "sub_on_minute", "sub_off_minute",
]


@dataclass
class HistoricalData:
    matches: pd.DataFrame
    appearances: pd.DataFrame
    team_league: dict[str, str] = field(default_factory=dict)  # team_id -> domestic lane/league code
    availability: dict[str, bool] = field(default_factory=dict)
    source_kind: str = "REAL"

    def as_of(self, cutoff: pd.Timestamp) -> HistoricalData:
        """Strictly-before-cutoff view (no lookahead)."""
        m = self.matches[self.matches["kickoff_utc"] < cutoff]
        a = self.appearances[self.appearances["match_id"].isin(m["match_id"])]
        return HistoricalData(m.copy(), a.copy(), dict(self.team_league), dict(self.availability), self.source_kind)


def validate(matches: pd.DataFrame, appearances: pd.DataFrame, team_league: dict | None = None,
             source_kind: str = "REAL") -> HistoricalData:
    miss_m = [c for c in MATCH_REQUIRED if c not in matches.columns]
    miss_a = [c for c in APP_REQUIRED if c not in appearances.columns]
    if miss_m or miss_a:
        raise DataBlockedError(f"Historical data missing required columns: matches={miss_m} appearances={miss_a}")
    m = matches.copy()
    a = appearances.copy()
    m["kickoff_utc"] = pd.to_datetime(m["kickoff_utc"], utc=True)
    if m["match_id"].duplicated().any():
        raise DataBlockedError("Duplicate match_id in matches table")
    if a.duplicated(["match_id", "player_id"]).any():
        raise DataBlockedError("Duplicate (match_id, player_id) in appearances table")
    orphan = set(a["match_id"]) - set(m["match_id"])
    if orphan:
        raise DataBlockedError(f"{len(orphan)} appearance rows reference unknown matches")
    a["started"] = a["started"].astype(bool)
    a["minutes"] = pd.to_numeric(a["minutes"], errors="raise").clip(lower=0)
    if (a["minutes"] > 130).any():
        raise DataBlockedError("minutes > 130 found")
    avail = {c: bool(c in m.columns and m[c].notna().any()) for c in MATCH_OPTIONAL}
    avail.update({c: bool(c in a.columns and a[c].notna().any()) for c in APP_OPTIONAL})
    # Goals consistency: player goals per team must not exceed team goals (own goals are residual)
    if "goals" in a.columns:
        g = a.groupby(["match_id", "team_id"])["goals"].sum()
        tg = pd.concat([
            m.set_index(["match_id", "home_team_id"])["home_goals"].rename_axis(["match_id", "team_id"]),
            m.set_index(["match_id", "away_team_id"])["away_goals"].rename_axis(["match_id", "team_id"]),
        ])
        j = g.to_frame("pg").join(tg.rename("tg"), how="left")
        bad = j[j["pg"] > j["tg"]]
        if len(bad):
            raise DataBlockedError(f"{len(bad)} team-matches where player goals exceed team goals")
    m = m.sort_values(["kickoff_utc", "match_id"], kind="mergesort").reset_index(drop=True)
    return HistoricalData(m, a, dict(team_league or {}), avail, source_kind)


def team_match_long(m: pd.DataFrame, target: str) -> pd.DataFrame:
    """One row per (match, team) with scoring target, opponent and venue."""
    cols = {
        "np_xg": ("home_np_xg", "away_np_xg"),
        "np_goals": (None, None),
    }
    if target not in cols:
        raise ValueError(f"unknown team target {target}")
    rows = []
    for side, opp_side, home in (("home", "away", 1), ("away", "home", 0)):
        df = pd.DataFrame({
            "match_id": m["match_id"],
            "competition": m["competition"],
            "lane": m["lane"],
            "kickoff_utc": m["kickoff_utc"],
            "team_id": m[f"{side}_team_id"],
            "opp_id": m[f"{opp_side}_team_id"],
            "home": home,
            "goals": m[f"{side}_goals"],
        })
        if target == "np_xg":
            if f"{side}_np_xg" not in m.columns or m[f"{side}_np_xg"].isna().any():
                raise DataBlockedError("team target np_xg requested but match np_xg missing")
            df["y"] = m[f"{side}_np_xg"].astype(float)
        else:
            if f"{side}_pk_goals" not in m.columns:
                raise DataBlockedError("team target np_goals requires pk_goals to remove penalties")
            pk = m[f"{side}_pk_goals"]
            # own goals credited FOR this side are a residual, removed when known
            ogf = m[f"{side}_own_goals_for"] if f"{side}_own_goals_for" in m.columns else 0
            df["y"] = (m[f"{side}_goals"] - pk - ogf).clip(lower=0).astype(float)
        for extra in ("pk_att", "pk_goals"):
            c = f"{side}_{extra}"
            df[extra] = m[c] if c in m.columns else pd.NA
        rows.append(df)
    return pd.concat(rows, ignore_index=True)
