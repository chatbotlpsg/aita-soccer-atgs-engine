"""Competition baselines and cross-league (UCL) strength linkage report.

Ratings are shared across a club's competitions; league-level attack/defense offsets are
identified only from cross-league fixtures (UCL). Thin linkage is flagged and keeps the
UCL lane research-only. No raw domestic xG is compared across leagues.
"""

from __future__ import annotations

import math

from .team_strength import TeamModel


def competition_report(model: TeamModel) -> dict:
    return {
        "baselines_goals_per_team_match": {c: math.exp(model.baseline(c)) for c in model.competitions},
        "home_effect_multiplier": math.exp(model.home_effect),
        "league_attack_offsets": {lg: model.league_attack(lg) for lg in model.leagues},
        "league_defense_offsets": {lg: model.league_defense(lg) for lg in model.leagues},
        "flags": list(model.flags),
        "cross_league_identified": bool(model.leagues) and not any(
            f.startswith("CROSS_LEAGUE_LINKAGE_THIN") for f in model.flags),
    }
