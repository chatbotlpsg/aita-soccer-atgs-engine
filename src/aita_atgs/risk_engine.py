"""Deterministic shadow risk gates and pricing rows. No live execution path exists.

Reason codes are always logged; every forecast row receives a decision (including PASS).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from .config import assert_shadow, sha256_obj
from .ev_engine import ev_pct, ev_pct_with_void, void_aware_probs
from .fair_odds import break_even
from .schemas import Decision, DecisionRow, OddsSnapshot, PricingRow

CRITICAL_FLAG_PREFIXES = ("TEAM_UNRATED", "LEAGUE_UNLINKED", "NO_RECENT_APPEARANCES", "SHARE_NO_HISTORY",
                          "GK_UNKNOWN", "OPTIMIZER_WARNING", "MINUTES_PRIOR_UNINFORMATIVE",
                          "LICENCE_UNRESOLVED")


@dataclass(frozen=True)
class BookRule:
    rules_id: str
    void_if_no_participation: bool
    includes_extra_time: bool = False
    own_goals_count: bool = False
    verified: bool = False


def model_probability(f: dict) -> tuple[float, str]:
    if f.get("p_calibrated") not in (None, ""):
        return float(f["p_calibrated"]), "CALIBRATED"
    if f.get("p_raw_mc") not in (None, ""):
        return float(f["p_raw_mc"]), "RAW_MC"
    return float(f["p_raw_analytic"]), "RAW_ANALYTIC"


def price_row(f: dict, snap: OddsSnapshot, rule: BookRule | None, benchmark: tuple[float | None, str, int],
              signal_tags: list[str]) -> PricingRow:
    p, _ = model_probability(f)
    p_low = f.get("p_low")
    p_low = min(float(p_low), p) if p_low not in (None, "") else None
    d = snap.odds_decimal
    if rule is not None and rule.verified:
        pp = float(f["p_participate"])
        pw, pl, pv = void_aware_probs(min(p, pp), pp, rule.void_if_no_participation)
        ev = ev_pct_with_void(pw, pl, pv, d)
        ev_low = ev_pct_with_void(*void_aware_probs(min(p_low, pp), pp, rule.void_if_no_participation), d) \
            if p_low is not None else None
        val = "RULE_VERIFIED"
    else:
        ev = ev_pct(p, d)
        ev_low = ev_pct(p_low, d) if p_low is not None else None
        val = "RULE_UNVERIFIED"
    return PricingRow(
        forecast_id=f["forecast_id"], forecast_hash=sha256_obj(f), snapshot_id=snap.snapshot_id, lane=snap.lane,
        fixture_id=snap.fixture_id, player_id=snap.player_id, bookmaker_id=snap.bookmaker_id, odds_decimal=d,
        odds_american=snap.odds_american, quote_source_updated_at_utc=snap.source_updated_at_utc,
        quote_fetched_at_utc=snap.fetched_at_utc, rules_id=snap.rules_id, p_model=p, p_model_low=p_low,
        break_even=break_even(d), ev_pct=ev, ev_low_pct=ev_low, benchmark_p=benchmark[0],
        benchmark_method=f"{benchmark[1]}:n={benchmark[2]}", signal_tags="|".join(signal_tags),
        quote_validation=f"{val}|{snap.freshness_status}|{snap.mapping_status}",
    )


def decide(f: dict, pricing: PricingRow | None, snap: OddsSnapshot | None, *, risk_cfg: dict, lane_status: str,
           decided_at: datetime, uncertainty_validated: bool = False, strategy: str = "INDEPENDENT_MODEL") -> DecisionRow:
    assert_shadow(risk_cfg.get("mode"))
    th = risk_cfg["thresholds"]
    reasons: list[str] = []
    decision: Decision | None = None
    flags = [x for x in (f.get("quality_flags") or "").split("|") if x]

    if f.get("source_kind") == "SYNTHETIC_TEST":
        decision, reasons = Decision.BLOCKED, ["SYNTHETIC_DATA_NOT_ELIGIBLE"]
    elif lane_status != "ACTIVE":
        decision, reasons = Decision.BLOCKED, [f"LANE_{lane_status}"]
    if decision is None:
        crit = [x for x in flags if x.startswith(CRITICAL_FLAG_PREFIXES)]
        if crit:
            reasons.append("MISSING_CRITICAL_INPUT:" + ",".join(sorted(crit)[:3]))
        if th.get("require_confirmed_starter", True) and f.get("start_status") != "CONFIRMED_STARTER":
            reasons.append("UNCONFIRMED_STARTER")
        if any(x.startswith("WATCH:") for x in flags):
            reasons.append("INTEL_UNRESOLVED")
        if reasons:
            decision = Decision.WATCH
    if decision is None:
        if snap is None or pricing is None:
            decision, reasons = Decision.PASS, ["NO_VALID_QUOTE"]
        elif snap.freshness_status != "FRESH":
            decision, reasons = Decision.PASS, [f"QUOTE_{snap.freshness_status}"]
        elif snap.rules_id is None or "RULE_UNVERIFIED" in pricing.quote_validation:
            decision, reasons = Decision.PASS, ["RULES_UNVERIFIED"]
        elif pricing.ev_pct < th["min_point_ev_pct"]:
            decision, reasons = Decision.PASS, ["LOW_EV"]
        elif pricing.ev_low_pct is None or pricing.ev_low_pct <= th["min_conservative_ev_pct"]:
            decision, reasons = Decision.PASS, ["CONSERVATIVE_EV_NOT_POSITIVE"]
    if decision is None:
        if f.get("p_calibrated") in (None, ""):
            decision, reasons = Decision.RESEARCH_ONLY, ["UNCALIBRATED"]
        elif th.get("require_validated_uncertainty", True) and not uncertainty_validated:
            decision, reasons = Decision.RESEARCH_ONLY, ["UNCERTAINTY_MODEL_UNVALIDATED"]
        else:
            decision, reasons = Decision.PAPER_CANDIDATE, ["ALL_GATES_PASSED"]
    stake = float(risk_cfg.get("paper_stake_units", 1.0)) if decision == Decision.PAPER_CANDIDATE else 0.0
    sid = snap.snapshot_id if snap else None
    return DecisionRow(
        decision_id=sha256_obj([f["forecast_id"], sid, strategy, risk_cfg.get("policy_version")])[:24],
        forecast_id=f["forecast_id"], snapshot_id=sid, lane=f["lane"], fixture_id=f["fixture_id"],
        player_id=f["player_id"], strategy=strategy, decision=decision, reason_codes="|".join(reasons),
        hypothetical_stake_units=stake, decided_at_utc=decided_at, policy_version=risk_cfg.get("policy_version", "?"),
    )
