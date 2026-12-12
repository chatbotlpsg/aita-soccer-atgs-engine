# AITA ATGS V2.1 — Engineering journal

Append-only log. Newest entry last. Times are America/Chicago unless stated.

---

## 2026-12-02 — Session 1: foundation, engine, validation harness

### 0. Workspace QC (roadmap §0)
| Check | Result |
|---|---|
| Path | `C:\Python\aita-soccer-atgs-engine` |
| Interpreter | `virt\Scripts\python.exe`, Python 3.12.9 (existing venv reused, not recreated) |
| Git | branch `main`, clean at start, 2 commits (`f1369d5`, `7f4bf09`); remote `origin` = GitHub `chatbotlpsg/aita-soccer-atgs-engine` |
| Remote privacy | **Not verified** — `gh` CLI not installed; no credentials used. Owner to confirm the repo is Private in GitHub settings. |
| Pre-existing files | `CLAUDE.md`, `README.md`, `.gitignore` (Python template), `docs/` (6 specs), `virt/` |
| `pip check` | No broken requirements |
| Master Audit Protocol V2.0 | **Not in repository** — canonical copy still required from owner |

### SECRET / REPOSITORY-HYGIENE CONCERNS FOR THE OWNER
1. **`virt/` is committed to Git** (`virt/pyvenv.cfg`, `virt/Scripts/*.exe`, activate scripts). It contains no
   credentials, but it embeds a local user path and binaries and should not be versioned. I added `virt/` to
   `.gitignore`, but that does not untrack files already committed. Owner action (GitHub Desktop: right-click →
   "Ignore"/remove, or terminal): `git rm -r --cached virt` then commit.
2. Remote visibility not verified (see above).
3. `.gitignore` now also excludes `.env*` (except `.env.example`), key/cert files, `secrets/`, `credentials*.json`,
   `data/raw|processed|odds|audit|historical|ledger|runs/`, `handoff/`, `logs/`, `reports/generated/`, `*.zip`, `*.parquet`.
4. The engine holds **no** sportsbook or odds-provider credentials by design; it reads Odds API Agent export
   files only. `.env.example` contains no values.
5. Handoff ZIPs are secret-scanned before writing; `scripts/secret_scan.py` runs in CI.
6. I performed **no** commits, pushes, branch or remote operations (owner manages Git via GitHub Desktop).

### 1. Dependencies installed into `virt` (pinned in `requirements*.txt` / `pyproject.toml`)
numpy 2.5.5, pandas 3.1.2, scipy 1.18.1, scikit-learn 1.9.1, pydantic 2.14.4, PyYAML 6.0.4, python-dotenv 1.2.4,
tzdata 2026.6; dev: pytest 9.2.0, ruff 0.17.6. Package installed editable (`pip install -e . --no-deps`).
(scikit-learn is installed but the current code uses scipy optimisers directly; kept for planned isotonic option.)

### 2. Modules completed
| Module | What it does | Key choices |
|---|---|---|
| `config.py`, `errors.py` | Config load + hash; **refuses any mode ≠ `shadow`** (file and env), nonzero live exposure, unapproved competitions | Exact, case-sensitive match |
| `schemas.py` | Pydantic models for fixtures, intelligence, odds snapshots, forecasts, pricing, decisions, audit | Naive datetimes rejected; forecast `as_of > kickoff` rejected; stake only on PAPER_CANDIDATE |
| `historical.py` | Canonical historical data contract, validation, strict as-of views | Missing required columns → `DataBlockedError`; optional columns → availability flags |
| `team_strength.py` | Layer 1: quasi-Poisson `log λ = μ_comp + H + A_team − D_opp (+ league offsets on cross-league rows)`, ridge partial pooling, time decay, penalised-Fisher covariance | All coefficients fitted; UCL linkage via league offsets identified only from cross-league fixtures; thin linkage flagged |
| `defense_strength.py` | DSI = opponent-adjusted D (+league offset for UCL); descriptive profile (npxGA, GA, shots, xGA/shot, clean sheets, last 5/10, venue, set-piece/transition when available); 0–100 percentile display | Display scale never used as an adjustment (spec) |
| `goalkeeper_model.py` | Shrunk goals-prevented per SoT; **fitted** conversion model `np_goals ~ Poisson(npxG·exp(c+γ·keeper))` | Unavailable without PSxG → explicitly flagged, zero effect |
| `player_scoring.py` | EB-shrunk on-pitch npxG share toward role-group mean; finishing residual candidate feature | `APPROX_ONPITCH_TEAM_XG` (team xG × minutes/90) flagged; minutes counted once |
| `recent_form.py` | Last 3/5/10 goals, npxG, shots, starts, streak, goals−npxG, opponent-adjusted npxG | Streak never a fixed multiplier; enters only via fitted calibration covariates in ablation |
| `minutes_model.py` | Shrunk start/sub probabilities + binned minute scenarios; confirmed lineup overrides | Unused-sub data absent → bench sub-probability flagged |
| `penalty_model.py` | Team attempt rate (shrunk), taker priority from historical attempts or verified intel, shrunk conversion | Attempt time uniform; on-pitch-at-time logic |
| `lineup_intelligence.py` | Applies only OFFICIAL/VERIFIED items known before `as_of`; UNVERIFIED/CONFLICTING → WATCH | Full applied-change audit trail |
| `tactical_matchup.py` | Role indicators + opponent set-piece/transition xGA shares when data exist | No hand-set multipliers |
| `competition_strength.py` | Baselines, home effect, league offsets, linkage status report | — |
| `monte_carlo.py` | Scenario-integrated analytic baseline + seeded joint MC (default 500,000) with Poisson thinning (player goals + residual = team goals), explicit penalty attempts, joint pair probabilities, MC SE, parameter-uncertainty 5/95% bounds | Analytic integrates exactly over higher-priority penalty takers' match-level scenarios (bug found by test and fixed, see §4) |
| `calibration.py` | Brier, log loss (ε=1e-15), reliability, ECE, match-cluster bootstrap; logistic calibrator with lane partial pooling | Isotonic only above configured n |
| `backtest.py` | Walk-forward, ablation A–E, expanding-window calibration (past folds only), untouched final holdout segment, paired comparisons | Market benchmark reported UNAVAILABLE until historical prices exist |
| `fair_odds.py`, `ev_engine.py`, `clv_tracker.py` | Spec formulas; p=0/1 → `None` (no divide-by-zero); void-aware EV; CLV null-not-zero; close quality tags | — |
| `odds_adapter.py` | Odds API Agent **export** normaliser: refuses until owner-verified mapping; exact ID or accent-normalised exact name within as-of squad; rejects unmapped/ambiguous/post-kickoff/suspended/naive-timestamp/bad/disagreeing prices; dedupes, poisons conflicting duplicates; consensus (de-vig only with matched YES/NO, otherwise labelled RAW_IMPLIED) | No fuzzy matching; no provider calls |
| `risk_engine.py` | Deterministic gates: SYNTHETIC→BLOCKED, lane≠ACTIVE→BLOCKED, missing critical/unconfirmed starter/unresolved intel→WATCH, no/stale/unknown-fresh quote, unverified rules, EV<5%, conservative EV≤0→PASS, uncalibrated or unvalidated uncertainty→RESEARCH_ONLY, else PAPER_CANDIDATE (1 unit, `paper_quote`) | Thresholds = proposed pilot settings, not approved |
| `audit_engine.py` | W/L/VOID/PENDING under verified book rules, P&L, Brier/log loss per row, gate ladder report (n = unique settled non-void) | `promotion_authorized` is always False |
| `ledger.py` | Atomic writes, never-overwrite freeze, hash-verified freeze records, hash-chained append-only JSONL with idempotency keys | Silent edits/removals detectable |
| `handoff_builder.py` | ZIP: manifest (run_id, stage, competition, UTC time, Chicago slate date, commit, model/config/input hashes, cutoff, seed, n_draws, mode, warnings, checksums) + forecasts/odds/pricing/decisions/evidence/README; secret scan; never overwritten; verifier | Deterministic file ordering |
| `workflow.py`, `cli.py`, `demo.py` | Stage orchestration; CLI; synthetic end-to-end | Odds read only after freeze hash verified |
| `statsbomb_open.py` | Converter for locally downloaded StatsBomb Open Data → canonical tables | No download performed (see §5) |
| `synthetic.py` | Synthetic generator for tests only, tagged SYNTHETIC_TEST everywhere | Never eligible for decisions |

Config: `config/competitions.yaml` (all five lanes **BLOCKED** with named blockers), `model.yaml`
(hyperparameters only — labelled unvalidated), `risk.yaml` (shadow, $0, proposed pilot thresholds),
`odds_adapter_mapping.yaml` (`verified: false`), `book_rules.yaml` (no verified rules).

### 3. Test and QA results (2026-12-02)
* `pytest`: **71 passed** (5 files) in ~15 s.
* `ruff check src tests scripts`: clean. `scripts/secret_scan.py`: 0 findings. `pip check`: clean.
* Coverage of roadmap §3/§4 test list: odds ± conversion, fair odds boundaries, EV, void EV, missing probability
  (p=0/1), stale/unknown/missing quotes, unmatched and ambiguous player, non-starter (WATCH), post-kickoff quote,
  unverified rules, live-mode rejection (config, env, risk engine, handoff), win/loss/void/pending/abandoned,
  extra-time rule, missing close → null CLV, duplicate (idempotent ledger), corrected result (append-only
  correction), manifest hash integrity and tamper detection, no lookahead (team-model fit unchanged when future
  data corrupted; forecast after kickoff refused; calibration uses only past folds), repeatability (seeded).
  *Not yet covered:* quota failure (no quota interface exists until the Odds API Agent contract is known).
* MC coherence: analytic vs 400k-draw MC within 4 SE for all players with and without penalties;
  E[team np goals] equals λ within 1%; 500,000 draws per fixture ≈ 1.5 s per team.
* Synthetic end-to-end (`synthetic-demo`, 500k draws): 40 forecast rows → frozen/hashed → 80 synthetic quotes
  → 80 pricing rows → 40 decisions (all BLOCKED, SYNTHETIC) → handoff ZIP verified → 40 rows graded.
* Synthetic walk-forward (3 leagues + UCL, 592 matches, 5,940 forecast rows, late stage): pipeline runs;
  form/streak covariates did not improve calibrated Brier (development diff −0.0007, 95% CI below 0) — the
  expected outcome since the generator contains no hot-hand effect. **This is a harness check on synthetic
  data, not evidence about real football or any edge.** Runtime 116 s → needs optimisation before
  multi-season real data (see §6).

### 4. Defects found and fixed during QA
1. Quotes for a team appearing in two slate fixtures collapsed (key lacked fixture_id) → fixed, regression
   asserted in the end-to-end test (`n_pricing == n_snapshots`).
2. Analytic penalty term averaged higher-priority takers' availability per attempt rather than per match
   (Jensen gap ≈0.4 pp vs MC) → analytic now integrates exactly over joint match-level scenarios of up to 3
   higher-priority takers (beyond that flagged `PK_HIGHER_TAKERS_APPROX`).
3. Price step compared historical decision time with wall-clock freeze time → split into two invariants:
   wall-clock odds-read ≥ freeze, and decision time ≥ forecast as-of.
4. Removed an accidental hard-coded penalty conversion for residual takers in MC (now the fitted league rate).

### 5. Data-source and adapter discovery (no endpoints, schemas or credentials guessed)
| Need | Candidate | Status |
|---|---|---|
| Historical player/team xG, shots, penalties, lineups, minutes | **StatsBomb Open Data** (public GitHub): includes some 2015/16 big-five seasons, La Liga seasons and some UCL finals | Converter built and unit-tested on hand-made files. **Not downloaded** — needs owner permission to download and confirmation that its user agreement fits proprietary research use. Limitations: no PSxG (keeper model unavailable), old seasons, kick-off timezone unverified |
| Current-season xG / lineups / injuries for 5 lanes | Licensed provider (e.g. Opta/Stats Perform, StatsBomb commercial, Sportmonks, API-Football) or official club/league lineup publications | **Owner decision** (paid data needs approval). No scraping of sites whose terms forbid it |
| Goalkeeper PSxG | Licensed event data only | Unavailable → flagged |
| Player-market odds (entry + close) | **AITA Odds API Agent** exports | Format, path, market keys, books, regions, quota, close capture schedule all **unverified**; adapter refuses until `config/odds_adapter_mapping.yaml` is filled from a real export and set `verified: true` |
| Book settlement rules | Each book's published ATGS terms per jurisdiction | None verified → all rows PASS (`RULES_UNVERIFIED`) / grading PENDING |
| Official results/scorers | Competition official sites or licensed feed | Source not chosen |

### 6. Blockers and outstanding requirements (owner input needed)
1. Master Audit Protocol V2.0 canonical text (reconcile proposed thresholds before production).
2. Odds API Agent: sample immutable export, delivery mechanism (file/shared storage), market key per lane,
   book list, YES/NO availability, timestamps semantics, quota/close-reserve policy.
3. Data licensing decision for historical and current player data across all five lanes; permission to
   download StatsBomb Open Data for the first real walk-forward.
4. Verified book rules (void on non-participation, extra time, own goals) per book/jurisdiction.
5. Confirm GitHub repo is Private; untrack `virt/`.
6. Engineering still to do: performance optimisation of feature building for multi-season data; quota-failure
   handling once the agent contract is known; `close`/`grade`/`audit` CLI wiring to real result and close
   sources; persistent scheduler (Windows Task Scheduler vs GitHub Actions) — deliberately **not** configured
   until data access is verified (roadmap §5); lineup-strength adjustment to team λ when a key attacker is out
   (currently redistribution happens via minutes/shares only, team λ unchanged — flagged); joint 11-starter
   constraint in MC (minutes currently independent across players — flagged); game-state effects.
7. **Real-data acceptance not achieved:** no real-data shadow row has been produced, priced, closed or
   settled. All lanes remain BLOCKED. Production-readiness report and trading-agent instructions are **not**
   due until this passes (roadmap §4/§6).

---

## 2026-12-02 — Session 1 (cont.): first real data

### Download (owner approved; scope chosen: 3 leagues, streamed)
* `scripts/statsbomb_fetch_convert.py`: per match download lineups + events → SHA-256 → convert → cache → discard raw.
  1,137 matches (EPL 380, La Liga 380, Ligue 1 377, 2015/16), **3.43 GB transferred, 0 failures, ~14 MB on disk**.
  All regulation scores reconcile with official scores. Bundesliga (34 matches) and UCL (1 match) not usable from this source.
* `ingest` passed the data contract (coverage report under `data/historical/<stamp>/`).
* Licence: StatsBomb Open Data user agreement terms — **owner still to confirm** fit for proprietary research use.

### Fixes and improvements
1. `FeatureCache` (per-fold pre-cutoff indexes) — walk-forward 2.4× faster; equality test with uncached path added.
2. **Reproducibility bug:** unstable sorts on tied kick-off times could change "last N matches" windows between
   code paths → all chronological sorts now stable with `match_id` tie-break.
3. **Removed an unfitted constant:** substitute-appearance prior 0.35 → estimated from the team's own window
   (rows with no information flagged `MINUTES_PRIOR_UNINFORMATIVE` and treated as critical → WATCH).
4. `ingest` coverage report JSON key bug; availability flags now booleans; `backtest --min-train-days/--fold-days`.
* Tests: 72 passed; ruff clean.

### First real-data walk-forward → see `docs/MODEL_EVALUATION_2015_16.md`
* B (team attack/defense × share) beats direct npxG×minutes baseline A out-of-sample (holdout Brier +0.0038, CI excludes 0).
* E (+ penalty pathway) improves on B (holdout raw Brier +0.00096, CI excludes 0).
* Recent form / scoring-streak covariates: **no added value** (slightly harmful in development) — kept out.
* Goalkeeper effect untestable (no PSxG). No market benchmark (no historical player prices) → no EV/CLV evidence.
* Lane blockers for EPL/LALIGA/LIGUE1 updated: `HISTORICAL_DATA_SINGLE_OLD_SEASON_2015_16`, `CURRENT_SEASON_DATA_UNLICENSED`.
  All lanes remain **BLOCKED**.

### Next requirements
* Current-season licensed player data (xG, lineups, PSxG) for all five lanes — owner decision.
* Historical player-market (ATGS) prices for a market-benchmark backtest — via Odds API Agent history if available.
* Odds API Agent export sample, verified book rules, Master Audit Protocol V2.0 (unchanged from earlier list).

## 2026-12-02 — Phase 4: modern data and market validation (preparation)

### Governance (new)
* `config/champion.yaml` — Model E frozen as **RESEARCH_CHAMPION_NOT_PROMOTED** (doc: `docs/MODEL_E_RESEARCH_CHAMPION.md`).
* `config/model.yaml` `feature_flags`: `form_adjustment: false`, `tactical_adjustment: false`, `goalkeeper_adjustment: true`.
  `governance.assert_feature_flags` (called by `fit_bundle`) refuses enabling unvalidated adjustments.
* `config/holdout_registry.yaml` — 2015/16 fold 6 registered **CONSUMED**; overlapping backtests are labelled
  `descriptive_only` with `HOLDOUT_ALREADY_CONSUMED`.
* `config/data_licences.yaml` — StatsBomb Open Data and Sportmonks **UNRESOLVED**. Bundles fitted on any source not
  confirmed for commercial training carry `LICENCE_UNRESOLVED:<source>` (critical risk flag); handoffs add a warning.
* 2015/16 artifacts preserved in `data/archive/statsbomb_2015_16_model_e/` with `SHA256SUMS` and `LICENCE_STATUS.md`
  (gitignored; `data/archive/` added to `.gitignore`).

### Validation harness extensions (`backtest.py`, `calibration.py`)
* New columns: `p_E_nodef`, `p_E_noatt`, `p_E_roleshare`, `stage`, `start_status`; extra calibrations `pc_Eplain`
  (champion) and `pc_Erole` (tactical test).
* `champion_report`: per-lane n / Brier / log loss / calibration slope, intercept, CITL / reliability; high-probability
  segments (≥0.30, ≥0.45); clustered paired CIs for each component. `calibration_slope_intercept` added.
* `leakage_audit` + CLI `leakage-audit`: scrambles all post-cutoff outcome fields and asserts unchanged raw probabilities.
* **Leakage fix:** projected-stage goalkeeper exclusion used future positions → now pre-cutoff history only.
* CLI `backtest` now writes `champion` and `governance` sections; `--descriptive-only` flag.

### Odds coverage tool
* `scripts/odds_api_atgs_coverage_test.py`: dry-run default, `--execute` needs `--max-credits`, key from env var only,
  ~55 credits for five lanes. **Not executed** — no Odds API Agent session reachable; awaiting owner budget approval.
  Doc: `docs/HISTORICAL_ATGS_ODDS_COVERAGE.md`.

### Provider research
* `docs/FOOTBALL_DATA_PROVIDER_COMPARISON.md`: Sportmonks covers all five lanes for xG from 2024 onward. Player npxG
  and big chances are not offered. Its general terms restrict use to personal/non-commercial purposes and need written
  consent for storage, so written permission is required before any purchase. Nothing purchased.

### Descriptive 2015/16 results (no tuning) → `docs/MODERN_DATA_VALIDATION_PLAN.md`
* Late raw Brier reproduces the earlier evaluation exactly (dev 0.07935, holdout 0.08145).
* Every structural component helps when pooled: attack, defense, individual share and penalties all have CIs above 0.
  Form and tactical calibration covariates do not; in the projected stage they hurt.
* Raw calibration slope ≈ 1.04–1.10 (top tail under-predicted); plain calibration corrects most of it.
* Real-data leakage audit (late, fold 1): max |Δp| = 0 → passed.

### Status
* Tests: 83 passed (72 preserved + 11 new in `tests/test_phase4_governance.py`); ruff clean; secret scan 0 findings.
* All lanes BLOCKED; shadow only; $0; zero Muse. No Git operations performed (owner).

### Owner actions required
1. Approve ≤ 60 Odds API credits and a snapshot date, and supply the existing key via env var (or hand the tool to the
   Odds API Agent).
2. Decide on contacting Sportmonks (written training/storage permission) and/or a commercial event-data provider.
3. Confirm StatsBomb Open Data licence position for the preserved research artifacts.

### 2026-12-03 — Odds API coverage test, run 1
* Script now also reads the key from the git-ignored `.env` (`odds_api`), never printing it; test added (83 tests pass).
* Result: historical event lists 200 for all five lanes; historical ATGS odds **401 HISTORICAL_UNAVAILABLE_ON_FREE_USAGE_PLAN**.
  5 credits used. Market coverage still unverified → needs a paid plan or the Odds API Agent's paid key.
  Details: `docs/HISTORICAL_ATGS_ODDS_COVERAGE.md`.

### 2026-12-03 — Upcoming-odds coverage (free plan)
* Coverage script gained `--upcoming` (current prices, 1 credit per lane; events list free); tests updated.
* Result: `player_goal_scorer_anytime` available for all 5 lanes (UCL: 1 book). **Yes-only everywhere (no "No" prices)**
  → benchmark must be labelled YES_ONLY_IMPLIED. No player IDs, so name mapping is required. 5 credits; 476 remaining.
* **Correction (2026-12-03):** the two flags raised here (Marmoush in Tottenham v Fulham; Viking FK v Feyenoord in UCL)
  were wrong. They came from outdated model knowledge. The owner verified both from official sources: Marmoush on
  season-long loan to Tottenham from 2026-08-27; Viking v Feyenoord is official UEFA match 2049651 on 2026-12-08.
  Policy since: rosters, transfers, competition membership and fixtures come only from the sourced identity registry.

## 2026-12-03 — Phase 5: football identity and market collection infrastructure

### Corrections
* The Marmoush and Viking v Feyenoord flags were false alarms from outdated model knowledge. Both are owner-verified
  from official sources (see the correction above and `docs/HISTORICAL_ATGS_ODDS_COVERAGE.md`).

### Built
* **Identity registry** (`identity_registry.py`, `config/identity/*.csv`, doc `FOOTBALL_IDENTITY_REGISTRY.md`):
  - permanent player and team IDs, approved exact aliases;
  - dated memberships (PERMANENT / LOAN with parent), dated competition membership, official fixture refs and provider
    crosswalk;
  - provenance and verification status on every row, fail-closed loading;
  - exact normalised matching only; quarantine codes UNKNOWN_ALIAS, NOT_IN_FIXTURE_SQUAD_AT_DATE, AMBIGUOUS_ALIAS.
* **Seed registry:** Marmoush loan (owner-verified), the UEFA 2049651 fixture (owner-verified), and 4 domestic pilot
  fixtures (provider-listed, evidence-bounded windows).
* **Market collection** (`market_collection.py`):
  - YES-only parsing with `implied_prob_raw` labelled RAW_IMPLIED_INCLUDES_MARGIN; no normalisation; fair probability
    only from a same-book YES/NO pair;
  - same-book movement kept separate from cross-book dispersion;
  - grading blocked without verified book rules;
  - credit guard with budget cap, explicit retry costing, and quota-exhaustion stop.
* **Market-only exclusion:** `governance.assert_no_market_only` is enforced in `champion_report`; `run_price` refuses
  MARKET_ONLY_RESEARCH files.
* `scripts/odds_api_capture_pilot.py`:
  - `import-early` has run: the 5 EARLY snapshots are preserved with SHA-256 in a hash-chained ledger, 0 credits;
  - `capture` covers one fixture at one stage, refuses outside its window, 1 credit, capped; **not run**;
  - `status`.
* `scripts/sportmonks_trial_acceptance.py`: contract checks C1–C14, dry run by default, licence gate; **not run** (no
  trial).
* Docs: `PROSPECTIVE_MARKET_COLLECTION_PLAN.md`, `API_CREDIT_BUDGET.md`; the provider comparison gained a Sportmonks
  Starter + xG section.

### Sportmonks findings
* About €58/month list (Starter + xG bundle).
* Player xG and xGoT are available. **Player npxG is not offered.** Expected lineups are **not available on Starter**
  (Growth/Pro add-on).
* Squads and sidelined are on all plans; transfers paths still to be verified.
* xG history starts with 2024/25.
* ToS: personal/non-commercial use only, storage needs written consent, nothing on model training → **written
  permission required**.
* Trial: 14 days, auto-renews, no refunds; card requirement conflicting.

### Status
* Tests: **111 passed** (83 preserved + 16 identity + 12 market collection/quota/Sportmonks); ruff clean; secret scan
  shows only the expected local `.env` notice (git-ignored, untracked).
* Credits: 15 used by this pipeline, 476 remaining. Proposed pilot capture budget of 10 credits awaits authorisation.
* All five lanes BLOCKED; shadow only; $0; zero Muse; Model E remains research champion with form/streak disabled; no
  current probabilities produced. No Git operations.

### Unresolved blockers
1. Licensed squad and transfer source to populate the registry. 559 of 565 early quotes are quarantined.
2. Sportmonks written permission (storage, model training, derived outputs) and answers on UCL counting, goals-prevented
   level and penalty xG.
3. Player npxG and expected minutes are not available on Sportmonks Starter.
4. Historical odds need a paid Odds API plan.
5. Book participation, void and settlement rules are unverified, so there is no economic grading.
6. Official verification of the four domestic pilot fixtures and kickoffs (currently provider-listed).
7. AITA Odds API Agent not reachable from this workspace; captures are owner-run.
8. Master Audit Protocol V2.0 canonical copy still missing.

### 2026-12-03 — Pilot capture budget authorised
* Owner authorised 10 Odds API credits for the 10 pilot captures (5 fixtures × CONFIRMED_LINEUP / PRE_KICKOFF, 1 credit each, hard cap 1 per command). No recurring collection.

### 2026-12-03 — Pilot schedule, labelling and kickoff verification (MARKET_ONLY_RESEARCH)
* **Owner approval:** today's market-only pilot, plus Friday (3 fixtures × 2 captures, ≤ 6 credits) and Dec 8 UCL
  (2 captures, ≤ 2 credits). Total ≤ 10 credits including today's two. `PILOT_BUDGET = 10` in
  `odds_api_capture_pilot.py` enforces it against the ledger.
* **Labelling:**
  - Lineup-window captures are `LINEUP_WINDOW_UNVERIFIED_T_MINUS_N` unless an official lineup announcement is
    evidenced at or before the read time (`annotate-lineup`). Only then are they `CONFIRMED_LINEUP_T_MINUS_N`.
  - The T-8 snapshot is `PRE_KICKOFF_T_MINUS_8` with `closing_line_status: NOT_ASSUMED_CLOSE`. It is not treated as
    the true close.
  - Original quotes, provider `last_update` and read times are preserved.
  - Each capture records an identity breakdown: matched, unmatched (unknown alias) and quarantined (known alias, not
    in squad).
  - `compare` reports same-book YES price movement in raw implied terms only. There is no de-vig and no
    normalisation.
* **Kickoffs verified on official sites** (browser in America/Chicago; no consent banners accepted):
  - Bayern v Paderborn: Fri 1:30 PM CT (bundesliga.com).
  - Toulouse v PSG: Fri 1:45 PM CT (ligue1.com match sheet 73936).
  - Alavés v Espanyol: Fri 2:00 PM CT (laliga.com).
  - Viking v Feyenoord: Tue Dec 8 11:45 AM CT (uefa.com match 2049651, SportsEvent startDate).
  - Tottenham v Fulham: 2:00 PM CT (club site; registry stays PROVIDER_LISTED because the exact URL was not recorded).
  - The three Friday fixtures are now `OFFICIAL_VERIFIED` in `config/identity/fixtures.csv`.
* **Scheduling:** new `scripts/pilot_capture_runner.py` runs a fixed job list once, then exits.
  - At most 10 jobs; a job more than 3 min late is skipped.
  - Three one-time background runners: today (Tottenham, 1:10 PM / 1:52 PM CT), Fri Dec 4 (6 captures,
    12:40 PM–1:52 PM CT) and Tue Dec 8 (10:55 AM / 11:37 AM CT).
  - They depend on the Claude desktop session staying open and the PC awake. A future Windows Task Scheduler
    migration (one-time, self-deleting tasks; key stays in `.env`) is documented in
    `docs/PROSPECTIVE_MARKET_COLLECTION_PLAN.md` but not created.
* **Results:** recorded below as each batch completes.

#### Results — Tottenham v Fulham (2026-12-03, kickoff 2:00 PM CT)
| Capture | Read (CT) | HTTP | Quotes | Books | Players | Provider last_update range (CT) | Credits | Remaining |
|---|---|---|---|---|---|---|---|---|
| EARLY (prior) | Dec 2, 7:49 PM | 200 | 238 | 6 | 51 | 7:44–7:49 PM | 1 | 480 |
| LINEUP_WINDOW_UNVERIFIED_T_MINUS_50 | 1:10 PM | 200 | 166 | 6 | 52 | 1:08–1:09 PM | 1 | 475 |
| PRE_KICKOFF_T_MINUS_8 (NOT_ASSUMED_CLOSE) | 1:52 PM | 200 | 166 | 6 | 52 | 1:45–1:51 PM | 1 | 474 |
* **Market shape:** books betmgm, betrivers, bovada, draftkings, fanduel and mybookieag. YES side only; no book
  offered NO, so `fair_prob` is empty everywhere.
* **Identity (each later capture):** 6 matched (Omar Marmoush, one per book), 160 unmatched (unknown alias),
  0 quarantined (known alias, not in squad). Players are unmatched because the registry holds only owner- or
  officially-verified players.
* **Lineup status:** not verified. No official lineup announcement time was evidenced, so the T-50 capture stays
  `LINEUP_WINDOW_UNVERIFIED`.
* **Same-book YES movement** (raw implied including margin; no de-vig or normalisation):
  - EARLY → T-50: shortenings outnumbered driftings at 5 of 6 books (mybookieag was the exception).
  - T-50 → T-8: mostly small drifts (for example bovada 17 drifted, 1 shortened; fanduel 8 shortened, 3 drifted).
    The median change was 0.0 at every book.
* **Marmoush YES (American):**
  - betmgm +200 / +175 / +180
  - betrivers +135 / +130 / +133
  - bovada +180 / +150 / +154
  - draftkings +250 / +185 / +190
  - fanduel +200 / +185 / +180
  - mybookieag +181 / +183 / +173
  - Order is EARLY / T-50 / T-8. Descriptive only.
* **Credits:** pilot spent 2 of 10; account remaining 474. Files are in
  `data/odds/pilot_collection/AITA-F-EPL-2026-12-03-TOTTENHAM-FULHAM/` (raw JSON plus SHA-256 in the ledger, quotes
  CSVs, `movement_EARLY_to_*.csv`). Ledger chain verified: 7 entries.

### 2026-12-04 — Mandatory Elite Goalscorer System (owner mandate)
* **Watchlist:** `config/elite_goalscorers.yaml`, players only.
  - ATGS-ELITE-001 Lamine Yamal (AITA-P-000002)
  - ATGS-ELITE-002 Erling Haaland (AITA-P-000003)
  - ATGS-ELITE-003 Kylian Mbappé (AITA-P-000004)
  - Club, lane and override keys are refused at load. Club is resolved from the dated registry at each kickoff, so
    the list survives transfers and competition changes.
* **Registry:**
  - Official club squad pages checked 2026-12-03 about 6:40 PM CT: Yamal at FC Barcelona (No. 10), Haaland at
    Manchester City (No. 9), Mbappé at Real Madrid (No. 10).
  - Memberships recorded as `SQUAD_LISTED`, a new kind (contract type not stated by the source), valid from
    2026-12-04, OFFICIAL_VERIFIED.
  - Identities and full-name aliases are OWNER_VERIFIED.
  - Transfer history NOT SOURCED: model knowledge is not a source.
  - No sportsbook aliases observed yet. The surname-only "Mbappé" was not approved.
  - New teams AITA-T-BARCELONA and AITA-T-REALMADRID; PROVIDER_LISTED team aliases "Barcelona" and "Real Madrid".
* **Code:**
  - `src/aita_atgs/elite.py`: config loader, `discover_fixtures`, `build_board`, `EliteHistory`.
  - Workflow: Phase A board after the forecast freeze (market data refused). Phase B board after pricing (the
    pipeline's decision is copied verbatim and never overridden).
  - `elite_goalscorer_board.csv` is now a required handoff file. `run_grade` appends elite grades. The audit rows now
    carry `player_id`.
  - CLI: `elite-discover` (saved free listings, no API call) and `elite-history`.
  - `data/elite/` is git-ignored.
* **Discovery:** the saved Dec 2 listing (0 credits) gave 9 eligible player-fixture pairs over 8 fixtures (Dec 5–13).
  All are provider-listed and await official fixture verification.
* **Probabilities:** none produced. There are no licensed current inputs for Model E, so every elite row is BLOCKED
  (`NO_INDEPENDENT_FORECAST`). No elite price collection was done: it is outside the 10-credit pilot.
* **Pilots:** Friday and Dec 8 runners untouched. Registry edits were validated to load cleanly for them.
* **Tests:** 120 passed (7 new elite tests; the handoff fixture is updated for the new required file). Ruff clean.
  Secret scan shows only the expected local `.env` notice.
* **Project agent:** the notice was drafted in `docs/PROJECT_AGENT_NOTICE_ELITE_GOALSCORER_SYSTEM.md`. Sending
  requires the owner to run `/send-to-project` or forward it manually.
* **Open:**
  - Phase A/B definition (owner).
  - Licensed squad, transfer and stats source.
  - Official verification of the 8 fixtures.
  - Book alias approvals.
  - Any credit authorisation for elite price collection.

### 2026-12-04 — Phase model confirmed; post-match audit wiring; audit-ledger fix
* **Owner confirmed the phases:**
  - EARLY_A: independent forecast and freeze.
  - EARLY_B: initial market comparison and pricing.
  - LATE_A: confirmed-lineup refresh and new independent freeze.
  - LATE_B: final market comparison and shadow decisions.
  - POST_MATCH: Master Audit Protocol V2.0.
  - Recorded in `config/elite_goalscorers.yaml` and the system doc.
  - Owner accepted the Elite System on 120 passing tests.
* **POST_MATCH ELITE_GOALSCORER_BOARD:** `run_grade` now writes `elite_board_POST_MATCH_<run>_<graded>.csv` and
  records it in elite history.
  - Columns: outcome, settlement, close, CLV, P&L, Brier, log loss, official source.
  - Board rows carry `probability_layer=FROZEN_FUNDAMENTAL`. `market_overlay_strategy` is empty: ATGS-04 stays a
    separate research layer.
* **Official results ingestion:** `audit_engine.load_official_results` reads a provenance-required CSV and fails
  closed on:
  - a missing or non-URL source;
  - a bad status, boolean or integer;
  - a FINAL row without goals or participation;
  - a non-participant with goals;
  - a conflicting duplicate.

  New CLI command: `grade --run-id ID --results R.csv [--closes C.json]`.
* **Bug fixed (silent record loss):** the audit-ledger idempotency key was `entry_id:settlement`.
  - Under unverified book rules, settlement is always PENDING. A later official result, or an official correction,
    therefore had the same key and was silently dropped.
  - The key now hashes the graded content (settlement, outcome, participation, minutes, source, close, CLV). The elite
    grade key is updated the same way.
  - Corrections are appended, earlier entries preserved, identical re-grades still idempotent. Tested.
* **Roadmap §4 synthetic coverage added:** substitute who scores, no appearance (VOID), missing close, corrected
  official result, idempotent duplicate re-grade, early/late freeze separation, Phase B/POST_MATCH freeze integrity.
* **Tests:** 126 passed (6 new). Ruff clean. Secret scan shows only the expected local `.env` notice.
* **Pilots:** Friday and Dec 8 runners confirmed alive (processes started Dec 3, 10:36 AM CT). Their console logs in the
  session temp folder were cleaned; the capture ledger remains the authoritative record.
* **Still outstanding (owner or data; not engineering-blocked):**
  - Licensed current squad, transfer and stats data (Sportmonks written permission, or another source).
  - Master Audit Protocol V2.0 canonical text.
  - Odds API Agent export format and close-capture contract.
  - Verified book rules.
  - Official verification of the 8 elite fixtures.
  - StatsBomb licence confirmation.
  - Real-data end-to-end shadow row (needs licensed inputs).
* **Deferred model items (flagged earlier; deliberately not redeveloped without data to validate them):** lineup
  adjustment to team λ, a joint 11-starter constraint in the Monte Carlo, game-state effects.

## 2026-12-03, 11:25 PM – 11:45 PM CT: December 4 slate, Early Phase A/B

**Runner failure found and restored.** Both background capture runners (Friday six jobs; Dec 8 two jobs) exited with
code 4 and no output when the previous Claude session ended. No capture ran and no credit was spent. The same eight
approved jobs were relaunched once as detached processes (Friday PID 21964, Tuesday PID 4072, started 11:27 PM CT),
which no longer depend on this conversation staying open. They still stop if the PC sleeps, restarts or logs off.
Logs: `data/odds/pilot_collection/runner_2026-12-04.log` and `runner_2026-12-08.log` (git-ignored). Dry run checked
first; no duplicates exist. Budget guard unchanged (PILOT_BUDGET = 10; 2 used by Tottenham).

**Early Phase A (commands run):**
`python -m aita_atgs.cli forecast --hist-dir data/historical/statsbomb_2015_16 --fixtures data/slates/2026-12-04/fixtures_2026-12-04.csv --lane {BUNDESLIGA|LIGUE1|LALIGA} --stage early`
- BUNDESLIGA: crashed with an unhandled `KeyError: ('MU', 'BUNDESLIGA')` (no Bundesliga history at all). **Fixed**:
  `team_strength.design_row` now raises `DataBlockedError("No historical data for competition ...")`. Test added
  (`test_team_model_blocks_unseen_competition`). Re-run: BLOCKED.
- LIGUE1: BLOCKED, `No squad available for team AITA-T-TOULOUSE`. LALIGA: BLOCKED, `No squad available for team
  AITA-T-ALAVES`.
- No forecast, no freeze, no run directory. Lineups, defensive strength, scoring stats, minutes and penalty order are
  UNAVAILABLE (no licensed current-season data, no verified lineup feed).

**Owner request: Michael Olise.** Registered `AITA-P-000005` Michael Olise → `AITA-T-BAYERN`, `SQUAD_LISTED`, valid from
2026-12-01, OFFICIAL_VERIFIED from bundesliga.com (Bayern squad page lists him under Strikers; the 03.12.2026 Kompany
injury-update article says he returned from a foot injury and started the 6-1 DFB Cup win over Hertha on Tuesday with
a goal and an assist, and he is not on the Paderborn absentee list). fcbayern.com was bot-protected and unreadable.
Lineup NOT confirmed (published about 1 hour before kickoff). Same article: Kane out (~March 2027), Musiala out,
Davies and Gnabry "too soon" for Paderborn, Neuer and Urbig out. Context is research only; never applied to any
probability.

**Early Phase B:** `python scripts/slate_report.py --date 2026-12-04 --context data/slates/2026-12-04/context_watch.json --phase-a-result ...`
(new thin report script reusing `parse_event_odds`, `attach_identity`, `cross_book_summary`, `build_board`; archived
early JSON re-identified in memory against the current registry, hashes verified, archive untouched, 0 credits).
- Bayern v Paderborn: 131 quotes, 4 books, 1/42 players matched (Olise).
- Toulouse v PSG: 131 quotes, 4 books, 0/40 matched.
- Alavés v Espanyol: 54 quotes, 2 books, 0/31 matched.
- Flags on all: STALE_EARLY_SNAPSHOT (read Dec 2, 7:49 PM CT, ~42 h before kickoff), YES only, book rules
  unverified, no model probability.
- Olise YES (raw implied incl. margin): BetMGM −108 (51.9%), FanDuel −120 (54.5%), DraftKings −120 (54.5%),
  BetRivers −143 (58.8%); spread 6.9 pp.

**Elite board:** Yamal, Haaland, Mbappé: NO_ELIGIBLE_FIXTURE_IN_RUN for EARLY_A and EARLY_B (6 history records).
Upcoming prepared (no forecast, no prices, no API): Yamal Barcelona v Celta Vigo Sat Dec 5 2:00 PM; Haaland Brentford
v Man City Sat Dec 5 2:00 PM; Mbappé Athletic Bilbao v Real Madrid Sun Dec 6 9:15 AM (all pending official fixture
verification).

**Handoff ZIP:** not built. `build_handoff` requires frozen `forecasts.csv`; none exist, so it correctly fails closed.

**Outputs:** `data/slates/2026-12-04/` (git-ignored): slate_manifest.json, phase_a_early_board.csv,
phase_b_early_market_board.csv, phase_b_identity_report.csv, phase_b_raw_implied.csv, phase_b_dispersion.csv,
elite_board_EARLY_A/B.csv, elite_upcoming.csv, data_quality_report.md.

**Pending:** Late Phase A (will re-block unless data changes); Late B captures run automatically 12:40 PM–1:52 PM CT
(max 6 credits); post-match market-only outcome records after about 4:00 PM CT. Tests 127 passed, ruff clean.

## 2026-12-04, 3:40 PM – 4:00 PM CT: December 4 slate, Late Phase B and post-match (Bayern)

- **Late Phase B captures:** all six jobs ran on schedule, each returned HTTP 200, and there were no duplicates. They used 6 credits; the pilot ledger now shows 8 of 10 used and 13 entries verified. The provider's remaining-requests counter fell from 474 to 464 between the Tuesday Tottenham close and the Bayern T-50 capture. Those 10 credits were not spent by pilot captures (the ledger accounts for every pilot credit), so they belong to another consumer of the same key. The owner should confirm which.
- **Identity matching:** Michael Olise (AITA-P-000005) matched at all three Bayern stages. Toulouse v PSG and Alavés v Espanyol matched 0 players at every stage.
- **Olise YES prices, raw implied probability including margin (no de-vig):**
  - EARLY: BetMGM −108, FanDuel −120, DraftKings −120, BetRivers −143.
  - T-50: −125, −110, −120, −175.
  - T-8: −145, −125, −120, −175.
  - The price shortened at BetMGM (−108 → −145) and BetRivers (−143 → −175), was flat at DraftKings, and was mixed at FanDuel.
- **Outcome:** Bayern 1-0 Paderborn. Olise scored in the 11th minute, assisted by Lennart Karl.
  - Source: the official bundesliga.com live ticker, https://www.bundesliga.com/en/bundesliga/matchday/2026-2027/12/fc-bayern-muenchen-vs-sc-paderborn-07/liveticker
  - Recorded in `data/slates/2026-12-04/market_only_outcomes.csv`.
- **Grading:** no model probability exists (Phase A was BLOCKED), so there is no model grade. Economic grade is BLOCKED_BOOK_RULES_UNVERIFIED. Exposure $0.
- **Pending:** Toulouse v PSG and Alavés v Espanyol remain PENDING_OFFICIAL_RESULT, with no identity-matched players. Handoff ZIP still not built because there are no frozen forecasts.

## 2026-12-04, 4:15 PM CT: Pipeline checkpoint after the December 4 slate

**Mode:** shadow, MARKET_ONLY_RESEARCH. $0 exposure. No Muse dependency. All five lanes (EPL, LALIGA, BUNDESLIGA, LIGUE1, UCL) are BLOCKED. Checks: 127 tests pass and ruff is clean. Nothing is committed (the owner manages Git).

**Roadmap status**

| Milestone | Status | Evidence / blocker |
|---|---|---|
| 0. Workspace QC | DONE, with gaps | Python 3.12.9 in `virt`, `.gitignore` protections in place. Still missing: Master Audit Protocol V2.0 and the Odds API Agent export contract. |
| 1. Foundation | DONE | Typed schemas, config, CLI, deterministic synthetic end-to-end test, immutable handoff builder that fails closed. |
| 2. Data and model | BUILT, BLOCKED ON DATA | Analytic and Monte Carlo engine, team/minutes/penalty/player layers, walk-forward backtest. Only 2015/16 StatsBomb history is available. No current-season licensed data, so Phase A blocks every 2026/27 fixture (Bundesliga is absent from the history; there are no current squads for Toulouse, PSG, Alavés or Espanyol). |
| 3. Market integration | PARTIAL | Odds API capture with a credit guard, append-only ledger, identity registry, raw-implied and dispersion boards. Book settlement rules are unverified, so economic grading is blocked. Identity coverage is thin: only Olise matched on Dec 4. |
| 4. Settlement and audit | PARTIAL | Market-only outcome records exist (Dec 4, Bayern). There is still no real-data shadow row from frozen forecast to official settlement, because no forecast can be frozen yet. |
| 5. Persistent operations | PILOT ONLY | Detached per-slate runners worked: Dec 4 ran 6 of 6 captures on schedule. They do not survive sleep, restart or logoff. No recurring scheduler has been approved. |
| 6. Acceptance / Claude Project | NOT STARTED | Requires milestones 2 to 4 to pass first. The trading-agent instructions draft is deferred. |

**December 4 slate summary**
- **Phase A:** Early and Late both BLOCKED for all three fixtures, as designed (fail closed).
- **Phase B:** EARLY plus T-50 plus T-8 captured for all three fixtures. 9 Dec 4 capture credits in total (3 EARLY plus 6 Late).
- **Pilot budget:** 8 of 10 credits used by the pilot ledger. A 10-credit drop outside the pilot (between ledger reads 474 and 464) is unexplained, and the owner is asked to identify the other consumer of the key.
- **Olise (Bayern):** identity matched at all stages. The price shortened toward kickoff. He scored in the 11th minute (Bayern 1-0 Paderborn, official Bundesliga live ticker). Market-only record, with no model grade and no economic grade.
- **Toulouse v PSG and Alavés v Espanyol:** 0 identity matches; results PENDING_OFFICIAL_RESULT.
- **Elite board:** Yamal, Haaland and Mbappé are NO_ELIGIBLE_FIXTURE for Dec 4. Their Dec 5–6 fixtures are ELIGIBLE_PENDING_OFFICIAL_FIXTURE.
- **Handoff ZIP:** NOT_BUILT, because there are no frozen forecasts.

**Gates to leave market-only mode (in order)**
1. Licensed current-season player and team data for at least one lane, fitted walk-forward and calibration-validated.
2. A frozen forecast for a real fixture, then a market capture, then the close, then official settlement: one complete shadow row.
3. Verified book ATGS settlement rules (non-participation void or loss) for each book in use.
4. Master Audit Protocol V2.0 and the Odds API Agent export contract, both from the owner.
5. Identity registry coverage for each activated lane's squads, sourced and versioned.
6. Owner review, then the n=30/50/100 paper review gates, before any lane is unblocked.

**Scheduled next:** Dec 8 UCL Viking v Feyenoord runner at 10:55 AM and 11:37 AM CT (2 pilot credits, which would bring the pilot to 10 of 10). Dec 5–6 elite fixtures are watch-only, with no paid calls.

## 2026-12-05, 2:19 PM CT: December 5 slate requested after kickoff

- **The request arrived at 2:19 PM CT, after kickoff.** The two tracked Dec 5 fixtures, Barcelona v Celta Vigo (Yamal) and Brentford v Man City (Haaland), both kicked off at 2:00 PM CT.
- **Neither fixture is in the registry** (`config/identity/fixtures.csv`), and there are no archived Dec 5 snapshots.
- **Pre-match phases cannot be run retroactively:**
  - Freeze-before-odds and pre-kickoff timing make Phase A and Phase B invalid after kickoff (`forecast_fixture` raises DataBlockedError once `as_of` is past kickoff).
  - In-play prices are not pre-kickoff evidence, so no capture was made and no credits were spent.
- **Status:** Dec 5 elite rows are MISSED_PRE_KICKOFF_WINDOW. A market-only outcome record is still possible after the final whistle, from official sources at no cost.
- **Remaining budget:** the pilot has 2 of 10 credits left, reserved for the Dec 8 Viking v Feyenoord job. Any Dec 6 Mbappé capture needs owner approval for credits beyond the pilot budget.
