"""AITA Odds API Agent EXPORT adapter (file based; no provider calls, no credentials).

The export schema is UNVERIFIED: ingestion of real exports is refused until the owner
fills config/odds_adapter_mapping.yaml from an actual export and sets ``verified: true``.
Identity is resolved by explicit crosswalks or exact normalised-name match within the
fixture's as-of squad; ambiguous/unmatched quotes are rejected, never fuzzy-matched.
"""

from __future__ import annotations

import csv
import json
import unicodedata
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from statistics import median

import pandas as pd

from .config import load_yaml, sha256_bytes
from .errors import AdapterNotVerifiedError
from .fair_odds import american_to_decimal, odds_agree
from .schemas import Lane, OddsSnapshot


def load_mapping(path: Path, *, allow_unverified: bool = False) -> dict:
    mp = load_yaml(Path(path))
    if not mp.get("verified") and not allow_unverified:
        raise AdapterNotVerifiedError(
            "Odds API Agent export mapping is not verified. Obtain a real export from the owner, "
            "fill config/odds_adapter_mapping.yaml and set verified: true.")
    missing = [k for k in ("provider_event_id", "player_name", "bookmaker_id", "fetched_at_utc")
               if not mp.get("columns", {}).get(k)]
    if missing:
        raise AdapterNotVerifiedError(f"Mapping lacks required columns: {missing}")
    if not (mp["columns"].get("odds_decimal") or mp["columns"].get("odds_american")):
        raise AdapterNotVerifiedError("Mapping needs odds_decimal or odds_american")
    return mp


def norm_name(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "")
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    return " ".join(s.casefold().replace(".", " ").replace("-", " ").split())


@dataclass
class Crosswalk:
    events: dict[str, dict]                      # provider_event_id -> {fixture_id, kickoff_utc, lane, season}
    players: dict[str, str] = field(default_factory=dict)          # provider_player_id -> player_id
    squads: dict[str, list[tuple[str, str, str]]] = field(default_factory=dict)  # fixture -> [(player_id, name, team_id)]

    def resolve_player(self, fixture_id: str, provider_player_id: str | None, name: str) -> tuple[str | None, str | None, str]:
        if provider_player_id and provider_player_id in self.players:
            pid = self.players[provider_player_id]
            team = next((t for p, _, t in self.squads.get(fixture_id, []) if p == pid), None)
            return pid, team, "MAPPED_PROVIDER_ID"
        cands = [(p, t) for p, n, t in self.squads.get(fixture_id, []) if norm_name(n) == norm_name(name)]
        if len(cands) == 1:
            return cands[0][0], cands[0][1], "MAPPED_EXACT_NAME"
        if len(cands) > 1:
            return None, None, "REJECT_AMBIGUOUS_NAME"
        return None, None, "REJECT_UNMATCHED_PLAYER"


def _parse_ts(v) -> datetime | None:
    if v in (None, "", "null"):
        return None
    ts = pd.Timestamp(v)
    if ts.tzinfo is None:
        return None  # naive timestamps are rejected (unknown offset)
    return ts.tz_convert("UTC").to_pydatetime()


def read_export(path: Path, mapping: dict) -> tuple[list[dict], bytes]:
    raw = Path(path).read_bytes()
    if mapping.get("format", "csv") == "jsonl":
        recs = [json.loads(line) for line in raw.decode("utf-8").splitlines() if line.strip()]
    else:
        recs = list(csv.DictReader(raw.decode("utf-8-sig").splitlines()))
    return recs, raw


def normalize(records: list[dict], raw: bytes, mapping: dict, crosswalk: Crosswalk, *, run_id: str, lane: Lane,
              decision_time: datetime, max_age_s: int = 120, rules_id: str | None = None
              ) -> tuple[list[OddsSnapshot], list[dict]]:
    cols = mapping["columns"]
    file_hash = sha256_bytes(raw)
    snaps: list[OddsSnapshot] = []
    rejects: list[dict] = []

    def g(r, k):
        c = cols.get(k)
        return r.get(c) if c else None

    seen: dict[tuple, OddsSnapshot] = {}
    for i, r in enumerate(records):
        reason = None
        ev = crosswalk.events.get(str(g(r, "provider_event_id")))
        if ev is None:
            reason = "REJECT_UNMAPPED_EVENT"
        dec_raw, am_raw = g(r, "odds_decimal"), g(r, "odds_american")
        dec = am = None
        try:
            am = float(am_raw) if am_raw not in (None, "") else None
            dec = float(dec_raw) if dec_raw not in (None, "") else (american_to_decimal(am) if am is not None else None)
        except (TypeError, ValueError):
            reason = reason or "REJECT_BAD_PRICE"
        if dec is None or not dec > 1:
            reason = reason or "REJECT_BAD_PRICE"
        elif not odds_agree(am, dec):
            reason = reason or "REJECT_AMERICAN_DECIMAL_DISAGREE"
        fetched = _parse_ts(g(r, "fetched_at_utc"))
        src_upd = _parse_ts(g(r, "source_updated_at_utc"))
        if fetched is None:
            reason = reason or "REJECT_FETCHED_TS_MISSING_OR_NAIVE"
        status = (g(r, "status") or "OPEN").upper()
        if status in {"SUSPENDED", "CLOSED"}:
            reason = reason or "REJECT_SUSPENDED"
        pid = team = None
        if reason is None:
            kickoff = ev["kickoff_utc"]
            if fetched >= kickoff or (src_upd is not None and src_upd >= kickoff):
                reason = "REJECT_POST_KICKOFF"
            pid, team, mstat = crosswalk.resolve_player(ev["fixture_id"], g(r, "provider_player_id"), g(r, "player_name") or "")
            if pid is None:
                reason = reason or mstat
        if reason:
            rejects.append({"row": i, "reason": reason, "provider_event_id": g(r, "provider_event_id"),
                            "player_name": g(r, "player_name"), "bookmaker_id": g(r, "bookmaker_id")})
            continue
        if src_upd is None:
            fresh = "FRESHNESS_UNKNOWN"
        else:
            fresh = "FRESH" if (decision_time - src_upd).total_seconds() <= max_age_s else "STALE"
        side = (g(r, "side") or "YES").upper()
        mtype = g(r, "market_type") or "ATGS"
        book = str(g(r, "bookmaker_id"))
        row_hash = sha256_bytes(json.dumps(r, sort_keys=True).encode())
        snap = OddsSnapshot(
            snapshot_id=f"{run_id}:{row_hash[:16]}", run_id=run_id, lane=lane, season=ev.get("season"),
            fixture_id=ev["fixture_id"], provider_event_id=str(g(r, "provider_event_id")), kickoff_utc=ev["kickoff_utc"],
            player_id=pid, provider_player_id=g(r, "provider_player_id"), player_name=g(r, "player_name"),
            team_id=team, bookmaker_id=book, market_type=mtype, side=side, odds_american=am, odds_decimal=dec,
            source_updated_at_utc=src_upd, fetched_at_utc=fetched, status=status, region=g(r, "region"),
            rules_id=rules_id, raw_hash=f"{file_hash}:{row_hash}", mapping_status=mstat, freshness_status=fresh,
        )
        key = (snap.fixture_id, snap.player_id, book, mtype, side, snap.source_updated_at_utc or snap.fetched_at_utc)
        if key in seen:
            if abs(seen[key].odds_decimal - dec) > 1e-9:
                rejects.append({"row": i, "reason": "REJECT_DUPLICATE_CONFLICT", "bookmaker_id": book,
                                "player_name": snap.player_name, "provider_event_id": snap.provider_event_id})
                seen[key] = None  # poison: both conflicting quotes removed
            continue
        seen[key] = snap
    snaps = [s for s in seen.values() if s is not None]
    poisoned = {k for k, v in seen.items() if v is None}
    snaps = [s for s in snaps if (s.fixture_id, s.player_id, s.bookmaker_id, s.market_type, s.side,
                                  s.source_updated_at_utc or s.fetched_at_utc) not in poisoned]
    return snaps, rejects


def latest_per_book(snaps: list[OddsSnapshot]) -> dict[tuple[str, str, str, str], OddsSnapshot]:
    """Most recent quote per (fixture, player, book, side); other observations are kept, not counted as bets."""
    out: dict = {}
    for s in sorted(snaps, key=lambda s: (s.source_updated_at_utc or s.fetched_at_utc)):
        out[(s.fixture_id, s.player_id, s.bookmaker_id, s.side)] = s
    return out


def consensus(player_snaps: list[OddsSnapshot], exclude_book: str | None = None) -> tuple[float | None, str, int]:
    """Market benchmark. Matched YES/NO same-book pairs -> proportional de-vig median (FAIR_DEVIG_MEDIAN).
    YES-only -> median raw implied (RAW_IMPLIED_MEDIAN, vig-included, NOT a fair probability)."""
    by_book: dict[str, dict[str, OddsSnapshot]] = {}
    for s in player_snaps:
        if s.bookmaker_id == exclude_book:
            continue
        by_book.setdefault(s.bookmaker_id, {})[s.side] = s
    fair = []
    raw = []
    for sides in by_book.values():
        y, n = sides.get("YES"), sides.get("NO")
        if y and n and y.rules_id == n.rules_id:
            fair.append((1 / y.odds_decimal) / ((1 / y.odds_decimal) + (1 / n.odds_decimal)))
        if y:
            raw.append(1 / y.odds_decimal)
    if len(fair) >= 2:
        return float(median(fair)), "FAIR_DEVIG_MEDIAN", len(fair)
    if raw:
        return float(median(raw)), "RAW_IMPLIED_MEDIAN", len(raw)
    return None, "UNAVAILABLE", 0


def now_utc() -> datetime:
    return datetime.now(UTC)
