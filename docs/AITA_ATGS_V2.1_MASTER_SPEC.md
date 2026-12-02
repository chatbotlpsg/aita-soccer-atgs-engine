# AITA ATGS V2.1 — Master engineering specification
**Status:** approved design scope; implementation and validation pending. December 2, 2026.

## Mission
Manufacture reproducible independent player scoring probabilities for European men's senior first-team soccer, compare against valid anytime-goalscorer quotes, and test whether the process adds value over the market. No performance claim from scouting alone. The reported Nov 25 scouting record (eight named scorers, 7–2 appearances, 6–2 first-match, 10 goals) has inconsistent denominators and no prices; reconcile official appearances, teams, matches and outcomes before using it, and never count it as priced evidence. Dec 1 reports eight books and Yamal −135 vs +130; these are unverified historical reports, not fixtures or actionable prices. Validate market identity, rules, and availability before accepting. No guaranteed edge.

## Scope
| Competition | Lane | Activation |
|---|---|---|
| La Liga | LALIGA | Verify feeds and data |
| UEFA Champions League | UCL | Verify feeds and data |
| English Premier League | EPL | Verify key, market and data coverage |
| German Bundesliga | BUNDESLIGA | Verify key, market and data coverage |
| French Ligue 1 | LIGUE1 | Verify key, market and data coverage |

One private repo, one Python engine, five configurable lanes, one dedicated Claude Trading Agent later. Exclude Serie A, cups and other leagues; historical training data outside coverage only if authorized and explicitly tagged (UCL opponent ratings may require cross-league data). All five are approved research scope, not proof of enabled feeds. Existing keys only where authorized; no key borrowing or purchases by default. December 8–9 UCL is a planning target, subject to verified fixtures and readiness. No forced entry quotas.

## Responsibilities
Claude Code builds and maintains the repository, scheduling, CI, monitoring, and tested software. Python owns inputs, probability, EV math, risk gates, handoff and audit computations. AITA Odds API Agent owns keys, quote acquisition and closing snapshots. Separate Claude Project trading agent reads handoff, audits evidence and recommends paper decisions within deterministic gates; it cannot invent probabilities, edit old records, or authorize live trades. No Muse integration, reporting, or runtime dependency. Persistent execution should be via approved scheduler (Windows Task Scheduler or GitHub Actions with appropriate runner/data access); no dependence on an open Claude Code chat. Store secrets in approved secret stores, not artifacts or console logs.

## Workflow
Early A: identify official fixtures, gather timestamped non-market player/team data, model minutes, freeze and hash forecasts. Early B: attach eligible odds, calculate EV, log candidate and pass rows; early unconfirmed lineups are watch-only. Late A: ingest confirmed lineups and public updates, independently refresh/freeze model with new versioned snapshot. Late B: attach fresh quotes, apply paper-entry policy and log decisions. Pre-kickoff close: separate collection; final eligible quote only with quality tags. Post-match: official outcomes, book-specific settlement, grading, CLV, Brier/log loss, paper ROI, calibration, lane and signal reports. Engineering changes use new version, no retrospective rewrite.

## Proposed repository layout
```
CLAUDE.md
README.md
pyproject.toml / requirements.txt
config/competitions.yaml
config/model.yaml
config/risk.yaml
src/aita_atgs/
  team_strength.py, defense_strength.py, goalkeeper_model.py
  player_scoring.py, recent_form.py, minutes_model.py, penalty_model.py
  tactical_matchup.py, lineup_intelligence.py, competition_strength.py
  monte_carlo.py, calibration.py, fair_odds.py
  odds_adapter.py, ev_engine.py, risk_engine.py, clv_tracker.py
  audit_engine.py, handoff_builder.py
  schemas.py, cli.py
scripts/
tests/
data/{raw,processed,odds,audit}/
handoff/
logs/
.github/workflows/
docs/
```
Adapt to existing layout; do not create competing package structures. Data, local credentials, generated handoffs and logs excluded from Git. Preserve `.env.example` without credentials. Use pinned dependencies after confirming compatibility, `python -m pip check`, pytest and lint. Suggested packages numpy, pandas, scipy, scikit-learn, pydantic, requests, python-dotenv, PyYAML, tenacity, tzdata, pytest, ruff; not an assertion of installed packages.

## Required inputs and outputs
Player IDs and team membership as-of kickoff; fixture IDs, competition, season, kickoff UTC, status; historical event/appearance data, xG/npxG, shots, goals, minutes, penalties; team attack/defense, xGA, opposing keeper, lineups, role/formation, suspensions, rest, travel and public intelligence. Record source, retrieved_at, known_at, effective_at, quality, license/permission, raw hash. Required core inputs missing = blocked; optional unsupported metrics explicitly unavailable, only validated fallback permitted. See model spec for details. Fixture/game identity crosswalks must handle transfers, accents and namesakes, never blindly fuzzy-match.

Handoff ZIP contains manifest, immutable independent forecast(s), model/config/data lineage and checksums, separate quote snapshots, pricing board, decisions/flags, evidence and audit status. No secrets. Agent consumes machine-readable artifacts, not screenshots or narrative as authoritative numerical inputs. All runs have unique IDs and idempotency keys. See audit and adapter specs.

## Research hypotheses (separately tagged, not proven)
ATGS-01 replacement starter / minutes changes; ATGS-02 penalty reassignment; ATGS-03 attacking position change; ATGS-04 team-total movement versus scorer quotes (market-derived overlay, not independent forecast feature); ATGS-00 established scorers comparison cohort, not presumed perfectly priced. Allow multiple tags but report overlap and avoid counting duplicated rows as independent evidence. Test model-driven vs price-shopping-only benchmark where possible.

## Project constraints
Shadow only; no live wagering or real funds. Record all forecasted players and passes, not just selected candidates. No fabricated data or post-kickoff lookahead. Human approval required for changes to scope, risk policy, paid data, key allocation, and model promotion. Master Audit Protocol V2.0 canonical document is not in this handoff; get it from owner and resolve conflicts explicitly before production. See roadmap for acceptance gates.
