import math
from datetime import UTC, datetime, timedelta

import pytest

from aita_atgs.clv_tracker import classify_close, clv_pct, prob_move_pp, summarize_clv
from aita_atgs.ev_engine import conditional_ev_pct_given_action, ev_pct, ev_pct_with_void, void_aware_probs
from aita_atgs.fair_odds import (
    american_to_decimal,
    break_even,
    decimal_to_american,
    fair_american,
    fair_decimal,
    odds_agree,
    poisson_p_score,
)
from aita_atgs.schemas import CloseQuality


@pytest.mark.parametrize("a,d", [(100, 2.0), (130, 2.3), (-135, 1 + 100 / 135), (250, 3.5)])
def test_american_decimal_roundtrip(a, d):
    assert american_to_decimal(a) == pytest.approx(d)
    assert decimal_to_american(d) == pytest.approx(a)


def test_minus_100_is_even():
    assert american_to_decimal(-100) == pytest.approx(2.0)


@pytest.mark.parametrize("bad", [99, -99, 0, 50, float("nan"), float("inf")])
def test_invalid_american(bad):
    with pytest.raises(ValueError):
        american_to_decimal(bad)


def test_fair_odds_boundaries():
    assert fair_decimal(0.0) is None and fair_american(0.0) is None and fair_american(1.0) is None
    assert fair_decimal(1.0) == 1.0
    assert fair_american(0.5) == pytest.approx(100.0)
    assert fair_american(0.25) == pytest.approx(300.0)
    assert fair_american(0.6) == pytest.approx(-150.0)
    with pytest.raises(ValueError):
        fair_decimal(1.2)


def test_break_even_and_ev():
    assert break_even(2.5) == pytest.approx(0.4)
    assert ev_pct(0.5, 2.2) == pytest.approx(10.0)
    assert ev_pct(0.4, 2.5) == pytest.approx(0.0)
    with pytest.raises(ValueError):
        ev_pct(0.5, 1.0)


def test_void_ev_and_conditional():
    pw, pl, pv = void_aware_probs(0.3, 0.8, True)
    assert (pw, pl, pv) == pytest.approx((0.3, 0.5, 0.2))
    assert ev_pct_with_void(pw, pl, pv, 3.0) == pytest.approx(100 * (0.3 * 2 - 0.5))
    assert conditional_ev_pct_given_action(pw, pl, 3.0) == pytest.approx(ev_pct(0.3 / 0.8, 3.0))
    assert void_aware_probs(0.3, 0.8, False) == pytest.approx((0.3, 0.7, 0.0))
    with pytest.raises(ValueError):
        ev_pct_with_void(0.3, 0.3, 0.3, 2.0)
    with pytest.raises(ValueError):
        void_aware_probs(0.9, 0.8, True)


def test_poisson_score():
    assert poisson_p_score(0.0) == 0.0
    assert poisson_p_score(0.7) == pytest.approx(1 - math.exp(-0.7))


def test_odds_agree():
    assert odds_agree(150, 2.5) and odds_agree(None, 2.5) and not odds_agree(150, 2.0)


def test_clv_null_not_zero():
    assert clv_pct(2.5, None) is None and prob_move_pp(2.5, None) is None
    assert clv_pct(2.5, 2.0) == pytest.approx(25.0)
    assert prob_move_pp(2.5, 2.0) == pytest.approx(10.0)
    s = summarize_clv([10.0, None, -5.0])
    assert s["n_valid"] == 2 and s["coverage"] == pytest.approx(2 / 3) and s["positive_share"] == 0.5


def test_close_classification():
    ko = datetime(2026, 12, 9, 20, 0, tzinfo=UTC)
    ok = dict(actual_kickoff=ko, status="OPEN", rules_match=True)
    m = timedelta(minutes=1)
    assert classify_close(quote_time=ko - 3 * m, capture_time=ko - 2 * m, **ok) == CloseQuality.VALID_CLOSE
    assert classify_close(quote_time=None, capture_time=None, **ok) == CloseQuality.MISSING_CLOSE
    assert classify_close(quote_time=ko - 20 * m, capture_time=ko - 2 * m, **ok) == CloseQuality.STALE_CLOSE
    assert classify_close(quote_time=ko - 30 * m, capture_time=ko - 30 * m, **ok) == CloseQuality.STALE_CLOSE
    assert classify_close(quote_time=ko + m, capture_time=ko + m, **ok) == CloseQuality.MISSING_CLOSE
    assert classify_close(quote_time=None, capture_time=ko - 2 * m, **ok) == CloseQuality.UNKNOWN_TIMESTAMP
    assert classify_close(quote_time=ko - 3 * m, capture_time=ko - 2 * m, actual_kickoff=ko, status="SUSPENDED",
                          rules_match=True) == CloseQuality.SUSPENDED
    assert classify_close(quote_time=ko - 3 * m, capture_time=ko - 2 * m, actual_kickoff=ko, status="OPEN",
                          rules_match=False) == CloseQuality.RULE_MISMATCH
