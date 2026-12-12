"""Phase 4: research champion freeze, licence guard, consumed holdout, validation extensions, leakage audit."""

from dataclasses import replace

import numpy as np
import pandas as pd
import pytest

from aita_atgs.backtest import ABLATIONS, champion_report, leakage_audit, walk_forward
from aita_atgs.calibration import calibration_slope_intercept
from aita_atgs.governance import (
    assert_feature_flags,
    consumed_holdout_overlap,
    data_sources,
    licence_flags,
    load_governance,
)
from aita_atgs.risk_engine import CRITICAL_FLAG_PREFIXES

KW = {"stage": "late", "max_folds": 3, "min_train_days": 40, "fold_days": 14}


@pytest.fixture(scope="module")
def wf(synth, cfg):
    hist, _ = synth
    return walk_forward(hist, cfg, **KW)


def test_champion_record_frozen_not_promoted():
    gov = load_governance()
    ch = gov["champion"]
    assert ch["status"] == "RESEARCH_CHAMPION_NOT_PROMOTED"
    assert set(ch["excluded_from_probability"]) == {"form_adjustment", "tactical_adjustment"}


def test_feature_flags_refuse_unvalidated_adjustments(cfg):
    ff = assert_feature_flags(cfg)
    assert ff["form_adjustment"] is False and ff["tactical_adjustment"] is False
    bad = replace(cfg, model={**cfg.model, "feature_flags": {**cfg.model["feature_flags"], "form_adjustment": True}})
    with pytest.raises(ValueError):
        assert_feature_flags(bad)


def test_statsbomb_licence_unresolved_is_critical():
    gov = load_governance()
    lic = gov["licences"]["sources"]["statsbomb_open_data"]
    assert lic["status"] == "UNRESOLVED" and not lic["commercial_model_training"] and not lic["redistribution"]
    flags = licence_flags(["statsbomb_open_data"], gov["licences"])
    assert flags == ["LICENCE_UNRESOLVED:statsbomb_open_data"]
    assert any(flags[0].startswith(p) for p in CRITICAL_FLAG_PREFIXES)
    assert licence_flags(["synthetic"], gov["licences"]) == []
    assert licence_flags(["some_new_feed"], gov["licences"]) == ["LICENCE_UNRESOLVED:some_new_feed"]


def test_data_sources(synth):
    hist, _ = synth
    assert data_sources(hist) == ["synthetic"]
    m = hist.matches.assign(source_kind="REAL")
    h2 = replace(hist, matches=m, source_kind="REAL")
    assert data_sources(h2) == ["UNKNOWN_SOURCE"]
    h3 = replace(hist, matches=m.assign(source="statsbomb_open_data"), source_kind="REAL")
    assert data_sources(h3) == ["statsbomb_open_data"]


def test_consumed_holdout_overlap_flags_descriptive():
    gov = load_governance()
    df = pd.DataFrame({"cutoff": pd.to_datetime(["2016-04-21T20:30:00Z"]), "lane": ["EPL"]})
    assert consumed_holdout_overlap(df, gov["holdouts"], ["statsbomb_open_data"]) == ["STATSBOMB_2015_16_FOLD6"]
    assert consumed_holdout_overlap(df, gov["holdouts"], ["synthetic"]) == []
    early = df.assign(cutoff=pd.to_datetime(["2015-11-05T20:30:00Z"]))
    assert consumed_holdout_overlap(early, gov["holdouts"], ["statsbomb_open_data"]) == []


def test_calibration_slope_intercept_recovers_known_values():
    rng = np.random.default_rng(1)
    p = rng.uniform(0.02, 0.6, 20000)
    y = (rng.random(20000) < p).astype(float)
    r = calibration_slope_intercept(p, y)
    assert abs(r["slope"] - 1) < 0.08 and abs(r["intercept"]) < 0.15 and abs(r["citl"]) < 0.05
    # over-confident probabilities -> slope < 1
    lo = 1 / (1 + np.exp(-2 * np.log(p / (1 - p))))
    assert calibration_slope_intercept(lo, y)["slope"] < 0.7


def test_walk_forward_phase4_columns(wf):
    df, _ = wf
    assert {"p_E_nodef", "p_E_noatt", "p_E_roleshare", "pc_Eplain", "pc_Erole", "stage", "start_status"} <= set(df)
    assert (df["start_status"] == "CONFIRMED_STARTER").all()
    first = df[df["fold"] == df["fold"].min()]
    assert (first["pc_Eplain"] == first["p_E"]).all()  # no earlier folds -> no calibration fitted
    assert df[["p_E_nodef", "p_E_noatt", "p_E_roleshare"]].apply(lambda c: c.between(0, 1).all()).all()


def test_champion_report_structure(wf, cfg):
    df, _ = wf
    rep = champion_report(df, cfg, sources=["synthetic"], holdouts=load_governance()["holdouts"])
    assert rep["descriptive_only"] is False and rep["market_benchmark"].startswith("UNAVAILABLE")
    seg = rep["segments"]["all"]
    pooled = seg["pooled"]
    assert {"brier", "logloss", "slope", "intercept", "reliability", "high_probability"} <= set(pooled["p_E"])
    assert set(pooled["p_E"]["high_probability"]) == {"p>=0.30", "p>=0.45"}
    inc = pooled["increments_positive_means_component_helps"]
    assert set(ABLATIONS) <= set(inc) and "tactical_role_calibration" in inc
    assert set(seg["by_lane"]) == set(df["lane"].unique())
    rep2 = champion_report(df, cfg, sources=["synthetic"], descriptive_only=True)
    assert rep2["descriptive_only"] is True


def test_projected_stage_runs_and_is_labelled(synth, cfg):
    hist, _ = synth
    df, _ = walk_forward(hist, cfg, stage="early", max_folds=2, min_train_days=40, fold_days=14)
    assert (df["stage"] == "early").all() and (df["start_status"] == "PROJECTED").all()


def test_leakage_audit_future_data_cannot_change_forecasts(synth, cfg):
    hist, _ = synth
    res = leakage_audit(hist, cfg, **{k: v for k, v in KW.items()})
    assert res["future_matches_scrambled"] > 0
    assert res["future_home_goals_changed"] > 0
    assert res["rows_unmatched"] == 0
    assert res["passed"], res["max_abs_diff"]


def test_odds_coverage_tool_dry_run_and_caps(monkeypatch, capsys, tmp_path):
    import importlib.util
    from pathlib import Path
    p = Path(__file__).resolve().parents[1] / "scripts" / "odds_api_atgs_coverage_test.py"
    spec = importlib.util.spec_from_file_location("cov", p)
    cov = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cov)
    assert cov.estimate(list(cov.SPORT_KEYS), ["us"]) == 55
    monkeypatch.setattr(cov, "_get", lambda *a, **k: (_ for _ in ()).throw(AssertionError("network call")))
    assert cov.main(["--date", "2025-10-18T10:00:00Z"]) == 0  # dry run: no request
    with pytest.raises(SystemExit):
        cov.main(["--date", "2025-10-18T10:00:00Z", "--execute"])  # no budget
    with pytest.raises(SystemExit):
        cov.main(["--date", "2025-10-18T10:00:00Z", "--execute", "--max-credits", "20"])  # estimate > cap
    monkeypatch.delenv("ODDS_API_KEY", raising=False)
    monkeypatch.delenv("odds_api", raising=False)
    with pytest.raises(SystemExit):
        cov.main(["--date", "2025-10-18T10:00:00Z", "--execute", "--max-credits", "60",
                  "--env-file", ""])  # no key
    envf = tmp_path / ".env"
    envf.write_text("# c\nOTHER=1\nodds_api = 'abc123'\n", encoding="utf-8")
    assert cov.read_key(["ODDS_API_KEY", "odds_api"], envf) == ("abc123", ".env (odds_api)")
    assert cov.read_key(["ODDS_API_KEY"], envf)[0] is None
    with pytest.raises(SystemExit):
        cov.main(["--date", "2025-10-18T10:00:00Z", "--lanes", "SERIEA"])
    # upcoming mode: 1 credit per lane, no --date, dry run makes no request
    assert cov.estimate(list(cov.SPORT_KEYS), ["us"], upcoming=True) == 5
    assert cov.main(["--upcoming"]) == 0
    with pytest.raises(SystemExit):
        cov.main(["--upcoming", "--date", "2025-10-18T10:00:00Z"])
    with pytest.raises(SystemExit):
        cov.main([])  # historical needs --date
    s = cov.summarize_event_odds({"timestamp": "t", "data": {"id": "e", "bookmakers": [{"key": "bk", "markets": [
        {"key": cov.MARKET, "last_update": "u", "outcomes": [{"name": "Yes", "description": "P1", "price": 300}]}]}]}})
    assert s["n_bookmakers_with_market"] == 1 and s["bookmakers"][0]["has_no_side"] is False
