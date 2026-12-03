# AITA ATGS — Audit & Calibration | <LANE> <DATE> <RUN_ID>
- Revision / correction_of / reason / timestamp:
- Model, config, schema, policy, stage, source kind and source hashes:
- Forecast freeze and odds export / close provenance:
- Scope, fixtures, forecasts, priced forecasts, quote count, unique decisions, missingness:
- Governance, canonical protocol version or pending, lane status, live capital $0:

## 1. Original boards and frozen decisions
Attach IDs and reference original tables. Record early/late separately; preserve source vs desk decisions.
## 2. Official results and forecast grades
All forecasts: forecast_id, lane, fixture_id, player_id, run_id, stage, p_model, probability_source, p_low/high, outcome, actual_minutes, participated, goals_regulation, result_source, retrieved_at, Brier, logloss, pending reason.
## 3. Quote / decision and settlement audit
Decision_id, forecast_id, snapshot_id, bookmaker, rules_id, entry odds/time, EV/low EV, source/desk decision, prospective paper entry ID if any, settlement, stake, P&L (null if no paper ticket), reason, source.
## 4. Closing-line evidence
Entry snapshot, close snapshot, actual kickoff, quote/capture UTC, exact identity/rules, quality, close odds, CLV%, implied move pp, coverage, missing reason, evidence. Cross-book proxies separate.
## 5. Separate board grades
All forecasts, top5/10/20, raw EV diagnostics, qualified paper, passes, each n and definition; no pooling across phases/books.
## 6. Calibration and risk
Brier/log loss/reliability, matched market baseline, EV bins, CLV mean/median/positive share/coverage, paper ROI denominator, drawdown, uncertainty and match clustering; null if unsupported.
## 7. Research hypotheses and source defects
Replacement starter, penalty, role, team total, established-scorer comparator (predeclared cohorts). Evidence and engineering tickets, no model changes.
## 8. Review gates and owner actions
30/50/100 counts by lane/strategy/version; pending blockers, no automatic promotion. Source list and revision history. Original artifacts immutable; export status and Odds Room operational status.
