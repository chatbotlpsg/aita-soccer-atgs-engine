import math

import numpy as np
import pandas as pd
import pytest

from aita_atgs.errors import DataBlockedError
from aita_atgs.historical import validate
from aita_atgs.lineup_intelligence import LineupState
from aita_atgs.minutes_model import MinutesDist, minutes_distribution, team_match_table
from aita_atgs.monte_carlo import PlayerSpec, TeamSpec, analytic_team, parameter_bounds, simulate_team
from aita_atgs.penalty_model import T_GRID, taker_time_share
from aita_atgs.pipeline import fit_bundle, forecast_fixture
from aita_atgs.player_scoring import player_match_frame
from aita_atgs.schemas import Fixture, StartStatus
from aita_atgs.team_strength import fit_team_model


def test_team_model_recovers_synthetic_truth(synth):
    hist, truth = synth
    cut = hist.matches["kickoff_utc"].max() + pd.Timedelta(days=1)
    tm = fit_team_model(hist, cut, half_life_days=None)
    att = np.array([[truth["attack"][t], tm.attack(t)] for t in tm.teams])
    dfn = np.array([[truth["defense"][t], tm.defense(t)] for t in tm.teams])
    assert np.corrcoef(att.T)[0, 1] > 0.5
    assert np.corrcoef(dfn.T)[0, 1] > 0.5
    assert tm.home_effect > 0  # synthetic truth home effect is +0.2
    lam, sd, flags = tm.predict("EPL", tm.teams[0], tm.teams[1], True)
    assert lam > 0 and sd > 0


def test_team_model_no_lookahead(synth):
    hist, _ = synth
    cut = hist.matches["kickoff_utc"].iloc[len(hist.matches) // 2]
    a = fit_team_model(hist, cut)
    m2 = hist.matches.copy()
    late = m2["kickoff_utc"] >= cut
    m2.loc[late, "home_np_xg"] = 9.0  # corrupt the future
    h2 = validate(m2, hist.appearances, hist.team_league, source_kind="SYNTHETIC_TEST")
    b = fit_team_model(h2, cut)
    assert np.allclose(a.params, b.params)


def test_team_model_blocks_unseen_competition(synth):
    hist, _ = synth
    tm = fit_team_model(hist, hist.matches["kickoff_utc"].max() + pd.Timedelta(days=1))
    with pytest.raises(DataBlockedError, match="No historical data for competition"):
        tm.predict("BUNDESLIGA", tm.teams[0], tm.teams[1], True)  # fail closed, never a raw KeyError


def test_team_model_blocks_on_tiny_history(synth):
    hist, _ = synth
    with pytest.raises(DataBlockedError):
        fit_team_model(hist, hist.matches["kickoff_utc"].iloc[5])


def test_validate_blocks_bad_data(synth):
    hist, _ = synth
    with pytest.raises(DataBlockedError):
        validate(hist.matches.drop(columns=["home_goals"]), hist.appearances)
    dup = pd.concat([hist.appearances, hist.appearances.head(1)])
    with pytest.raises(DataBlockedError):
        validate(hist.matches, dup)
    bad = hist.appearances.copy()
    bad.loc[bad.index[0], "goals"] = 50
    with pytest.raises(DataBlockedError):
        validate(hist.matches, bad)


def _md(scen):
    p_start = sum(w for w, s, m in scen if s)
    return MinutesDist(scen, p_start, sum(w for w, _, m in scen if m > 0), sum(w * m for w, _, m in scen))


def _team(lam=1.5, pk=0.0, prio=None, conv=0.8):
    players = [
        PlayerSpec("ST", 0.30, 0.05, _md([(0.7, True, 90.0), (0.2, True, 60.0), (0.1, False, 0.0)]), conv),
        PlayerSpec("W", 0.15, 0.04, _md([(0.5, True, 75.0), (0.3, False, 20.0), (0.2, False, 0.0)]), conv),
        PlayerSpec("OUT", 0.20, 0.04, _md([(1.0, False, 0.0)]), conv),
    ]
    return TeamSpec("T", lam, 0.1, pk, prio or [], players, pk_conv_residual=0.75)


def test_analytic_matches_monte_carlo_no_penalties():
    t = _team()
    res = analytic_team(t)
    simulate_team(t, 400_000, np.random.default_rng(1), results=res)
    for pid, r in res.items():
        assert abs(r.p_analytic - r.p_mc) <= 4 * max(r.mc_se, 1e-9) + 1e-12, pid
    assert res["OUT"].p_analytic == 0.0 and res["OUT"].p_mc == 0.0
    # analytic integrates over scenarios: never equal to plugging mean lambda
    st = res["ST"]
    plug = -math.expm1(-st.lambda_np_expected)
    assert st.p_analytic < plug


def test_analytic_matches_monte_carlo_with_penalties():
    t = _team(pk=0.4, prio=["W", "ST"])
    res = analytic_team(t)
    sim = simulate_team(t, 400_000, np.random.default_rng(2), results=res)
    for _pid, r in res.items():
        assert abs(r.p_analytic - r.p_mc) <= 4 * max(r.mc_se, 1e-9) + 1e-12
    assert sim["np_goals_mean"] == pytest.approx(t.lambda_np, rel=0.01)  # conservation


def test_simulation_deterministic_with_seed():
    a = simulate_team(_team(pk=0.3, prio=["ST"]), 50_000, np.random.default_rng(42))
    b = simulate_team(_team(pk=0.3, prio=["ST"]), 50_000, np.random.default_rng(42))
    assert np.array_equal(a["p_score"], b["p_score"])
    assert np.array_equal(a["joint_p"], b["joint_p"])


def test_monotonic_in_team_lambda():
    lo = analytic_team(_team(lam=1.0))["ST"].p_analytic
    hi = analytic_team(_team(lam=2.0))["ST"].p_analytic
    assert hi > lo


def test_zero_lambda_gives_zero():
    res = analytic_team(_team(lam=0.0))
    assert all(r.p_analytic == 0.0 for r in res.values())


def test_share_cap_flagged():
    t = _team()
    for p in t.players:
        p.share = 0.9
    analytic_team(t)
    assert any(f.startswith("SHARE_SUM_CAPPED") for f in t.flags)


def test_parameter_bounds_bracket_point():
    t = _team()
    res = analytic_team(t)
    parameter_bounds(t, res, np.random.default_rng(0))
    r = res["ST"]
    assert r.p_low <= r.p_analytic <= r.p_high


def test_taker_time_share_respects_timing():
    starter60 = (T_GRID < 60).astype(float)
    sub30 = (T_GRID >= 60).astype(float)
    # sub (on at 60') behind a starter who goes off at 60': takes every attempt after 60'
    share = taker_time_share(["A", "B"], {"A": starter60, "B": sub30}, "B")
    assert share == pytest.approx(30 / 90, abs=0.01)
    assert taker_time_share(["A", "B"], {"A": starter60, "B": sub30}, "A") == pytest.approx(60 / 90, abs=0.01)
    assert taker_time_share(["A"], {"A": starter60}, "Z") == 0.0


def test_minutes_distribution_states(synth):
    hist, _ = synth
    pmf = player_match_frame(hist)
    tm = team_match_table(hist.matches)
    cut = hist.matches["kickoff_utc"].max()
    pid = pmf["player_id"].iat[-1]
    team = pmf["team_id"].iat[-1]
    out = minutes_distribution(pmf, tm, pid, team, cut, StartStatus.CONFIRMED_OUT)
    assert out.p_participate == 0 and out.expected_minutes == 0
    st = minutes_distribution(pmf, tm, pid, team, cut, StartStatus.CONFIRMED_STARTER)
    assert st.p_start == 1.0 and st.p_participate == pytest.approx(1.0)
    pr = minutes_distribution(pmf, tm, pid, team, cut, StartStatus.PROJECTED)
    assert sum(w for w, _, _ in pr.scenarios) == pytest.approx(1.0)
    assert 0 < pr.p_start < 1 and pr.p_participate >= pr.p_start


def test_forecast_fixture_end_to_end(synth, cfg):
    hist, _ = synth
    fx = hist.matches[hist.matches["lane"] == "EPL"].iloc[-3]
    b = fit_bundle(hist, fx["kickoff_utc"] - pd.Timedelta(hours=6), cfg)
    f = Fixture(fixture_id=fx["match_id"], lane="EPL", season="S", kickoff_utc=fx["kickoff_utc"].to_pydatetime(),
                home_team_id=fx["home_team_id"], away_team_id=fx["away_team_id"])
    as_of = (fx["kickoff_utc"] - pd.Timedelta(hours=2)).to_pydatetime()
    rows1, _ = forecast_fixture(b, f, "early", as_of, LineupState(), cfg, run_id="r", n_draws=20_000)
    rows2, _ = forecast_fixture(b, f, "early", as_of, LineupState(), cfg, run_id="r", n_draws=20_000)
    assert len(rows1) > 10
    assert [r.p_raw_mc for r in rows1] == [r.p_raw_mc for r in rows2]  # reproducible
    for r in rows1:
        assert 0 <= r.p_raw_analytic <= 1 and r.p_low <= r.p_high
        assert r.source_kind == "SYNTHETIC_TEST"
        assert "SQUAD_FROM_RECENT_APPEARANCES" in r.quality_flags
    with pytest.raises(DataBlockedError):
        forecast_fixture(b, f, "early", (fx["kickoff_utc"] + pd.Timedelta(minutes=5)).to_pydatetime(), LineupState(),
                         cfg, run_id="r", n_draws=1000)


def test_feature_cache_matches_uncached(synth, cfg):
    hist, _ = synth
    cut = hist.matches["kickoff_utc"].iloc[-10]
    b = fit_bundle(hist, cut, cfg)
    pre = b.pmf[b.pmf["kickoff_utc"] < cut]
    for pid, team in pre[["player_id", "team_id"]].drop_duplicates().head(25).itertuples(index=False):
        a = minutes_distribution(b.pmf, b.team_matches, pid, team, cut)
        c = minutes_distribution(b.pmf, b.team_matches, pid, team, cut, cache=b.cache.minutes_cache())
        assert a.scenarios == c.scenarios and a.flags == c.flags
