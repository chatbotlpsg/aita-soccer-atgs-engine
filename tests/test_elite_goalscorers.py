"""Elite Goalscorer System tests. Registry records below are SYNTHETIC (test://), not real-world facts."""

import zipfile
from datetime import UTC, datetime

import pandas as pd
import pytest
import yaml

from aita_atgs.elite import (
    BOARD,
    EliteConfigError,
    EliteHistory,
    build_board,
    discover_fixtures,
    load_elite_config,
)
from aita_atgs.errors import FreezeViolationError
from aita_atgs.identity_registry import IdentityRegistry

P = {"source_url": "test://synthetic", "verified_utc": "2026-01-01T00:00:00Z", "verified_by": "test",
     "verification_status": "OFFICIAL_VERIFIED"}


def reg():
    return IdentityRegistry({
        "teams": [{"team_id": t, "canonical_name": n, **P} for t, n in
                  (("T-OLD", "Old Club"), ("T-NEW", "New Club"), ("T-OPP", "Opponent FC"))],
        "team_aliases": [],
        "players": [{"player_id": "PE", "canonical_name": "Star Striker", "provider_ids": "", **P}],
        "player_aliases": [{"alias": "Star Striker", "player_id": "PE", "valid_from": "2020-01-01", "valid_to": "", **P}],
        "memberships": [  # transfer on 2026-12-10
            {"player_id": "PE", "team_id": "T-OLD", "kind": "PERMANENT", "parent_team_id": "", "valid_from": "2025-07-01",
             "valid_to": "2026-12-10", **P},
            {"player_id": "PE", "team_id": "T-NEW", "kind": "PERMANENT", "parent_team_id": "", "valid_from": "2026-12-10",
             "valid_to": "", **P}],
        "competition_membership": [], "fixtures": []})


def cfg_file(tmp_path, players=None, extra=None):
    d = {"schema_version": 1, "cohort": "ATGS-00", "approved_lanes": ["EPL", "UCL"],
         "players": players or [{"elite_id": "ATGS-ELITE-901", "player_id": "PE", "display_name": "Star Striker"}]}
    d.update(extra or {})
    p = tmp_path / "elite.yaml"
    p.write_text(yaml.safe_dump(d), encoding="utf-8")
    return p


def test_real_watchlist_loads_three_mandatory_players():
    c = load_elite_config()
    assert [p.elite_id for p in c.players] == ["ATGS-ELITE-001", "ATGS-ELITE-002", "ATGS-ELITE-003"]
    assert {p.display_name for p in c.players} == {"Lamine Yamal", "Erling Haaland", "Kylian Mbappé"}
    r = IdentityRegistry.load()
    for p in c.players:  # club comes from the dated registry, never the watchlist
        assert r.team_of(p.player_id, "2026-12-08") is not None


def test_config_refuses_club_override_and_unknown_player(tmp_path):
    r = reg()
    assert load_elite_config(cfg_file(tmp_path), registry=r).players[0].player_id == "PE"
    with pytest.raises(EliteConfigError, match="dated registry"):
        load_elite_config(cfg_file(tmp_path, [{"elite_id": "ATGS-ELITE-901", "player_id": "PE", "club": "T-OLD"}]), registry=r)
    with pytest.raises(EliteConfigError, match="override"):
        load_elite_config(cfg_file(tmp_path, extra={"force_decision": "PAPER_CANDIDATE"}), registry=r)
    with pytest.raises(EliteConfigError, match="not in identity registry"):
        load_elite_config(cfg_file(tmp_path, [{"elite_id": "ATGS-ELITE-902", "player_id": "NOPE"}]), registry=r)
    with pytest.raises(EliteConfigError, match="five V2.1 lanes"):
        load_elite_config(cfg_file(tmp_path, extra={"approved_lanes": ["SERIEA"]}), registry=r)


def test_discovery_follows_transfer_and_skips_unapproved_lane(tmp_path):
    r = reg()
    c = load_elite_config(cfg_file(tmp_path), registry=r)
    listings = {
        "EPL": [{"id": "e1", "commence_time": "2026-12-05T15:00:00Z", "home_team": "Old Club", "away_team": "Opponent FC"},
                {"id": "e2", "commence_time": "2026-12-12T15:00:00Z", "home_team": "Old Club", "away_team": "Opponent FC"},
                {"id": "e3", "commence_time": "2026-12-12T15:00:00Z", "home_team": "Opponent FC", "away_team": "New Club"}],
        "LIGUE1": [{"id": "e4", "commence_time": "2026-12-06T15:00:00Z", "home_team": "Old Club", "away_team": "Opponent FC"}],
    }
    rows = discover_fixtures(c, r, listings, listing_read_utc="x", listing_source="test",
                             now_utc=datetime(2026, 12, 1, tzinfo=UTC))
    got = {(x["provider_event_id"], x["team_id"]) for x in rows}
    assert got == {("e1", "T-OLD"), ("e3", "T-NEW")}  # e2: player already left; e4: lane not approved
    assert all(x["eligibility"] == "ELIGIBLE_PENDING_OFFICIAL_FIXTURE" for x in rows)
    assert all("CT" in x["kickoff_chicago"] for x in rows)


def _fixture(ko="2026-12-05T15:00:00Z"):
    return {"fixture_id": "F1", "lane": "EPL", "kickoff_utc": ko, "home_team_id": "T-OLD", "away_team_id": "T-OPP"}


def _forecast(p=0.41, kind="REAL"):
    return pd.DataFrame([{"forecast_id": "FC1", "fixture_id": "F1", "player_id": "PE", "team_id": "T-OLD",
                          "p_raw_analytic": p, "p_calibrated": "", "expected_minutes": 80, "dsi_opponent": 1.1,
                          "lambda_np_expected": 0.4, "lambda_pk_expected": 0.05, "player_share": 0.3,
                          "form_streak": 3, "source_kind": kind}])


def test_phase_a_is_forecast_only_and_phase_b_copies_pipeline_decision(tmp_path):
    r = reg()
    c = load_elite_config(cfg_file(tmp_path), registry=r)
    q = pd.DataFrame([{"fixture_id": "F1", "player_id": "PE", "side": "YES", "bookmaker": "b1", "price_decimal": 2.0}])
    with pytest.raises(FreezeViolationError):
        build_board(c, r, phase="EARLY_A", run_id="R", fixtures=[_fixture()], forecasts=_forecast(), quotes=q)
    a = build_board(c, r, phase="EARLY_A", run_id="R", fixtures=[_fixture()], forecasts=_forecast(),
                    feature_flags={"form_adjustment": False, "goalkeeper_adjustment": True})
    assert a[0]["board"] == BOARD and a[0]["decision"] is None and a[0]["observation_status"] == "FORECAST_RECORDED"
    assert '"recent_scoring_streak": {"status": "RESEARCH_ONLY_NOT_APPLIED"' in a[0]["features_json"]
    # Phase B: negative-EV PASS from the pipeline is preserved verbatim, never upgraded because of elite status
    dec = pd.DataFrame([{"fixture_id": "F1", "player_id": "PE", "decision": "PASS", "reason_codes": "EV_BELOW_MIN"}])
    pr = pd.DataFrame([{"fixture_id": "F1", "player_id": "PE", "ev_pct": -6.5, "ev_low_pct": -12.0}])
    b = build_board(c, r, phase="EARLY_B", run_id="R", fixtures=[_fixture()], forecasts=_forecast(), decisions=dec,
                    pricing=pr, quotes=q, lane_status={"EPL": "BLOCKED"})
    assert b[0]["decision"] == "PASS" and b[0]["best_ev_pct"] == -6.5
    assert "EV_BELOW_MIN" in b[0]["reason_codes"] and "LANE_BLOCKED" in b[0]["reason_codes"]
    assert b[0]["model_minus_market_raw_pp"] == pytest.approx(100 * (0.41 - 0.5))
    assert b[0]["implied_label"] == "RAW_IMPLIED_INCLUDES_MARGIN"


def test_unavailable_market_only_and_no_fixture_rows_are_kept(tmp_path):
    r = reg()
    c = load_elite_config(cfg_file(tmp_path), registry=r)
    q = pd.DataFrame([{"fixture_id": "F1", "player_id": "PE", "side": "YES", "bookmaker": "b1", "price_decimal": 2.5,
                       "research_label": "MARKET_ONLY_RESEARCH"}])
    b = build_board(c, r, phase="LATE_B", run_id="R", fixtures=[_fixture()], quotes=q)
    assert b[0]["decision"] == "BLOCKED" and "NO_INDEPENDENT_FORECAST" in b[0]["reason_codes"]
    assert b[0]["n_books"] == 1 and b[0]["model_minus_market_raw_pp"] is None  # no model -> no discrepancy
    none = build_board(c, r, phase="LATE_B", run_id="R", fixtures=[{**_fixture(), "home_team_id": "T-OPP",
                                                                    "away_team_id": "T-NEW"}])
    assert none[0]["observation_status"] == "NO_ELIGIBLE_FIXTURE_IN_RUN"  # PE was still at T-OLD on Dec 5


def test_history_keeps_every_observation_and_scores_per_player(tmp_path):
    r = reg()
    c = load_elite_config(cfg_file(tmp_path), registry=r)
    h = EliteHistory(tmp_path / "elite_history.jsonl")
    dec = pd.DataFrame([{"fixture_id": "F1", "player_id": "PE", "decision": "PASS", "reason_codes": "EV_BELOW_MIN"}])
    pr = pd.DataFrame([{"fixture_id": "F1", "player_id": "PE", "ev_pct": -6.5, "ev_low_pct": ""}])
    rows = build_board(c, r, phase="LATE_B", run_id="R", fixtures=[_fixture()], forecasts=_forecast(0.4),
                       decisions=dec, pricing=pr)
    rows += build_board(c, r, phase="LATE_B", run_id="R2", fixtures=[_fixture()])  # BLOCKED, unavailable
    assert h.record_board(rows) == 2 and h.record_board(rows) == 0  # idempotent
    grades = [{"entry_id": "D1:grade", "player_id": "PE", "decision_id": "D1", "decision": "PASS", "p_model": 0.4,
               "player_scored": True, "settlement": "WIN", "close_quality": "MISSING_CLOSE", "fixture_id": "F1"},
              {"entry_id": "D9:grade", "player_id": "OTHER", "decision_id": "D9", "decision": "PASS", "p_model": 0.1,
               "player_scored": False, "settlement": "LOSS"}]
    assert h.record_grades(grades, c) == 1  # non-elite players ignored
    s = h.summary(c)[0]
    assert s["n_observations"] == 2 and s["observations_by_status"] == {"PASS": 1, "BLOCKED": 1}
    assert s["brier"] == pytest.approx(0.36) and s["goals_observed"] == 1
    assert s["mean_best_ev_pct"] == -6.5 and s["hypothetical_roi"] is None  # PASS rows carry no ticket P&L


def test_synthetic_demo_handoff_contains_elite_board(tmp_path):
    from aita_atgs.demo import run_synthetic_demo
    from aita_atgs.handoff_builder import verify_handoff
    out = run_synthetic_demo(n_draws=5_000, out_root=tmp_path / "data", n_fixtures=1)
    verify_handoff(out["handoff_zip"])
    with zipfile.ZipFile(out["handoff_zip"]) as z:
        board = pd.read_csv(z.open("elite_goalscorer_board.csv"))
    assert list(board["elite_id"]) == ["ATGS-ELITE-001", "ATGS-ELITE-002", "ATGS-ELITE-003"]
    assert set(board["observation_status"]) == {"NO_ELIGIBLE_FIXTURE_IN_RUN"}
    hist = EliteHistory(tmp_path / "data" / "ledger" / "elite_history.jsonl")
    assert hist.ledger.verify_chain() >= 3
