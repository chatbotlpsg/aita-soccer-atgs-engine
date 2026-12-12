"""Small, credit-capped coverage test for historical anytime-goalscorer odds (The Odds API v4).

SHADOW / RESEARCH ONLY. Reads prices; never places, logs into or automates any sportsbook.

* The API key is NOT stored in tracked files. It is read from an environment variable
  (ODDS_API_KEY or odds_api) or from the git-ignored repo ``.env`` file (same names).
  The key value is never printed or written to output files.
  No new keys are created by this tool.
* Default is a DRY RUN that prints the estimated credit cost and makes no request.
* ``--execute`` additionally requires ``--max-credits``; the run aborts before any request if
  the estimate exceeds the cap, and stops mid-run if the credits reported by the API
  (x-requests-last / x-requests-used headers) would exceed it.
* One event per lane, one market (player_goal_scorer_anytime), one region (default us).

Cost model (documented by The Odds API, verify on the account's usage page):
  historical events list       = 1 credit per call
  historical event odds        = 10 x markets x regions per call (10 here)
=> about 11 credits per lane, about 55 for all five lanes.

Usage (dry run):
  virt/Scripts/python.exe scripts/odds_api_atgs_coverage_test.py --date 2025-10-18T10:00:00Z
Execute (only with an approved budget):
  set ODDS_API_KEY in the shell for this session, then
  virt/Scripts/python.exe scripts/odds_api_atgs_coverage_test.py --date 2025-10-18T10:00:00Z --execute --max-credits 60
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
BASE = "https://api.the-odds-api.com"
MARKET = "player_goal_scorer_anytime"
SPORT_KEYS = {
    "EPL": "soccer_epl",
    "LALIGA": "soccer_spain_la_liga",
    "BUNDESLIGA": "soccer_germany_bundesliga",
    "LIGUE1": "soccer_france_ligue_one",
    "UCL": "soccer_uefa_champs_league",
}
COST_EVENTS = 1
COST_EVENT_ODDS_PER_MARKET_REGION = 10
# upcoming (current) prices: events list is free; event odds = 1 x markets x regions
COST_UPCOMING_EVENTS = 0
COST_UPCOMING_ODDS_PER_MARKET_REGION = 1


def read_key(names: list[str], env_file: Path | None) -> tuple[str | None, str]:
    """Return (key, where-found label). Environment first, then the .env file; names case-insensitive."""
    low = [n.lower() for n in names]
    for k, v in os.environ.items():
        if k.lower() in low and v.strip():
            return v.strip(), f"environment variable {k}"
    if env_file and env_file.exists():
        for line in env_file.read_text(encoding="utf-8-sig").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k = k.strip().removeprefix("export ").strip()
            v = v.strip().strip('"').strip("'")
            if k.lower() in low and v:
                return v, f"{env_file.name} ({k})"
    return None, ""


def estimate(lanes: list[str], regions: list[str], upcoming: bool = False) -> int:
    if upcoming:
        return len(lanes) * (COST_UPCOMING_EVENTS + COST_UPCOMING_ODDS_PER_MARKET_REGION * 1 * len(regions))
    return len(lanes) * (COST_EVENTS + COST_EVENT_ODDS_PER_MARKET_REGION * 1 * len(regions))


class Budget:
    def __init__(self, cap: int):
        self.cap, self.spent, self.log = cap, 0, []

    def check(self, next_cost: int) -> None:
        if self.spent + next_cost > self.cap:
            raise SystemExit(f"STOP: next call (~{next_cost}) would exceed --max-credits {self.cap} (spent {self.spent})")


def _get(path: str, params: dict, key: str) -> tuple[int, dict, object]:
    q = urllib.parse.urlencode({**params, "apiKey": key})
    req = urllib.request.Request(f"{BASE}{path}?{q}", headers={"User-Agent": "atgs-coverage-test/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            body = r.read()
            return r.status, {k.lower(): v for k, v in r.headers.items()}, json.loads(body)
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace").replace(key, "***")
        return e.code, {k.lower(): v for k, v in e.headers.items()}, {"error": body[:500]}


def summarize_event_odds(payload: dict) -> dict:
    data = payload.get("data", payload) if isinstance(payload, dict) else {}
    books = []
    for bk in data.get("bookmakers", []) or []:
        for mk in bk.get("markets", []) or []:
            if mk.get("key") != MARKET:
                continue
            names = sorted({o.get("name") for o in mk.get("outcomes", [])})
            players = {o.get("description") for o in mk.get("outcomes", [])}
            books.append({"bookmaker": bk.get("key"), "market_last_update": mk.get("last_update"),
                          "outcome_names": names, "n_outcomes": len(mk.get("outcomes", [])),
                          "n_players": len(players), "has_no_side": "No" in names,
                          "n_yes": sum(o.get("name") == "Yes" for o in mk.get("outcomes", [])),
                          "n_no": sum(o.get("name") == "No" for o in mk.get("outcomes", []))})
    return {"snapshot_timestamp": payload.get("timestamp") if isinstance(payload, dict) else None,
            "previous_timestamp": payload.get("previous_timestamp") if isinstance(payload, dict) else None,
            "event_id": data.get("id"), "commence_time": data.get("commence_time"),
            "home_team": data.get("home_team"), "away_team": data.get("away_team"),
            "n_bookmakers_with_market": len(books), "bookmakers": books}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--date", help="historical snapshot time, ISO-8601 UTC (e.g. 2025-10-18T10:00:00Z)")
    ap.add_argument("--upcoming", action="store_true",
                    help="current prices for the next upcoming event per lane (works on free plans)")
    ap.add_argument("--lanes", default=",".join(SPORT_KEYS), help="comma list of lanes")
    ap.add_argument("--regions", default="us")
    ap.add_argument("--key-env", default="ODDS_API_KEY,odds_api", help="comma list of variable names holding the key")
    ap.add_argument("--env-file", default=str(REPO / ".env"), help="git-ignored .env file to read the key from")
    ap.add_argument("--execute", action="store_true", help="actually call the API (default dry run)")
    ap.add_argument("--max-credits", type=int, default=0, help="hard credit cap; required with --execute")
    a = ap.parse_args(argv)
    lanes = [x.strip().upper() for x in a.lanes.split(",") if x.strip()]
    bad = [x for x in lanes if x not in SPORT_KEYS]
    if bad:
        raise SystemExit(f"Unapproved lanes: {bad}")
    regions = [r.strip() for r in a.regions.split(",") if r.strip()]
    if not a.upcoming and not a.date:
        raise SystemExit("--date is required for the historical test (or use --upcoming)")
    if a.upcoming and a.date:
        raise SystemExit("--upcoming reads current prices; do not combine with --date")
    est = estimate(lanes, regions, a.upcoming)
    plan = {"mode": "DRY_RUN" if not a.execute else "EXECUTE", "kind": "UPCOMING" if a.upcoming else "HISTORICAL",
            "date": a.date, "lanes": lanes, "regions": regions,
            "market": MARKET, "estimated_credits": est, "max_credits": a.max_credits}
    print(json.dumps(plan, indent=2))
    if not a.execute:
        print("Dry run only: no request made.")
        return 0
    if a.max_credits <= 0:
        raise SystemExit("--execute requires an approved --max-credits budget")
    if est > a.max_credits:
        raise SystemExit(f"Estimated {est} credits exceeds --max-credits {a.max_credits}; aborting before any request")
    key, where = read_key([n.strip() for n in a.key_env.split(",") if n.strip()], Path(a.env_file) if a.env_file else None)
    if not key:
        raise SystemExit(f"No API key found in environment or {a.env_file} (names: {a.key_env})")
    print(f"API key loaded from {where} (value not shown)")

    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    out = REPO / "data" / "odds" / "coverage_test" / stamp
    out.mkdir(parents=True, exist_ok=True)
    budget = Budget(a.max_credits)
    report = {"plan": plan, "run_utc": stamp, "lanes": {}}

    def call(path, params, cost, tag):
        budget.check(cost)
        status, hdr, body = _get(path, params, key)
        raw = json.dumps(body, sort_keys=True).encode()
        (out / f"{tag}.json").write_bytes(raw)
        used_last = int(hdr.get("x-requests-last", cost) or 0)
        budget.spent += used_last
        rec = {"tag": tag, "status": status, "credits_last": used_last, "requests_used": hdr.get("x-requests-used"),
               "requests_remaining": hdr.get("x-requests-remaining"), "sha256": hashlib.sha256(raw).hexdigest()}
        budget.log.append(rec)
        return status, body, rec

    for lane in lanes:
        sk = SPORT_KEYS[lane]
        lr: dict = {"sport_key": sk}
        if a.upcoming:
            now_iso = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
            st, ev, rec = call(f"/v4/sports/{sk}/events", {"dateFormat": "iso"}, COST_UPCOMING_EVENTS, f"{lane}_events")
            events = ev if isinstance(ev, list) else []
            ref = now_iso
        else:
            st, ev, rec = call(f"/v4/historical/sports/{sk}/events", {"date": a.date}, COST_EVENTS, f"{lane}_events")
            events = (ev.get("data") if isinstance(ev, dict) else None) or []
            ref = a.date
        lr["events_call"] = rec
        lr["n_events_listed"] = len(events)
        upcoming = sorted((e for e in events if e.get("commence_time", "") > ref), key=lambda e: e["commence_time"])
        if st != 200 or not upcoming:
            lr["result"] = "NO_EVENT_AT_SNAPSHOT" if st == 200 else f"HTTP_{st}"
            report["lanes"][lane] = lr
            continue
        e = upcoming[0]
        odds_params = {"regions": ",".join(regions), "markets": MARKET, "oddsFormat": "american", "dateFormat": "iso"}
        if a.upcoming:
            cost = COST_UPCOMING_ODDS_PER_MARKET_REGION * len(regions)
            st, od, rec = call(f"/v4/sports/{sk}/events/{e['id']}/odds", odds_params, cost, f"{lane}_event_odds")
            lr["read_at_utc"] = datetime.now(UTC).isoformat()
        else:
            cost = COST_EVENT_ODDS_PER_MARKET_REGION * len(regions)
            st, od, rec = call(f"/v4/historical/sports/{sk}/events/{e['id']}/odds", {"date": a.date, **odds_params},
                               cost, f"{lane}_event_odds")
        lr["event"] = {"id": e.get("id"), "commence_time": e.get("commence_time"), "home_team": e.get("home_team"),
                       "away_team": e.get("away_team")}
        lr["event_odds_call"] = rec
        lr["summary"] = summarize_event_odds(od) if st == 200 else None
        lr["result"] = ("MARKET_AVAILABLE" if st == 200 and lr["summary"]["n_bookmakers_with_market"]
                        else ("MARKET_NOT_RETURNED" if st == 200 else f"HTTP_{st}"))
        report["lanes"][lane] = lr
        if st == 401 and "HISTORICAL_UNAVAILABLE_ON_FREE_USAGE_PLAN" in json.dumps(od):
            lr["result"] = "HISTORICAL_UNAVAILABLE_ON_FREE_USAGE_PLAN"
            report["stopped_early"] = "key is on the free plan; historical odds need a paid Odds API plan"
            print("STOPPED: this API key is on the FREE plan - historical odds need a paid Odds API plan.")
            break
    report["credits_spent_reported"] = budget.spent
    report["calls"] = budget.log
    (out / "coverage_report.json").write_text(json.dumps(report, indent=2))
    print(json.dumps({k: v.get("result") for k, v in report["lanes"].items()}, indent=2))
    print(f"credits spent (API-reported): {budget.spent}; report: {out / 'coverage_report.json'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
