"""Football Identity Registry: permanent IDs, approved aliases, dated squad membership (transfers,
loans), dated competition membership (promotion / relegation / European entry) and official
fixture identifiers. Every record carries source provenance, verification time, verification
status and validity dates.

Rules (fail closed):
* A table missing provenance columns or values refuses to load.
* Names are matched only by EXACT normalised alias (accents/case/punctuation folded, see
  ``odds_adapter.norm_name``) against aliases explicitly approved in the registry. No fuzzy matching.
* A sportsbook name resolves only if exactly one approved alias holder has a membership record
  valid at the as-of time with one of the fixture's two teams. Everything else is QUARANTINED
  with a reason code: UNKNOWN_ALIAS, NOT_IN_FIXTURE_SQUAD_AT_DATE, AMBIGUOUS_ALIAS.
* Validity windows are half-open [valid_from, valid_to). An empty valid_to means "open, until a
  sourced end date is recorded". Model knowledge is never a source.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from .config import CONFIG_DIR
from .errors import DataBlockedError
from .odds_adapter import norm_name

REGISTRY_DIR = CONFIG_DIR / "identity"
VERIFICATION_STATUSES = ("OFFICIAL_VERIFIED", "OWNER_VERIFIED", "PROVIDER_LISTED")
PROVENANCE = ["source_url", "verified_utc", "verified_by", "verification_status"]
TABLES = {
    "teams": ["team_id", "canonical_name", *PROVENANCE],
    "team_aliases": ["alias", "team_id", "valid_from", "valid_to", *PROVENANCE],
    "players": ["player_id", "canonical_name", "provider_ids", *PROVENANCE],
    "player_aliases": ["alias", "player_id", "valid_from", "valid_to", *PROVENANCE],
    "memberships": ["player_id", "team_id", "kind", "parent_team_id", "valid_from", "valid_to", *PROVENANCE],
    "competition_membership": ["team_id", "lane", "season", "valid_from", "valid_to", *PROVENANCE],
    "fixtures": ["fixture_id", "lane", "season", "home_team_id", "away_team_id", "kickoff_utc", "official_ref",
                 "provider_refs", *PROVENANCE],
}
DATED = {"team_aliases", "player_aliases", "memberships", "competition_membership"}
MEMBERSHIP_KINDS = ("PERMANENT", "LOAN", "SQUAD_LISTED")  # SQUAD_LISTED: on official squad page, contract type not sourced


class IdentityRegistryError(DataBlockedError):
    pass


@dataclass(frozen=True)
class Resolution:
    status: str                  # MATCHED | QUARANTINED
    reason: str
    player_id: str | None = None
    team_id: str | None = None
    membership_kind: str | None = None
    verification_status: str | None = None


def _ts(v, field: str, table: str, required: bool) -> pd.Timestamp | None:
    if v is None or str(v).strip() == "":
        if required:
            raise IdentityRegistryError(f"{table}: {field} is required")
        return None
    t = pd.Timestamp(str(v).strip())
    if t.tzinfo is None:
        t = t.tz_localize("UTC")  # dates without time are interpreted as 00:00 UTC
    return t.tz_convert("UTC")


def _active(row: dict, as_of: pd.Timestamp) -> bool:
    return row["valid_from"] <= as_of and (row["valid_to"] is None or as_of < row["valid_to"])


class IdentityRegistry:
    def __init__(self, tables: dict[str, list[dict]]):
        self.t = tables
        self._validate()
        self.teams = {r["team_id"]: r for r in self.t["teams"]}
        self.players = {r["player_id"]: r for r in self.t["players"]}
        self.fixtures = {r["fixture_id"]: r for r in self.t["fixtures"]}

    # ---- loading ------------------------------------------------------------------
    @classmethod
    def load(cls, directory: Path | None = None) -> IdentityRegistry:
        d = Path(directory) if directory else REGISTRY_DIR
        tables = {}
        for name, cols in TABLES.items():
            p = d / f"{name}.csv"
            if not p.exists():
                raise IdentityRegistryError(f"identity table missing: {p}")
            with open(p, encoding="utf-8", newline="") as f:
                rd = csv.DictReader(f)
                miss = [c for c in cols if c not in (rd.fieldnames or [])]
                if miss:
                    raise IdentityRegistryError(f"{name}.csv missing columns {miss}")
                tables[name] = [dict(r) for r in rd]
        return cls(tables)

    def _validate(self) -> None:
        for name, cols in TABLES.items():
            rows = self.t.setdefault(name, [])
            for i, r in enumerate(rows):
                for c in cols:
                    r.setdefault(c, "")
                    r[c] = (r[c] or "").strip()
                where = f"{name} row {i + 1}"
                for c in ("source_url", "verified_utc", "verified_by"):
                    if not r[c]:
                        raise IdentityRegistryError(f"{where}: provenance field {c} is empty")
                if r["verification_status"] not in VERIFICATION_STATUSES:
                    raise IdentityRegistryError(f"{where}: verification_status {r['verification_status']!r} invalid")
                r["verified_utc"] = _ts(r["verified_utc"], "verified_utc", where, True)
                if name in DATED:
                    r["valid_from"] = _ts(r["valid_from"], "valid_from", where, True)
                    r["valid_to"] = _ts(r["valid_to"], "valid_to", where, False)
                    if r["valid_to"] is not None and r["valid_to"] <= r["valid_from"]:
                        raise IdentityRegistryError(f"{where}: valid_to must be after valid_from")
                if name == "memberships":
                    if r["kind"] not in MEMBERSHIP_KINDS:
                        raise IdentityRegistryError(f"{where}: kind must be one of {MEMBERSHIP_KINDS}")
                    if r["kind"] == "LOAN" and not r["parent_team_id"]:
                        raise IdentityRegistryError(f"{where}: LOAN requires parent_team_id")
                if name == "fixtures":
                    r["kickoff_utc"] = _ts(r["kickoff_utc"], "kickoff_utc", where, True)
        team_ids = {r["team_id"] for r in self.t["teams"]}
        player_ids = {r["player_id"] for r in self.t["players"]}
        for name, key in (("team_aliases", "team_id"), ("memberships", "team_id"),
                          ("competition_membership", "team_id")):
            for r in self.t[name]:
                if r[key] not in team_ids:
                    raise IdentityRegistryError(f"{name}: unknown team_id {r[key]}")
        for r in self.t["memberships"]:
            if r["parent_team_id"] and r["parent_team_id"] not in team_ids:
                raise IdentityRegistryError(f"memberships: unknown parent_team_id {r['parent_team_id']}")
        for name in ("player_aliases", "memberships"):
            for r in self.t[name]:
                if r["player_id"] not in player_ids:
                    raise IdentityRegistryError(f"{name}: unknown player_id {r['player_id']}")
        for r in self.t["fixtures"]:
            for k in ("home_team_id", "away_team_id"):
                if r[k] not in team_ids:
                    raise IdentityRegistryError(f"fixtures: unknown {k} {r[k]}")
        for name, key in (("teams", "team_id"), ("players", "player_id"), ("fixtures", "fixture_id")):
            ids = [r[key] for r in self.t[name]]
            if len(ids) != len(set(ids)):
                raise IdentityRegistryError(f"{name}: duplicate {key}")
        # overlapping memberships of one player at two clubs are a data error (except none allowed)
        by_p: dict[str, list[dict]] = {}
        for r in self.t["memberships"]:
            by_p.setdefault(r["player_id"], []).append(r)
        for pid, rows in by_p.items():
            rows = sorted(rows, key=lambda x: x["valid_from"])
            for a, b in zip(rows, rows[1:], strict=False):
                if a["valid_to"] is None or b["valid_from"] < a["valid_to"]:
                    raise IdentityRegistryError(f"memberships: overlapping club spells for {pid}")

    # ---- queries --------------------------------------------------------------------
    def team_of(self, player_id: str, as_of) -> dict | None:
        t = _as_utc(as_of)
        for r in self.t["memberships"]:
            if r["player_id"] == player_id and _active(r, t):
                return r
        return None

    def resolve_team(self, name: str, as_of) -> tuple[str | None, str]:
        t = _as_utc(as_of)
        n = norm_name(name)
        cands = {r["team_id"] for r in self.t["team_aliases"] if norm_name(r["alias"]) == n and _active(r, t)}
        cands |= {tid for tid, r in self.teams.items() if norm_name(r["canonical_name"]) == n}
        if len(cands) == 1:
            return next(iter(cands)), "MATCHED"
        return None, "AMBIGUOUS_TEAM" if cands else "UNKNOWN_TEAM"

    def in_competition(self, team_id: str, lane: str, as_of) -> bool:
        t = _as_utc(as_of)
        return any(r["team_id"] == team_id and r["lane"] == lane and _active(r, t)
                   for r in self.t["competition_membership"])

    def check_fixture(self, fixture_id: str) -> dict:
        fx = self.fixtures.get(fixture_id)
        if fx is None:
            return {"ok": False, "reasons": ["UNKNOWN_FIXTURE"]}
        reasons = []
        for k in ("home_team_id", "away_team_id"):
            if not self.in_competition(fx[k], fx["lane"], fx["kickoff_utc"]):
                reasons.append(f"TEAM_NOT_IN_COMPETITION_AT_KICKOFF:{fx[k]}")
        if fx["verification_status"] != "OFFICIAL_VERIFIED":
            reasons.append(f"FIXTURE_{fx['verification_status']}")
        return {"ok": not any(r.startswith("TEAM_NOT") for r in reasons), "reasons": reasons,
                "official_ref": fx["official_ref"] or None, "verification_status": fx["verification_status"]}

    def fixture_by_provider_ref(self, ref: str) -> str | None:
        hits = [fid for fid, r in self.fixtures.items() if ref and ref in [x.strip() for x in r["provider_refs"].split(";")]]
        return hits[0] if len(hits) == 1 else None

    def resolve_player(self, name: str, fixture_team_ids: tuple[str, str] | list[str], as_of) -> Resolution:
        t = _as_utc(as_of)
        n = norm_name(name)
        holders = {r["player_id"] for r in self.t["player_aliases"] if norm_name(r["alias"]) == n and _active(r, t)}
        if not holders:
            return Resolution("QUARANTINED", "UNKNOWN_ALIAS")
        in_fixture = []
        for pid in sorted(holders):
            m = self.team_of(pid, t)
            if m is not None and m["team_id"] in set(fixture_team_ids):
                in_fixture.append((pid, m))
        if not in_fixture:
            return Resolution("QUARANTINED", "NOT_IN_FIXTURE_SQUAD_AT_DATE")
        if len(in_fixture) > 1:
            return Resolution("QUARANTINED", "AMBIGUOUS_ALIAS")
        pid, m = in_fixture[0]
        reason = "MATCHED_EXACT_ALIAS" if len(holders) == 1 else "MATCHED_EXACT_ALIAS_SQUAD_DISAMBIGUATED"
        weakest = max((self.players[pid]["verification_status"], m["verification_status"]),
                      key=VERIFICATION_STATUSES.index)
        return Resolution("MATCHED", reason, pid, m["team_id"], m["kind"], weakest)


def _as_utc(v) -> pd.Timestamp:
    t = pd.Timestamp(v)
    return t.tz_convert("UTC") if t.tzinfo else t.tz_localize("UTC")
