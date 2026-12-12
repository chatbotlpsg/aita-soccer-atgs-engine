# Historical anytime-goalscorer odds coverage (Phase 4)

**Date:** 2026-12-02 · **Status:** coverage test PREPARED, **NOT EXECUTED** · no credits spent · no new keys.

## Coordination status
The mandate asks to coordinate with the AITA Odds API Agent. No Odds API Agent session was reachable from this
workspace (only an unrelated NFL pipeline session is listed). The key therefore was not requested, and the test is
packaged as a tool that the owner or the Odds API Agent runs with the **existing** key and an approved credit budget.

## What is known from public documentation (to be confirmed by the test)
| Item | Documented position |
|---|---|
| Endpoint | `GET /v4/historical/sports/{sport}/events/{eventId}/odds?date=…&regions=…&markets=player_goal_scorer_anytime` |
| Event discovery | `GET /v4/historical/sports/{sport}/events?date=…` (1 credit) |
| Cost | historical event odds = 10 × markets × regions per call → 10 credits for one market, one region |
| Snapshot granularity | 5-minute snapshots (10-minute before Sept 2022) |
| Player-prop history | additional markets / player props available from **2023-05-03** |
| Soccer player props | EPL, La Liga, Bundesliga, Ligue 1 (and Serie A, MLS — not approved lanes) — **UCL not listed** |
| Bookmakers | soccer player props "limited to US bookmakers" → region `us` |
| YES/NO | market documented as Yes/No; whether a **No** outcome is actually returned per bookmaker is not stated → test records `outcome_names` and `has_no_side` per bookmaker |
| Timestamps | response `timestamp` (snapshot), `previous_timestamp`; market-level `last_update` (bookmaker-level deprecated) |
| Access | paid plans only (historical not on free tier): 20K credits $30, 100K $59, 5M $119, 15M $249 per month |

## Test design (`scripts/odds_api_atgs_coverage_test.py`)
* One snapshot time (`--date`), one event per lane (first event starting after the snapshot), one market, one region.
* Dry run by default; `--execute` requires `--max-credits`; aborts if the estimate exceeds the cap and stops mid-run if
  API-reported spend (`x-requests-last`) would exceed it.
* Key read from an environment variable (`ODDS_API_KEY` by default) for that session only; never written to disk or logs;
  redacted from error bodies.
* Raw responses saved under `data/odds/coverage_test/<UTC stamp>/` (gitignored) with SHA-256; `coverage_report.json`
  records per lane: result (`MARKET_AVAILABLE` / `MARKET_NOT_RETURNED` / `NO_EVENT_AT_SNAPSHOT` / HTTP code),
  bookmakers, outcome names, YES/NO availability, player counts, snapshot and market timestamps, credits per call,
  remaining credits.

| Lane | Sport key | Estimated credits |
|---|---|---|
| EPL | soccer_epl | 11 |
| LALIGA | soccer_spain_la_liga | 11 |
| BUNDESLIGA | soccer_germany_bundesliga | 11 |
| LIGUE1 | soccer_france_ligue_one | 11 |
| UCL | soccer_uefa_champs_league | 11 (expected: market not returned) |
| **Total** | | **55** |

Dry run verified locally (no request made): estimate 55 credits.

## Requested owner approval
* Approve a budget of **≤ 60 credits** for the five-lane coverage test, and choose the snapshot time (a Saturday morning UTC
  during 2024/25 or 2025/26 is suggested so that all four domestic leagues have fixtures).
* Run (owner or Odds API Agent, existing key):
  `virt/Scripts/python.exe scripts/odds_api_atgs_coverage_test.py --date <ISO UTC> --execute --max-credits 60`
* Results to be appended to this document; no large historical download without a separately approved credit budget.

## Implications for market comparison (planned, not run)
* Market benchmark requires the YES price and, where offered, the NO price from the same bookmaker and snapshot. If NO is not
  offered, no fair (de-vigged) market probability exists for that row: the benchmark is labelled
  `YES_ONLY_IMPLIED (includes margin)` and YES prices are **never normalised to 100 %** across players.
* Comparison rows must match Model E forecasts on player, fixture, forecast timestamp (forecast frozen before the odds
  snapshot) and settlement rules (regulation time, own goals excluded, void on non-participation per book rule).
* Forecast accuracy (Brier/log loss vs benchmark), simulated profitability and CLV are reported separately.

## Run 1 — 2026-12-03 01:20 UTC (owner key from git-ignored `.env`, cap 60 credits)
Snapshot requested 2025-10-18T10:00:00Z; API snapshot returned 2025-10-18T09:55:39Z. Raw responses and SHA-256 in
`data/odds/coverage_test/20261203T012043Z/` (gitignored).

| Lane | Historical events list | First event after snapshot | Historical ATGS odds |
|---|---|---|---|
| EPL | 200, 20 events | 2025-10-18 11:30Z Nottingham Forest v Chelsea | **401 HISTORICAL_UNAVAILABLE_ON_FREE_USAGE_PLAN** |
| LALIGA | 200, 19 events | 2025-10-18 12:00Z Sevilla v Mallorca | 401 (same) |
| BUNDESLIGA | 200, 17 events | 2025-10-18 13:30Z 1. FC Heidenheim v Werder Bremen | 401 (same) |
| LIGUE1 | 200, 17 events | 2025-10-18 15:00Z Nice v Lyon | 401 (same) |
| UCL | 200, 18 events | 2025-10-21 16:45Z Barcelona v Olympiakos Piraeus | 401 (same) |

* Credits: 5 used (1 per events call; 0 for the refused odds calls); account shows 486 remaining after the run.
* **Finding:** the key is on the free usage plan. Historical event lists are accessible, but historical odds are not
  ("Historical odds are only available on paid usage plans"). Bookmakers, YES/NO availability and timestamps for
  `player_goal_scorer_anytime` therefore remain **UNVERIFIED**.
* **Next step (owner decision, not a purchase instruction):** historical odds need a paid Odds API plan (cheapest listed:
  20K credits, $30/month). Alternatively the AITA Odds API Agent may hold a paid key. Re-run the same command on a
  paid key; expected cost about 55 credits.

## Run 2 — 2026-12-03 01:39 UTC (owner, same `.env` key)
Identical outcome: events 200, historical odds 401 `HISTORICAL_UNAVAILABLE_ON_FREE_USAGE_PLAN`; 5 credits; 481 remaining.
Script now stops at the first free-plan refusal (saves ~4 credits per mistaken run).

## Run 3 — UPCOMING prices (free plan), 2026-12-03 01:49 UTC
Command: `scripts/odds_api_atgs_coverage_test.py --upcoming --execute --max-credits 10` (key from `.env`).
5 credits (1 per event-odds call; events lists free); 476 remaining. Raw files: `data/odds/coverage_test/20261203T014955Z/`.

| Lane | Events listed | Event tested (kickoff UTC) | Bookmakers with `player_goal_scorer_anytime` (Yes outcomes) |
|---|---|---|---|
| EPL | 21 | 2026-12-03 20:00 Tottenham Hotspur v Fulham | betmgm 32, fanduel 41, mybookieag 45, bovada 51, betrivers 27, draftkings 42 |
| LALIGA | 20 | 2026-12-04 20:00 Alavés v Espanyol | betrivers 28, betmgm 26 |
| BUNDESLIGA | 18 | 2026-12-04 19:30 Bayern Munich v SC Paderborn | betmgm 28, fanduel 41, draftkings 42, betrivers 20 |
| LIGUE1 | 18 | 2026-12-04 19:45 Toulouse v Paris Saint Germain | fanduel 37, betrivers 28, draftkings 37, betmgm 29 |
| UCL | 18 | 2026-12-08 17:45 Viking FK v Feyenoord | betrivers 11 |

### Findings
* **Upcoming ATGS prices are available on the free plan for all five lanes**, including UCL (contrary to the documented
  list, which omitted UCL; coverage there is thin: one book, 11 players, five days before kickoff).
* **YES only: no bookmaker returned a "No" outcome** (n_no = 0 everywhere). So no de-vigged fair market probability
  exists per player; the benchmark must be labelled `YES_ONLY_IMPLIED (includes margin)`, and YES prices must not be
  normalised to 100 %.
* Outcome format: `name: "Yes"`, `description: <player name>`, American `price`. There are no player IDs, so player
  matching must use the verified accent-normalised exact-name mapping (`config/odds_adapter_mapping.yaml`, still
  `verified: false`).
* Timestamps: market-level `last_update` is present and was 1–6 minutes old at read time. The read time is recorded
  separately (`read_at_utc`).
* US bookmakers only (region `us`): betmgm, fanduel, draftkings, betrivers, bovada, mybookieag.

### Data-quality flags — RESOLVED by owner verification (2026-12-03)
Both suspected anomalies were **false alarms**. They were raised from the assistant's internal (outdated) knowledge,
which is not an authority for rosters, transfers or fixtures.
1. **Omar Marmoush in Tottenham v Fulham — CORRECT.** He joined Tottenham on a season-long loan from Manchester City on
   2026-08-27. Source: https://www.tottenhamhotspur.com/news/1087177/omar-marmoush-arrives-on-loan (owner-verified).
2. **Viking FK v Feyenoord — CORRECT.** It is an official UEFA Champions League fixture on 2026-12-08. Source:
   https://www.uefa.com/uefachampionsleague/match/2049651/ (owner-verified).

Lesson recorded: roster, transfer, competition-membership and fixture questions are answered only from the identity
registry (`docs/FOOTBALL_IDENTITY_REGISTRY.md`), with source provenance. Never from model knowledge.

### What this enables / does not enable
* Enables forward shadow tracking: freeze the Model E forecast, then read the price, then settle and grade. That takes
  weeks of matches to build evidence.
* Does **not** replace historical odds for a backtest market comparison; that still needs a paid plan.

## Phase 5 follow-up (2026-12-03)
* The five run-3 EARLY snapshots are preserved unmodified in `data/odds/pilot_collection/` (hash-chained ledger, SHA-256
  matches the originals): 565 YES quotes, 0 NO quotes.
* Identity resolution against the registry: 6 matched (Omar Marmoush, owner-verified loan); 559 quarantined
  (`UNKNOWN_ALIAS`), pending a licensed squad source.
* Confirmed-lineup and pre-kickoff capture commands: `docs/PROSPECTIVE_MARKET_COLLECTION_PLAN.md` (10 credits, awaiting
  authorisation). Credit ledger: `docs/API_CREDIT_BUDGET.md`.
