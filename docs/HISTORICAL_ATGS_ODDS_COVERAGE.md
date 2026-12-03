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
