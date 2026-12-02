"""Closing-line value. CLV is process evidence, not realised profit. No close -> None, never 0."""

from __future__ import annotations

from datetime import datetime, timedelta

from .schemas import CloseQuality


def clv_pct(d_entry: float, d_close: float | None) -> float | None:
    """Same-book price CLV% = 100*(d_entry/d_close - 1); positive = favourable."""
    if d_close is None:
        return None
    if not (d_entry > 1 and d_close > 1):
        raise ValueError("decimal odds must be > 1")
    return 100.0 * (d_entry / d_close - 1.0)


def prob_move_pp(d_entry: float, d_close: float | None) -> float | None:
    """Probability movement in percentage points, vig-included: 100*(1/d_close - 1/d_entry)."""
    if d_close is None:
        return None
    return 100.0 * (1.0 / d_close - 1.0 / d_entry)


def classify_close(
    *,
    quote_time: datetime | None,
    capture_time: datetime | None,
    actual_kickoff: datetime,
    status: str | None,
    rules_match: bool,
    max_age_s: int = 300,
    window_min: tuple[int, int] = (1, 5),
) -> CloseQuality:
    """Tag a candidate close quote. Never upgrades a stale or missing close."""
    if capture_time is None:
        return CloseQuality.MISSING_CLOSE
    if not rules_match:
        return CloseQuality.RULE_MISMATCH
    if status and status.upper() in {"SUSPENDED", "CLOSED"}:
        return CloseQuality.SUSPENDED
    if quote_time is None:
        return CloseQuality.UNKNOWN_TIMESTAMP
    if quote_time >= actual_kickoff or capture_time >= actual_kickoff:
        return CloseQuality.MISSING_CLOSE  # post-kickoff quotes are never a close
    lo, hi = window_min
    if not (actual_kickoff - timedelta(minutes=hi) <= capture_time <= actual_kickoff - timedelta(minutes=lo)):
        return CloseQuality.STALE_CLOSE
    if (capture_time - quote_time).total_seconds() > max_age_s:
        return CloseQuality.STALE_CLOSE
    return CloseQuality.VALID_CLOSE


def summarize_clv(values: list[float | None]) -> dict:
    vals = [v for v in values if v is not None]
    n = len(vals)
    if n == 0:
        return {"n_valid": 0, "n_total": len(values), "mean": None, "median": None, "positive_share": None}
    s = sorted(vals)
    med = s[n // 2] if n % 2 else 0.5 * (s[n // 2 - 1] + s[n // 2])
    return {
        "n_valid": n,
        "n_total": len(values),
        "coverage": n / len(values),
        "mean": sum(vals) / n,
        "median": med,
        "positive_share": sum(v > 0 for v in vals) / n,
    }
