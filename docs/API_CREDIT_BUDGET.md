# API credit budget (The Odds API)

**Plan:** free (500 credits per month). Confirmed by `HISTORICAL_UNAVAILABLE_ON_FREE_USAGE_PLAN` on historical
endpoints. The key comes from the git-ignored `.env` (`odds_api`); the value is never printed or stored.

## Usage ledger (provider-reported headers)
| Time (UTC) | Run | Calls | Credits (`x-requests-last` sum) | Used after | Remaining after | Failures |
|---|---|---|---|---|---|---|
| before 2026-12-03 01:20 | prior account use (not by this pipeline) | — | 9 | 9 | 491 | — |
| 2026-12-03 01:20 | historical coverage test, run 1 (assistant) | 10 | 5 | 14 | 486 | 5 × HTTP 401 free plan (0 credits each) |
| 2026-12-03 01:39 | historical coverage test, run 2 (owner) | 10 | 5 | 19 | 481 | 5 × HTTP 401 free plan (0 credits each) |
| 2026-12-03 01:49 | upcoming coverage test, run 3 (assistant) | 10 | 5 | 24 | 476 | none |
| **Total by this pipeline** | | 30 | **15** | | **476** | 10 refused calls, no retries |

Notes:
* Historical events-list calls cost 1 credit each, even when the follow-up odds call is refused.
* Upcoming events lists cost 0. Upcoming event odds cost 1 credit per market per region.
* Run 2 duplicated run 1. The historical script now stops at the first free-plan refusal, so a repeat mistake costs at
  most 2 credits.

## Pilot prospective capture — AUTHORISED by owner 2026-12-03 (10 credits)
| Item | Credits |
|---|---|
| 5 fixtures × CONFIRMED_LINEUP × 1 market × region us | 5 |
| 5 fixtures × PRE_KICKOFF × 1 market × region us | 5 |
| **Total cap** | **10** (each command hard-capped at 1; retries need separate approval) |

The remaining balance after the pilot would be about 466 or more. There are no historical calls: they are impossible on
the free plan.

## Controls
* Every script is a dry run by default. `--execute` requires an explicit `--max-credits`.
* The pre-request check refuses a call that would exceed the cap. Spend is tracked from `x-requests-last`.
* Quota exhaustion (HTTP 429, `OUT_OF_USAGE_CREDITS`, remaining ≤ 0) stops the run immediately and is recorded.
* There is no recurring collection. The ten pilot captures run as one-time background jobs
  (`scripts/pilot_capture_runner.py`, schedule in `docs/PROSPECTIVE_MARKET_COLLECTION_PLAN.md`). The capture script
  enforces `PILOT_BUDGET = 10` against the ledger.
* Actual pilot usage is recorded per capture in `data/odds/pilot_collection/ledger.jsonl` (`x-requests-last`,
  `x-requests-remaining`) and summarised in the engineering journal once each batch finishes.
* Not budgeted: historical odds (need a paid plan; the cheapest listed is $30/month for 20K credits) and any expansion
  beyond the five pilot fixtures.
