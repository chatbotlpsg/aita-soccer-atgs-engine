"""Mandatory Elite Goalscorer System (owner-designated, V2.1).

Owner-designated players (``config/elite_goalscorers.yaml``) are MANDATORY MODELLING CANDIDATES: every eligible fixture
in an approved lane gets an ELITE_GOALSCORER_BOARD row in every workflow phase. They are never automatic
recommendations:

* The board copies the pipeline's own frozen probability, EV and deterministic decision. It never computes or
  overrides a decision, and the config may not carry override keys.
* Club membership is NOT stored in the watchlist. It is resolved at each fixture's kickoff from the dated identity
  registry, so the list survives seasons, transfers, loans and competition changes.
* Every observation is preserved (PASS, BLOCKED, unavailable, negative EV, no fixture) in an append-only, hash-chained
  history. Nothing is filtered to positive-EV rows, so there is no selection bias.
* Phase A rows (forecast frozen before odds) may not carry market data. Phase B rows carry market data and the
  pipeline's EV and decision.
* Market rows labelled MARKET_ONLY_RESEARCH are descriptive only. Model-versus-market discrepancy is reported only when
  a valid frozen independent probability exists, and it is computed against RAW implied (margin included). It is
  never de-vigged or normalised.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd

from .calibration import brier, log_loss
from .clv_tracker import summarize_clv
from .config import CONFIG_DIR, load_yaml, sha256_obj
from .errors import DataBlockedError, FreezeViolationError
from .identity_registry import IdentityRegistry
from .ledger import AppendOnlyLedger

CHI = ZoneInfo("America/Chicago")
ELITE_CONFIG = CONFIG_DIR / "elite_goalscorers.yaml"
BOARD = "ELITE_GOALSCORER_BOARD"
PHASES = ("EARLY_A", "EARLY_B", "LATE_A", "LATE_B", "POST_MATCH")
PROBABILITY_LAYER = "FROZEN_FUNDAMENTAL"  # board p_model is always the frozen independent forecast
GRADE_FIELDS = ("player_scored", "actual_participated", "actual_minutes", "settlement", "close_quality", "clv_pct",
                "pnl_units", "brier", "logloss", "official_source", "graded_at_utc")
FORBIDDEN_PLAYER_KEYS = {"team", "team_id", "club", "club_id", "lane", "competition", "squad"}
FORBIDDEN_OVERRIDE_KEYS = {"override", "force_decision", "min_ev_override", "force_bet", "stake", "priority_stake",
                           "p_override", "probability_override", "skip_gates"}
RAW_LABEL = "RAW_IMPLIED_INCLUDES_MARGIN"
# feature -> (forecast column(s), governing feature flag or None)
FEATURES = {
    "defensive_strength": (("dsi_opponent",), None),
    "goalkeeper_strength": (("opp_keeper_rating",), "goalkeeper_adjustment"),
    "expected_minutes": (("expected_minutes",), None),
    "recent_scoring_streak": (("form_streak", "form_goals_last5"), "form_adjustment"),
    "underlying_xg": (("form_npxg_last5", "lambda_np_expected"), None),
    "shot_production": (("player_share",), None),
    "tactical_positioning": ((), "tactical_adjustment"),
    "penalty_responsibility": (("lambda_pk_expected",), None),
}


class EliteConfigError(DataBlockedError):
    pass


@dataclass(frozen=True)
class ElitePlayer:
    elite_id: str
    player_id: str
    display_name: str


@dataclass(frozen=True)
class EliteConfig:
    players: tuple[ElitePlayer, ...]
    cohort: str
    approved_lanes: tuple[str, ...]
    config_hash: str

    def by_player(self) -> dict[str, ElitePlayer]:
        return {p.player_id: p for p in self.players}


def load_elite_config(path: Path | None = None, registry: IdentityRegistry | None = None) -> EliteConfig:
    """Fail closed: unknown players, club keys or override keys refuse to load."""
    data = load_yaml(Path(path) if path else ELITE_CONFIG)
    bad = FORBIDDEN_OVERRIDE_KEYS & set(data)
    if bad:
        raise EliteConfigError(f"elite config may not override gates: {sorted(bad)}")
    players, seen_e, seen_p = [], set(), set()
    for p in data.get("players") or []:
        keys = set(p)
        if keys & FORBIDDEN_PLAYER_KEYS:
            raise EliteConfigError(f"{p.get('elite_id')}: club/competition must come from the dated registry, "
                                   f"not the watchlist ({sorted(keys & FORBIDDEN_PLAYER_KEYS)})")
        if keys & FORBIDDEN_OVERRIDE_KEYS:
            raise EliteConfigError(f"{p.get('elite_id')}: override keys are not allowed")
        e, pid = str(p["elite_id"]), str(p["player_id"])
        if not e.startswith("ATGS-ELITE-") or e in seen_e or pid in seen_p:
            raise EliteConfigError(f"invalid or duplicate elite entry {e}/{pid}")
        seen_e.add(e)
        seen_p.add(pid)
        players.append(ElitePlayer(e, pid, str(p.get("display_name", ""))))
    if not players:
        raise EliteConfigError("elite config lists no players")
    reg = registry if registry is not None else IdentityRegistry.load()
    missing = [p.player_id for p in players if p.player_id not in reg.players]
    if missing:
        raise EliteConfigError(f"elite players not in identity registry: {missing}")
    lanes = tuple(data.get("approved_lanes") or ())
    if not lanes or set(lanes) - {"LALIGA", "UCL", "EPL", "BUNDESLIGA", "LIGUE1"}:
        raise EliteConfigError(f"approved_lanes must be a subset of the five V2.1 lanes: {lanes}")
    return EliteConfig(tuple(players), str(data.get("cohort", "ATGS-00")), lanes, sha256_obj(data))


def chicago_label(ts) -> str:
    """Owner-facing America/Chicago 12-hour label, e.g. 'Tue Dec 8, 11:45 AM CT'. Storage stays UTC."""
    if ts is None or ts == "" or (isinstance(ts, float) and math.isnan(ts)):
        return ""
    t = pd.Timestamp(ts)
    t = (t.tz_convert("UTC") if t.tzinfo else t.tz_localize("UTC")).tz_convert(CHI)
    return f"{t:%a %b} {t.day}, {t.hour % 12 or 12}:{t:%M} {'AM' if t.hour < 12 else 'PM'} CT"


# ---------------------------------------------------------------------------------------- fixture discovery
def discover_fixtures(cfg: EliteConfig, registry: IdentityRegistry, listings: dict[str, list[dict]],
                      *, listing_read_utc: str, listing_source: str, now_utc: datetime | None = None) -> list[dict]:
    """Every upcoming listed fixture in an approved lane where an elite player's registry club plays at kickoff.

    Membership is resolved at each kickoff, so transfers are respected automatically. A player whose club is unknown at
    a kickoff yields no fixture there, plus one NO_REGISTRY_MEMBERSHIP row, so the gap stays visible.
    """
    now = pd.Timestamp(now_utc or datetime.now(UTC))
    out = []
    for p in cfg.players:
        found = 0
        for lane, events in sorted(listings.items()):
            if lane not in cfg.approved_lanes:
                continue
            for ev in events or []:
                ko = pd.Timestamp(ev["commence_time"])
                ko = ko.tz_convert("UTC") if ko.tzinfo else ko.tz_localize("UTC")
                if ko <= now:
                    continue
                m = registry.team_of(p.player_id, ko)
                if m is None:
                    continue
                home, _ = registry.resolve_team(ev.get("home_team", ""), ko)
                away, _ = registry.resolve_team(ev.get("away_team", ""), ko)
                if m["team_id"] not in (home, away):
                    continue
                is_home = m["team_id"] == home
                ref = f"oddsapi:{ev.get('id')}"
                fid = registry.fixture_by_provider_ref(ref)
                fstatus = registry.fixtures[fid]["verification_status"] if fid else "UNREGISTERED"
                found += 1
                out.append({
                    "elite_id": p.elite_id, "player_id": p.player_id, "player_name": p.display_name,
                    "team_id": m["team_id"], "membership_kind": m["kind"],
                    "membership_verification": m["verification_status"], "lane": lane,
                    "provider_event_id": ev.get("id"), "kickoff_utc": ko.isoformat(),
                    "kickoff_chicago": chicago_label(ko), "home_team_raw": ev.get("home_team"),
                    "away_team_raw": ev.get("away_team"), "is_home": is_home,
                    "opponent_raw": ev.get("away_team") if is_home else ev.get("home_team"),
                    "registry_fixture_id": fid, "fixture_verification": fstatus,
                    "eligibility": "ELIGIBLE_PENDING_OFFICIAL_FIXTURE" if fstatus != "OFFICIAL_VERIFIED"
                    and fstatus != "OWNER_VERIFIED" else "ELIGIBLE",
                    "listing_source": listing_source, "listing_read_utc": listing_read_utc,
                })
        if not found:
            m = registry.team_of(p.player_id, now)
            out.append({"elite_id": p.elite_id, "player_id": p.player_id, "player_name": p.display_name,
                        "team_id": m["team_id"] if m else None, "lane": None, "provider_event_id": None,
                        "kickoff_utc": None, "eligibility": "NO_REGISTRY_MEMBERSHIP" if m is None
                        else "NO_UPCOMING_LISTED_FIXTURE", "listing_source": listing_source,
                        "listing_read_utc": listing_read_utc})
    return out


def load_listing_dir(d: Path) -> dict[str, list[dict]]:
    """Read ``<LANE>_events.json`` files saved by the coverage tool (free events listing, 0 credits)."""
    out = {}
    for f in sorted(Path(d).glob("*_events.json")):
        data = json.loads(f.read_text(encoding="utf-8"))
        data = data.get("data", data) if isinstance(data, dict) else data
        out[f.name.removesuffix("_events.json")] = data if isinstance(data, list) else []
    return out


# ---------------------------------------------------------------------------------------- board
def _num(v):
    if v is None or v == "":
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(x) else x


def feature_status(f: dict | None, flags: dict) -> dict:
    """Value + availability for every tracked feature. Disabled research features are reported but not applied."""
    out = {}
    for name, (cols, flag) in FEATURES.items():
        vals = {c: _num(f.get(c)) for c in cols} if f else {}
        have = {k: v for k, v in vals.items() if v is not None}
        if flag is not None and not flags.get(flag, False):
            status = "RESEARCH_ONLY_NOT_APPLIED"
        elif not f:
            status = "UNAVAILABLE_NO_FORECAST"
        elif not cols or not have:
            status = "UNAVAILABLE"
        else:
            status = "AVAILABLE"
        out[name] = {"status": status, "values": have}
    return out


def build_board(cfg: EliteConfig, registry: IdentityRegistry, *, phase: str, run_id: str,
                fixtures: list[dict], forecasts: pd.DataFrame | None = None, pricing: pd.DataFrame | None = None,
                decisions: pd.DataFrame | None = None, quotes: pd.DataFrame | None = None,
                earlier_quotes: pd.DataFrame | None = None, grades: pd.DataFrame | None = None,
                lane_status: dict[str, str] | None = None,
                feature_flags: dict | None = None, built_at_utc: datetime | None = None) -> list[dict]:
    """One row per (elite player x eligible fixture), plus one row per elite player with no eligible fixture.

    ``fixtures``: dicts with fixture_id, lane, kickoff_utc, home_team_id, away_team_id (registry or run fixtures).
    Never filters rows and never decides. The decision column is copied from the pipeline or BLOCKED with reasons.
    """
    if phase not in PHASES:
        raise ValueError(f"phase must be one of {PHASES}")
    if phase.endswith("_A") and any(x is not None and len(x) for x in (pricing, quotes, earlier_quotes)):
        raise FreezeViolationError("Phase A elite board is forecast-only: market data may not be read before freeze")
    built = (built_at_utc or datetime.now(UTC)).isoformat()
    flags = feature_flags or {}
    lane_status = lane_status or {}
    fc = {} if forecasts is None or forecasts.empty else {
        (r["fixture_id"], r["player_id"]): r for r in forecasts.to_dict("records")}
    dec = {} if decisions is None or decisions.empty else {
        (r["fixture_id"], r["player_id"]): r for r in decisions.to_dict("records")}
    if phase == "POST_MATCH" and any(x is not None and len(x) for x in (pricing, quotes, earlier_quotes)):
        raise ValueError("POST_MATCH board grades frozen rows; market comparison belongs to Phase B")
    grd = {} if grades is None or grades.empty else {
        (r["fixture_id"], r["player_id"]): r for r in grades.to_dict("records")}
    rows = []
    for p in cfg.players:
        n = 0
        for fx in fixtures:
            ko = fx["kickoff_utc"]
            m = registry.team_of(p.player_id, ko)
            f = fc.get((fx["fixture_id"], p.player_id))
            in_fx = (m is not None and m["team_id"] in (fx["home_team_id"], fx["away_team_id"])) or f is not None
            if not in_fx or fx["lane"] not in cfg.approved_lanes:
                continue
            n += 1
            row = _row(cfg, p, fx, m, f, dec.get((fx["fixture_id"], p.player_id)), phase, run_id, built,
                       pricing, quotes, earlier_quotes, lane_status.get(fx["lane"]), flags)
            if phase == "POST_MATCH":
                g = grd.get((fx["fixture_id"], p.player_id))
                row.update({k: (g.get(k) if g else None) for k in GRADE_FIELDS})
                row["observation_status"] = f"GRADED_{g.get('settlement')}" if g else "NOT_GRADED"
            rows.append(row)
        if n == 0:
            rows.append({"board": BOARD, "cohort": cfg.cohort, "elite_id": p.elite_id, "player_id": p.player_id,
                         "player_name": p.display_name, "workflow_phase": phase, "run_id": run_id,
                         "fixture_id": None, "lane": None, "kickoff_utc": None, "kickoff_chicago": "",
                         "observation_status": "NO_ELIGIBLE_FIXTURE_IN_RUN", "decision": None,
                         "reason_codes": "NO_ELIGIBLE_FIXTURE_IN_RUN", "built_at_utc": built,
                         "elite_config_hash": cfg.config_hash,
                         "note": "Mandatory modelling candidate, not a recommendation"})
    for r in rows:
        r["observation_id"] = sha256_obj([r["elite_id"], r.get("fixture_id"), r["workflow_phase"], r["run_id"]])[:24]
    return rows


def _row(cfg, p, fx, m, f, d, phase, run_id, built, pricing, quotes, earlier, lane_status, flags) -> dict:
    reasons = []
    if m is None:
        reasons.append("NO_REGISTRY_MEMBERSHIP_AT_KICKOFF")
    if f is None:
        reasons.append("NO_INDEPENDENT_FORECAST")
    if lane_status and lane_status != "ACTIVE":
        reasons.append(f"LANE_{lane_status}")
    p_model, fid, p_src = None, None, None
    if f is not None:
        fid = f.get("forecast_id")
        p_model = _num(f.get("p_calibrated")) if _num(f.get("p_calibrated")) is not None else _num(f.get("p_raw_analytic"))
        p_src = "p_calibrated" if _num(f.get("p_calibrated")) is not None else "p_raw_analytic_uncalibrated"
        if str(f.get("source_kind")) == "SYNTHETIC_TEST":
            reasons.append("SYNTHETIC_TEST_DATA")
    row = {
        "board": BOARD, "cohort": cfg.cohort, "elite_id": p.elite_id, "player_id": p.player_id,
        "player_name": p.display_name, "team_id": m["team_id"] if m else (f.get("team_id") if f else None),
        "membership_kind": m["kind"] if m else None,
        "membership_verification": m["verification_status"] if m else None,
        "workflow_phase": phase, "run_id": run_id, "fixture_id": fx["fixture_id"], "lane": fx["lane"],
        "kickoff_utc": str(fx["kickoff_utc"]), "kickoff_chicago": chicago_label(fx["kickoff_utc"]),
        "forecast_id": fid, "p_model": p_model, "p_model_source": p_src, "probability_layer": PROBABILITY_LAYER,
        "market_overlay_strategy": None,  # ATGS-04 (market-informed) lives in a separate research layer
        "p_low": _num(f.get("p_low")) if f else None, "p_high": _num(f.get("p_high")) if f else None,
        "start_status": f.get("start_status") if f else None,
        "features_json": json.dumps(feature_status(f, flags), sort_keys=True),
        "built_at_utc": built, "elite_config_hash": cfg.config_hash,
        "note": "Mandatory modelling candidate, not a recommendation",
    }
    if phase.endswith("_B") or phase == "POST_MATCH":
        if phase.endswith("_B"):
            row.update(_market(fx["fixture_id"], p.player_id, p_model, pricing, quotes, earlier))
        if d is not None:  # the pipeline's deterministic decision, copied verbatim
            row["decision"] = d.get("decision")
            reasons.extend(c for c in str(d.get("reason_codes", "")).split("|") if c)
        else:
            row["decision"] = "BLOCKED"
            reasons.append("NO_PIPELINE_DECISION")
    else:
        row["decision"] = None  # Phase A: no market read, no decision yet
    row["reason_codes"] = "|".join(dict.fromkeys(reasons))
    row["observation_status"] = ("FORECAST_RECORDED" if f is not None else "UNAVAILABLE") if phase.endswith("_A") \
        else (row["decision"] or "UNAVAILABLE")
    return row


def _market(fixture_id, player_id, p_model, pricing, quotes, earlier) -> dict:
    out = {"n_books": 0, "best_yes_decimal": None, "best_yes_book": None, "raw_implied_min": None,
           "raw_implied_median": None, "raw_implied_max": None, "implied_label": RAW_LABEL,
           "same_book_move_median": None, "n_same_book_pairs": 0, "best_ev_pct": None, "best_ev_low_pct": None,
           "model_minus_market_raw_pp": None, "discrepancy_basis": None, "market_research_label": None}
    q = _yes(quotes, fixture_id, player_id)
    if q is not None and len(q):
        imp = 1.0 / q["price_decimal"].astype(float)
        best = q.sort_values(["price_decimal", "bookmaker"], ascending=[False, True]).iloc[0]
        out.update(n_books=int(q["bookmaker"].nunique()), best_yes_decimal=float(best["price_decimal"]),
                   best_yes_book=best["bookmaker"], raw_implied_min=float(imp.min()),
                   raw_implied_median=float(imp.median()), raw_implied_max=float(imp.max()),
                   market_research_label=";".join(sorted(set(q.get("research_label", pd.Series(["MODEL_PIPELINE"]))
                                                               .fillna("MODEL_PIPELINE").astype(str)))))
        e = _yes(earlier, fixture_id, player_id)
        if e is not None and len(e):
            j = e[["bookmaker", "price_decimal"]].merge(q[["bookmaker", "price_decimal"]], on="bookmaker",
                                                       suffixes=("_from", "_to"))
            if len(j):
                mv = 1 / j["price_decimal_to"].astype(float) - 1 / j["price_decimal_from"].astype(float)
                out.update(same_book_move_median=float(mv.median()), n_same_book_pairs=int(len(j)))
        if p_model is not None and "MARKET_ONLY_RESEARCH" not in (out["market_research_label"] or ""):
            out.update(model_minus_market_raw_pp=100 * (p_model - out["raw_implied_median"]),
                       discrepancy_basis="FROZEN_MODEL_vs_MEDIAN_RAW_IMPLIED_INCL_MARGIN")
    if pricing is not None and len(pricing):
        pr = pricing[(pricing["fixture_id"] == fixture_id) & (pricing["player_id"] == player_id)]
        if len(pr):
            ev = pr["ev_pct"].astype(float)
            out["best_ev_pct"] = float(ev.max())
            if "ev_low_pct" in pr and pr["ev_low_pct"].replace("", None).notna().any():
                out["best_ev_low_pct"] = float(pd.to_numeric(pr["ev_low_pct"], errors="coerce").max())
    return out


def _yes(df, fixture_id, player_id):
    """Normalise either market_collection quotes or pipeline odds_snapshots to bookmaker/price_decimal rows."""
    if df is None or not len(df):
        return None
    d = df.copy()
    if "odds_decimal" in d and "price_decimal" not in d:
        d = d.rename(columns={"odds_decimal": "price_decimal", "bookmaker_id": "bookmaker"})
    d = d[(d["fixture_id"] == fixture_id) & (d["player_id"] == player_id) & (d["side"].astype(str).str.upper() == "YES")]
    d = d[pd.to_numeric(d["price_decimal"], errors="coerce") > 1]
    return d.assign(price_decimal=pd.to_numeric(d["price_decimal"]))


# ---------------------------------------------------------------------------------------- history
class EliteHistory:
    """Per-player cumulative record built on the append-only, hash-chained ledger. Every observation is kept."""

    def __init__(self, path: Path):
        self.ledger = AppendOnlyLedger(path)

    def record_board(self, rows: list[dict]) -> int:
        n = 0
        for r in rows:
            n += self.ledger.append({"kind": "OBSERVATION", **r}, idempotency_key=f"obs:{r['observation_id']}")
        return n

    def record_grades(self, audit_rows: list[dict], cfg: EliteConfig) -> int:
        elite = cfg.by_player()
        n = 0
        for a in audit_rows:
            p = elite.get(a.get("player_id"))
            if p is None:
                continue
            rec = {"kind": "GRADE", "elite_id": p.elite_id, "player_id": p.player_id,
                   "fixture_id": a.get("fixture_id"), "forecast_id": a.get("forecast_id"),
                   "decision_id": a.get("decision_id"), "decision": a.get("decision"), "p_model": a.get("p_model"),
                   "player_scored": a.get("player_scored"), "settlement": a.get("settlement"),
                   "close_quality": a.get("close_quality"), "clv_pct": a.get("clv_pct"),
                   "pnl_units": a.get("pnl_units"), "hypothetical_stake_units": a.get("hypothetical_stake_units"),
                   "graded_at_utc": a.get("graded_at_utc"), "correction_of": a.get("correction_of")}
            content = sha256_obj([a.get(k) for k in ("settlement", "player_scored", "actual_participated",
                                                      "actual_minutes", "official_source", "close_quality", "clv_pct")])
            n += self.ledger.append(rec, idempotency_key=f"grade:{a['entry_id']}:{content[:16]}")
        return n

    def summary(self, cfg: EliteConfig) -> list[dict]:
        self.ledger.verify_chain()
        recs = self.ledger.records()
        out = []
        for p in cfg.players:
            obs = [r for r in recs if r.get("kind") == "OBSERVATION" and r.get("elite_id") == p.elite_id]
            gr = {}
            for g in (r for r in recs if r.get("kind") == "GRADE" and r.get("elite_id") == p.elite_id):
                gr[g["decision_id"]] = g  # later entries (corrections) supersede earlier ones
            g = list(gr.values())
            scored = [x for x in g if x.get("player_scored") is not None and x.get("p_model") is not None]
            pv = [float(x["p_model"]) for x in scored]
            yv = [int(bool(x["player_scored"])) for x in scored]
            paper = [x for x in g if x.get("decision") == "PAPER_CANDIDATE" and x.get("settlement") in ("WIN", "LOSS")]
            pnl = [float(x["pnl_units"]) for x in paper if x.get("pnl_units") is not None]
            stakes = sum(float(x.get("hypothetical_stake_units") or 0) for x in paper)
            evs = [float(r["best_ev_pct"]) for r in obs if _num(r.get("best_ev_pct")) is not None]
            dec_counts: dict[str, int] = {}
            for r in obs:
                k = str(r.get("decision") or r.get("observation_status"))
                dec_counts[k] = dec_counts.get(k, 0) + 1
            out.append({
                "elite_id": p.elite_id, "player_id": p.player_id, "player_name": p.display_name,
                "n_observations": len(obs), "observations_by_status": dec_counts,
                "n_with_model_probability": sum(_num(r.get("p_model")) is not None for r in obs),
                "n_graded": len(scored), "goals_observed": sum(yv),
                "brier": brier(pv, yv) if yv else None, "log_loss": log_loss(pv, yv) if yv else None,
                "mean_best_ev_pct": (sum(evs) / len(evs)) if evs else None, "n_ev_observations": len(evs),
                "clv_valid": summarize_clv([x.get("clv_pct") for x in paper if x.get("close_quality") == "VALID_CLOSE"]),
                "n_paper_settled": len(paper), "hypothetical_roi": (sum(pnl) / stakes) if stakes else None,
                "note": "Elite status is a modelling mandate; metrics are review evidence only. Shadow mode.",
            })
        return out
