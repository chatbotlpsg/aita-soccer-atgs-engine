# aita-soccer-atgs-engine
Proprietary AITA European soccer anytime-goalscorer (ATGS) probability engine V2.1: opponent defensive
strength, goalkeeper ratings, player form, xG, minutes, penalties, Monte Carlo simulation, EV pricing,
CLV tracking and audit-driven calibration across five competition lanes (LALIGA, UCL, EPL, BUNDESLIGA, LIGUE1).

**Status: engineering build, SHADOW ONLY, $0 live exposure. Every lane is BLOCKED** until real data feeds,
the AITA Odds API Agent export format and book settlement rules are verified (see
[docs/ENGINEERING_JOURNAL.md](docs/ENGINEERING_JOURNAL.md)). No output of this repository is a wager
recommendation, and no part of it can place a bet.

## Install (existing `virt`, Python 3.12.9)
```powershell
virt\Scripts\python.exe -m pip install -r requirements-dev.txt
virt\Scripts\python.exe -m pip install -e . --no-deps
virt\Scripts\python.exe -m pip check
```

## Verify
```powershell
virt\Scripts\python.exe -m pytest -q
virt\Scripts\python.exe -m ruff check src tests scripts
virt\Scripts\python.exe scripts\secret_scan.py
virt\Scripts\python.exe -m aita_atgs.cli doctor
```

## Commands (`python -m aita_atgs.cli ...`)
| Command | Purpose |
|---|---|
| `doctor` | Environment, config hash, lane blockers, unverified dependencies, protected paths tracked by Git |
| `synthetic-demo [--n-draws 500000]` | Deterministic SYNTHETIC end-to-end run (forecast, freeze, synthetic quotes, price, decide, handoff ZIP, grade). Output is tagged SYNTHETIC_TEST and every decision is BLOCKED |
| `ingest --matches --appearances [--team-league]` | Validate canonical historical tables, write coverage report (approved lanes only) |
| `statsbomb-convert --root --out --competition-map` | Convert locally downloaded StatsBomb Open Data into canonical tables (no download performed) |
| `backtest --hist-dir [--stage late|early]` | Chronological walk-forward, ablation A–E, per-lane calibration, cluster-bootstrap comparisons |
| `forecast --hist-dir --fixtures --lane --stage [--intel]` | Fit as-of models, forecast, freeze and hash (never reads odds) |
| `price --run-id --odds-export --crosswalk --lane` | Verify freeze, then read the Odds API Agent export (refused until mapping verified), price, decide |
| `handoff --run-id --lane --stage` / `verify-handoff --zip` | Immutable trading-agent ZIP with manifest + checksums |

## Architecture (src/aita_atgs)
`historical` (data contract) → `team_strength` (fitted attack/defense Poisson model, cross-league UCL
linkage) · `defense_strength` (DSI) · `goalkeeper_model` (shrunk goals-prevented, fitted conversion effect) ·
`player_scoring` (EB-shrunk on-pitch npxG share) · `recent_form` · `minutes_model` · `penalty_model` ·
`tactical_matchup` · `lineup_intelligence` · `competition_strength` → `monte_carlo` (scenario-integrated
analytic baseline + seeded 500k joint simulation) → `calibration` / `backtest` → `fair_odds` · `ev_engine` ·
`odds_adapter` · `risk_engine` · `clv_tracker` · `audit_engine` · `ledger` · `handoff_builder` · `workflow` · `cli`.

Specifications: `docs/AITA_ATGS_*.md`. Owner manages all Git operations.
