"""Owner-confirmed phase model (EARLY_A/B, LATE_A/B, POST_MATCH), freeze separation, Phase B immutability,
official results ingestion and audit-ledger correction handling. All data SYNTHETIC."""

import json
from datetime import UTC, datetime, timedelta

import pandas as pd
import pytest

from aita_atgs.audit_engine import OfficialResult, grade_row, load_official_results
from aita_atgs.errors import DataBlockedError, FreezeViolationError
from aita_atgs.ledger import AppendOnlyLedger, freeze_forecasts, verify_freeze
from aita_atgs.risk_engine import BookRule
from aita_atgs.schemas import CloseQuality, Settlement

COLS = "fixture_id,player_id,participated,minutes,goals_regulation,goals_extra_time,status,source_url,recorded_utc,recorded_by"
SRC = "https://example.org/official/match-report"


def _results(tmp_path, *lines):
    p = tmp_path / "results.csv"
    p.write_text("\n".join([COLS, *lines]) + "\n", encoding="utf-8")
    return p


def test_official_results_loader_fails_closed(tmp_path):
    ok = load_official_results(_results(
        tmp_path, f"F1,P1,true,90,1,0,FINAL,{SRC},2026-12-05T22:00:00Z,owner",
        f"F1,P2,false,0,0,0,FINAL,{SRC},2026-12-05T22:00:00Z,owner",
        f"F1,P3,,,,,PENDING,{SRC},2026-12-05T22:00:00Z,owner"))
    assert ok[("F1", "P1")].goals_regulation == 1 and ok[("F1", "P2")].participated is False
    assert ok[("F1", "P3")].status == "PENDING"
    bad = [
        "F1,P1,true,90,1,0,FINAL,,2026-12-05T22:00:00Z,owner",                       # no source
        "F1,P1,true,90,1,0,FINAL,memory,2026-12-05T22:00:00Z,owner",                 # not an official URL
        f"F1,P1,true,90,,0,FINAL,{SRC},2026-12-05T22:00:00Z,owner",                   # FINAL without goals
        f"F1,P1,false,0,1,0,FINAL,{SRC},2026-12-05T22:00:00Z,owner",                  # DNP with a goal
        f"F1,P1,maybe,90,1,0,FINAL,{SRC},2026-12-05T22:00:00Z,owner",                 # bad boolean
        f"F1,P1,true,90,1,0,DONE,{SRC},2026-12-05T22:00:00Z,owner",                   # bad status
    ]
    for line in bad:
        with pytest.raises(DataBlockedError):
            load_official_results(_results(tmp_path, line))
    with pytest.raises(DataBlockedError, match="conflicting duplicate"):
        load_official_results(_results(tmp_path, f"F1,P1,true,90,1,0,FINAL,{SRC},x,owner",
                                       f"F1,P1,true,90,0,0,FINAL,{SRC},x,owner"))


def test_grade_cases_substitute_no_appearance_missing_close():
    rule = BookRule("R", void_if_no_participation=True, verified=True)
    dec = {"decision_id": "D", "decision": "PAPER_CANDIDATE", "hypothetical_stake_units": 1.0}
    fc = {"forecast_id": "FC"}
    now = datetime(2026, 12, 6, tzinfo=UTC)
    sub = grade_row(entry_id="e", decision=dec, forecast=fc, result=OfficialResult("F", "P", True, 18, 1, source=SRC),
                    rule=rule, d_entry=3.0, close=None, graded_at=now, p_model=0.3)
    assert sub.settlement == Settlement.WIN and sub.pnl_units == 2.0  # substitute who scores settles normally
    assert sub.close_quality == CloseQuality.MISSING_CLOSE and sub.clv_pct is None
    dnp = grade_row(entry_id="e", decision=dec, forecast=fc, result=OfficialResult("F", "P", False, 0, 0, source=SRC),
                    rule=rule, d_entry=3.0, close={"quality": "VALID_CLOSE", "odds_decimal": 2.5}, graded_at=now,
                    p_model=0.3)
    assert dnp.settlement == Settlement.VOID and dnp.pnl_units == 0.0 and dnp.player_scored is False


def test_early_and_late_freezes_are_separate_and_immutable(tmp_path):
    early = freeze_forecasts([{"forecast_id": "E1", "p_raw_analytic": 0.31}], tmp_path, "RUN-EARLY")
    late = freeze_forecasts([{"forecast_id": "L1", "p_raw_analytic": 0.36}], tmp_path, "RUN-LATE")
    assert early["sha256"] != late["sha256"]
    assert verify_freeze(tmp_path / "forecasts_RUN-EARLY.freeze.json")["sha256"] == early["sha256"]
    with pytest.raises(FreezeViolationError):  # an early forecast can never be overwritten by a refresh
        freeze_forecasts([{"forecast_id": "E1", "p_raw_analytic": 0.36}], tmp_path, "RUN-EARLY")


def test_phase_b_and_post_match_never_modify_frozen_probabilities(tmp_path):
    from aita_atgs.demo import run_synthetic_demo
    out = run_synthetic_demo(n_draws=5_000, out_root=tmp_path / "data", n_fixtures=1)
    rec = verify_freeze(tmp_path / "data" / "runs" / out["run_id"] / f"forecasts_{out['run_id']}.freeze.json")
    assert rec["sha256"] == out["freeze"]["sha256"]  # pricing, handoff and grading left the freeze intact
    run_dir = tmp_path / "data" / "runs" / out["run_id"]
    assert list(run_dir.glob(f"elite_board_A_{out['run_id']}.csv"))
    assert list(run_dir.glob(f"elite_board_B_{out['run_id']}.csv"))
    post = list(run_dir.glob(f"elite_board_POST_MATCH_{out['run_id']}_*.csv"))
    assert len(post) == 1 and set(pd.read_csv(post[0])["workflow_phase"]) == {"POST_MATCH"}


def test_correction_is_appended_and_identical_regrade_is_idempotent(tmp_path):
    from aita_atgs.demo import SYNTH_RULE, run_synthetic_demo
    from aita_atgs.workflow import run_grade
    out = run_synthetic_demo(n_draws=5_000, out_root=tmp_path / "data", n_fixtures=1)
    run_dir = tmp_path / "data" / "runs" / out["run_id"]
    led = AppendOnlyLedger(tmp_path / "data" / "ledger" / "audit.jsonl")
    n0 = len(led.records())
    fc = pd.read_csv(run_dir / f"forecasts_{out['run_id']}.csv", dtype=str)
    first = fc.iloc[0]
    later = datetime(2027, 1, 1, tzinfo=UTC)
    # official correction: the first player is now credited with a goal (everyone else unchanged -> not re-added)
    prev = {(r["fixture_id"], r["player_id"]): r for r in led.records()}
    results = {}
    for k, r in prev.items():
        results[k] = OfficialResult(k[0], k[1], r["actual_participated"], r["actual_minutes"],
                                    1 if r["player_scored"] else 0, source=r["official_source"] or "SYNTHETIC_TEST")
    k0 = (first["fixture_id"], first["player_id"])
    results[k0] = OfficialResult(k0[0], k0[1], True, 90.0, 0 if prev[k0]["player_scored"] else 1,
                                 source="SYNTHETIC_TEST_CORRECTED")
    run_grade(run_dir, out["run_id"], results, closes={}, book_rules={SYNTH_RULE.rules_id: SYNTH_RULE},
              graded_at=later)
    recs = led.records()
    assert len(recs) == n0 + 1  # exactly the corrected row appended; history before it preserved
    assert recs[-1]["official_source"] == "SYNTHETIC_TEST_CORRECTED"
    run_grade(run_dir, out["run_id"], results, closes={}, book_rules={SYNTH_RULE.rules_id: SYNTH_RULE},
              graded_at=later + timedelta(hours=1))
    assert len(led.records()) == n0 + 1  # identical re-grade adds nothing
    assert led.verify_chain() == n0 + 1


def test_post_match_board_rows_and_market_refusal(tmp_path):
    import yaml

    from aita_atgs.elite import build_board, load_elite_config
    from aita_atgs.identity_registry import IdentityRegistry
    P = {"source_url": "test://s", "verified_utc": "2026-01-01T00:00:00Z", "verified_by": "t",
         "verification_status": "OFFICIAL_VERIFIED"}
    reg = IdentityRegistry({
        "teams": [{"team_id": t, "canonical_name": t, **P} for t in ("T-A", "T-B")], "team_aliases": [],
        "players": [{"player_id": "PE", "canonical_name": "Star", "provider_ids": "", **P}], "player_aliases": [],
        "memberships": [{"player_id": "PE", "team_id": "T-A", "kind": "PERMANENT", "parent_team_id": "",
                         "valid_from": "2025-01-01", "valid_to": "", **P}],
        "competition_membership": [], "fixtures": []})
    cf = tmp_path / "e.yaml"
    cf.write_text(yaml.safe_dump({"approved_lanes": ["EPL"], "players": [
        {"elite_id": "ATGS-ELITE-901", "player_id": "PE", "display_name": "Star"}]}), encoding="utf-8")
    cfg = load_elite_config(cf, registry=reg)
    fx = [{"fixture_id": "F1", "lane": "EPL", "kickoff_utc": "2026-12-05T15:00:00Z", "home_team_id": "T-A",
           "away_team_id": "T-B"}]
    fcs = pd.DataFrame([{"forecast_id": "FC1", "fixture_id": "F1", "player_id": "PE", "p_raw_analytic": "0.42",
                         "p_calibrated": "", "source_kind": "REAL"}])
    before = fcs.copy()
    g = pd.DataFrame([{"fixture_id": "F1", "player_id": "PE", "settlement": "PENDING", "player_scored": True,
                       "close_quality": "MISSING_CLOSE", "brier": 0.3364}])
    dec = pd.DataFrame([{"fixture_id": "F1", "player_id": "PE", "decision": "BLOCKED", "reason_codes": "LANE_BLOCKED"}])
    rows = build_board(cfg, reg, phase="POST_MATCH", run_id="R", fixtures=fx, forecasts=fcs, decisions=dec, grades=g)
    assert rows[0]["observation_status"] == "GRADED_PENDING" and rows[0]["player_scored"] is True
    assert rows[0]["p_model"] == 0.42 and rows[0]["probability_layer"] == "FROZEN_FUNDAMENTAL"
    assert rows[0]["market_overlay_strategy"] is None
    pd.testing.assert_frame_equal(fcs, before)  # board never mutates frozen inputs
    q = pd.DataFrame([{"fixture_id": "F1", "player_id": "PE", "side": "YES", "bookmaker": "b", "price_decimal": 2.0}])
    with pytest.raises(ValueError):
        build_board(cfg, reg, phase="POST_MATCH", run_id="R", fixtures=fx, forecasts=fcs, quotes=q)
    assert json.loads(rows[0]["features_json"])["expected_minutes"]["status"] == "UNAVAILABLE"
