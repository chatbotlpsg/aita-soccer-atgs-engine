"""Chronological walk-forward validation with feature ablation (A..E) and per-lane calibration.

A  player npxG/90 x minutes (direct baseline, no team model)
B  team attack/defense model x player share x minutes
C  B + recent scoring / underlying form covariates (fitted in calibration)
D  C + goalkeeper effect on conversion (+ confirmed-lineup minutes in late stage)
E  D + penalty pathway + tactical role covariates
Every fold fits ONLY on data before its cutoff; calibrators use only earlier folds.
The final ``holdout_fraction`` of folds is reported separately as untouched test.
No historical market prices are available here -> market benchmark reported UNAVAILABLE.
"""

from __future__ import annotations

import math
from dataclasses import replace

import numpy as np
import pandas as pd

from .calibration import Calibrator, brier, cluster_bootstrap_diff, ece, log_loss
from .config import EngineConfig
from .errors import DataBlockedError
from .historical import HistoricalData
from .lineup_intelligence import LineupState
from .minutes_model import minutes_distribution
from .monte_carlo import PlayerSpec, TeamSpec, analytic_team
from .pipeline import _last_keeper, default_squad, fit_bundle
from .player_scoring import player_match_frame
from .recent_form import form_covariates, form_features
from .schemas import StartStatus
from .tactical_matchup import matchup_features

VARIANTS = ("A", "B", "C", "D", "E")
COVS = {
    "A": [], "B": [],
    "C": ["form_goals90_l5", "form_npxg90_l5", "form_streak", "form_gmx_l5"],
    "D": ["form_goals90_l5", "form_npxg90_l5", "form_streak", "form_gmx_l5"],
    "E": ["form_goals90_l5", "form_npxg90_l5", "form_streak", "form_gmx_l5", "role_FORWARD", "role_WINGER", "role_ATT_MID"],
}


def _fresh(players: list[PlayerSpec]) -> list[PlayerSpec]:
    return [replace(p) for p in players]


def walk_forward(hist: HistoricalData, cfg: EngineConfig, *, stage: str = "late", max_folds: int | None = None,
                 progress=None, min_train_days: int | None = None, fold_days: int | None = None
                 ) -> tuple[pd.DataFrame, dict]:
    vc = dict(cfg.model["validation"])
    if min_train_days is not None:
        vc["min_train_days"] = min_train_days
    if fold_days is not None:
        vc["fold_days"] = fold_days
    pmf = player_match_frame(hist)
    m = hist.matches
    t0, t1 = m["kickoff_utc"].min(), m["kickoff_utc"].max()
    cut = t0 + pd.Timedelta(days=vc["min_train_days"])
    step = pd.Timedelta(days=vc["fold_days"])
    cutoffs = []
    while cut <= t1:
        cutoffs.append(cut)
        cut += step
    if max_folds:
        cutoffs = cutoffs[:max_folds]
    if not cutoffs:
        raise DataBlockedError("Not enough history for a walk-forward fold")
    records = []
    outcomes = pmf.set_index(["match_id", "player_id"])["goals"].to_dict()
    by_match = {mid: g for mid, g in pmf.groupby("match_id")}
    for fi, c in enumerate(cutoffs):
        test = m[(m["kickoff_utc"] >= c) & (m["kickoff_utc"] < c + step)]
        if test.empty:
            continue
        try:
            b = fit_bundle(hist, c, cfg, pmf=pmf)
        except DataBlockedError:
            continue
        if progress:
            progress(fi, len(cutoffs), c)
        for _, fx in test.iterrows():
            for team, opp, home in ((fx["home_team_id"], fx["away_team_id"], True),
                                    (fx["away_team_id"], fx["home_team_id"], False)):
                if not (b.team.known(team) and b.team.known(opp)):
                    continue
                if stage == "late":
                    g = by_match.get(fx["match_id"])
                    if g is None:
                        continue
                    st = g[g["started"] & (g["team_id"] == team)]
                    squad = [(str(r.player_id), str(r.player_id), getattr(r, "position", None))
                             for r in st.itertuples()]
                    lineup = LineupState(status={pid: StartStatus.CONFIRMED_STARTER for pid, _, _ in squad})
                else:
                    squad = default_squad(b, team)
                    lineup = LineupState()
                if "is_goalkeeper" in pmf.columns:
                    gks = set(pmf.loc[pmf["is_goalkeeper"].fillna(False).astype(bool), "player_id"])
                    squad = [s for s in squad if s[0] not in gks]
                if not squad:
                    continue
                lam_xg, sd, _ = b.team.predict(fx["competition"], team, opp, home)
                k_rating, _ = b.keepers.get(_last_keeper(b, opp))
                lam_b = lam_xg * b.conversion.multiplier(None)
                lam_d = lam_xg * b.conversion.multiplier(k_rating)
                base = []
                for pid, _, _pos in squad:
                    md = minutes_distribution(b.pmf, b.team_matches, pid, team, c, lineup.status.get(pid, StartStatus.PROJECTED),
                                              lookback=cfg.model["minutes"]["lookback_appearances"],
                                              prior_weight=cfg.model["minutes"]["prior_weight"])
                    s, s_sd, _ = b.shares.get(pid)
                    base.append(PlayerSpec(pid, s, s_sd, md, b.penalties.conversion(pid)))
                prio = b.penalties.takers.get(team, [])
                rB = analytic_team(TeamSpec(team, lam_b, sd, 0.0, [], _fresh(base)))
                rD = analytic_team(TeamSpec(team, lam_d, sd, 0.0, [], _fresh(base)))
                rE = analytic_team(TeamSpec(team, lam_d, sd, b.penalties.rate(team), prio, _fresh(base),
                                            pk_conv_residual=b.penalties.league_conv))
                for p, (pid, _, pos) in zip(base, squad, strict=True):
                    x90 = b.shares.npxg90.get(pid, 0.0)
                    pA = sum(w * (-math.expm1(-x90 * mm / 90.0)) for w, _, mm in p.minutes.scenarios if mm > 0)
                    ff = form_covariates(form_features(b.pmf, pid, c))
                    tf, _ = matchup_features(pos, {})
                    y = int(outcomes.get((fx["match_id"], pid), 0) > 0)
                    records.append({
                        "fold": fi, "cutoff": c, "match_id": fx["match_id"], "lane": fx["competition"],
                        "team_id": team, "player_id": pid, "y": y, "p_participate": p.minutes.p_participate,
                        "p_A": pA, "p_B": rB[pid].p_analytic, "p_C": rB[pid].p_analytic,
                        "p_D": rD[pid].p_analytic, "p_E": rE[pid].p_analytic, **ff, **tf,
                    })
    df = pd.DataFrame(records)
    if df.empty:
        raise DataBlockedError("walk-forward produced no forecast rows")
    _calibrate_expanding(df, cfg)
    return df, report(df, cfg)


def _calibrate_expanding(df: pd.DataFrame, cfg: EngineConfig) -> None:
    cc = cfg.model["calibration"]
    for v in VARIANTS:
        df[f"pc_{v}"] = np.nan
    for f in sorted(df["fold"].unique()):
        past = df[df["fold"] < f]
        cur = df["fold"] == f
        for v in VARIANTS:
            cal = Calibrator(COVS[v])
            if len(past):
                cal.fit(past[f"p_{v}"], past["y"], past["lane"], {c: past[c].to_numpy() for c in COVS[v]},
                        lane_l2=cc["lane_pooling_l2"])
            cd = df.loc[cur]
            df.loc[cur, f"pc_{v}"] = cal.predict(cd[f"p_{v}"], cd["lane"], {c: cd[c].to_numpy() for c in COVS[v]})


def report(df: pd.DataFrame, cfg: EngineConfig) -> dict:
    vc = cfg.model["validation"]
    folds = sorted(df["fold"].unique())
    n_hold = max(1, int(round(len(folds) * vc["holdout_fraction"])))
    hold_folds = set(folds[-n_hold:])
    out: dict = {"n_rows": int(len(df)), "n_matches": int(df["match_id"].nunique()), "n_folds": len(folds),
                 "holdout_folds": sorted(int(f) for f in hold_folds), "base_rate": float(df["y"].mean()),
                 "market_benchmark": "UNAVAILABLE (no historical player-market prices ingested)", "segments": {}}
    for seg_name, seg in (("development", df[~df["fold"].isin(hold_folds)]), ("holdout", df[df["fold"].isin(hold_folds)])):
        if seg.empty:
            continue
        sr: dict = {"n": int(len(seg)), "n_matches": int(seg["match_id"].nunique()), "variants": {}, "by_lane": {}}
        for v in VARIANTS:
            sr["variants"][v] = {
                "brier_raw": brier(seg[f"p_{v}"], seg["y"]), "logloss_raw": log_loss(seg[f"p_{v}"], seg["y"]),
                "brier_cal": brier(seg[f"pc_{v}"], seg["y"]), "logloss_cal": log_loss(seg[f"pc_{v}"], seg["y"]),
                "ece_cal": ece(seg[f"pc_{v}"], seg["y"]), "mean_p_cal": float(seg[f"pc_{v}"].mean()),
            }
            if v != "A":
                sr["variants"][v]["paired_brier_vs_A_cal"] = cluster_bootstrap_diff(
                    seg["pc_A"], seg[f"pc_{v}"], seg["y"], seg["match_id"], reps=vc["bootstrap_reps"],
                    seed=cfg.seed)  # positive = variant improves on A
        for lane, g in seg.groupby("lane"):
            sr["by_lane"][lane] = {v: {"n": int(len(g)), "brier_cal": brier(g[f"pc_{v}"], g["y"])} for v in VARIANTS}
        # streak / form value test: does C beat B after npxG & minutes?
        sr["form_increment_C_vs_B"] = cluster_bootstrap_diff(seg["pc_B"], seg["pc_C"], seg["y"], seg["match_id"],
                                                             reps=vc["bootstrap_reps"], seed=cfg.seed)
        out["segments"][seg_name] = sr
    return out
