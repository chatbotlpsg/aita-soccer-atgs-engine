# Prospective market collection plan — five pilot fixtures (Phase 5)

**Label:** `MARKET_ONLY_RESEARCH`. No independent Model E probabilities exist for these fixtures: no licensed current
data, rosters or goalkeeper inputs. These observations are therefore excluded from model EV, ROI, calibration and
validation samples, and code refuses them (`governance.assert_no_market_only`, `run_price`). Shadow only. No wagering.
No recurring collection.

## Fixtures and capture times
Stages:
- **EARLY:** already captured and preserved.
- **Lineup window:** run inside 75–20 min before kickoff (scheduled at T-50). The recorded label is
  `LINEUP_WINDOW_UNVERIFIED_T_MINUS_50` unless actual lineup publication is evidenced. Only a capture whose read time
  is at or after an officially evidenced lineup announcement is labelled `CONFIRMED_LINEUP_T_MINUS_N`
  (`annotate-lineup --evidence URL --announced-utc ...`). Clock time alone never confirms a lineup.
- **Pre-kickoff:** run inside 15–1 min before kickoff (scheduled at T-8). Labelled `PRE_KICKOFF_T_MINUS_8` with
  `closing_line_status: NOT_ASSUMED_CLOSE`. It is the last snapshot taken, **not** the true closing line.

The script refuses to run outside these windows. All times are America/Chicago (CST).

| Fixture (registry id) | Kickoff | Confirmed-lineup run (window) | Pre-kickoff run (window) |
|---|---|---|---|
| Tottenham v Fulham, EPL (`AITA-F-EPL-2026-12-03-TOTTENHAM-FULHAM`) | Thu Dec 3, 2:00 PM | 1:10 PM (12:45–1:40 PM) | 1:52 PM (1:45–1:59 PM) |
| Bayern v Paderborn, Bundesliga (`AITA-F-BUNDESLIGA-2026-12-04-BAYERN-PADERBORN`) | Fri Dec 4, 1:30 PM | 12:40 PM (12:15–1:10 PM) | 1:22 PM (1:15–1:29 PM) |
| Toulouse v PSG, Ligue 1 (`AITA-F-LIGUE1-2026-12-04-TOULOUSE-PSG`) | Fri Dec 4, 1:45 PM | 12:55 PM (12:30–1:25 PM) | 1:37 PM (1:30–1:44 PM) |
| Alavés v Espanyol, La Liga (`AITA-F-LALIGA-2026-12-04-ALAVES-ESPANYOL`) | Fri Dec 4, 2:00 PM | 1:10 PM (12:45–1:40 PM) | 1:52 PM (1:45–1:59 PM) |
| Viking v Feyenoord, UCL (`AITA-F-UCL-2026-12-08-VIKING-FEYENOORD`) | Tue Dec 8, 11:45 AM | 10:55 AM (10:30–11:25 AM) | 11:37 AM (11:30–11:44 AM) |

**Kickoff verification (official sources, checked 2026-12-03 between about 10:00 and 10:35 AM CT; browser set to
America/Chicago):**
- Tottenham v Fulham: 8:00 PM GMT per the Tottenham club site = 2:00 PM CT. Registry still `PROVIDER_LISTED`
  (exact club URL not recorded).
- Bayern v Paderborn: bundesliga.com matchday page shows Fri 4 Dec 1:30 PM CT. Registry `OFFICIAL_VERIFIED`.
- Toulouse v PSG: ligue1.com match sheet 73936 shows 4 Dec 2026 1:45 PM CT. Registry `OFFICIAL_VERIFIED`.
- Alavés v Espanyol: laliga.com match page shows Fri 04.12.2026 2:00 PM CT, with a matching countdown. Registry
  `OFFICIAL_VERIFIED`.
- Viking v Feyenoord: uefa.com match 2049651 SportsEvent `startDate` is Tue 8 Dec 11:45 AM CT. Registry
  `OWNER_VERIFIED`, `UEFA:2049651`.

No cookie or consent banner was accepted during these checks.

## Commands (owner or AITA Odds API Agent; existing key from `.env` or the environment)
Each command makes **one** call, costs **1 credit**, and is capped at 1 credit, so no retry is possible without a new
approval. Git Bash, from the project folder with `(virt)` active.

```bash
# status / audit (0 credits)
python scripts/odds_api_capture_pilot.py status

# Tottenham v Fulham
python scripts/odds_api_capture_pilot.py capture --fixture AITA-F-EPL-2026-12-03-TOTTENHAM-FULHAM --stage CONFIRMED_LINEUP --execute --max-credits 1
python scripts/odds_api_capture_pilot.py capture --fixture AITA-F-EPL-2026-12-03-TOTTENHAM-FULHAM --stage PRE_KICKOFF --execute --max-credits 1

# Bayern v Paderborn
python scripts/odds_api_capture_pilot.py capture --fixture AITA-F-BUNDESLIGA-2026-12-04-BAYERN-PADERBORN --stage CONFIRMED_LINEUP --execute --max-credits 1
python scripts/odds_api_capture_pilot.py capture --fixture AITA-F-BUNDESLIGA-2026-12-04-BAYERN-PADERBORN --stage PRE_KICKOFF --execute --max-credits 1

# Toulouse v PSG
python scripts/odds_api_capture_pilot.py capture --fixture AITA-F-LIGUE1-2026-12-04-TOULOUSE-PSG --stage CONFIRMED_LINEUP --execute --max-credits 1
python scripts/odds_api_capture_pilot.py capture --fixture AITA-F-LIGUE1-2026-12-04-TOULOUSE-PSG --stage PRE_KICKOFF --execute --max-credits 1

# Alaves v Espanyol
python scripts/odds_api_capture_pilot.py capture --fixture AITA-F-LALIGA-2026-12-04-ALAVES-ESPANYOL --stage CONFIRMED_LINEUP --execute --max-credits 1
python scripts/odds_api_capture_pilot.py capture --fixture AITA-F-LALIGA-2026-12-04-ALAVES-ESPANYOL --stage PRE_KICKOFF --execute --max-credits 1

# Viking v Feyenoord
python scripts/odds_api_capture_pilot.py capture --fixture AITA-F-UCL-2026-12-08-VIKING-FEYENOORD --stage CONFIRMED_LINEUP --execute --max-credits 1
python scripts/odds_api_capture_pilot.py capture --fixture AITA-F-UCL-2026-12-08-VIKING-FEYENOORD --stage PRE_KICKOFF --execute --max-credits 1
```
Without `--execute`, each command is a dry run that shows the window status and makes no request.

## What each capture records (append-only, hash-chained `data/odds/pilot_collection/ledger.jsonl`, git-ignored)
* **Request and response:**
  - request time and read time (UTC);
  - HTTP status for every attempt;
  - `x-requests-last` (actual credit cost), `x-requests-used` and `x-requests-remaining`;
  - failed attempts and retry credits.
* **Stop reason**, if the run stops early: the budget cap, or quota exhaustion (HTTP 429, `OUT_OF_USAGE_CREDITS`, or
  remaining ≤ 0).
* **Raw response file** and its SHA-256.
* **Parsed quotes CSV:**
  - book, player name as written, side, American and decimal price;
  - `implied_prob_raw`, labelled `RAW_IMPLIED_INCLUDES_MARGIN`; `fair_prob` stays empty;
  - provider market `last_update`, our read time, stage;
  - identity resolution (`player_id` or quarantine reason).
* **Summary:** books, sides, matched vs quarantined names, and the range of provider timestamps.

## YES-only handling rules (implemented in `market_collection.py`)
* YES prices and raw implied probabilities are preserved exactly. They are never normalised across a team's or match's
  players, and never labelled fair or de-vigged.
* A fair probability exists only when the **same book** quotes YES and NO for the same player in the same snapshot. No
  book has done so yet.
* **Same-book movement** (`same_book_movement`: EARLY → CONFIRMED_LINEUP → PRE_KICKOFF, same book, player and side) is
  kept separate from **cross-book dispersion** (`cross_book_summary`).
* Economic grading (settled outcome per book) is blocked until that book's participation, void and settlement rules are
  verified in `config/book_rules.yaml` (`grading_allowed` → `BOOK_RULES_UNVERIFIED`).

## What this collection can and cannot show
* **Can show:**
  - market availability and depth per stage;
  - how YES prices move from early to close at the same book;
  - timestamp freshness;
  - how often book names fail identity resolution.
* **Cannot show:** model edge, EV, ROI or calibration. There are no valid independent model probabilities, and these
  rows are excluded from those samples by design.

## Scheduled one-time runs (authorised 2026-12-03, 10 credits total including today's two)
`scripts/pilot_capture_runner.py` runs a fixed list of jobs once, in time order, and then exits. It is **not**
recurring. Each job is one capture (1 credit, `--max-credits 1`, no retry).
- Budget guard: the capture script refuses any call that would push the ledger's non-EARLY credits past
  `PILOT_BUDGET = 10`.
- Late jobs: a job more than 3 min late is skipped with no request.

| Background job | Fixture | Lineup-window run | Pre-kickoff run | Max credits |
|---|---|---|---|---|
| Thu Dec 3 (started earlier) | Tottenham v Fulham | 1:10 PM | 1:52 PM | 2 |
| Fri Dec 4 | Bayern v Paderborn | 12:40 PM | 1:22 PM | 2 |
| Fri Dec 4 | Toulouse v PSG | 12:55 PM | 1:37 PM | 2 |
| Fri Dec 4 | Alavés v Espanyol | 1:10 PM | 1:52 PM | 2 |
| Tue Dec 8 | Viking v Feyenoord | 10:55 AM | 11:37 AM | 2 |
| **Total** | | | | **10** |

**Limitation:** these runners are background processes of the open Claude Code desktop session. They stop if that app
is closed, the session ends, or the PC sleeps or restarts. Any missed run is skipped, not retried, and is recorded
as missed in the journal.

## Future migration: Windows Task Scheduler (documented only, not created)
Goal: collection should not depend on an open Claude conversation. Each approved capture becomes its own **one-time**
Windows task. There is no repeat trigger, the task deletes itself after running, and each task makes exactly one
1-credit call.

1. **Prerequisites:**
   - The key stays in the git-ignored `.env`. The task runs as the owner's Windows account, with the project folder as
     the working directory, so the capture script reads it. Never put the key in the task definition.
   - Disable sleep during collection windows, or tick "Wake the computer to run this task".
2. **Create one task per capture** (PowerShell, owner runs it; local time = America/Chicago). Example for one job:
   ```powershell
   $py  = 'C:\Python\aita-soccer-atgs-engine\virt\Scripts\python.exe'
   $arg = 'scripts\pilot_capture_runner.py --job "2026-12-08T16:55:00Z|AITA-F-UCL-2026-12-08-VIKING-FEYENOORD|CONFIRMED_LINEUP"'
   $act = New-ScheduledTaskAction -Execute $py -Argument $arg -WorkingDirectory 'C:\Python\aita-soccer-atgs-engine'
   $trg = New-ScheduledTaskTrigger -Once -At '2026-12-08 10:54 AM'
   $trg.EndBoundary = '2026-12-08T11:30:00'
   $set = New-ScheduledTaskSettingsSet -WakeToRun -StartWhenAvailable:$false -DeleteExpiredTaskAfter (New-TimeSpan -Days 1) -ExecutionTimeLimit (New-TimeSpan -Minutes 10)
   Register-ScheduledTask -TaskName 'AITA_ATGS_PILOT_UCL_VIKING_LINEUP' -Action $act -Trigger $trg -Settings $set
   ```
   The task starts one minute early. The runner waits until the exact UTC job time, and the capture script still
   enforces the stage window and budget.
3. **Logging:** wrap the command to append stdout/stderr to `data/odds/pilot_collection/runner_<date>.log`
   (git-ignored). The ledger stays the authoritative record.
4. **Review gate:** every new batch of tasks needs a fresh owner credit authorisation. A standing or repeating trigger
   is out of scope until the owner approves recurring collection.
5. **Remove** with `Unregister-ScheduledTask -TaskName <name> -Confirm:$false` and list with
   `Get-ScheduledTask AITA_ATGS_*`.
