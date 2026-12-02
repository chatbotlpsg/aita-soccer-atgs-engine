from datetime import UTC, datetime, timedelta

import pytest

from aita_atgs.audit_engine import OfficialResult, gate_report, pnl_units, settle
from aita_atgs.config import REPO_ROOT, load_config
from aita_atgs.errors import AdapterNotVerifiedError, NonShadowModeError
from aita_atgs.odds_adapter import Crosswalk, consensus, load_mapping, normalize
from aita_atgs.risk_engine import BookRule, decide, price_row
from aita_atgs.schemas import Decision, Lane, OddsSnapshot, Settlement

KO = datetime(2026, 12, 9, 20, 0, tzinfo=UTC)
DT = KO - timedelta(hours=1)
MAP = {"verified": True, "columns": {"provider_event_id": "e", "player_name": "n", "provider_player_id": "pp",
                                     "bookmaker_id": "b", "odds_decimal": "d", "odds_american": "a", "side": "s",
                                     "fetched_at_utc": "f", "source_updated_at_utc": "u", "status": "st"}}
CW = Crosswalk({"E1": {"fixture_id": "F1", "kickoff_utc": KO, "season": "2026/27"}}, {"PX9": "P9"},
               {"F1": [("P1", "Kylian Mbappé", "T1"), ("P2", "J. Silva", "T2"), ("P3", "J Silva", "T2"),
                       ("P9", "Someone", "T1")]})


def _row(**kw):
    ts = (DT - timedelta(seconds=30)).isoformat()
    r = {"e": "E1", "n": "Kylian Mbappe", "pp": "", "b": "bk1", "d": "2.50", "a": "150", "s": "YES", "f": ts, "u": ts,
         "st": "OPEN"}
    r.update(kw)
    return r


def _norm(rows):
    return normalize(rows, b"raw", MAP, CW, run_id="R", lane=Lane.UCL, decision_time=DT, rules_id=None)


def test_real_mapping_unverified_refused():
    with pytest.raises(AdapterNotVerifiedError):
        load_mapping(REPO_ROOT / "config" / "odds_adapter_mapping.yaml")


def test_accent_insensitive_exact_name_and_provider_id():
    snaps, rej = _norm([_row(), _row(n="whatever", pp="PX9")])
    assert not rej and {s.player_id for s in snaps} == {"P1", "P9"}
    assert snaps[0].freshness_status == "FRESH"


@pytest.mark.parametrize("kw,reason", [
    ({"e": "NOPE"}, "REJECT_UNMAPPED_EVENT"),
    ({"n": "Unknown Player"}, "REJECT_UNMATCHED_PLAYER"),
    ({"n": "J Silva"}, "REJECT_AMBIGUOUS_NAME"),
    ({"d": "1.0", "a": ""}, "REJECT_BAD_PRICE"),
    ({"d": "2.0", "a": "150"}, "REJECT_AMERICAN_DECIMAL_DISAGREE"),
    ({"f": "2026-12-09T19:00:00"}, "REJECT_FETCHED_TS_MISSING_OR_NAIVE"),
    ({"st": "SUSPENDED"}, "REJECT_SUSPENDED"),
    ({"f": (KO + timedelta(minutes=1)).isoformat()}, "REJECT_POST_KICKOFF"),
])
def test_rejections(kw, reason):
    snaps, rej = _norm([_row(**kw)])
    assert not snaps and rej[0]["reason"] == reason


def test_stale_and_unknown_freshness():
    old = (DT - timedelta(minutes=10)).isoformat()
    snaps, _ = _norm([_row(u=old)])
    assert snaps[0].freshness_status == "STALE"
    snaps, _ = _norm([_row(u="")])
    assert snaps[0].freshness_status == "FRESHNESS_UNKNOWN"


def test_duplicate_conflict_removes_both():
    snaps, rej = _norm([_row(), _row(d="2.60", a="160")])
    assert not snaps and rej[0]["reason"] == "REJECT_DUPLICATE_CONFLICT"
    snaps, rej = _norm([_row(), _row()])  # exact duplicate: deduplicated, kept once
    assert len(snaps) == 1 and not rej


def test_consensus_yes_only_is_raw():
    snaps, _ = _norm([_row(b="b1"), _row(b="b2", d="3.0", a="200")])
    p, method, n = consensus(snaps)
    assert method == "RAW_IMPLIED_MEDIAN" and n == 2 and p == pytest.approx((0.4 + 1 / 3) / 2)
    p, method, n = consensus(snaps, exclude_book="b1")
    assert n == 1


def _snap(fresh="FRESH", rules="R1", d=3.0):
    return OddsSnapshot(snapshot_id="S", run_id="R", lane="UCL", fixture_id="F1", provider_event_id="E1",
                        kickoff_utc=KO, player_id="P1", player_name="x", bookmaker_id="bk", market_type="ATGS",
                        odds_decimal=d, source_updated_at_utc=DT, fetched_at_utc=DT, rules_id=rules,
                        raw_hash="h", mapping_status="MAPPED_EXACT_NAME", freshness_status=fresh)


def _f(**kw):
    f = {"forecast_id": "F", "lane": "UCL", "fixture_id": "F1", "player_id": "P1", "start_status": "CONFIRMED_STARTER",
         "quality_flags": "", "source_kind": "REAL", "p_raw_analytic": 0.45, "p_raw_mc": "", "p_calibrated": 0.45,
         "p_low": 0.40, "p_participate": 1.0}
    f.update(kw)
    return f


RULE = BookRule("R1", True, verified=True)


def _decide(f, snap, lane="ACTIVE", rule=RULE, validated=True, risk=None):
    cfg = load_config()
    pr = price_row(f, snap, rule, (None, "UNAVAILABLE", 0), []) if snap else None
    return decide(f, pr, snap, risk_cfg=risk or cfg.risk, lane_status=lane, decided_at=DT,
                  uncertainty_validated=validated)


def test_gate_ladder_each_reason():
    assert _decide(_f(), _snap()).decision == Decision.PAPER_CANDIDATE
    d = _decide(_f(), _snap())
    assert d.hypothetical_stake_units == 1.0 and d.label == "paper_quote"
    assert _decide(_f(source_kind="SYNTHETIC_TEST"), _snap()).decision == Decision.BLOCKED
    assert _decide(_f(), _snap(), lane="BLOCKED").decision == Decision.BLOCKED
    assert _decide(_f(start_status="PROJECTED"), _snap()).decision == Decision.WATCH
    assert _decide(_f(quality_flags="TEAM_UNRATED:x"), _snap()).decision == Decision.WATCH
    assert _decide(_f(quality_flags="WATCH:UNVERIFIED_INTEL:1"), _snap()).decision == Decision.WATCH
    assert _decide(_f(), None).reason_codes == "NO_VALID_QUOTE"
    assert _decide(_f(), _snap(fresh="STALE")).reason_codes == "QUOTE_STALE"
    assert _decide(_f(), _snap(fresh="FRESHNESS_UNKNOWN")).decision == Decision.PASS
    assert _decide(_f(), _snap(rules=None), rule=None).reason_codes == "RULES_UNVERIFIED"
    assert _decide(_f(), _snap(d=2.3)).reason_codes == "LOW_EV"
    assert _decide(_f(p_low=0.30), _snap()).reason_codes == "CONSERVATIVE_EV_NOT_POSITIVE"
    assert _decide(_f(p_calibrated=""), _snap()).reason_codes == "UNCALIBRATED"
    assert _decide(_f(), _snap(), validated=False).reason_codes == "UNCERTAINTY_MODEL_UNVALIDATED"
    for dd in (_decide(_f(start_status="PROJECTED"), _snap()), _decide(_f(), None)):
        assert dd.hypothetical_stake_units == 0.0


def test_decide_refuses_live_mode():
    cfg = load_config()
    with pytest.raises(NonShadowModeError):
        _decide(_f(), _snap(), risk={**cfg.risk, "mode": "live"})


def test_void_aware_pricing():
    pr = price_row(_f(p_participate=0.8, p_calibrated=0.3, p_low=0.25, start_status="PROJECTED"), _snap(), RULE,
                   (None, "UNAVAILABLE", 0), [])
    assert pr.ev_pct == pytest.approx(100 * (0.3 * 2.0 - 0.5))


def test_settlement_cases():
    win = OfficialResult("F1", "P1", True, 90, 1, source="official")
    loss = OfficialResult("F1", "P1", True, 90, 0)
    dnp = OfficialResult("F1", "P1", False, 0, 0)
    et = OfficialResult("F1", "P1", True, 120, 0, goals_extra_time=1)
    assert settle(win, RULE) == Settlement.WIN
    assert settle(loss, RULE) == Settlement.LOSS
    assert settle(dnp, RULE) == Settlement.VOID
    assert settle(dnp, BookRule("R2", False, verified=True)) == Settlement.LOSS
    assert settle(et, RULE) == Settlement.LOSS
    assert settle(et, BookRule("R3", True, includes_extra_time=True, verified=True)) == Settlement.WIN
    assert settle(None, RULE) == Settlement.PENDING
    assert settle(OfficialResult("F1", "P1", None, None, None, status="ABANDONED"), RULE) == Settlement.PENDING
    assert settle(win, BookRule("R4", True, verified=False)) == Settlement.PENDING
    assert pnl_units(Settlement.WIN, 3.0, 1.0) == 2.0
    assert pnl_units(Settlement.LOSS, 3.0, 1.0) == -1.0
    assert pnl_units(Settlement.VOID, 3.0, 1.0) == 0.0
    assert pnl_units(Settlement.PENDING, 3.0, 1.0) is None


def test_gate_report_counts_unique_nonvoid():
    rows = [
        {"decision": "PAPER_CANDIDATE", "decision_id": "a", "settlement": "WIN", "pnl_units": 2.0,
         "hypothetical_stake_units": 1, "player_scored": True, "p_model": 0.4, "fixture_id": "m1", "clv_pct": 5.0},
        {"decision": "PAPER_CANDIDATE", "decision_id": "b", "settlement": "VOID", "pnl_units": 0.0,
         "hypothetical_stake_units": 1, "player_scored": False, "p_model": 0.3, "fixture_id": "m1", "clv_pct": None},
        {"decision": "PASS", "decision_id": "c", "settlement": "PENDING", "pnl_units": None,
         "hypothetical_stake_units": 0, "player_scored": False, "p_model": 0.1, "fixture_id": "m2", "clv_pct": None},
    ]
    r = gate_report(rows)
    assert r["n_settled_nonvoid"] == 1 and r["n_void"] == 1 and r["paper_roi"] == 2.0
    assert r["n_graded_forecasts"] == 3 and r["promotion_authorized"] is False
    assert r["clv"]["n_valid"] == 1
