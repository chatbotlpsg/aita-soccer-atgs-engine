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
