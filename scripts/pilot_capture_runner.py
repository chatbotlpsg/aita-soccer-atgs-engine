"""One-shot runner for pre-approved pilot captures (MARKET_ONLY_RESEARCH). NOT a recurring scheduler.

Each ``--job`` is ``UTC_TIME|FIXTURE_ID|STAGE``. Jobs run once, in time order: the runner sleeps until each
time, runs exactly one ``odds_api_capture_pilot.py capture ... --execute --max-credits 1`` and moves on. It
exits after the last job. All budget, window, quota and labelling guards stay in the capture script
(PILOT_BUDGET, stage windows, QuotaExhausted, LINEUP_WINDOW_UNVERIFIED / PRE_KICKOFF_T_MINUS_N labels).

A job whose time has already passed by more than ``--late-grace-min`` is skipped (recorded, no request).

Example (Git Bash, project folder):
  virt/Scripts/python.exe scripts/pilot_capture_runner.py \
      --job "2026-12-04T18:40:00Z|AITA-F-BUNDESLIGA-2026-12-04-BAYERN-PADERBORN|CONFIRMED_LINEUP"
Add ``--dry-run`` to print the plan without waiting or calling the API.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CAPTURE = ROOT / "scripts" / "odds_api_capture_pilot.py"
STAGES = {"CONFIRMED_LINEUP", "PRE_KICKOFF"}
MAX_JOBS = 10  # never more than the whole authorised pilot budget


def parse_job(s: str) -> tuple[datetime, str, str]:
    try:
        t, fx, st = (p.strip() for p in s.split("|"))
        when = datetime.fromisoformat(t.replace("Z", "+00:00")).astimezone(UTC)
    except ValueError as e:
        raise SystemExit(f"bad --job {s!r}: expected UTC_TIME|FIXTURE_ID|STAGE ({e})") from e
    if st not in STAGES:
        raise SystemExit(f"bad stage {st!r}; allowed {sorted(STAGES)}")
    if not fx.startswith("AITA-F-"):
        raise SystemExit(f"bad fixture id {fx!r}")
    return when, fx, st


def log(msg: str) -> None:
    print(f"[{datetime.now(UTC).isoformat(timespec='seconds')}] {msg}", flush=True)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--job", action="append", required=True)
    ap.add_argument("--late-grace-min", type=float, default=3.0)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    jobs = sorted(parse_job(j) for j in a.job)
    if len(jobs) > MAX_JOBS:
        raise SystemExit(f"{len(jobs)} jobs exceeds the {MAX_JOBS}-capture pilot ceiling")
    for when, fx, st in jobs:
        log(f"PLAN {when.isoformat()} {fx} {st}")
    if a.dry_run:
        return 0
    rc_all = 0
    for when, fx, st in jobs:
        while (wait := (when - datetime.now(UTC)).total_seconds()) > 0:
            time.sleep(min(wait, 30))
        late = -(when - datetime.now(UTC)).total_seconds() / 60
        if late > a.late_grace_min:
            log(f"SKIP_LATE {fx} {st} ({late:.1f} min late; no request made)")
            rc_all = rc_all or 3
            continue
        log(f"RUN {fx} {st}")
        rc = subprocess.call([sys.executable, str(CAPTURE), "capture", "--fixture", fx, "--stage", st,
                              "--execute", "--max-credits", "1"], cwd=ROOT)
        log(f"DONE {fx} {st} exit={rc}")
        rc_all = rc_all or rc
    subprocess.call([sys.executable, str(CAPTURE), "status"], cwd=ROOT)
    return rc_all


if __name__ == "__main__":
    raise SystemExit(main())
