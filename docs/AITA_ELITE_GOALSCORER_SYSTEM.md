# AITA ATGS V2.1 — Mandatory Elite Goalscorer System

**Status:**
- Implemented 2026-12-04 (engineering).
- Modelling output currently BLOCKED: no licensed current data and all five lanes are BLOCKED.
- Shadow only, $0 live capital, zero Muse dependencies. Git stays under owner control through GitHub Desktop.

**What this is:**
- These three players are owner-designated **mandatory modelling candidates**. Every eligible fixture of theirs in an
  approved lane must be evaluated and recorded.
- They are **not betting recommendations**.
- Elite status never overrides model probability, EV, data-quality, lane or risk gates.

| Elite ID | Player | Registry player_id |
|---|---|---|
| ATGS-ELITE-001 | Lamine Yamal | AITA-P-000002 |
| ATGS-ELITE-002 | Erling Haaland | AITA-P-000003 |
| ATGS-ELITE-003 | Kylian Mbappé | AITA-P-000004 |

## Files
| File | Role |
|---|---|
| `config/elite_goalscorers.yaml` | The watchlist: players only, plus cohort, approved lanes and phases. Loading fails closed. |
| `config/identity/*.csv` | Identity, aliases and dated club membership (the only source of club and squad). |
| `src/aita_atgs/elite.py` | Config loader, fixture discovery, `build_board`, `EliteHistory`. |
| `src/aita_atgs/workflow.py` | Phase A board at forecast freeze, Phase B board at pricing, board in the handoff ZIP, grades into elite history. |
| `src/aita_atgs/handoff_builder.py` | `elite_goalscorer_board.csv` is a **required** handoff file. |
| `src/aita_atgs/cli.py` | `elite-discover` (saved free listings, no API call) and `elite-history`. |
| `tests/test_elite_goalscorers.py` | 7 tests covering transfers, refusals, phases, no-override, unavailable rows, history and handoff. |

## Persistence across seasons, transfers and competition changes
- The watchlist names **players only**. Keys such as `team`, `club`, `team_id`, `lane`, `competition` or `squad` are
  refused at load time, so permanent club membership cannot be hard-coded.
- Club membership is resolved from `memberships.csv` **at each fixture's kickoff** (half-open validity windows).
  Recording a transfer means:
  1. close the old row with a sourced `valid_to`;
  2. add the new row.

  Discovery and boards then follow automatically. A regression test covers a transfer.
- Unknown membership at a kickoff yields no fixture. The player still appears with `NO_REGISTRY_MEMBERSHIP` or
  `NO_ELIGIBLE_FIXTURE_IN_RUN`, so the gap stays visible.

## Registry entries (verified 2026-12-03, about 6:40 PM CT)
| Item | Value | Source | Status |
|---|---|---|---|
| Identity and canonical name | as owner-designated | owner mandate, 2026-12-04 | OWNER_VERIFIED |
| Approved alias (exact match, accents folded) | "Lamine Yamal", "Erling Haaland", "Kylian Mbappé" (matches "Kylian Mbappe") | owner mandate | OWNER_VERIFIED |
| Yamal → FC Barcelona (`AITA-T-BARCELONA`) | listed, No. 10 | fcbarcelona.com first-team squad page | OFFICIAL_VERIFIED |
| Haaland → Manchester City (`AITA-T-MANCITY`) | listed, No. 9 | mancity.com men's players page | OFFICIAL_VERIFIED |
| Mbappé → Real Madrid (`AITA-T-REALMADRID`) | listed as "Mbappé", No. 10 | realmadrid.com first-team players page | OFFICIAL_VERIFIED |

- **Membership kind:** `SQUAD_LISTED`, a new kind added to the registry. The official pages list the player but not
  the contract type, so neither PERMANENT nor LOAN is claimed.
- **Validity:** from 2026-12-04, evidence-bounded. Earlier spells are not asserted.
- **Transfer history:** NOT SOURCED. Earlier clubs and transfer dates are not in the registry because model knowledge
  is never a source. This needs a licensed squad and transfer feed, or official club or league records supplied by
  the owner.
- **Sportsbook aliases:** none observed yet. No captured quote so far includes these players.
  - Book spellings that differ from the approved names (for example a surname only) will be quarantined as
    `UNKNOWN_ALIAS` until approved.
  - The surname-only "Mbappé" was deliberately **not** approved. It is too broad.
- **Team aliases:** "Barcelona" and "Real Madrid" are PROVIDER_LISTED, as named by the Odds API listing.

## Workflow phases (owner-confirmed 2026-12-04)
| Phase | Meaning | Where produced | Board file |
|---|---|---|---|
| EARLY_A | Independent forecast and freeze | `run_forecast`, after `freeze_forecasts` | `elite_board_A_<run>.csv` |
| EARLY_B | Initial market comparison and pricing | `run_price`, after decisions | `elite_board_B_<run>.csv` and the handoff ZIP |
| LATE_A | Confirmed-lineup model refresh and **new** independent freeze | `run_forecast` (stage late, new run id) | `elite_board_A_<run>.csv` |
| LATE_B | Final market comparison and shadow decisions | `run_price` / `run_handoff` | `elite_board_B_<run>.csv` and the handoff ZIP |
| POST_MATCH | Master Audit Protocol V2.0 grading | `run_grade` / `cli grade` | `elite_board_POST_MATCH_<run>_<graded>.csv` |

**Enforced rules:**
- **Separate freezes:** early and late forecasts are frozen separately (one immutable file and hash per run). A refresh
  can never overwrite the early freeze (`FreezeViolationError`; tested).
- **Phase A:** reads no market data; code refuses it.
- **Phase B and POST_MATCH:** never modify frozen probabilities. `p_model` is always the frozen fundamental value
  (`probability_layer=FROZEN_FUNDAMENTAL`). The freeze hash is re-verified after pricing, handoff and grading
  (tested).
- **ATGS-04:** `market_overlay_strategy` is empty. Any market-informed ATGS-04 strategy must be a separately
  identified research layer and may never replace `p_model`.
- **POST_MATCH board:** adds official outcome, participation, minutes, settlement, close quality, CLV, P&L (paper
  candidates only), Brier, log loss and the official source.
- **Re-grades:** a re-grade after an official correction produces a new timestamped board and a new history entry.
  Earlier entries are kept.
- **Coverage:** a board row appears in all five phases whenever Yamal, Haaland or Mbappé has an eligible fixture;
  otherwise a `NO_ELIGIBLE_FIXTURE_IN_RUN` row.
- **Not a betting mandate:** mandatory tracking never means mandatory betting. All data-quality, lane and risk gates
  apply unchanged.

## ELITE_GOALSCORER_BOARD columns
- **Identity:** `elite_id`, `player_id`, `player_name`, `cohort` (ATGS-00), `team_id`, `membership_kind`,
  `membership_verification`, `fixture_id`, `lane`, `kickoff_utc`, `kickoff_chicago` (12-hour CT).
- **Model:** `forecast_id`, `p_model` (frozen; `p_calibrated` if present, else `p_raw_analytic_uncalibrated`),
  `p_low`, `p_high`, `start_status`.
- **Features (`features_json`):** every tracked feature has a status: `AVAILABLE`, `UNAVAILABLE`,
  `UNAVAILABLE_NO_FORECAST` or `RESEARCH_ONLY_NOT_APPLIED`.
  - Defensive strength: `dsi_opponent`.
  - Goalkeeper strength: `opp_keeper_rating`.
  - Expected minutes.
  - Recent scoring streak: `form_streak`, `form_goals_last5`. Research only; form adjustment is disabled.
  - Underlying xG: `form_npxg_last5`, `lambda_np_expected`.
  - Shot production: `player_share`, an on-pitch npxG share proxy. Raw shot counts are not in the current data.
  - Tactical positioning: research only; tactical adjustment is disabled.
  - Penalty responsibility: `lambda_pk_expected`.
- **Market (Phase B only):**
  - `n_books`, `best_yes_decimal`, `best_yes_book`;
  - `raw_implied_min`, `raw_implied_median`, `raw_implied_max`, with `implied_label=RAW_IMPLIED_INCLUDES_MARGIN`;
  - `same_book_move_median`, `n_same_book_pairs`;
  - `best_ev_pct`, `best_ev_low_pct` (from the pipeline's pricing board);
  - `market_research_label`.
- **Discrepancy:** `model_minus_market_raw_pp`, computed **only** when a valid frozen model probability exists and
  the quotes are not MARKET_ONLY_RESEARCH. The basis is frozen model versus median raw implied, margin included. No
  de-vig, no normalisation.
- **Decision:** `decision` and `reason_codes`, copied verbatim from the pipeline's deterministic `decide()`.
  `BLOCKED` adds reasons such as `NO_INDEPENDENT_FORECAST`, `NO_PIPELINE_DECISION`, `LANE_BLOCKED` or
  `SYNTHETIC_TEST_DATA`.
- **Status and lineage:** `observation_status`, `observation_id`, `run_id`, `elite_config_hash`, `built_at_utc`.

## Historical record (no selection bias)
- **Storage:** `data/ledger/elite_history.jsonl`, append-only and hash-chained (`AppendOnlyLedger`), git-ignored.
- **Contents:** every board row is recorded as an `OBSERVATION`. That includes PASS, BLOCKED, unavailable, negative
  EV and no-fixture rows.
- **Grades:** `run_grade` appends `GRADE` records for elite players. Corrections supersede by `decision_id`.
- **Idempotent:** keys are elite × fixture × phase × run.
- **Per-player summary** (`elite-history`):
  - observations by status;
  - number with a model probability;
  - graded count and goals;
  - Brier and log loss (frozen model vs outcome);
  - mean best EV;
  - valid-close CLV only (`VALID_CLOSE`);
  - settled paper count and hypothetical ROI (PAPER_CANDIDATE only; PASS rows carry no ticket P&L).

**Cohort:** elite rows carry `cohort=ATGS-00` (established-goalscorer research cohort). They are tracked
independently of ATGS-01 replacement starter, ATGS-02 penalty reassignment, ATGS-03 position change and ATGS-04
market movement. Overlapping tags must not be double-counted as independent evidence.

## Current state (2026-12-03 evening CT)
Discovery from the saved free events listing (read Dec 2, 7:49 PM CT; 0 credits) found 9 eligible player-fixture
pairs. All are provider-listed and need official fixture verification before modelling.

| Player | Fixtures (CT) |
|---|---|
| Yamal | Barcelona v Celta Vigo, Sat Dec 5, 2:00 PM · Barcelona v Manchester City (UCL), Tue Dec 8, 2:00 PM · Málaga v Barcelona, Sat Dec 12, 11:30 AM |
| Haaland | Brentford v Manchester City, Sat Dec 5, 2:00 PM · Barcelona v Manchester City (UCL), Tue Dec 8, 2:00 PM · Manchester City v Chelsea, Sat Dec 12, 11:30 AM |
| Mbappé | Athletic Bilbao v Real Madrid, Sun Dec 6, 9:15 AM · Arsenal v Real Madrid (UCL), Wed Dec 9, 2:00 PM · Real Madrid v CA Osasuna, Sun Dec 13, 2:00 PM |

**No probabilities exist yet.** Model E has no licensed current-season inputs for these players (npxG share, minutes,
penalty order, goalkeeper). Producing numbers would mean fabricating them. Every row is therefore
BLOCKED / `NO_INDEPENDENT_FORECAST` until a licensed data source is in place.

**No market prices were requested.** Prices for these fixtures were not collected. Collecting them needs a separate
owner credit authorisation; the 10-credit pilot budget is reserved for the scheduled pilots, which are unaffected.

## Unresolved (owner decisions or data)
2. A licensed squad, transfer and player-statistics source, needed for transfer history and every model feature.
3. Official verification of the 8 discovered fixtures before any forecast.
4. Sportsbook alias approvals once real quotes for these players are observed.
5. Whether to authorise credits for elite-fixture price collection (not part of the current 10-credit pilot).
6. Book participation and settlement rules, needed before any economic grading.
7. Phase A/B definition: **resolved**, owner-confirmed 2026-12-04.
