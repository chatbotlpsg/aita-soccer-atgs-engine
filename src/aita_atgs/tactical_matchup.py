"""Tactical matchup features (role x opponent vulnerability).

Produces candidate covariates with availability flags. No hand-set multipliers: features
enter the forecast only through coefficients fitted in walk-forward calibration (model E).
Set-piece / transition xGA splits usually require licensed event data; when absent the
features are explicitly unavailable.
"""

from __future__ import annotations

from .player_scoring import role_group


def matchup_features(position: str | None, opp_profile: dict) -> tuple[dict, dict]:
    rg = role_group(position)
    feats: dict = {f"role_{r}": 1.0 if rg == r else 0.0 for r in ("FORWARD", "WINGER", "ATT_MID", "MID", "DEF")}
    avail = {"role": rg != "UNKNOWN"}
    npxga = opp_profile.get("npxga_per_match")
    sp = opp_profile.get("set_piece_xga_per_match")
    ct = opp_profile.get("counter_xga_per_match")
    if npxga and sp is not None:
        feats["opp_set_piece_xga_share"] = sp / npxga
        avail["opp_set_piece_xga_share"] = True
    else:
        avail["opp_set_piece_xga_share"] = False
    if npxga and ct is not None:
        feats["opp_counter_xga_share"] = ct / npxga
        avail["opp_counter_xga_share"] = True
    else:
        avail["opp_counter_xga_share"] = False
    return feats, avail
