"""Forecast orchestration: fit components as-of a cutoff, build independent per-player forecasts.

Forecast first, odds second: this module never reads market data.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime

import numpy as np
import pandas as pd

from .calibration import Calibrator
from .config import EngineConfig, sha256_obj
from .defense_strength import dsi_record
from .errors import DataBlockedError
from .fair_odds import fair_american, fair_decimal
from .goalkeeper_model import (
    ConversionModel,
    KeeperRatings,
    fit_conversion,
    keeper_ratings,
    starting_keeper_map,
)
from .governance import assert_feature_flags, data_sources, licence_flags, load_governance
from .historical import HistoricalData
from .lineup_intelligence import LineupState
from .minutes_model import minutes_distribution, team_match_table
from .monte_carlo import PlayerSpec, TeamSpec, analytic_team, parameter_bounds, simulate_team
from .penalty_model import PenaltyModel, fit_penalties
from .player_scoring import ShareModel, fit_shares, player_match_frame
from .recent_form import form_features
from .schemas import DataSourceKind, Fixture, ForecastRow, Stage, StartStatus
from .team_strength import TeamModel, fit_team_model


class FeatureCache:
    """Pre-cutoff indexes built once per fitted bundle (performance only; identical results)."""

    def __init__(self, pmf: pd.DataFrame, team_matches: pd.DataFrame, hist: HistoricalData, cutoff: pd.Timestamp):
        pre = pmf[pmf["kickoff_utc"] < cutoff]
        self.by_player = {k: g for k, g in pre.groupby("player_id", sort=False)}
        self.by_team = {k: g for k, g in pre.groupby("team_id", sort=False)}
        tm = team_matches[team_matches["kickoff_utc"] < cutoff].sort_values(["kickoff_utc", "match_id"], kind="mergesort")
        self.tm_by_team = {k: g for k, g in tm.groupby("team_id", sort=False)}
        played = pre[pre["minutes"] > 0]
        self.pooled_start = played.loc[played["started"], "minutes"].to_numpy()[-5000:]
        self.pooled_sub = played.loc[~played["started"], "minutes"].to_numpy()[-5000:]
        self.keeper_map = starting_keeper_map(hist.as_of(cutoff))
        self._win: dict = {}
        self.empty_pmf = pre.iloc[0:0]
        self.empty_tm = tm.iloc[0:0]

    def team_recent(self, team_id: str, lookback: int) -> pd.DataFrame:
        return self.tm_by_team.get(team_id, self.empty_tm).tail(lookback)

    def team_window(self, team_id: str, lookback: int) -> pd.DataFrame:
        key = (team_id, lookback)
        if key not in self._win:
            ids = set(self.team_recent(team_id, lookback)["match_id"])
            g = self.by_team.get(team_id, self.empty_pmf)
            self._win[key] = g[g["match_id"].isin(ids)]
        return self._win[key]

    def player(self, player_id: str) -> pd.DataFrame:
        return self.by_player.get(player_id, self.empty_pmf)

    def minutes_cache(self) -> dict:
        return {"team_recent": self.team_recent, "team_window": self.team_window,
                "pooled_start": self.pooled_start, "pooled_sub": self.pooled_sub}


@dataclass
class ModelBundle:
    cutoff: pd.Timestamp
    hist: HistoricalData
    pmf: pd.DataFrame
    team_matches: pd.DataFrame
    team: TeamModel
    conversion: ConversionModel
    keepers: KeeperRatings
    shares: ShareModel
    penalties: PenaltyModel
    calibrator: Calibrator | None = None
    data_hash: str = ""
    flags: list[str] = field(default_factory=list)
    _cache: FeatureCache | None = None

    @property
    def cache(self) -> FeatureCache:
        if self._cache is None:
            self._cache = FeatureCache(self.pmf, self.team_matches, self.hist, self.cutoff)
        return self._cache


def data_fingerprint(hist: HistoricalData) -> str:
    m = hist.matches
    a = hist.appearances
    return sha256_obj({
        "n_matches": len(m), "n_apps": len(a),
        "matches": pd.util.hash_pandas_object(m.astype(str), index=False).sum().item(),
        "apps": pd.util.hash_pandas_object(a.astype(str), index=False).sum().item(),
        "source_kind": hist.source_kind,
    })


def fit_bundle(hist: HistoricalData, cutoff: pd.Timestamp, cfg: EngineConfig, pmf: pd.DataFrame | None = None
               ) -> ModelBundle:
    mc = cfg.model
    tm_cfg = mc["team_model"]
    target = tm_cfg["target"]
    if target == "np_xg" and not hist.availability.get("home_np_xg", False):
        target = "np_goals"
    team = fit_team_model(hist, cutoff, target=target, l2_ad=tm_cfg["l2_attack_defense"],
                          l2_beta=tm_cfg["l2_beta"], half_life_days=tm_cfg.get("half_life_days"))
    kr = keeper_ratings(hist, cutoff, mc["goalkeeper"]["prior_sot_faced"])
    conv = fit_conversion(hist, cutoff, kr) if target == "np_xg" else ConversionModel(0.0, None, 0, ["TARGET_IS_GOALS"])
    pmf = pmf if pmf is not None else player_match_frame(hist)
    shares = fit_shares(pmf, cutoff, prior_minutes=mc["player_share"]["prior_minutes"],
                        max_share=mc["player_share"]["max_share"])
    pens = fit_penalties(pmf, hist.matches, cutoff, team_prior_matches=mc["penalties"]["team_prior_matches"],
                         conv_prior_attempts=mc["penalties"]["conversion_prior_attempts"])
    assert_feature_flags(cfg)
    flags = list(team.flags) + conv.flags + kr.flags + shares.flags + pens.flags
    flags += licence_flags(data_sources(hist), load_governance()["licences"])
    if target != tm_cfg["target"]:
        flags.append("TEAM_TARGET_FALLBACK_NP_GOALS")
    return ModelBundle(cutoff, hist, pmf, team_match_table(hist.matches), team, conv, kr, shares, pens,
                       None, data_fingerprint(hist), flags)


def default_squad(bundle: ModelBundle, team_id: str, lookback_matches: int = 10) -> list[tuple[str, str, str | None]]:
    """Players with appearances in the team's last N matches before cutoff (projection only)."""
    tm = bundle.team_matches
    ids = tm[(tm["team_id"] == team_id) & (tm["kickoff_utc"] < bundle.cutoff)].sort_values(["kickoff_utc", "match_id"], kind="mergesort")
    ids = set(ids.tail(lookback_matches)["match_id"])
    d = bundle.pmf[(bundle.pmf["team_id"] == team_id) & bundle.pmf["match_id"].isin(ids)]
    if "is_goalkeeper" in d.columns:
        d = d[~d["is_goalkeeper"].fillna(False).astype(bool)]
    out = []
    for pid, g in d.groupby("player_id"):
        name = str(g["player_name"].iat[-1]) if "player_name" in g.columns else str(pid)
        pos = g["position"].iat[-1] if "position" in g.columns else None
        out.append((str(pid), name, pos))
    return sorted(out)


def _last_keeper(bundle: ModelBundle, team_id: str) -> str | None:
    km = bundle.cache.keeper_map
    recent = bundle.cache.team_recent(team_id, 10**6)
    for mid in reversed(recent["match_id"].tolist()):
        k = km.get((str(mid), str(team_id)))
        if k:
            return k
    return None


def build_team_spec(bundle: ModelBundle, fixture: Fixture, team_id: str, opp_id: str, is_home: bool,
                    lineup: LineupState, squad: list[tuple[str, str, str | None]] | None, cfg: EngineConfig
                    ) -> tuple[TeamSpec, dict, list[str]]:
    flags: list[str] = []
    comp = fixture.lane.value
    lam_xg, sd, f = bundle.team.predict(comp, team_id, opp_id, is_home)
    flags += f
    opp_keeper = lineup.goalkeeper.get(opp_id) or _last_keeper(bundle, opp_id)
    if opp_id not in lineup.goalkeeper:
        flags.append("OPP_GK_PROJECTED_LAST_START")
    k_rating, kf = bundle.keepers.get(opp_keeper)
    flags += kf
    if not cfg.model.get("feature_flags", {}).get("goalkeeper_adjustment", True):
        k_rating = None
        flags.append("GK_ADJUSTMENT_DISABLED")
    lam = lam_xg * bundle.conversion.multiplier(k_rating)
    if squad is None:
        squad = default_squad(bundle, team_id)
        flags.append("SQUAD_FROM_RECENT_APPEARANCES")
    if not squad:
        raise DataBlockedError(f"No squad available for team {team_id}")
    priority = lineup.penalty_order.get(team_id) or bundle.penalties.takers.get(team_id, [])
    if team_id not in lineup.penalty_order:
        flags.append("PK_ORDER_HISTORICAL")
    players, meta = [], {}
    for pid, name, pos in squad:
        status = lineup.status.get(pid, StartStatus.PROJECTED)
        md = minutes_distribution(bundle.pmf, bundle.team_matches, pid, team_id, bundle.cutoff, status,
                                  lookback=cfg.model["minutes"]["lookback_appearances"],
                                  prior_weight=cfg.model["minutes"]["prior_weight"], cache=bundle.cache.minutes_cache())
        role = lineup.role.get(pid) or pos
        s, s_sd, sf = bundle.shares.get(pid, None)
        players.append(PlayerSpec(pid, s, s_sd, md, bundle.penalties.conversion(pid)))
        meta[pid] = {"name": name, "position": role, "status": status, "flags": sf + md.flags}
    spec = TeamSpec(team_id, lam, sd, bundle.penalties.rate(team_id), priority, players,
                    pk_conv_residual=bundle.penalties.league_conv)
    meta["_team"] = {"lambda_np_xg": lam_xg, "lambda_np_goals": lam, "sd_log": sd, "opp_keeper": opp_keeper,
                     "opp_keeper_rating": k_rating}
    return spec, meta, flags


def forecast_fixture(bundle: ModelBundle, fixture: Fixture, stage: Stage, as_of: datetime, lineup: LineupState,
                     cfg: EngineConfig, *, run_id: str, n_draws: int | None = None,
                     squads: dict[str, list] | None = None, seed: int | None = None) -> tuple[list[ForecastRow], dict]:
    if as_of > fixture.kickoff_utc:
        raise DataBlockedError("forecast as_of after kickoff (lookahead)")
    if pd.Timestamp(as_of) < bundle.cutoff:
        raise DataBlockedError("bundle cutoff is after forecast as_of")
    n_draws = int(n_draws if n_draws is not None else cfg.model["simulation"]["n_draws"])
    seed = int(seed if seed is not None else cfg.seed)
    # deterministic per-fixture stream independent of processing order
    rng = np.random.default_rng([seed, int(sha256_obj(fixture.fixture_id)[:8], 16)])
    rows: list[ForecastRow] = []
    sim_info: dict = {"fixture_id": fixture.fixture_id, "teams": {}}
    cross = fixture.lane.value == "UCL"
    frozen_at = datetime.now(UTC)
    if frozen_at > fixture.kickoff_utc:
        frozen_at = as_of  # backtest / replay: freeze stamp equals as_of (recorded as such)
    for team_id, opp_id, home in ((fixture.home_team_id, fixture.away_team_id, True),
                                  (fixture.away_team_id, fixture.home_team_id, False)):
        spec, meta, tflags = build_team_spec(bundle, fixture, team_id, opp_id, home, lineup,
                                             (squads or {}).get(team_id), cfg)
        res = analytic_team(spec)
        parameter_bounds(spec, res, rng)
        sim = simulate_team(spec, n_draws, rng, chunk=cfg.model["simulation"]["chunk_size"], results=res)
        dsi = dsi_record(bundle.team, bundle.hist.as_of(bundle.cutoff), opp_id, fixture.lane.value, bundle.cutoff, cross)
        sim_info["teams"][team_id] = {
            "lambda_np_goals": spec.lambda_np, "sd_log": spec.sd_log_lambda, "pk_rate": spec.pk_rate,
            "pk_priority": spec.pk_priority, "flags": tflags + spec.flags,
            "team_goals_mean_mc": sim["team_goals_mean"], "np_goals_mean_mc": sim["np_goals_mean"],
            "overflow_draw_fraction": sim["overflow_draw_fraction"], "rng": sim["rng"],
            "joint_pairs_top": _top_pairs(sim),
        }
        for p in spec.players:
            r = res[p.player_id]
            m = meta[p.player_id]
            ff = form_features(bundle.cache.player(p.player_id), p.player_id, bundle.cutoff)
            p_out = r.p_mc if r.p_mc is not None else r.p_analytic
            flags = sorted(set(tflags + spec.flags + m["flags"] + bundle.flags
                               + [f"WATCH:{w}" for w in lineup.watch.get(p.player_id, [])]))
            fa = {
                "player_npxg": bundle.shares.basis == "np_xg", "team_model": True,
                "goalkeeper": bundle.keepers.available, "penalties": "PENALTY_DATA_UNAVAILABLE" not in bundle.penalties.flags,
                "confirmed_lineup": m["status"] != StartStatus.PROJECTED, "form_in_model": False,
                "tactical_in_model": False, "calibrated": bundle.calibrator is not None,
            }
            rows.append(ForecastRow(
                forecast_id=f"{run_id}:{fixture.fixture_id}:{p.player_id}",
                run_id=run_id, stage=stage, lane=fixture.lane, fixture_id=fixture.fixture_id,
                kickoff_utc=fixture.kickoff_utc, player_id=p.player_id, player_name=m["name"], team_id=team_id,
                opponent_team_id=opp_id, is_home=home, as_of_utc=as_of, frozen_at_utc=frozen_at,
                start_status=m["status"], p_start=round(p.minutes.p_start, 10),
                p_participate=round(max(p.minutes.p_participate, p.minutes.p_start), 10),
                expected_minutes=p.minutes.expected_minutes, minutes_scenarios=p.minutes.to_json(),
                lambda_team_np=spec.lambda_np, player_share=p.share,
                lambda_np_expected=r.lambda_np_expected, lambda_pk_expected=r.lambda_pk_expected,
                dsi_opponent=dsi["dsi"], dsi_display_0_100=dsi["dsi_display_0_100"],
                opp_keeper_rating=meta["_team"]["opp_keeper_rating"],
                form_goals_last5=ff.get("goals_last5"), form_npxg_last5=ff.get("npxg_last5"),
                form_streak=ff.get("scoring_streak_apps"),
                p_raw_analytic=r.p_analytic, p_raw_mc=r.p_mc, mc_se=r.mc_se, p_calibrated=None,
                p_conditional_participation=r.p_cond_participation, p_low=r.p_low, p_high=r.p_high,
                fair_decimal=fair_decimal(p_out), fair_american=fair_american(p_out),
                quality_flags="|".join(flags), feature_availability=json.dumps(fa, sort_keys=True),
                model_version=cfg.model["model_version"], config_hash=cfg.config_hash, data_hash=bundle.data_hash,
                seed=seed, n_draws=n_draws, source_kind=DataSourceKind(bundle.hist.source_kind),
            ))
    return rows, sim_info


def _top_pairs(sim: dict, k: int = 5) -> list:
    ids = sim["player_ids"]
    J = sim["joint_p"]
    pairs = [(float(J[i, j]), ids[i], ids[j]) for i in range(len(ids)) for j in range(i + 1, len(ids))]
    return [{"p_both": round(p, 6), "a": a, "b": b} for p, a, b in sorted(pairs, reverse=True)[:k]]


def new_run_id(prefix: str = "atgs") -> str:
    return f"{prefix}-{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}-{uuid.uuid4().hex[:8]}"
