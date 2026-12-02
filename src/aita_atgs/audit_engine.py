"""Settlement, grading and gate-ladder reporting. Every printed row is graded explicitly."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

import numpy as np

from .calibration import EPS, brier, log_loss, reliability_table
from .clv_tracker import clv_pct, prob_move_pp, summarize_clv
from .risk_engine import BookRule
from .schemas import AuditRow, CloseQuality, Decision, Settlement


@dataclass(frozen=True)
class OfficialResult:
    fixture_id: str
    player_id: str
    participated: bool | None
    minutes: float | None
    goals_regulation: int | None   # regulation + stoppage, excluding shootouts
    goals_extra_time: int = 0
    source: str = ""
    status: str = "FINAL"          # FINAL | ABANDONED | POSTPONED | PENDING


def settle(result: OfficialResult | None, rule: BookRule | None) -> Settlement:
    if result is None or result.status != "FINAL" or result.goals_regulation is None or result.participated is None:
        return Settlement.PENDING
    if rule is None or not rule.verified:
        return Settlement.PENDING  # cannot grade book settlement under unverified rules
    if not result.participated:
        return Settlement.VOID if rule.void_if_no_participation else Settlement.LOSS
    goals = result.goals_regulation + (result.goals_extra_time if rule.includes_extra_time else 0)
    return Settlement.WIN if goals > 0 else Settlement.LOSS


def scorer_outcome(result: OfficialResult | None) -> int | None:
    """Model target: unconditional score >=1 in regulation+stoppage (independent of book rules)."""
    if result is None or result.status != "FINAL" or result.goals_regulation is None:
        return None
    return int(result.goals_regulation > 0)


def pnl_units(settlement: Settlement, d_entry: float | None, stake: float) -> float | None:
    if stake <= 0 or d_entry is None:
        return None
    return {Settlement.WIN: stake * (d_entry - 1.0), Settlement.LOSS: -stake, Settlement.VOID: 0.0}.get(settlement)


def grade_row(*, entry_id: str, decision: dict, forecast: dict, result: OfficialResult | None, rule: BookRule | None,
              d_entry: float | None, close: dict | None, graded_at: datetime, p_model: float) -> AuditRow:
    st = settle(result, rule)
    y = scorer_outcome(result)
    stake = float(decision.get("hypothetical_stake_units") or 0.0)
    cq = CloseQuality(close["quality"]) if close else CloseQuality.MISSING_CLOSE
    d_close = close["odds_decimal"] if (close and cq == CloseQuality.VALID_CLOSE) else None
    return AuditRow(
        entry_id=entry_id, decision_id=decision["decision_id"], forecast_id=forecast["forecast_id"],
        official_source=result.source if result else None,
        player_scored=(bool(y) if y is not None else None),
        actual_participated=result.participated if result else None,
        actual_minutes=result.minutes if result else None,
        settlement=st,
        close_snapshot_id=close.get("snapshot_id") if close else None, close_quality=cq,
        clv_pct=clv_pct(d_entry, d_close) if d_entry else None,
        prob_move_pp=prob_move_pp(d_entry, d_close) if d_entry else None,
        pnl_units=pnl_units(st, d_entry, stake) if decision["decision"] == Decision.PAPER_CANDIDATE else None,
        brier=((p_model - y) ** 2) if y is not None else None,
        logloss=(-(y * np.log(max(p_model, EPS)) + (1 - y) * np.log(max(1 - p_model, EPS)))) if y is not None else None,
        graded_at_utc=graded_at,
    )


def gate_report(rows: list[dict], gates=(30, 50, 100)) -> dict:
    """n = unique settled non-void paper entries. Gates never authorise promotion by themselves."""
    paper = [r for r in rows if r.get("decision") == "PAPER_CANDIDATE"]
    settled = [r for r in paper if r.get("settlement") in ("WIN", "LOSS")]
    n = len({r["decision_id"] for r in settled})
    pnl = [float(r["pnl_units"]) for r in settled if r.get("pnl_units") is not None]
    stakes = sum(float(r.get("hypothetical_stake_units") or 0) for r in settled)
    graded = [r for r in rows if r.get("player_scored") is not None]
    p = [float(r["p_model"]) for r in graded]
    y = [int(bool(r["player_scored"])) for r in graded]
    cum = np.cumsum(pnl) if pnl else np.array([])
    dd = float(np.max(np.maximum.accumulate(cum) - cum)) if len(cum) else 0.0
    return {
        "n_forecast_rows": len(rows),
        "n_graded_forecasts": len(graded),
        "n_paper_entries": len(paper),
        "n_settled_nonvoid": n,
        "n_void": sum(r.get("settlement") == "VOID" for r in paper),
        "n_pending": sum(r.get("settlement") == "PENDING" for r in paper),
        "distinct_matches": len({r.get("fixture_id") for r in rows}),
        "paper_roi": (sum(pnl) / stakes) if stakes else None,
        "paper_pnl_units": sum(pnl) if pnl else 0.0,
        "max_drawdown_units": dd,
        "brier_all": brier(p, y) if y else None,
        "logloss_all": log_loss(p, y) if y else None,
        "reliability": reliability_table(p, y) if y else [],
        "clv": summarize_clv([r.get("clv_pct") for r in settled]),
        "gates": {g: ("REACHED" if n >= g else f"{n}/{g}") for g in gates},
        "promotion_authorized": False,
        "note": "Gate status is review evidence only; owner approval required. Shadow mode only.",
    }
