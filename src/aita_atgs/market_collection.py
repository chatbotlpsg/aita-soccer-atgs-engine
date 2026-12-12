"""Prospective anytime-goalscorer market collection (MARKET_ONLY_RESEARCH) and YES-only handling.

* Quotes are preserved exactly as returned: book, player name as written, side, American price,
  provider timestamps and our read time.
* ``implied_prob_raw = 1 / decimal_price``. It INCLUDES the bookmaker margin, is labelled
  RAW_IMPLIED_INCLUDES_MARGIN, and is never normalised across players or called fair / de-vigged.
  ``fair_prob`` stays empty unless the SAME book offers both YES and NO for that player at the
  same snapshot (not observed so far).
* Same-book price movement and cross-book dispersion are separate tables.
* Rows without a frozen independent model probability are labelled MARKET_ONLY_RESEARCH and are
  refused by every model EV / ROI / calibration / validation path (``governance.assert_no_market_only``).
* Economic grading is blocked until the book's participation and settlement rules are verified.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from .fair_odds import american_to_decimal
from .identity_registry import IdentityRegistry

MARKET = "player_goal_scorer_anytime"
MARKET_ONLY = "MARKET_ONLY_RESEARCH"
RAW_LABEL = "RAW_IMPLIED_INCLUDES_MARGIN"
STAGES = ("EARLY", "CONFIRMED_LINEUP", "PRE_KICKOFF")
# Recorded stage labels carry the actual minutes before kickoff, e.g. PRE_KICKOFF_T_MINUS_8.
# A lineup-window capture is labelled CONFIRMED_LINEUP_* only with lineup evidence; otherwise
# LINEUP_WINDOW_UNVERIFIED_*. A pre-kickoff snapshot is never assumed to be the closing line.
STAGE_LABEL_PREFIXES = ("EARLY", "CONFIRMED_LINEUP_T_MINUS_", "LINEUP_WINDOW_UNVERIFIED_T_MINUS_",
                        "PRE_KICKOFF_T_MINUS_", "CONFIRMED_LINEUP", "PRE_KICKOFF")


def stage_label(cli_stage: str, minutes_before: float, lineup_evidence: str | None) -> str:
    m = int(round(minutes_before))
    if cli_stage == "PRE_KICKOFF":
        return f"PRE_KICKOFF_T_MINUS_{m}"
    if cli_stage == "CONFIRMED_LINEUP":
        return f"CONFIRMED_LINEUP_T_MINUS_{m}" if lineup_evidence else f"LINEUP_WINDOW_UNVERIFIED_T_MINUS_{m}"
    raise ValueError(f"unknown capture stage {cli_stage}")
# capture windows relative to kickoff (minutes before kickoff): (earliest, latest)
STAGE_WINDOWS = {"CONFIRMED_LINEUP": (75, 20), "PRE_KICKOFF": (15, 1)}
BASE = "https://api.the-odds-api.com"
SPORT_KEYS = {"EPL": "soccer_epl", "LALIGA": "soccer_spain_la_liga", "BUNDESLIGA": "soccer_germany_bundesliga",
              "LIGUE1": "soccer_france_ligue_one", "UCL": "soccer_uefa_champs_league"}


# ------------------------------------------------------------------ parsing / YES-only handling
def parse_event_odds(payload: dict, *, stage: str, read_at_utc: str, lane: str, fixture_id: str | None) -> list[dict]:
    if not (stage in STAGES or stage.startswith(STAGE_LABEL_PREFIXES)):
        raise ValueError(f"unknown stage {stage}")
    data = payload.get("data", payload) if isinstance(payload, dict) else {}
    rows = []
    for bk in data.get("bookmakers", []) or []:
        for mk in bk.get("markets", []) or []:
            if mk.get("key") != MARKET:
                continue
            for o in mk.get("outcomes", []) or []:
                side = str(o.get("name", "")).upper()
                price = o.get("price")
                dec = american_to_decimal(float(price)) if price is not None else None
                rows.append({
                    "research_label": MARKET_ONLY, "stage": stage, "lane": lane, "fixture_id": fixture_id,
                    "provider_event_id": data.get("id"), "commence_time": data.get("commence_time"),
                    "bookmaker": bk.get("key"), "market": MARKET, "side": side,
                    "player_name_raw": o.get("description"), "price_american": price, "price_decimal": dec,
                    "implied_prob_raw": (1.0 / dec) if dec else None, "implied_prob_label": RAW_LABEL,
                    "fair_prob": None, "market_last_update": mk.get("last_update"), "read_at_utc": read_at_utc,
                })
    _attach_same_book_fair(rows)
    return rows


def _attach_same_book_fair(rows: list[dict]) -> None:
    """Fair probability ONLY from a same-book YES/NO pair for the same player and snapshot."""
    idx: dict = {}
    for r in rows:
        idx.setdefault((r["bookmaker"], r["player_name_raw"]), {})[r["side"]] = r
    for sides in idx.values():
        y, n = sides.get("YES"), sides.get("NO")
        if y and n and y["implied_prob_raw"] and n["implied_prob_raw"]:
            fair = y["implied_prob_raw"] / (y["implied_prob_raw"] + n["implied_prob_raw"])
            y["fair_prob"], n["fair_prob"] = fair, 1 - fair
            y["implied_prob_label"] = n["implied_prob_label"] = "SAME_BOOK_YES_NO_DEVIG"


def attach_identity(rows: list[dict], registry: IdentityRegistry, fixture_id: str) -> list[dict]:
    fx = registry.fixtures.get(fixture_id)
    out = []
    for r in rows:
        r = dict(r)
        if fx is None:
            r.update(player_id=None, team_id=None, identity_status="QUARANTINED", identity_reason="UNKNOWN_FIXTURE")
        else:
            res = registry.resolve_player(r["player_name_raw"] or "", (fx["home_team_id"], fx["away_team_id"]),
                                          r["read_at_utc"])
            r.update(player_id=res.player_id, team_id=res.team_id, identity_status=res.status,
                     identity_reason=res.reason, identity_verification=res.verification_status)
        out.append(r)
    return out


def same_book_movement(earlier: pd.DataFrame, later: pd.DataFrame) -> pd.DataFrame:
    """Price change for the SAME book, player and side between two stages. Never mixes books."""
    k = ["fixture_id", "bookmaker", "player_name_raw", "side"]
    cols = k + ["price_decimal", "implied_prob_raw", "read_at_utc", "stage"]
    j = earlier[cols].merge(later[cols], on=k, suffixes=("_from", "_to"))
    j["implied_change_raw"] = j["implied_prob_raw_to"] - j["implied_prob_raw_from"]
    j["comparison"] = "SAME_BOOK"
    return j


def cross_book_summary(df: pd.DataFrame) -> pd.DataFrame:
    """Dispersion of raw implied YES probability across books at one stage (descriptive only)."""
    y = df[df["side"] == "YES"]
    g = y.groupby(["fixture_id", "stage", "player_name_raw"])["implied_prob_raw"]
    out = g.agg(n_books="count", min_raw="min", median_raw="median", max_raw="max").reset_index()
    out["comparison"] = "CROSS_BOOK"
    out["implied_prob_label"] = RAW_LABEL
    return out


def grading_allowed(book: str, book_rules: dict) -> tuple[bool, str]:
    r = (book_rules or {}).get(book)
    if not r or not r.get("verified"):
        return False, "BOOK_RULES_UNVERIFIED"
    return True, "OK"


# ------------------------------------------------------------------ capture with credit/quota guard
class QuotaExhausted(RuntimeError):
    pass


@dataclass
class CreditGuard:
    cap: int
    spent: int = 0
    log: list[dict] = field(default_factory=list)

    def before(self, expected_cost: int) -> None:
        if self.spent + expected_cost > self.cap:
            raise QuotaExhausted(f"BUDGET_CAP: next call (~{expected_cost}) would exceed cap {self.cap} (spent {self.spent})")

    def after(self, status: int, headers: dict, body, expected_cost: int, tag: str, attempt: int) -> dict:
        last = headers.get("x-requests-last")
        cost = int(last) if last not in (None, "") else expected_cost
        self.spent += cost
        rec = {"tag": tag, "attempt": attempt, "status": status, "credits_last": cost,
               "requests_used": headers.get("x-requests-used"), "requests_remaining": headers.get("x-requests-remaining"),
               "at_utc": datetime.now(UTC).isoformat()}
        err = json.dumps(body)[:400] if status != 200 else None
        if err:
            rec["error"] = err
        self.log.append(rec)
        remaining = headers.get("x-requests-remaining")
        if status == 429 or (err and ("OUT_OF_USAGE_CREDITS" in err or "QUOTA" in err.upper())) or \
                (remaining not in (None, "") and float(remaining) <= 0):
            raise QuotaExhausted(f"QUOTA_EXHAUSTED at {tag} (status {status}, remaining {remaining})")
        return rec


def http_get(path: str, params: dict, key: str) -> tuple[int, dict, object]:
    q = urllib.parse.urlencode({**params, "apiKey": key})
    req = urllib.request.Request(f"{BASE}{path}?{q}", headers={"User-Agent": "atgs-pilot-capture/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, {k.lower(): v for k, v in r.headers.items()}, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, {k.lower(): v for k, v in e.headers.items()}, \
            {"error": e.read().decode("utf-8", "replace").replace(key, "***")[:500]}


def stage_window_ok(stage: str, kickoff_utc: pd.Timestamp, now: pd.Timestamp) -> tuple[bool, str]:
    if now >= kickoff_utc:
        return False, "KICKED_OFF"
    lo, hi = STAGE_WINDOWS[stage]
    mins = (kickoff_utc - now).total_seconds() / 60.0
    if mins > lo:
        return False, f"TOO_EARLY({mins:.0f}min_before;window_{lo}-{hi})"
    if mins < hi:
        return False, f"TOO_LATE({mins:.0f}min_before)"
    return True, "IN_WINDOW"


def capture_event(sport_key: str, event_id: str, *, key: str, guard: CreditGuard, regions: str = "us",
                  retries: int = 0, getter=http_get, tag: str = "") -> tuple[int, object, list[dict]]:
    """One event-odds call (1 credit per market per region). Retries are explicit and each costs credits."""
    cost = len(regions.split(","))
    attempts = []
    st, body = 0, None
    for attempt in range(retries + 1):
        guard.before(cost)
        st, hdr, body = getter(f"/v4/sports/{sport_key}/events/{event_id}/odds",
                               {"regions": regions, "markets": MARKET, "oddsFormat": "american", "dateFormat": "iso"}, key)
        attempts.append(guard.after(st, hdr, body, cost, tag, attempt))
        if st == 200 or st in (401, 403, 404, 422):
            break
    return st, body, attempts


def raw_sha(path: Path) -> str:
    import hashlib
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()
