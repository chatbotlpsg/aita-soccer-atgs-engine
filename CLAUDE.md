# Claude Code — AITA Soccer ATGS Engine V2.1

## Authority and assignment
Build the proprietary, reproducible anytime-goalscorer (ATGS) Python pipeline in this existing repository. This is an engineering handoff, not a working model or permission to wager. Start by reading every `docs/AITA_ATGS_*.md` file, inspecting the current repository, and checking the active interpreter, Git status, existing files and tests. Do not overwrite unrelated work. Work incrementally, report evidence and blockers, and commit only after tests pass and the owner approves the intended changes. Do not publish the repository or push without the owner's authorization.

- Local target: `C:\Python\aita-soccer-atgs-engine`; Git Bash `/c/Python/aita-soccer-atgs-engine`; Python 3.12.9; virtual environment `virt`.
- One Python engine, five lanes: LALIGA, UCL, EPL, BUNDESLIGA, LIGUE1. No Serie A or other competition without owner approval. No Muse dependency.
- Python owns model probability, fair odds, EV, deterministic risk, and machine-readable grading. The existing AITA Odds API Agent owns odds and keys. Claude Code implements engineering, tests and persistent scheduling. The separate Claude Project trading agent is created only after the pipeline passes acceptance tests.
- Shadow only. No sportsbook login, wager, order placement, live execution module, credentials for execution, or real-money allocation. $0 live exposure. Fail closed on invalid data or configuration; refuse any non-shadow runtime mode.
- Forecast first, odds second. Freeze each independent forecast before reading the corresponding player market. Keep market-assisted strategies separately labelled and evaluated; never overwrite frozen probabilities.
- No fabricated data, prices, outcomes, coefficients or lineup intelligence. Use public/authorized inputs with timestamped provenance; mark unavailable fields. Protect secrets, private data, and audit history. Do not request or use improperly obtained nonpublic information.
- Use `America/Chicago` for slate reports, UTC for storage and joins. Use fixed seeds and versioned model/config/data hashes. Default joint simulation capacity 500,000, analytical baseline where appropriate.
- Existing governance: Master Audit Protocol V2.0 (obtain canonical copy from owner if missing); n=30/50/100 review gates, confirmed starters, grade every printed row, CLV is process not profit. Proposed settings in handoff are not validated or user-approved as permanent thresholds.

## First assignment
1. Inventory current repository and existing `virt` without recreating it. Confirm Git status and dependency versions; add `.gitignore` protections before staging secrets or data. Verify existing remote is private through owner/authorized access; never expose tokens.
2. Read the master spec and produce a brief implementation plan with data-provider and Odds API adapter discovery. No guessed endpoint credentials or schemas.
3. Implement typed schemas, deterministic pure math, a synthetic fixture end-to-end test, and immutable handoff format. Then implement historical data ingestion, walk-forward models, and actual feed adapters.
4. Prove one complete real-data shadow row from forecast to close and official settlement before broad activation; keep blocked lanes visibly blocked.
5. Generate the production-readiness report and a separate trading-agent instructions draft only after pipeline tests. No assumption that a Claude Project can be programmatically invoked; manual handoff is acceptable until an authorized supported interface is confirmed.

Read `docs/AITA_ATGS_BUILD_ROADMAP.md` for exact milestones and definition of done. All implementation choices and unresolved dependencies must be recorded.
