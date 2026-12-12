"""Slate report for one Chicago date (MARKET_ONLY_RESEARCH). Reuses existing engine functions; no API calls.

Writes to data/slates/<date>/ (git-ignored):
  phase_a_early_board.csv       Early Phase A: forecast status per fixture and per registered player (BLOCKED rows).
  phase_b_early_market_board.csv Early Phase B: market coverage per fixture from ARCHIVED early snapshots.
  phase_b_identity_report.csv   Player identity matching (re-resolved in memory against the current registry;
                                archived files are never modified).
  phase_b_raw_implied.csv       Every YES/NO quote: book, price, raw implied (margin included, no de-vig).
  phase_b_dispersion.csv        Cross-book dispersion of raw implied YES (descriptive only).
  elite_board_EARLY_A.csv / elite_board_EARLY_B.csv  ELITE_GOALSCORER_BOARD for the slate (rows recorded in history).
  elite_upcoming.csv            Elite fixtures in the next window, from the latest saved free discovery file.
  data_quality_report.md, slate_manifest.json

Phase A inputs: the forecast attempt results are passed with --phase-a-result FIXTURE_ID=MESSAGE (the exact
blocker printed by `aita_atgs.cli forecast`). Nothing here produces a probability.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))

from aita_atgs.config import load_config  # noqa: E402
from aita_atgs.elite import EliteHistory, build_board, chicago_label, load_elite_config  # noqa: E402
from aita_atgs.identity_registry import IdentityRegistry  # noqa: E402
from aita_atgs.ledger import AppendOnlyLedger  # noqa: E402
from aita_atgs.market_collection import attach_identity, cross_book_summary, parse_event_odds  # noqa: E402

CHI = ZoneInfo("America/Chicago")
PILOT = REPO / "data" / "odds" / "pilot_collection"
INPUTS = ("projected_lineup", "opponent_defensive_strength", "player_scoring_stats", "expected_minutes",
          "penalty_responsibility")


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--date", required=True, help="Chicago slate date YYYY-MM-DD")
    ap.add_argument("--phase-a-result", action="append", default=[], help="FIXTURE_ID=blocker message")
    ap.add_argument("--context", type=Path, help="JSON list of sourced player context notes (watch list)")
    ap.add_argument("--upcoming-days", type=int, default=2)
    ap.add_argument("--no-history", action="store_true", help="do not record elite rows in elite history")
    a = ap.parse_args(argv)

    cfg = load_config()
    reg = IdentityRegistry.load()
    elite = load_elite_config(registry=reg)
    out = REPO / "data" / "slates" / a.date
    out.mkdir(parents=True, exist_ok=True)
    now = datetime.now(UTC)
    day = datetime.fromisoformat(a.date).date()
    fixtures = [dict(fx, fixture_id=fid) for fid, fx in reg.fixtures.items()
                if pd.Timestamp(fx["kickoff_utc"]).tz_convert(CHI).date() == day]
    fixtures.sort(key=lambda f: f["kickoff_utc"])
    if not fixtures:
        raise SystemExit(f"no registered fixtures on {a.date} (Chicago)")
    lanes = cfg.competitions["lanes"]
    results = dict(x.split("=", 1) for x in a.phase_a_result)
    context = json.loads(a.context.read_text(encoding="utf-8")) if a.context else []

    # ---------------- Early Phase A (forecast-only; no market data read) ----------------
    pa = []
    for fx in fixtures:
        fid = fx["fixture_id"]
        base = {"workflow_phase": "EARLY_A", "fixture_id": fid, "lane": fx["lane"],
                "kickoff_chicago": chicago_label(fx["kickoff_utc"]), "fixture_verification": fx["verification_status"],
                "lane_status": lanes.get(fx["lane"], {}).get("status"),
                "lane_blockers": ";".join(lanes.get(fx["lane"], {}).get("blockers", [])),
                "p_model": None, "decision": "BLOCKED", **{f"input_{k}": "UNAVAILABLE" for k in INPUTS}}
        pa.append({**base, "row_type": "FIXTURE", "player_id": None, "player_name": None,
                   "forecast_status": "BLOCKED", "reason": results.get(fid, "FORECAST_NOT_ATTEMPTED")})
        ko = pd.Timestamp(fx["kickoff_utc"]).to_pydatetime()
        for pid, p in reg.players.items():
            m = reg.team_of(pid, ko)
            if m and m["team_id"] in (fx["home_team_id"], fx["away_team_id"]):
                notes = [c for c in context if c.get("player_id") == pid and c.get("fixture_id") == fid]
                pa.append({**base, "row_type": "PLAYER", "player_id": pid, "player_name": p["canonical_name"],
                           "team_id": m["team_id"], "membership_kind": m["kind"],
                           "forecast_status": "BLOCKED", "reason": "NO_INDEPENDENT_FORECAST;" + results.get(fid, ""),
                           "context_status": ";".join(n["status"] for n in notes) or "NONE_SOURCED",
                           "context_source": ";".join(n["source_url"] for n in notes),
                           "context_note": " | ".join(n["note"] for n in notes)})
    pd.DataFrame(pa).to_csv(out / "phase_a_early_board.csv", index=False)

    # ---------------- Early Phase B (archived EARLY snapshots only; 0 credits) ----------------
    led = AppendOnlyLedger(PILOT / "ledger.jsonl")
    recs = led.records()
    quotes, cov, src_files = [], [], []
    for fx in fixtures:
        fid = fx["fixture_id"]
        early = [r for r in recs if r.get("fixture_id") == fid and r.get("stage") == "EARLY"]
        if not early:
            cov.append({"fixture_id": fid, "status": "NO_ARCHIVED_EARLY_SNAPSHOT"})
            continue
        r = early[-1]
        raw = REPO / r["raw_file"]
        if _sha(raw) != r["raw_sha256"]:
            raise SystemExit(f"archived snapshot hash mismatch: {raw}")
        src_files.append({"file": r["raw_file"], "sha256": r["raw_sha256"], "read_at_utc": r["read_at_utc"]})
        rows = attach_identity(parse_event_odds(json.loads(raw.read_text(encoding="utf-8")), stage="EARLY",
                                                read_at_utc=r["read_at_utc"], lane=fx["lane"], fixture_id=fid), reg, fid)
        quotes += rows
        df = pd.DataFrame(rows)
        age_h = (pd.Timestamp(fx["kickoff_utc"]) - pd.Timestamp(r["read_at_utc"])).total_seconds() / 3600
        flags = ["MARKET_ONLY_RESEARCH", "RAW_IMPLIED_INCLUDES_MARGIN", f"SNAPSHOT_{age_h:.0f}H_BEFORE_KICKOFF"]
        if age_h > 24:
            flags.append("STALE_EARLY_SNAPSHOT")
        if df.empty or "NO" not in set(df["side"]):
            flags.append("YES_ONLY_NO_DEVIG_POSSIBLE")
        if not df.empty and (df["identity_status"] != "MATCHED").any():
            flags.append("UNMATCHED_PLAYER_NAMES_QUARANTINED")
        flags += ["BOOK_RULES_UNVERIFIED", "NO_MODEL_PROBABILITY"]
        cov.append({"workflow_phase": "EARLY_B", "fixture_id": fid, "lane": fx["lane"],
                    "kickoff_chicago": chicago_label(fx["kickoff_utc"]),
                    "snapshot_read_chicago": chicago_label(r["read_at_utc"]), "snapshot_read_utc": r["read_at_utc"],
                    "n_quotes": len(df), "n_books": df["bookmaker"].nunique() if len(df) else 0,
                    "books": ";".join(sorted(df["bookmaker"].unique())) if len(df) else "",
                    "n_players_raw": df["player_name_raw"].nunique() if len(df) else 0,
                    "n_quotes_matched": int((df["identity_status"] == "MATCHED").sum()) if len(df) else 0,
                    "n_players_matched": df.loc[df["identity_status"] == "MATCHED", "player_name_raw"].nunique()
                    if len(df) else 0, "credits_used_now": 0, "decision": "NO_DECISION_MARKET_ONLY",
                    "data_quality_flags": ";".join(flags)})
    q = pd.DataFrame(quotes)
    pd.DataFrame(cov).to_csv(out / "phase_b_early_market_board.csv", index=False)
    if len(q):
        q.to_csv(out / "phase_b_raw_implied.csv", index=False)
        ident = (q.groupby(["fixture_id", "player_name_raw", "identity_status", "identity_reason"], dropna=False)
                 .agg(player_id=("player_id", "first"), team_id=("team_id", "first"), n_quotes=("bookmaker", "size"),
                      n_books=("bookmaker", "nunique")).reset_index()
                 .sort_values(["fixture_id", "identity_status", "player_name_raw"]))
        ident.to_csv(out / "phase_b_identity_report.csv", index=False)
        disp = cross_book_summary(q)
        disp["spread_raw_pp"] = (disp["max_raw"] - disp["min_raw"]) * 100
        ids = q.drop_duplicates(["fixture_id", "player_name_raw"]).set_index(["fixture_id", "player_name_raw"])
        disp["identity_status"] = [ids.loc[(f, n), "identity_status"] for f, n in
                                   zip(disp["fixture_id"], disp["player_name_raw"], strict=True)]
        disp.sort_values(["fixture_id", "median_raw"], ascending=[True, False]).to_csv(
            out / "phase_b_dispersion.csv", index=False)

    # ---------------- Elite Goalscorer Board ----------------
    efx = [{"fixture_id": f["fixture_id"], "lane": f["lane"], "kickoff_utc": pd.Timestamp(f["kickoff_utc"]).to_pydatetime(),
            "home_team_id": f["home_team_id"], "away_team_id": f["away_team_id"]} for f in fixtures]
    status = {k: v.get("status") for k, v in lanes.items()}
    run_id = f"slate-{a.date}"
    ea = build_board(elite, reg, phase="EARLY_A", run_id=run_id, fixtures=efx, lane_status=status)
    eb = build_board(elite, reg, phase="EARLY_B", run_id=run_id, fixtures=efx, lane_status=status,
                     quotes=q if len(q) else None)
    pd.DataFrame(ea).to_csv(out / "elite_board_EARLY_A.csv", index=False)
    pd.DataFrame(eb).to_csv(out / "elite_board_EARLY_B.csv", index=False)
    recorded = 0
    if not a.no_history:
        h = EliteHistory(REPO / "data" / "ledger" / "elite_history.jsonl")
        recorded = h.record_board(ea) + h.record_board(eb)
    disc = sorted((REPO / "data" / "elite").glob("discovery_*.csv"))
    up = pd.DataFrame()
    if disc:
        d = pd.read_csv(disc[-1])
        kd = pd.to_datetime(d["kickoff_utc"], utc=True).dt.tz_convert(CHI).dt.date
        up = d[(kd > day) & (kd <= day + timedelta(days=a.upcoming_days))].copy()
        up["record_status"] = "PREPARED_NO_FORECAST_NO_PRICES"
        up["blockers"] = ("NO_LICENSED_CURRENT_DATA;FIXTURE_OFFICIAL_VERIFICATION_PENDING;"
                          "NO_PRICE_COLLECTION_AUTHORISED;LANE_BLOCKED")
        up["discovery_file"] = str(disc[-1].relative_to(REPO))
        up.to_csv(out / "elite_upcoming.csv", index=False)

    # ---------------- Data-quality report and manifest ----------------
    credits = [r for r in recs if r.get("stage") not in ("EARLY", "ANNOTATION")]
    spent = sum(int(r.get("credits_spent") or 0) for r in credits)
    lines = [f"# Data-quality report: slate {a.date} (America/Chicago)", "",
             f"Generated {chicago_label(now)}. MARKET_ONLY_RESEARCH; shadow only; $0 live capital.", "",
             "## Phase A (independent forecast)"]
    for r in pa:
        if r["row_type"] == "FIXTURE":
            lines.append(f"- {r['fixture_id']}: **BLOCKED**: {r['reason']} (lane {r['lane_status']}: {r['lane_blockers']})")
    lines += ["- Inputs: projected lineups, opponent defensive strength, player scoring stats, expected minutes and "
              "penalty responsibility are all UNAVAILABLE. No licensed current-season data, no verified lineup feed.",
              "", "## Phase B (archived early snapshots)"]
    for c in cov:
        lines.append(f"- {c['fixture_id']}: {c.get('n_quotes', 0)} quotes, {c.get('n_books', 0)} books, "
                     f"{c.get('n_players_matched', 0)}/{c.get('n_players_raw', 0)} players matched; "
                     f"flags {c.get('data_quality_flags', c.get('status'))}")
    lines += ["", f"## Pilot credits recorded in ledger (non-EARLY): {spent} of 10", "",
              "## Elite", f"- {len(ea)} EARLY_A rows, {len(eb)} EARLY_B rows; {recorded} new history records.",
              f"- Upcoming ({a.upcoming_days} days): {len(up)} prepared records, no forecast, no prices."]
    (out / "data_quality_report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    files = sorted(p for p in out.iterdir() if p.is_file() and p.name != "slate_manifest.json")
    manifest = {"slate_date_chicago": a.date, "generated_utc": now.isoformat(), "generated_chicago": chicago_label(now),
                "mode": "shadow", "research_label": "MARKET_ONLY_RESEARCH", "live_capital_usd": 0,
                "fixtures": [{"fixture_id": f["fixture_id"], "lane": f["lane"], "kickoff_utc": f["kickoff_utc"],
                              "kickoff_chicago": chicago_label(f["kickoff_utc"]),
                              "verification": f["verification_status"], "source_url": f["source_url"]} for f in fixtures],
                "phase_a_results": results, "archived_market_sources": src_files,
                "credits_used_by_this_report": 0, "pilot_capture_credits_recorded": spent,
                "handoff_zip": "NOT_BUILT: no frozen forecasts exist (all Phase A lanes BLOCKED); build_handoff "
                               "requires forecasts.csv and fails closed",
                "files": [{"file": p.name, "sha256": _sha(p)} for p in files]}
    (out / "slate_manifest.json").write_text(json.dumps(manifest, indent=2, default=str), encoding="utf-8")
    print(json.dumps({"out": str(out.relative_to(REPO)), "files": [f["file"] for f in manifest["files"]],
                      "elite_history_new": recorded}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
