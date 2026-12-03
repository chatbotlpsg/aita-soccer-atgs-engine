# AITA Soccer ATGS V2.1 — Context for the Claude Project Creation Agent

**As of:** December 2, 2026  
**Purpose:** Provide the next agent with the project background, established decisions, pipeline status and intended trading-desk scope. This is a context handoff only, not the final Claude Project instructions, a new engineering specification, or an implementation request. The receiving agent will design and create the Claude Project separately.

## 1. What AITA is building

AITA Soccer ATGS Engine V2.1 is a proprietary European football anytime-goalscorer probability and pricing research system. The objective is to estimate each player's scoring probability independently, compare it against authorized sportsbook prices, and determine through forward testing whether the model identifies repeatable mispricing. It is not a generic goalscorer picks service. Hit rate alone does not establish an edge.

The original V2 scouting exercise on November 25 identified eight players and reported promising scorer outcomes, but had no recorded entry odds and was not a profitability test. On December 1, the project reported access to eight books for selected soccer markets and substantial price disagreement, including a reported Yamal quote of -135 versus +130. Those quotes are research observations, not independently verified executable opportunities.

## 2. Approved competition scope

One shared Python engine and one dedicated Claude Trading Project, with separate competition calibration and reporting lanes:

| Competition | Lane | Expected Odds API sport key (verify actual export) |
|---|---|---|
| English Premier League | EPL | `soccer_epl` |
| Spanish La Liga | LALIGA | `soccer_spain_la_liga` |
| German Bundesliga | BUNDESLIGA | `soccer_germany_bundesliga` |
| French Ligue 1 | LIGUE1 | `soccer_france_ligue_one` |
| UEFA Champions League | UCL | `soccer_uefa_champs_league` |

The intended market is pre-match anytime goalscorer (`player_goal_scorer_anytime`, subject to actual export verification). Serie A and other competitions are outside the agreed initial scope. Reporting timezone is America/Chicago; retain UTC source timestamps.

## 3. Architecture already agreed

- **Claude Code:** engineering, Python development, tests, infrastructure for scheduling and monitoring, approved data integrations and versioned upgrades.
- **AITA Python ATGS Engine:** independent probability authority, simulations, calibrated fair odds, EV/CLV arithmetic, deterministic risk controls, immutable forecast records, settlement and handoff artifacts.
- **AITA Odds API Agent:** authorized sportsbook quotes, API credits and keys, opening/updated/closing snapshots and market-data exports. No separate odds keys for the trading project.
- **Dedicated Claude Trading Project:** intended consumer of Python handoff artifacts; reviews forecast and price evidence, checks quality, presents shadow decisions and diagnoses post-match results. It does not invent or overwrite model probabilities.
- **Master Audit Protocol V2.0:** governance for grading, calibration, evidence preservation and engineering feedback.
- **Owner:** approves data licenses, expenditure, competition activation and model promotion; handles Git operations through GitHub Desktop.
- **Muse:** excluded completely; no integration or dependency.

Repository: `aita-soccer-atgs-engine` (intended private; visibility not independently verified). Local path: `C:\Python\aita-soccer-atgs-engine`. Python 3.12.9; virtual environment `virt`. Claude Projects do not automatically inherit access to the local repository or Claude Code terminal; the creation agent must determine the actual artifact-transfer arrangement.

## 4. Professional oddsmaking methodology

The original engineering design includes team attacking strength, opponent defensive strength (DSI), player non-penalty xG, team scoring share, expected minutes and starting probability, goalkeeper strength, penalties and penalty-taker availability, tactical role, shots and chance quality, recent form and scoring streaks, injuries, teammate availability, rest, home/away context, and cross-league strength. Public pre-match intelligence must be verified and timestamped. Unavailable features must be flagged, not invented.

The proposed mathematical backbone is a fitted regularized Poisson team attack/defense model, player allocation of team non-penalty scoring expectation, and a separate penalty component. For a conditional Poisson scenario, `p(score >= 1) = 1 - exp(-lambda_player)`. The engine integrates lineup, minutes and penalty scenarios rather than blindly using average minutes, and supports seeded 500,000-draw Monte Carlo simulations. Actual implementation and fitted coefficients belong to Python; the Claude Trading Project must use the delivered output, not reconstruct forecasts from these conceptual formulas.

Model E is the current historical research champion: team strength and player scoring share plus penalties and positional features. Recent form and scoring streak modules should be preserved as research/monitoring features, with their probability adjustments disabled in the candidate model unless fresh validation supports them. Goalkeeper and cross-league effects still require adequate data. The contribution of individual feature groups requires further isolation; no fixed subjective multipliers should be invented.

## 5. Current engineering evidence (reported by Claude Code)

The prototype is implemented and has passed synthetic end-to-end testing. The latest reported results are 72 passing tests, clean lint, clean secret scan and clean dependency checks. A feature-cache optimization reduced the synthetic walk-forward runtime from 116 to 48 seconds. The pipeline includes exact identity matching, a fail-closed odds adapter, frozen forecast hashes before odds ingestion, append-only ledger with tamper detection, checksummed handoff ZIPs and shadow-only risk enforcement. Earlier fixes addressed missing fixture identifiers in quote deduplication, penalty scenario discrepancies, historical timestamp comparisons, unfitted penalty/substitute constants and reproducible match ordering. These results have not been independently reproduced in this conversation.

Reported CLI commands: `doctor`, `synthetic-demo`, `ingest`, `statsbomb-convert`, `backtest`, `forecast`, `price`, `handoff`, `verify-handoff`. Consult current README/CLI help for actual arguments.

### First real-data walk-forward

Claude Code reported processing 1,137 StatsBomb matches from 2015/16 (EPL 380, La Liga 380, Ligue 1 377), 3.43 GB transferred and approximately 14 MB of converted tables retained, with zero download failures and score reconciliation on every match. It produced 16,130 confirmed-outfield-starter forecasts across 807 matches, using an initial 90-day training window and 28-day folds. Approximately 10% of the forecast players scored.

| Model | Development Brier | Holdout Brier |
|---|---:|---:|
| A — player xG and expected minutes | 0.0813 | 0.0839 |
| B — team attack/defense and player share | 0.0796 | 0.0824 |
| E — B plus penalty takers and position | 0.0794 | 0.0815 |

Model E improved holdout Brier by about 2.86% relative to A. Claude Code reported favorable paired intervals for the model upgrades and ECE around 0.6–0.7%, with slight underprediction above 45% scoring probability. Recent form/streak adjustments did not add value in this old sample; additional calibration was neutral or slightly harmful. The holdout has now been inspected and should not be reused as a fresh final test set.

These are historical forecasting results against internal baselines, not evidence of sportsbook outperformance, CLV, ROI or profitability. The data is one old season, lacks post-shot xG, contains no historical ATGS prices, and did not adequately cover Bundesliga or UCL. Confirm pre-match feature availability and clustered confidence intervals before accepting a formal validation claim.

## 6. Intended trading-desk workflow and audit context

AITA's existing operating sequence is Early Phase A (independent forecast), Early Phase B (first odds comparison), Late Phase A (confirmed lineup/news refresh and new frozen forecast), Late Phase B (fresh price comparison and shadow decisions), followed by pre-kickoff close capture, official settlement and audit. Each forecast version is preserved separately. The trading desk consumes the Python outputs and authorized odds, with no post-result modification of probabilities.

Expected records include player/fixture/competition IDs, forecast version and timestamp, scoring probability and uncertainty, fair odds, lineup status, sportsbook and quote timestamp, entry odds, EV, decision and reason, closing odds and close quality, outcome and settlement, Brier/log loss and paper ROI. Include passes and blocked rows in the forecast/audit universe. Separate unique player-match forecasts from individual bookmaker quotes and paper entries.

Anytime scorers are not mutually exclusive: never normalize all YES odds across players to 100%. Use matched YES/NO odds if available for a fair-probability estimate, or clearly label a one-sided benchmark. For decimal odds D and no voids, EV per unit risked is `p_win * D - 1`; with voids, use `p_win * (D - 1) - p_loss`, with the probabilities defined under the book's settlement rules. Distinguish same-book closing movement from cross-book proxies and do not label stale snapshots true closes. CLV is process evidence, not profit. Official results and book participation/void rules control settlement.

Existing governance: Master Audit Protocol V2.0, separate league/slate audits, n=30 operational review, n=50 preliminary model verdict, n=100 pilot eligibility review. These are review milestones, not proof of statistical significance or automatic permission to risk capital. Compare model and market on matched rows and timestamps, report positive-CLV share and mean CLV, paper ROI, calibration, uncertainty and sample coverage. Account for correlated players in the same match. Any future promotion requires separate owner approval and stronger evidence.

Research hypotheses to track separately: replacement starter/minutes repricing, penalty-taker reassignment, position/role changes, team-total movement versus scorer prices, and established scorers as a comparison group. These are hypotheses, not established trading edges.

## 7. Outstanding blockers and next engineering phase

**All five lanes remain BLOCKED. Shadow research only; authorized live capital is $0.** Creating a Claude Project now is preparatory and does not activate a lane.

- StatsBomb licensing for proprietary/commercial use remains unresolved; preserve the existing research separately and do not assume deletion of raw files confers rights to derived data or trained models.
- Investigate Sportmonks as a candidate modern football-data provider; verify all five leagues, current and historical player/team xG, non-penalty xG, minutes, lineups, penalties, keeper xGOT, injuries, data completeness, costs, usage rights and rate limits before purchase. No purchase authorized.
- Modern validation target: 2024/25, 2025/26, 2026/27, subject to actual coverage and permissions. Keep a fresh chronological test set. Check historical features were known before kickoff and distinguish projected from confirmed lineups.
- Need an actual Odds API Agent export, delivery interface, approved player/fixture mapping, quota handling, valid book-specific participation/void rules and closing-price evidence. Historical ATGS coverage and credit costs require a small authorized test before bulk collection.
- Need canonical Master Audit Protocol V2.0 in the project and verified compliance with its requirements.
- Need current-data, per-league and market-benchmark validation before activation. December 8–9 UCL was an initial planning target, not an authorization or confirmed run.
- Repository concerns reported by Claude Code: tracked `virt/` folder and private visibility check. Owner handles repository work through GitHub Desktop; not a trading-project responsibility.

## 8. Relevant files for the receiving agent

The following filenames are from the existing engineering handoff or Claude Code's reported outputs. Obtain the latest versions from the owner or approved repo access; this context file does not contain or replace them.

| File | Purpose |
|---|---|
| `CLAUDE.md` | Engineering instructions and boundaries; context only for the trading desk |
| `docs/AITA_ATGS_V2.1_MASTER_SPEC.md` | Original architecture |
| `docs/AITA_ATGS_PROBABILITY_MODEL.md` | Mathematical requirements |
| `docs/AITA_ATGS_ODDS_API_INTEGRATION.md` | Market adapter requirements |
| `docs/AITA_ATGS_AUDIT_AND_RISK.md` | Risk and audit requirements |
| `docs/AITA_ATGS_BUILD_ROADMAP.md` | Implementation order |
| `docs/SOURCE_ODDMAKING_REQUIREMENTS.txt` | Original oddsmaking requirements |
| `README.md` | Actual pipeline usage and outputs |
| `docs/ENGINEERING_JOURNAL.md` | Latest engineering status and blockers |
| `docs/MODEL_EVALUATION_2015_16.md` | Initial real-data results and limitations |
| `AITA MASTER POST-SLATE AUDIT & CALIBRATION PROTOCOL V2.0.md` | Canonical AITA governance, to be supplied |
| Sanitized example Python handoff ZIP and actual schema | Runtime artifact contract, to be supplied |
| Sanitized real Odds API Agent export and book-rule evidence | Market interface, to be supplied |

Phase 4 proposed further documents: `docs/FOOTBALL_DATA_PROVIDER_COMPARISON.md`, `docs/HISTORICAL_ATGS_ODDS_COVERAGE.md`, `docs/MODEL_E_RESEARCH_CHAMPION.md`, `docs/MODERN_DATA_VALIDATION_PLAN.md`. Their existence/completion is not yet confirmed.

## 9. What the next agent is intended to build

A single dedicated Claude Project named **AITA Soccer ATGS Trading Agent V2.1**, specific to the existing Python engine and its five lanes. The project-creation agent will determine its final instructions, knowledge-file selection, operational prompts, forecast/pricing/decision/audit board layouts and artifact intake procedure using the latest actual repository outputs and canonical governance. It should be prepared for the existing four-phase workflow and separate post-slate audit. It must remain research-only and respect the pipeline's BLOCKED states until independently verified activation requirements are met.

This handoff does not create that project, implement any code, approve any data subscription, change any model, or authorize any wagers. It provides context for the agent that will design the project next.

## Source and status note

Based on the user's agreed architecture, original oddsmaking requirements, Claude Code's implementation and walk-forward reports, and the supplied December 2 historical-validation/Phase 4 context. Reported tests and results are not independently reproduced; current provider permissions, exact market export and final repository schema remain unverified. No new project configuration has been created by this handoff.
