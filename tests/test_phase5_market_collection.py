"""Phase 5: YES-only market handling, market-only exclusion, quota exhaustion, capture windows,
Sportmonks acceptance evaluator. Synthetic payloads only."""

import importlib.util
from pathlib import Path

import pandas as pd
import pytest

from aita_atgs.governance import assert_no_market_only
from aita_atgs.identity_registry import IdentityRegistry
from aita_atgs.market_collection import (
    MARKET,
    CreditGuard,
    QuotaExhausted,
    attach_identity,
    capture_event,
    cross_book_summary,
    grading_allowed,
    parse_event_odds,
    same_book_movement,
    stage_window_ok,
)

REPO = Path(__file__).resolve().parents[1]
FID = "AITA-F-EPL-2026-12-03-TOTTENHAM-FULHAM"


def payload(prices: dict, no_prices: dict | None = None, ts="2026-12-03T19:00:00Z"):
    books = []
    for bk, plist in prices.items():
        outs = [{"name": "Yes", "description": n, "price": p} for n, p in plist.items()]
        outs += [{"name": "No", "description": n, "price": p} for n, p in (no_prices or {}).get(bk, {}).items()]
        books.append({"key": bk, "markets": [{"key": MARKET, "last_update": ts, "outcomes": outs}]})
    return {"id": "ev1", "commence_time": "2026-12-03T20:00:00Z", "bookmakers": books}


def test_yes_only_preserved_raw_not_normalised_not_fair():
    rows = parse_event_odds(payload({"bkA": {"P One": 180, "P Two": 200, "P Three": -120}}), stage="EARLY",
                            read_at_utc="2026-12-03T19:00:05Z", lane="EPL", fixture_id=FID)
    assert {r["side"] for r in rows} == {"YES"}
    assert all(r["fair_prob"] is None and r["implied_prob_label"] == "RAW_IMPLIED_INCLUDES_MARGIN" for r in rows)
    raw = {r["player_name_raw"]: r["implied_prob_raw"] for r in rows}
    assert raw["P One"] == pytest.approx(1 / 2.8) and raw["P Three"] == pytest.approx(1 / (1 + 100 / 120))
    # no normalisation: probabilities are NOT rescaled to any total
    assert sum(raw.values()) == pytest.approx(1 / 2.8 + 1 / 3.0 + 1 / (1 + 100 / 120))
    assert all(r["research_label"] == "MARKET_ONLY_RESEARCH" for r in rows)
    assert rows[0]["price_american"] == 180 and rows[0]["market_last_update"] == "2026-12-03T19:00:00Z"


def test_fair_only_from_same_book_yes_no_pair():
    rows = parse_event_odds(payload({"bkA": {"P One": 150}, "bkB": {"P One": 160}}, {"bkA": {"P One": -200}}),
                            stage="EARLY", read_at_utc="t", lane="EPL", fixture_id=FID)
    a_yes = next(r for r in rows if r["bookmaker"] == "bkA" and r["side"] == "YES")
    b_yes = next(r for r in rows if r["bookmaker"] == "bkB")
    assert a_yes["implied_prob_label"] == "SAME_BOOK_YES_NO_DEVIG" and 0 < a_yes["fair_prob"] < a_yes["implied_prob_raw"]
    assert b_yes["fair_prob"] is None  # a NO price at another book is never used


def test_same_book_and_cross_book_are_separate():
    e = pd.DataFrame(parse_event_odds(payload({"bkA": {"X": 200}, "bkB": {"X": 150}}), stage="EARLY",
                                      read_at_utc="t0", lane="EPL", fixture_id=FID))
    c = pd.DataFrame(parse_event_odds(payload({"bkA": {"X": 175}, "bkB": {"X": 150}}), stage="PRE_KICKOFF",
                                      read_at_utc="t1", lane="EPL", fixture_id=FID))
    mv = same_book_movement(e, c)
    assert set(mv["comparison"]) == {"SAME_BOOK"} and len(mv) == 2
    a = mv[mv["bookmaker"] == "bkA"].iloc[0]
    assert a["implied_change_raw"] == pytest.approx(1 / 2.75 - 1 / 3.0)
    xb = cross_book_summary(c)
    assert set(xb["comparison"]) == {"CROSS_BOOK"} and int(xb["n_books"].iloc[0]) == 2


def test_identity_quarantine_on_collection():
    reg = IdentityRegistry.load()
    rows = parse_event_odds(payload({"bkA": {"Omar Marmoush": 200, "Unregistered Player": 300}}), stage="EARLY",
                            read_at_utc="2026-12-03T19:00:00Z", lane="EPL", fixture_id=FID)
    out = {r["player_name_raw"]: r for r in attach_identity(rows, reg, FID)}
    assert out["Omar Marmoush"]["identity_status"] == "MATCHED" and out["Omar Marmoush"]["player_id"] == "AITA-P-000001"
    assert out["Unregistered Player"]["identity_status"] == "QUARANTINED"
    assert attach_identity(rows, reg, "NOPE")[0]["identity_reason"] == "UNKNOWN_FIXTURE"


def test_market_only_excluded_from_validation_paths(cfg):
    df = pd.DataFrame({"research_label": ["MARKET_ONLY_RESEARCH"], "y": [1]})
    with pytest.raises(ValueError, match="MARKET_ONLY"):
        assert_no_market_only(df, "calibration")
    from aita_atgs.backtest import champion_report
    with pytest.raises(ValueError, match="MARKET_ONLY"):
        champion_report(df.assign(fold=0, match_id="m", lane="EPL"), cfg)
    assert_no_market_only(pd.DataFrame({"y": [1]}), "ok")  # unlabelled model rows pass


def test_grading_requires_verified_book_rules():
    assert grading_allowed("draftkings", {}) == (False, "BOOK_RULES_UNVERIFIED")
    assert grading_allowed("bk", {"bk": {"verified": True}}) == (True, "OK")


def _getter(responses):
    it = iter(responses)

    def g(path, params, key):
        return next(it)
    return g


@pytest.mark.parametrize("resp,match", [
    ((429, {"x-requests-remaining": "10"}, {"message": "too many"}), "QUOTA_EXHAUSTED"),
    ((401, {"x-requests-remaining": "0"}, {"error_code": "OUT_OF_USAGE_CREDITS"}), "QUOTA_EXHAUSTED"),
    ((200, {"x-requests-remaining": "0", "x-requests-last": "1"}, {"bookmakers": []}), "QUOTA_EXHAUSTED"),
])
def test_api_quota_exhaustion_stops(resp, match):
    g = CreditGuard(cap=10)
    with pytest.raises(QuotaExhausted, match=match):
        capture_event("soccer_epl", "ev1", key="k", guard=g, getter=_getter([resp]))
    assert len(g.log) == 1 and g.log[0]["status"] == resp[0]


def test_budget_cap_blocks_before_request_and_retries_cost():
    g = CreditGuard(cap=1)
    calls = []

    def g500(path, params, key):
        calls.append(1)
        return 500, {"x-requests-last": "1", "x-requests-remaining": "400"}, {"error": "server"}
    with pytest.raises(QuotaExhausted, match="BUDGET_CAP"):
        capture_event("soccer_epl", "ev1", key="k", guard=g, retries=2, getter=g500)
    assert len(calls) == 1 and g.spent == 1  # second attempt refused before any request
    g2 = CreditGuard(cap=5)
    st, _, attempts = capture_event("soccer_epl", "ev1", key="k", guard=g2, retries=2, getter=_getter([
        (500, {"x-requests-last": "1", "x-requests-remaining": "400"}, {}),
        (200, {"x-requests-last": "1", "x-requests-remaining": "399"}, {"bookmakers": []})]))
    assert st == 200 and len(attempts) == 2 and g2.spent == 2 and attempts[0]["status"] == 500


def test_stage_windows():
    ko = pd.Timestamp("2026-12-03T20:00:00Z")
    assert stage_window_ok("CONFIRMED_LINEUP", ko, ko - pd.Timedelta(minutes=50))[0]
    assert stage_window_ok("CONFIRMED_LINEUP", ko, ko - pd.Timedelta(hours=5))[1].startswith("TOO_EARLY")
    assert stage_window_ok("PRE_KICKOFF", ko, ko - pd.Timedelta(minutes=5))[0]
    assert stage_window_ok("PRE_KICKOFF", ko, ko + pd.Timedelta(minutes=1))[1] == "KICKED_OFF"


def _load(name):
    spec = importlib.util.spec_from_file_location(name, REPO / "scripts" / f"{name}.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_sportmonks_acceptance_evaluator():
    sm = _load("sportmonks_trial_acceptance")
    T = sm.TYPE
    lineup = [{"team_id": t, "type_id": 11, "details": [{"type_id": T["minutes"]}],
               "xglineup": [{"type_id": T["xg"]}, {"type_id": T["xgot"]}]} for t in (1, 2) for _ in range(11)]
    fx = {"lineups": lineup, "xgfixture": [{"type_id": T["xg"]}, {"type_id": T["goals_prevented"]}],
          "events": [{"type": {"developer_name": "SUBSTITUTION"}}], "sidelined": []}
    r = sm.evaluate_fixtures([fx, fx])
    assert r["C3_starting_xi_11"]["verdict"] == "PASS" and r["C5_player_xg"]["verdict"] == "PASS"
    assert r["C8_goals_prevented"]["verdict"] == "PASS" and r["C13_player_npxg"]["verdict"] == "GAP"
    bad = dict(fx, lineups=lineup[:10] + lineup[11:])
    assert sm.evaluate_fixtures([bad])["C3_starting_xi_11"]["verdict"] == "FAIL"
    assert sm.evaluate_fixtures([])["C4_minutes"]["verdict"] == "NO_SAMPLE"
    assert sm.licence_item({"sources": {"sportmonks": {"status": "UNRESOLVED"}}})["verdict"] == "FAIL"
    assert sm.overall({"EPL": {"fixture_contract": r}}) == "ACCEPT_WITH_GAPS"
    assert sm.overall({"EPL": {"x": {"verdict": "UNVERIFIED_PATH"}}}) == "REJECT"
    assert sm.main([]) == 0  # dry run, no request


def test_capture_labels_budget_and_compare(tmp_path, monkeypatch, capsys):
    cap = _load("odds_api_capture_pilot")
    from aita_atgs.ledger import AppendOnlyLedger
    from aita_atgs.market_collection import stage_label
    assert stage_label("PRE_KICKOFF", 7.9, None) == "PRE_KICKOFF_T_MINUS_8"
    assert stage_label("CONFIRMED_LINEUP", 50.2, None) == "LINEUP_WINDOW_UNVERIFIED_T_MINUS_50"
    assert stage_label("CONFIRMED_LINEUP", 50.2, "https://club/lineup") == "CONFIRMED_LINEUP_T_MINUS_50"
    monkeypatch.setattr(cap, "OUT", tmp_path)
    monkeypatch.setattr(cap, "REPO", tmp_path)
    monkeypatch.setattr(cap, "stage_window_ok", lambda *a, **k: (True, "IN_WINDOW"))
    monkeypatch.setattr(cap, "_read_key", lambda *a: "k")
    prices = iter([{"bkA": {"Omar Marmoush": 200, "Nobody Known": 400}}, {"bkA": {"Omar Marmoush": 175, "Nobody Known": 400}}])

    def fake_capture(sk, ev, *, key, guard, retries, tag):
        guard.before(1)
        rec = guard.after(200, {"x-requests-last": "1", "x-requests-remaining": "470"}, {}, 1, tag, 0)
        return 200, payload(next(prices)), [rec]
    monkeypatch.setattr(cap, "capture_event", fake_capture)
    reg = IdentityRegistry.load()
    led = AppendOnlyLedger(tmp_path / "ledger.jsonl")
    ns = type("A", (), {})

    def args(stage, ev=None):
        a = ns()
        a.fixture, a.stage, a.execute, a.max_credits, a.retries = FID, stage, True, 1, 0
        a.ignore_window, a.lineup_evidence, a.env_file = False, ev, ""
        return a
    assert cap.cmd_capture(args("CONFIRMED_LINEUP"), reg, led) == 0
    assert cap.cmd_capture(args("PRE_KICKOFF"), reg, led) == 0
    recs = led.records()
    assert recs[0]["stage"].startswith("LINEUP_WINDOW_UNVERIFIED_T_MINUS_") and recs[0]["lineup_verified"] is False
    assert recs[1]["stage"].startswith("PRE_KICKOFF_T_MINUS_") and recs[1]["closing_line_status"] == "NOT_ASSUMED_CLOSE"
    bd = recs[1]["identity_breakdown"]
    assert bd == {"matched": 1, "unmatched_unknown_alias": 1, "quarantined_known_alias": 0}
    assert recs[1]["credits_spent"] == 1 and recs[1]["requests_remaining"] == "470"
    # compare: rename the first capture to act as EARLY baseline is not allowed; compare needs an EARLY entry
    with pytest.raises(SystemExit):
        cap.cmd_compare(type("C", (), {"fixture": FID})(), reg, led)
    # pilot budget: fill ledger to 10 credits, next capture refused before any request
    for i in range(8):
        led.append({"fixture_id": "X", "stage": "PRE_KICKOFF_T_MINUS_8", "credits_spent": 1}, f"fill{i}")
    with pytest.raises(SystemExit, match="pilot budget"):
        cap.cmd_capture(args("PRE_KICKOFF"), reg, led)


def test_one_shot_runner_parsing_and_limits():
    import importlib.util
    from pathlib import Path as _P
    spec = importlib.util.spec_from_file_location("runner", _P(__file__).resolve().parents[1] / "scripts" / "pilot_capture_runner.py")
    runner = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(runner)
    when, fx, st = runner.parse_job("2026-12-04T18:40:00Z|AITA-F-BUNDESLIGA-2026-12-04-BAYERN-PADERBORN|CONFIRMED_LINEUP")
    assert when.isoformat() == "2026-12-04T18:40:00+00:00" and st == "CONFIRMED_LINEUP"
    for bad in ["2026-12-04T18:40:00Z|AITA-F-X|EARLY", "nonsense", "2026-12-04T18:40:00Z|bad-id|PRE_KICKOFF"]:
        with pytest.raises(SystemExit):
            runner.parse_job(bad)
    jobs = ["--job", "2030-01-01T00:00:00Z|AITA-F-X|PRE_KICKOFF"] * 11
    with pytest.raises(SystemExit, match="ceiling"):
        runner.main(jobs + ["--dry-run"])
    assert runner.main(jobs[:2] + ["--dry-run"]) == 0
