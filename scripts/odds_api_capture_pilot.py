"""Pilot ATGS market capture for the five registered pilot fixtures. MARKET_ONLY_RESEARCH.

Shadow only: reads prices, never places or automates any wager. No scheduling: every capture is
one explicit, owner-run command (no loops, no recurring collection).

Commands
  import-early   preserve the existing EARLY snapshots (run 20261203T014955Z) into the collection
                 ledger; originals are not modified; SHA-256 recorded. 0 credits.
  capture        one fixture, one stage (CONFIRMED_LINEUP or PRE_KICKOFF), one market, region us.
                 1 credit per call. Requires --execute and --max-credits. Refuses outside the stage
                 window (CONFIRMED_LINEUP 75-20 min before kickoff; PRE_KICKOFF 15-1 min) unless
                 --ignore-window. Retries only with --retries N (each attempt costs credits).
                 Stops on quota exhaustion (HTTP 429, OUT_OF_USAGE_CREDITS, remaining <= 0).
  status         show ledger entries and credits recorded.

Key: environment ODDS_API_KEY / odds_api, or git-ignored .env (value never printed or stored).
Output (git-ignored): data/odds/pilot_collection/{ledger.jsonl, <fixture>/<stage>_<stamp>.*}
"""

from __future__ import annotations

import argparse
import csv
import json
import shutil
import sys
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))

from aita_atgs.identity_registry import IdentityRegistry  # noqa: E402
from aita_atgs.ledger import AppendOnlyLedger  # noqa: E402
from aita_atgs.market_collection import (  # noqa: E402
    SPORT_KEYS,
    CreditGuard,
    QuotaExhausted,
    attach_identity,
    capture_event,
    parse_event_odds,
    raw_sha,
    same_book_movement,
    stage_label,
    stage_window_ok,
)

PILOT_BUDGET = 10  # owner-authorised total for all non-EARLY pilot captures (2026-12-03)

OUT = REPO / "data" / "odds" / "pilot_collection"
EARLY_RUN = REPO / "data" / "odds" / "coverage_test" / "20261203T014955Z"


def _read_key(env_file: Path) -> str | None:
    from importlib.util import module_from_spec, spec_from_file_location
    spec = spec_from_file_location("cov", REPO / "scripts" / "odds_api_atgs_coverage_test.py")
    cov = module_from_spec(spec)
    spec.loader.exec_module(cov)
    return cov.read_key(["ODDS_API_KEY", "odds_api"], env_file)[0]


def _pilot(reg: IdentityRegistry) -> dict[str, dict]:
    out = {}
    for fid, fx in reg.fixtures.items():
        ref = next((x.split(":", 1)[1] for x in fx["provider_refs"].split(";") if x.startswith("oddsapi:")), None)
        if ref:
            out[fid] = {**fx, "oddsapi_event_id": ref}
    return out


def _write_quotes(path: Path, rows: list[dict]) -> None:
    cols = sorted({k for r in rows for k in r}) if rows else ["research_label"]
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(rows)


def _summary(rows: list[dict]) -> dict:
    df = pd.DataFrame(rows)
    if df.empty:
        return {"n_quotes": 0}
    return {"n_quotes": int(len(df)), "n_books": int(df["bookmaker"].nunique()),
            "sides": sorted(df["side"].unique().tolist()), "n_players_raw": int(df["player_name_raw"].nunique()),
            "identity": df["identity_status"].value_counts().to_dict(),
            "identity_breakdown": {
                "matched": int((df["identity_status"] == "MATCHED").sum()),
                "unmatched_unknown_alias": int((df["identity_reason"] == "UNKNOWN_ALIAS").sum()),
                "quarantined_known_alias": int(((df["identity_status"] == "QUARANTINED")
                                                & (df["identity_reason"] != "UNKNOWN_ALIAS")).sum())},
            "matched_players": sorted(df.loc[df["identity_status"] == "MATCHED", "player_name_raw"].unique().tolist()),
            "quarantine_reasons": df.loc[df["identity_status"] == "QUARANTINED", "identity_reason"].value_counts().to_dict(),
            "market_last_update_min": df["market_last_update"].min(), "market_last_update_max": df["market_last_update"].max()}


def cmd_import_early(a, reg, led) -> int:
    pilot = _pilot(reg)
    rep = json.loads((EARLY_RUN / "coverage_report.json").read_text())
    for lane, lr in rep["lanes"].items():
        ev = (lr.get("event") or {}).get("id")
        fid = next((f for f, fx in pilot.items() if fx["oddsapi_event_id"] == ev), None)
        src = EARLY_RUN / f"{lane}_event_odds.json"
        if not fid or not src.exists():
            print(f"{lane}: no registered pilot fixture for event {ev}; skipped")
            continue
        d = OUT / fid
        d.mkdir(parents=True, exist_ok=True)
        dst = d / f"EARLY_{rep['run_utc']}.json"
        if not dst.exists():
            shutil.copy2(src, dst)
        assert raw_sha(dst) == raw_sha(src)
        read_at = lr.get("read_at_utc") or rep["run_utc"]
        rows = attach_identity(parse_event_odds(json.loads(dst.read_text()), stage="EARLY", read_at_utc=read_at,
                                                lane=lane, fixture_id=fid), reg, fid)
        _write_quotes(d / f"EARLY_{rep['run_utc']}_quotes.csv", rows)
        qfile = str((d / f"EARLY_{rep['run_utc']}_quotes.csv").relative_to(REPO))
        call = lr.get("event_odds_call", {})
        rec = {"fixture_id": fid, "stage": "EARLY", "lane": lane, "oddsapi_event_id": ev, "read_at_utc": read_at,
               "raw_file": str(dst.relative_to(REPO)), "raw_sha256": raw_sha(dst), "original": str(src.relative_to(REPO)),
               "credits_last": call.get("credits_last"), "requests_remaining": call.get("requests_remaining"),
               "attempts": [call], "research_label": "MARKET_ONLY_RESEARCH", "quotes_file": qfile, **_summary(rows)}
        added = led.append(rec, f"EARLY|{fid}|{rep['run_utc']}")
        print(f"{fid}: EARLY {'recorded' if added else 'already recorded'} ({rec['n_quotes']} quotes)")
    return 0


def cmd_capture(a, reg, led) -> int:
    pilot = _pilot(reg)
    fx = pilot.get(a.fixture)
    if fx is None:
        raise SystemExit(f"Unknown pilot fixture {a.fixture}. Registered: {sorted(pilot)}")
    now = pd.Timestamp.now(tz="UTC")
    ok, why = stage_window_ok(a.stage, fx["kickoff_utc"], now)
    mins_before = (fx["kickoff_utc"] - now).total_seconds() / 60.0
    label = stage_label(a.stage, mins_before, a.lineup_evidence)
    spent_so_far = sum(int(r.get("credits_spent") or 0) for r in led.records() if r.get("stage") != "EARLY")
    plan = {"mode": "EXECUTE" if a.execute else "DRY_RUN", "fixture": a.fixture, "stage": a.stage,
            "stage_label": label, "lineup_evidence": a.lineup_evidence,
            "pilot_credits_spent_so_far": spent_so_far, "pilot_budget": PILOT_BUDGET,
            "kickoff_utc": fx["kickoff_utc"].isoformat(), "window": why, "estimated_credits": 1 * (1 + a.retries),
            "max_credits": a.max_credits}
    print(json.dumps(plan, indent=2))
    if not ok and not (a.ignore_window and why != "KICKED_OFF"):
        raise SystemExit(f"Refused: outside {a.stage} window ({why})")
    if not a.execute:
        print("Dry run only: no request made.")
        return 0
    if a.max_credits <= 0:
        raise SystemExit("--execute requires --max-credits")
    if spent_so_far + 1 * (1 + a.retries) > PILOT_BUDGET:
        raise SystemExit(f"Refused: pilot budget {PILOT_BUDGET} credits would be exceeded (spent {spent_so_far})")
    key = _read_key(Path(a.env_file))
    if not key:
        raise SystemExit("No Odds API key in environment or .env")
    guard = CreditGuard(a.max_credits)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    d = OUT / a.fixture
    d.mkdir(parents=True, exist_ok=True)
    rec = {"fixture_id": a.fixture, "stage": label, "capture_stage": a.stage, "lane": fx["lane"],
           "oddsapi_event_id": fx["oddsapi_event_id"], "research_label": "MARKET_ONLY_RESEARCH",
           "requested_at_utc": now.isoformat(), "minutes_before_kickoff": round(mins_before, 2),
           "lineup_verified": bool(a.lineup_evidence), "lineup_evidence": a.lineup_evidence,
           "closing_line_status": "NOT_ASSUMED_CLOSE" if a.stage == "PRE_KICKOFF" else None}
    try:
        st, body, attempts = capture_event(SPORT_KEYS[fx["lane"]], fx["oddsapi_event_id"], key=key, guard=guard,
                                           retries=a.retries, tag=f"{a.fixture}|{a.stage}")
        read_at = datetime.now(UTC).isoformat()
        raw = d / f"{label}_{stamp}.json"
        raw.write_text(json.dumps(body, sort_keys=True))
        rec.update(status=st, read_at_utc=read_at, raw_file=str(raw.relative_to(REPO)), raw_sha256=raw_sha(raw),
                   attempts=attempts, failed_attempts=sum(x["status"] != 200 for x in attempts),
                   retry_credits=sum(x["credits_last"] for x in attempts[1:]))
        if st == 200:
            rows = attach_identity(parse_event_odds(body, stage=label, read_at_utc=read_at, lane=fx["lane"],
                                                    fixture_id=a.fixture), reg, a.fixture)
            qp = d / f"{label}_{stamp}_quotes.csv"
            _write_quotes(qp, rows)
            rec["quotes_file"] = str(qp.relative_to(REPO))
            rec.update(_summary(rows))
    except QuotaExhausted as e:
        rec.update(status="STOPPED", stop_reason=str(e), attempts=guard.log)
    rec["credits_spent"] = guard.spent
    rec["requests_remaining"] = guard.log[-1]["requests_remaining"] if guard.log else None
    led.append(rec, f"{a.stage}|{a.fixture}|{stamp}")
    print(json.dumps({k: rec.get(k) for k in ("stage", "status", "stop_reason", "n_quotes", "n_books", "sides",
                                              "identity_breakdown", "matched_players", "credits_spent",
                                              "requests_remaining", "raw_file")}, indent=2))
    return 0 if rec.get("status") == 200 else 2


def cmd_annotate_lineup(a, reg, led) -> int:
    """Append (never edit) lineup evidence for an earlier capture: source URL and announcement time.
    The capture is treated as lineup-confirmed only if the announcement precedes its read time."""
    recs = [r for r in led.records() if r.get("fixture_id") == a.fixture and r.get("capture_stage") == "CONFIRMED_LINEUP"]
    if not recs:
        raise SystemExit("No lineup-window capture recorded for that fixture")
    cap = recs[-1]
    announced = pd.Timestamp(a.announced_utc)
    announced = announced.tz_convert("UTC") if announced.tzinfo else announced.tz_localize("UTC")
    ok = announced <= pd.Timestamp(cap["read_at_utc"])
    rec = {"type": "LINEUP_ANNOTATION", "fixture_id": a.fixture, "stage": "ANNOTATION", "annotates": cap.get("raw_file"),
           "evidence_url": a.evidence, "announced_utc": announced.isoformat(), "capture_read_at_utc": cap["read_at_utc"],
           "lineup_confirmed_before_capture": bool(ok), "research_label": "MARKET_ONLY_RESEARCH", "credits_spent": 0}
    led.append(rec, f"ANNOTATE|{a.fixture}|{cap.get('raw_file')}|{a.evidence}")
    print(json.dumps(rec, indent=2))
    return 0


def cmd_compare(a, reg, led) -> int:
    """Same-book YES-price movement from EARLY to each later capture (raw implied, margin included).
    No de-vigging, no normalisation, no model probabilities."""
    def qfile(r):
        if r.get("quotes_file"):
            return r["quotes_file"]
        raw = r.get("raw_file") or ""
        return raw[:-5] + "_quotes.csv" if raw.endswith(".json") else None
    recs = [r for r in led.records() if r.get("fixture_id") == a.fixture and r.get("stage") != "ANNOTATION"
            and qfile(r) and (REPO / qfile(r)).exists() and r.get("status", 200) == 200]
    if len(recs) < 2:
        raise SystemExit("Need at least two captures with quotes for this fixture")
    frames = {r["stage"]: pd.read_csv(REPO / qfile(r)) for r in recs}
    if "EARLY" not in frames:
        raise SystemExit("No EARLY baseline capture recorded for this fixture")
    base_label = "EARLY"
    out_rows = []
    for lbl, df in frames.items():
        if lbl == base_label:
            continue
        mv = same_book_movement(frames[base_label], df)
        if mv.empty:
            continue
        g = mv.groupby("bookmaker")
        for bk, x in g:
            out_rows.append({"from": base_label, "to": lbl, "bookmaker": bk, "players_common": int(len(x)),
                             "players_shortened": int((x["implied_change_raw"] > 1e-12).sum()),
                             "players_drifted": int((x["implied_change_raw"] < -1e-12).sum()),
                             "players_unchanged": int((x["implied_change_raw"].abs() <= 1e-12).sum()),
                             "median_raw_implied_change": float(x["implied_change_raw"].median())})
        mv.to_csv(REPO / "data" / "odds" / "pilot_collection" / a.fixture / f"movement_EARLY_to_{lbl}.csv", index=False)
    summ = pd.DataFrame(out_rows)
    print("SAME-BOOK YES movement (raw implied incl. margin; no de-vig):")
    print(summ.to_string(index=False) if len(summ) else "no common book/player rows")
    return 0


def cmd_status(a, reg, led) -> int:
    n = led.verify_chain()
    total = 0
    for r in led.records():
        total += int(r.get("credits_spent") or 0) if r["stage"] not in ("EARLY", "ANNOTATION") else 0
        print(f"{r['stage']:17} {r['fixture_id']:48} status={r.get('status', 'EARLY')} quotes={r.get('n_quotes')} "
              f"credits={r.get('credits_spent', r.get('credits_last'))} remaining={r.get('requests_remaining')}")
    print(f"ledger entries verified: {n}; credits spent by captures: {total}")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--env-file", default=str(REPO / ".env"))
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("import-early")
    c = sub.add_parser("capture")
    c.add_argument("--fixture", required=True)
    c.add_argument("--stage", required=True, choices=["CONFIRMED_LINEUP", "PRE_KICKOFF"])
    c.add_argument("--execute", action="store_true")
    c.add_argument("--max-credits", type=int, default=0)
    c.add_argument("--retries", type=int, default=0)
    c.add_argument("--ignore-window", action="store_true")
    c.add_argument("--lineup-evidence", help="official source URL showing the confirmed lineup was published")
    an = sub.add_parser("annotate-lineup")
    an.add_argument("--fixture", required=True)
    an.add_argument("--evidence", required=True)
    an.add_argument("--announced-utc", required=True)
    cp = sub.add_parser("compare")
    cp.add_argument("--fixture", required=True)
    sub.add_parser("status")
    a = ap.parse_args(argv)
    reg = IdentityRegistry.load()
    led = AppendOnlyLedger(OUT / "ledger.jsonl")
    return {"import-early": cmd_import_early, "capture": cmd_capture, "status": cmd_status,
            "annotate-lineup": cmd_annotate_lineup, "compare": cmd_compare}[a.cmd](a, reg, led)


if __name__ == "__main__":
    sys.exit(main())
