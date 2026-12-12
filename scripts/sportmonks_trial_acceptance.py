"""Sportmonks data-contract acceptance test, for use ONLY during an owner-authorised trial.

SHADOW / RESEARCH. Nothing is purchased or activated by this script. It reads a trial token from the
environment or the git-ignored ``.env`` (names: SPORTMONKS_API_TOKEN, sportmonks). Dry run by default;
``--execute`` requires ``--max-calls`` (hard cap on HTTP calls; Starter limit is 2,000 calls/entity/hour).

The test does NOT store provider data beyond the raw sample responses needed as evidence
(``data/raw/sportmonks_trial/<stamp>/``, git-ignored). Sportmonks ToS art. 6(2) requires written
consent for storage: run only after that consent is recorded in config/data_licences.yaml, or with
``--evidence-only-no-storage`` (keeps only the computed report, deletes raw samples).

Contract (each item PASS / FAIL / GAP / UNVERIFIED_PATH):
  C1 entitlement per lane (league endpoint returns 200, not 401/403)
  C2 seasons 2024/25 and current present
  C3 lineups: 11 starters per team in sampled finished fixtures
  C4 minutes played per lineup player (statistic type 119)
  C5 player xG (type 5304) on lineups
  C6 team xG on fixture (xGFixture)
  C7 player xGOT (type 5305)
  C8 goals prevented (type 9686)
  C9 substitution and penalty events present
  C10 sidelined include returns a list (may be empty)
  C11 squad endpoint by season and team
  C12 transfers by team (path to verify during trial)
  C13 player npxG (expected GAP: not offered at player level)
  C14 written commercial training/storage permission (config/data_licences.yaml sportmonks CONFIRMED)
Thresholds: coverage >= --min-coverage (default 0.95) of sampled rows.
Type IDs and lineup type codes are taken from published docs and MUST be re-checked against
/v3/core/types during the trial; a mismatch is reported, never silently corrected.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))
BASE = "https://api.sportmonks.com/v3"
LEAGUES = {"UCL": 2, "EPL": 8, "BUNDESLIGA": 82, "LIGUE1": 301, "LALIGA": 564}   # verify via /football/leagues/search
TYPE = {"minutes": 119, "xg": 5304, "xgot": 5305, "goals_prevented": 9686}
LINEUP_STARTER_TYPE = 11   # published lineup type for starting XI; verify in trial
FIXTURE_INCLUDES = "lineups.details;lineups.xGLineup;xGFixture;events;formations;sidelined"


def read_token(names: list[str], env_file: Path | None) -> str | None:
    from importlib.util import module_from_spec, spec_from_file_location
    spec = spec_from_file_location("cov", REPO / "scripts" / "odds_api_atgs_coverage_test.py")
    cov = module_from_spec(spec)
    spec.loader.exec_module(cov)
    return cov.read_key(names, env_file)[0]


# ---------------------------------------------------------------- pure evaluators (unit tested)
def _rate(hits: int, n: int) -> float | None:
    return hits / n if n else None


def _verdict(rate: float | None, min_cov: float) -> str:
    if rate is None:
        return "NO_SAMPLE"
    return "PASS" if rate >= min_cov else "FAIL"


def evaluate_fixtures(fixtures: list[dict], min_cov: float = 0.95) -> dict:
    """Evaluate contract items C3-C10 on sampled fixture payloads (``data`` objects)."""
    teams = starters_ok = 0
    players = mins = xg = xgot = 0
    fx_xg = subs = pens = side_ok = 0
    gp_seen = False
    for fx in fixtures:
        lineups = fx.get("lineups") or []
        by_team: dict = {}
        for lp in lineups:
            by_team.setdefault(lp.get("team_id"), []).append(lp)
        for _, lps in by_team.items():
            teams += 1
            starters_ok += sum(1 for lp in lps if lp.get("type_id") == LINEUP_STARTER_TYPE) == 11
        for lp in lineups:
            if lp.get("type_id") != LINEUP_STARTER_TYPE:
                continue
            players += 1
            det = {d.get("type_id") for d in (lp.get("details") or [])}
            mins += TYPE["minutes"] in det
            xgl = {d.get("type_id") for d in (lp.get("xglineup") or lp.get("xGLineup") or [])}
            xg += TYPE["xg"] in xgl
            xgot += TYPE["xgot"] in xgl
            gp_seen |= TYPE["goals_prevented"] in xgl or TYPE["goals_prevented"] in det
        xf = fx.get("xgfixture") or fx.get("xGFixture") or []
        fx_xg += any(d.get("type_id") == TYPE["xg"] for d in xf)
        gp_seen |= any(d.get("type_id") == TYPE["goals_prevented"] for d in xf)
        ev = fx.get("events") or []
        names = " ".join(str(e.get("type", {}).get("developer_name", e.get("type_id", ""))) for e in ev).upper()
        subs += "SUBSTITUTION" in names
        pens += "PENALTY" in names
        side_ok += isinstance(fx.get("sidelined"), list)
    n = len(fixtures)
    items = {
        "C3_starting_xi_11": _rate(starters_ok, teams), "C4_minutes": _rate(mins, players),
        "C5_player_xg": _rate(xg, players), "C6_team_xg": _rate(fx_xg, n), "C7_player_xgot": _rate(xgot, players),
        "C9_substitution_events": _rate(subs, n), "C10_sidelined_list": _rate(side_ok, n),
    }
    out = {k: {"coverage": v, "verdict": _verdict(v, min_cov)} for k, v in items.items()}
    out["C8_goals_prevented"] = {"verdict": "PASS" if gp_seen else ("NO_SAMPLE" if not n else "FAIL"),
                                 "note": "presence only; level (player vs team) to confirm"}
    out["C9b_penalty_events_seen"] = {"fixtures_with_penalty_event": pens, "note": "penalties are rare; descriptive"}
    out["C13_player_npxg"] = {"verdict": "GAP", "note": "not offered at player level per published metric list"}
    out["n_fixtures"], out["n_starters"] = n, players
    return out


def licence_item(licences: dict) -> dict:
    s = (licences or {}).get("sources", {}).get("sportmonks", {})
    ok = s.get("status") == "CONFIRMED" and bool(s.get("commercial_model_training"))
    return {"verdict": "PASS" if ok else "FAIL", "status": s.get("status", "MISSING")}


def overall(report: dict) -> str:
    verdicts: list[str] = []

    def walk(o):
        if isinstance(o, dict):
            if isinstance(o.get("verdict"), str):
                verdicts.append(o["verdict"])
            for v in o.values():
                walk(v)
    walk(report)
    if any(x in ("FAIL", "NO_SAMPLE", "UNVERIFIED_PATH") for x in verdicts):
        return "REJECT"
    return "ACCEPT_WITH_GAPS" if "GAP" in verdicts else "ACCEPT"


# ---------------------------------------------------------------- HTTP (trial only)
class CallCap:
    def __init__(self, cap: int):
        self.cap, self.n = cap, 0

    def take(self) -> None:
        if self.n >= self.cap:
            raise SystemExit(f"STOP: --max-calls {self.cap} reached")
        self.n += 1


def _get(path: str, params: dict, token: str, cap: CallCap) -> tuple[int, object]:
    cap.take()
    q = urllib.parse.urlencode({**params, "api_token": token})
    try:
        with urllib.request.urlopen(f"{BASE}{path}?{q}", timeout=30) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, {"error": e.read().decode("utf-8", "replace").replace(token, "***")[:500]}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--lanes", default=",".join(LEAGUES))
    ap.add_argument("--fixtures-per-season", type=int, default=5)
    ap.add_argument("--min-coverage", type=float, default=0.95)
    ap.add_argument("--execute", action="store_true")
    ap.add_argument("--max-calls", type=int, default=0)
    ap.add_argument("--env-file", default=str(REPO / ".env"))
    ap.add_argument("--evidence-only-no-storage", action="store_true")
    a = ap.parse_args(argv)
    lanes = [x.strip().upper() for x in a.lanes.split(",") if x.strip()]
    if bad := [x for x in lanes if x not in LEAGUES]:
        raise SystemExit(f"Unapproved lanes: {bad}")
    # calls: league(1) + season fixtures list(2 seasons) + fixtures(2 x n) + squad(1) + transfers(1) per lane
    est = len(lanes) * (1 + 2 + 2 * a.fixtures_per_season + 2)
    print(json.dumps({"mode": "EXECUTE" if a.execute else "DRY_RUN", "lanes": lanes, "estimated_calls": est,
                      "max_calls": a.max_calls}, indent=2))
    if not a.execute:
        print("Dry run only: no request made. Requires an owner-authorised trial token.")
        return 0
    if a.max_calls < est:
        raise SystemExit(f"--max-calls must be >= estimated {est}")
    from aita_atgs.governance import load_governance
    lic = load_governance()["licences"]
    if lic.get("sources", {}).get("sportmonks", {}).get("status") != "CONFIRMED" and not a.evidence_only_no_storage:
        raise SystemExit("Storage consent not recorded (ToS art. 6(2)); rerun with --evidence-only-no-storage")
    token = read_token(["SPORTMONKS_API_TOKEN", "sportmonks"], Path(a.env_file) if a.env_file else None)
    if not token:
        raise SystemExit("No Sportmonks trial token in environment or .env")
    cap = CallCap(a.max_calls)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    raw_dir = REPO / "data" / "raw" / "sportmonks_trial" / stamp
    raw_dir.mkdir(parents=True, exist_ok=True)
    report: dict = {"run_utc": stamp, "lanes": {}, "C14_licence": licence_item(lic)}
    for lane in lanes:
        lid = LEAGUES[lane]
        lr: dict = {}
        st, lg = _get(f"/football/leagues/{lid}", {"include": "seasons"}, token, cap)
        (raw_dir / f"{lane}_league.json").write_text(json.dumps(lg))
        lr["C1_entitlement"] = {"verdict": "PASS" if st == 200 else "FAIL", "http": st}
        seasons = (lg.get("data", {}) or {}).get("seasons", []) if st == 200 else []
        want = [s for s in seasons if str(s.get("name", "")).startswith(("2024/2025", "2025/2026", "2026/2027"))]
        lr["C2_seasons"] = {"verdict": "PASS" if any(str(s.get("name", "")).startswith("2024/2025") for s in want)
                            and any(s.get("is_current") for s in seasons) else "FAIL",
                            "found": [s.get("name") for s in want]}
        sample = []
        for s in [x for x in want if not x.get("is_current")][:1] + [x for x in seasons if x.get("is_current")][:1]:
            st2, sfx = _get(f"/football/seasons/{s['id']}", {"include": "fixtures"}, token, cap)
            fx_ids = [f["id"] for f in ((sfx.get("data") or {}).get("fixtures") or []) if f.get("state_id") == 5]
            for fid in fx_ids[: a.fixtures_per_season]:
                st3, fx = _get(f"/football/fixtures/{fid}", {"include": FIXTURE_INCLUDES}, token, cap)
                if st3 == 200:
                    sample.append(fx.get("data") or {})
        lr["fixture_contract"] = evaluate_fixtures(sample, a.min_coverage)
        lr["C11_squads"] = {"verdict": "UNVERIFIED_PATH", "path": "/football/squads/seasons/{season}/teams/{team}",
                            "note": "run once a team id from the sample is known"}
        lr["C12_transfers"] = {"verdict": "UNVERIFIED_PATH", "note": "endpoint path to confirm in docs during trial"}
        report["lanes"][lane] = lr
    report["calls_used"] = cap.n
    report["overall"] = overall(report["lanes"]) if report["C14_licence"]["verdict"] == "PASS" else "REJECT"
    out = REPO / "reports" / "generated" / f"sportmonks_acceptance_{stamp}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2))
    if a.evidence_only_no_storage:
        shutil.rmtree(raw_dir, ignore_errors=True)
    print(json.dumps({"overall": report["overall"], "calls_used": cap.n, "report": str(out)}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
