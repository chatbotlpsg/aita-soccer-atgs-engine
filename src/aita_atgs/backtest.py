"""Chronological walk-forward validation with feature ablation (A..E) and per-lane calibration.

A  player npxG/90 x minutes (direct baseline, no team model)
B  team attack/defense model x player share x minutes
C  B + recent scoring / underlying form covariates (fitted in calibration)
D  C + goalkeeper effect on conversion (+ confirmed-lineup minutes in late stage)
E  D + penalty pathway + tactical role covariates
Phase 4 champion ablations (counterfactual removal inside the SAME fitted fold model, not refits):
  E_nodef     opponent defensive rating set to league average (D_opp = 0)
  E_noatt     own attacking rating set to league average (A_team = 0)
  E_roleshare player share replaced by the pre-cutoff role-mean share (no individual share)
  D           = E without the penalty pathway
Calibrations: Eplain (no covariates, champion), Erole (tactical role covariates only).
Every fold fits ONLY on data before its cutoff; calibrators use only earlier folds.
The final ``holdout_fraction`` of folds is reported separately as untouched test.
No historical market prices are available here -> market benchmark reported UNAVAILABLE.
"""

from __future__ import annotations

import math
from dataclasses import replace

import numpy as np
import pandas as pd

from .calibration import (
    Calibrator,
    brier,
    calibration_slope_intercept,
    cluster_bootstrap_diff,
    ece,
    log_loss,
    reliability_table,
)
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
ROLE_COVS = ["role_FORWARD", "role_WINGER", "role_ATT_MID"]
# extra calibrations: name -> (raw probability column, covariates)
EXTRA_CALS = {"Eplain": ("p_E", []), "Erole": ("p_E", ROLE_COVS)}
CHAMPION_RAW, CHAMPION_CAL = "p_E", "pc_Eplain"
ABLATIONS = {"no_defense": "p_E_nodef", "no_attack": "p_E_noatt", "no_player_share": "p_E_roleshare",
             "no_penalties": "p_D"}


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
    has_gk = "is_goalkeeper" in pmf.columns
    for fi, c in enumerate(cutoffs):
        test = m[(m["kickoff_utc"] >= c) & (m["kickoff_utc"] < c + step)]
        if test.empty:
            continue
        # projected-stage goalkeeper exclusion may only use pre-cutoff history (no future positions)
        past = pmf[pmf["kickoff_utc"] < c]
        gks_past = set(past.loc[past["is_goalkeeper"].fillna(False).astype(bool), "player_id"]) if has_gk else set()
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
                    # confirmed lineup (announced pre-kickoff) carries the starting keeper's designation
                    gks = set(st.loc[st["is_goalkeeper"].fillna(False).astype(bool), "player_id"]) if has_gk else set()
                    squad = [(str(r.player_id), str(r.player_id), getattr(r, "position", None))
                             for r in st.itertuples()]
                    lineup = LineupState(status={pid: StartStatus.CONFIRMED_STARTER for pid, _, _ in squad})
                else:
                    squad = default_squad(b, team)
                    lineup = LineupState()
                    gks = gks_past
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
                                              prior_weight=cfg.model["minutes"]["prior_weight"],
                                              cache=b.cache.minutes_cache())
                    s, s_sd, _ = b.shares.get(pid)
                    base.append(PlayerSpec(pid, s, s_sd, md, b.penalties.conversion(pid)))
                prio = b.penalties.takers.get(team, [])
                rB = analytic_team(TeamSpec(team, lam_b, sd, 0.0, [], _fresh(base)))
                rD = analytic_team(TeamSpec(team, lam_d, sd, 0.0, [], _fresh(base)))
                pk = {"pk_conv_residual": b.penalties.league_conv}
                rE = analytic_team(TeamSpec(team, lam_d, sd, b.penalties.rate(team), prio, _fresh(base), **pk))
                lam_nodef = lam_d * math.exp(b.team.defense(opp))
                lam_noatt = lam_d * math.exp(-b.team.attack(team))
                rNoDef = analytic_team(TeamSpec(team, lam_nodef, sd, b.penalties.rate(team), prio, _fresh(base), **pk))
                rNoAtt = analytic_team(TeamSpec(team, lam_noatt, sd, b.penalties.rate(team), prio, _fresh(base), **pk))
                role_base = []
                for p in base:
                    rm = b.shares.role_mean.get(b.shares.role.get(p.player_id, "UNKNOWN"),
                                                b.shares.role_mean.get("UNKNOWN", 0.0))
                    role_base.append(replace(p, share=rm))
                rRole = analytic_team(TeamSpec(team, lam_d, sd, b.penalties.rate(team), prio, role_base, **pk))
                for p, (pid, _, pos) in zip(base, squad, strict=True):
                    x90 = b.shares.npxg90.get(pid, 0.0)
                    pA = sum(w * (-math.expm1(-x90 * mm / 90.0)) for w, _, mm in p.minutes.scenarios if mm > 0)
                    ff = form_covariates(form_features(b.cache.player(pid), pid, c))
                    tf, _ = matchup_features(pos, {})
                    y = int(outcomes.get((fx["match_id"], pid), 0) > 0)
                    records.append({
                        "fold": fi, "cutoff": c, "match_id": fx["match_id"], "lane": fx["competition"],
                        "team_id": team, "player_id": pid, "y": y, "p_participate": p.minutes.p_participate,
                        "p_A": pA, "p_B": rB[pid].p_analytic, "p_C": rB[pid].p_analytic,
                        "p_D": rD[pid].p_analytic, "p_E": rE[pid].p_analytic,
                        "p_E_nodef": rNoDef[pid].p_analytic, "p_E_noatt": rNoAtt[pid].p_analytic,
                        "p_E_roleshare": rRole[pid].p_analytic, "stage": stage,
                        "start_status": lineup.status.get(pid, StartStatus.PROJECTED).value, **ff, **tf,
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
    for name, (col, covs) in EXTRA_CALS.items():
        df[f"pc_{name}"] = np.nan
        for f in sorted(df["fold"].unique()):
            past = df[df["fold"] < f]
            cur = df["fold"] == f
            cal = Calibrator(covs)
            if len(past):
                cal.fit(past[col], past["y"], past["lane"], {c: past[c].to_numpy() for c in covs},
                        lane_l2=cc["lane_pooling_l2"])
            cd = df.loc[cur]
            df.loc[cur, f"pc_{name}"] = cal.predict(cd[col], cd["lane"], {c: cd[c].to_numpy() for c in covs})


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


HIGH_P_THRESHOLDS = (0.30, 0.45)


def _metrics(p, y) -> dict:
    p, y = np.asarray(p, float), np.asarray(y, float)
    if len(y) == 0:
        return {"n": 0}
    return {"n": int(len(y)), "brier": brier(p, y), "logloss": log_loss(p, y), "mean_p": float(p.mean()),
            "obs_rate": float(y.mean()), "ece": ece(p, y), **{k: v for k, v in calibration_slope_intercept(p, y).items()
                                                              if k != "n"}}


def champion_report(df: pd.DataFrame, cfg: EngineConfig, *, sources: list[str] | None = None,
                    holdouts: dict | None = None, descriptive_only: bool = False) -> dict:
    """Phase 4 validation of the frozen research champion (Model E structural).

    Per competition: counts, Brier, log loss, calibration slope/intercept, reliability buckets.
    High-probability segments reported separately. Ablation increments are match-clustered paired
    bootstrap differences (positive = full champion better than the ablated version)."""
    from .governance import assert_no_market_only, consumed_holdout_overlap

    assert_no_market_only(df, "champion_report")
    vc = cfg.model["validation"]
    reps, seed = vc["bootstrap_reps"], cfg.seed
    folds = sorted(df["fold"].unique())
    n_hold = max(1, int(round(len(folds) * vc["holdout_fraction"])))
    hold_folds = set(folds[-n_hold:])
    overlap = consumed_holdout_overlap(df, holdouts or {}, sources or [])
    out: dict = {
        "champion": "MODEL_E (structural; form/tactical adjustments disabled)",
        "champion_raw": CHAMPION_RAW, "champion_calibrated": CHAMPION_CAL,
        "stage": sorted(df["stage"].unique().tolist()) if "stage" in df else None,
        "descriptive_only": bool(descriptive_only or overlap),
        "consumed_holdouts_overlapping": overlap,
        "market_benchmark": "UNAVAILABLE (no historical player-market prices ingested)",
        "segments": {},
    }
    if overlap:
        out["warning"] = ("HOLDOUT_ALREADY_CONSUMED: results are descriptive only and must not be used for "
                          "model selection, tuning or promotion")
    for seg_name, seg in (("development", df[~df["fold"].isin(hold_folds)]), ("holdout", df[df["fold"].isin(hold_folds)]),
                          ("all", df)):
        if seg.empty:
            continue
        sr: dict = {"n": int(len(seg)), "n_matches": int(seg["match_id"].nunique()), "by_lane": {}, "pooled": {}}
        for lane, g in [("ALL", seg), *sorted(seg.groupby("lane"), key=lambda kv: kv[0])]:
            lr: dict = {}
            for col in (CHAMPION_RAW, CHAMPION_CAL):
                lr[col] = _metrics(g[col], g["y"])
                lr[col]["reliability"] = reliability_table(g[col], g["y"])
                lr[col]["high_probability"] = {
                    f"p>={t:.2f}": _metrics(g.loc[g[col] >= t, col], g.loc[g[col] >= t, "y"]) for t in HIGH_P_THRESHOLDS}
            inc = {}
            for name, col in ABLATIONS.items():
                inc[name] = cluster_bootstrap_diff(g[col], g[CHAMPION_RAW], g["y"], g["match_id"], reps=reps, seed=seed)
                inc[name]["logloss"] = cluster_bootstrap_diff(g[col], g[CHAMPION_RAW], g["y"], g["match_id"], reps=reps,
                                                              seed=seed, metric=log_loss)
            inc["tactical_role_calibration"] = cluster_bootstrap_diff(g["pc_Eplain"], g["pc_Erole"], g["y"],
                                                                      g["match_id"], reps=reps, seed=seed)
            inc["form_vs_plain_calibration"] = cluster_bootstrap_diff(g["pc_Eplain"], g["pc_E"], g["y"],
                                                                      g["match_id"], reps=reps, seed=seed)
            lr["increments_positive_means_component_helps"] = inc
            (sr["pooled"] if lane == "ALL" else sr["by_lane"].setdefault(lane, {})).update(lr)
        out["segments"][seg_name] = sr
    return out


def leakage_audit(hist: HistoricalData, cfg: EngineConfig, *, stage: str = "late", max_folds: int = 2,
                  min_train_days: int | None = None, fold_days: int | None = None, seed: int = 0) -> dict:
    """Feature-timing audit: scramble every outcome/performance field at or after the last audited
    fold's cutoff (keeping schedule, starters and positions, which are known pre-kickoff for a
    confirmed lineup) and verify that the audited fold's RAW probabilities do not change."""
    df0, _ = walk_forward(hist, cfg, stage=stage, max_folds=max_folds, min_train_days=min_train_days,
                          fold_days=fold_days)
    f = int(df0["fold"].max())
    cutoff = pd.Timestamp(df0.loc[df0["fold"] == f, "cutoff"].iat[0])
    rng = np.random.default_rng(seed)
    m, a = hist.matches.copy(), hist.appearances.copy()
    fut = m["kickoff_utc"] >= cutoff
    fut_ids = set(m.loc[fut, "match_id"])
    keep = {"match_id", "lane", "competition", "season", "kickoff_utc", "home_team_id", "away_team_id", "source",
            "source_kind", "player_id", "team_id", "player_name", "started", "position", "is_goalkeeper"}
    for frame, sel in ((m, fut), (a, a["match_id"].isin(fut_ids))):
        for col in frame.columns:
            if col in keep or not pd.api.types.is_numeric_dtype(frame[col]):
                continue
            vals = frame.loc[sel, col]
            if pd.api.types.is_bool_dtype(frame[col]):
                frame.loc[sel, col] = rng.random(int(sel.sum())) < 0.5
            elif pd.api.types.is_integer_dtype(frame[col]):
                frame.loc[sel, col] = rng.integers(0, 4, size=int(sel.sum())).astype(frame[col].dtype)
            else:
                frame.loc[sel, col] = (vals.fillna(0).to_numpy() * rng.uniform(0, 3, size=int(sel.sum()))
                                       + rng.uniform(0, 1, size=int(sel.sum())))
    hist2 = HistoricalData(m, a, dict(hist.team_league), dict(hist.availability), hist.source_kind)
    df1, _ = walk_forward(hist2, cfg, stage=stage, max_folds=max_folds, min_train_days=min_train_days,
                          fold_days=fold_days)
    k = ["match_id", "player_id", "team_id"]
    cols = ["p_A", "p_B", "p_D", "p_E", "p_E_nodef", "p_E_noatt", "p_E_roleshare", "p_participate"]
    j = df0[df0["fold"] == f][k + cols].merge(df1[df1["fold"] == f][k + cols], on=k, how="outer",
                                               suffixes=("_0", "_1"), indicator=True)
    diffs = {c: float(np.nanmax(np.abs(j[f"{c}_0"] - j[f"{c}_1"]))) if len(j) else 0.0 for c in cols}
    n_y_changed = int((m.loc[fut, "home_goals"] != hist.matches.loc[fut, "home_goals"]).sum()) \
        if "home_goals" in m.columns else 0
    return {"audited_fold": f, "cutoff": cutoff.isoformat(), "n_rows": int(len(j)),
            "rows_unmatched": int((j["_merge"] != "both").sum()), "max_abs_diff": diffs,
            "future_matches_scrambled": int(fut.sum()), "future_home_goals_changed": n_y_changed,
            "passed": bool((j["_merge"] == "both").all() and max(diffs.values()) == 0.0)}
