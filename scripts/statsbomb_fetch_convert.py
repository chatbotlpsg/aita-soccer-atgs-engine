"""Stream StatsBomb Open Data -> canonical tables without keeping raw event files.

Per match: download lineups + events, record SHA-256 of the raw bytes, convert with
aita_atgs.statsbomb_open.convert_match, cache the small converted result, discard raw bytes.
Resumable (cached matches are skipped). Owner approved the download on 2026-12-02;
the StatsBomb Open Data user agreement terms remain for the owner to confirm.

Usage: python scripts/statsbomb_fetch_convert.py [--workers 6] [--only EPL]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import pandas as pd

from aita_atgs.statsbomb_open import convert_match

ROOT = Path(__file__).resolve().parents[1]
BASE = "https://raw.githubusercontent.com/statsbomb/open-data/master/data"
RAW = ROOT / "data" / "raw" / "statsbomb_open" / "data"
CACHE = ROOT / "data" / "processed" / "statsbomb_cache"
OUT = ROOT / "data" / "historical" / "statsbomb_2015_16"
SEASONS = {"EPL": ("2", "27"), "LALIGA": ("11", "27"), "LIGUE1": ("7", "27")}


def fetch(url: str, tries: int = 4) -> bytes:
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "research-client"})
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.read()
        except Exception:  # noqa: BLE001
            if i == tries - 1:
                raise
            time.sleep(2 ** i)
    raise RuntimeError("unreachable")


def process(match: dict, lane: str) -> dict:
    mid = match["match_id"]
    cache = CACHE / f"{mid}.json"
    if cache.exists():
        return json.loads(cache.read_text(encoding="utf-8"))
    lb = fetch(f"{BASE}/lineups/{mid}.json")
    eb = fetch(f"{BASE}/events/{mid}.json")
    row, apps, flags = convert_match(match, json.loads(lb), json.loads(eb), lane, "2015/16")
    row["kickoff_utc"] = row["kickoff_utc"].isoformat()
    res = {"row": row, "apps": apps, "flags": flags,
           "sha256": {"lineups": hashlib.sha256(lb).hexdigest(), "events": hashlib.sha256(eb).hexdigest()},
           "bytes": len(lb) + len(eb)}
    tmp = cache.with_suffix(".tmp")
    tmp.write_text(json.dumps(res), encoding="utf-8")
    tmp.replace(cache)
    return res


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--only", choices=list(SEASONS))
    a = ap.parse_args()
    CACHE.mkdir(parents=True, exist_ok=True)
    jobs = []
    for lane, (cid, sid) in SEASONS.items():
        if a.only and lane != a.only:
            continue
        mf = RAW / "matches" / cid / f"{sid}.json"
        if not mf.exists():
            mf.parent.mkdir(parents=True, exist_ok=True)
            mf.write_bytes(fetch(f"{BASE}/matches/{cid}/{sid}.json"))
        jobs += [(m, lane) for m in json.loads(mf.read_text(encoding="utf-8"))]
    results, failures, done, nbytes = [], [], 0, 0
    t0 = time.time()
    with ThreadPoolExecutor(a.workers) as ex:
        futs = {ex.submit(process, m, lane): m["match_id"] for m, lane in jobs}
        for f in as_completed(futs):
            try:
                r = f.result()
                results.append(r)
                nbytes += r.get("bytes", 0)
            except Exception as e:  # noqa: BLE001
                failures.append({"match_id": futs[f], "error": str(e)[:200]})
            done += 1
            if done % 50 == 0 or done == len(jobs):
                print(f"{done}/{len(jobs)} matches, {nbytes / 1e9:.2f} GB fetched this run, "
                      f"{time.time() - t0:.0f}s, failures={len(failures)}", flush=True)
    OUT.mkdir(parents=True, exist_ok=True)
    m = pd.DataFrame([r["row"] for r in results]).sort_values("kickoff_utc")
    apps = pd.DataFrame([x for r in results for x in r["apps"]])
    m.to_csv(OUT / "matches.csv", index=False)
    apps.to_csv(OUT / "appearances.csv", index=False)
    tl = {}
    for r in results:
        tl[r["row"]["home_team_id"]] = r["row"]["lane"]
        tl[r["row"]["away_team_id"]] = r["row"]["lane"]
    pd.DataFrame({"team_id": list(tl), "league": list(tl.values())}).to_csv(OUT / "team_league.csv", index=False)
    flag_counts: dict = {}
    for r in results:
        for fl in r["flags"]:
            flag_counts[fl] = flag_counts.get(fl, 0) + 1
    report = {"source": "StatsBomb Open Data (github.com/statsbomb/open-data), streamed", "n_matches": len(m),
              "n_appearances": len(apps), "by_lane": m["lane"].value_counts().to_dict(), "failures": failures,
              "flag_counts": flag_counts, "raw_sha256": {str(r["row"]["match_id"]): r["sha256"] for r in results},
              "license_note": "StatsBomb Open Data user agreement - owner confirmation required",
              "limitations": ["no PSxG -> goalkeeper model unavailable", "kick-off timezone unverified",
                              "single season (2015/16) per league"]}
    (OUT / "conversion_report.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    print(json.dumps({k: report[k] for k in ("n_matches", "n_appearances", "by_lane", "flag_counts")}, indent=1))
    print("failures:", len(failures))
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
