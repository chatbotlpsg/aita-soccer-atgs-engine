# Claude Code — Ordered implementation and acceptance roadmap

## 0. Existing workspace QC
Confirm `pwd`, `python --version` (3.12.9), interpreter path (virt), `git status`, `git remote -v` (redact credentials if any), branch, `python -m pip check`, current files, ignore rules and private remote. Do not recreate virt or blindly initialize an existing repo. Inspect prior work first. Obtain canonical Master Audit Protocol V2.0 and Odds API Agent export details. Report missing licenses/data and owner decisions. No live trades.

## 1. Foundation
Create/extend typed schemas, configs, CLI, data directories and tests. Pin dependencies after installation checks. Add `.gitignore` for virt, .env, key files, raw data, odds/audit/handoff/logs; do not delete existing data. Add CI for lint, unit tests, secret scanning where appropriate, deterministic synthetic end-to-end test, no network requirement for CI. Proposed CLI (adapt existing layout): `python -m aita_atgs.cli doctor`, `forecast --lane ... --slate-date ... --stage early|late`, `price --forecast-id ...`, `handoff --run-id ...`, `close --slate-date ...`, `grade --slate-date ...`, `audit --slate-date ...`, `backtest ...`. Document installation and commands once implemented; these are interface proposals, not working commands.

## 2. Data and model
Discover authorized historical player/team xG and fixture/lineup/result sources for five lanes, retain coverage report and as-of raw data. Establish identity crosswalks and historical data cutoff. Implement simple analytic baseline first, then defense, goalkeeper, minutes, recent form, penalties, tactical and public news modules. Train time-split models, shrink sparse estimates, validate calibration and ablation. Add seeded simulation capability and coherence tests. Include defense strength and streak features explicitly even if ablation later rejects them. Missing required data blocks paper eligibility; optional features need validated fallback.

## 3. Market and paper decision integration
Validate Odds API Agent interface, key allocations and book rules lane by lane. Implement raw normalization, freshness and identity QC, odds/EV/void math and consensus methodology. Enforce freeze before odds; separate market overlays. Implement paper-only gates and deterministic decisions, handoff ZIP checksums and schema. Unit tests for odds +/- conversion, fair odds, EV, void, missing probability, stale/missing quotes, unmatched player, nonstarter, false kickoff, incorrect rules, quota failure and live-mode rejection.

## 4. Settlement and audit
Official goal/appearance ingestion, W/L/VOID/PENDING, close quality, same-book CLV and consensus metrics, forecast and selected cohort Brier/log loss, ROI, calibration and cluster analysis. Synthetic test must cover win, loss, void, missing close, duplicate, no appearance, substitute rule and corrected official result. Validate audit completeness, manifest hash integrity, no lookahead, repeatability, idempotent retries and no silent record loss. Prove one real-data end-to-end shadow row after official settlement; if data absent report blocked, not passed.

## 5. Persistent operations
Choose scheduler only after verifying runtime and data-access constraints. Schedule early/late per fixture, confirmed lineup refresh, closing capture and post-match grade; account for UTC/Central DST, actual kickoff changes, quota reserve and race conditions. Monitor expected vs delivered, late/blocked steps, retry limits, log rotation, backup and alerting. GitHub Actions or Windows Task Scheduler are proposed options; hosted runners cannot read local files without authorized transport. Claude Code builds/maintains; no reliance on active terminal session. No new API spend without approval. Dec 8–9 UCL target is conditional, not deadline to bypass tests. Activate lanes independently after readiness.

## 6. Acceptance and later Claude Project
Provide repo tree, reproducible install/run commands, dependency and test results, actual data sources and limitations, model/evaluation report, data/market mapping coverage, sample ZIP, audit ledger, blocked lanes, risk-mode test and operational schedule. All critical tests must pass and real-data QC must be documented before declaring production-ready; shadow only. User reviews. Only then create dedicated Claude Project trading-agent instructions and attach approved example handoff; not a current deliverable and no claim of automatic Project access. Use manual handoff until supported authorized integration is proven. Continue n=30/50/100 governance and paper validation.

## Reference context
- AITA Expected Value % Framework: EV per risk dollar, uncertainty, time-split validation, CLV and risk governance.
- AITA Sports Economics Model: independent forecasting, multi-book pricing, audit loop.
- AITA Sports Model Agents 2026 Investor Guideline: Python model authority, frozen handoff, trading/risk/audit separation, immutable lineage and paper before capital.
- `docs/SOURCE_ODDMAKING_REQUIREMENTS.txt`: original user-provided professional oddsmaking requirements, retained for provenance; illustrative numbers are not fitted results. If any reference conflicts with current approved scope, use current scope and document conflict for owner.
