# Model E — historical research champion (frozen, NOT promoted)

**Date frozen:** 2026-12-02 · **Record:** `config/champion.yaml` (`RESEARCH_CHAMPION_NOT_PROMOTED`) ·
shadow only · $0 live capital · all lanes BLOCKED.

## Definition
`P(score ≥ 1) = Σ_z w_z · (1 − exp(−λ_player(z)))`, integrated over expected-minutes scenarios z and, exactly, over
penalty-taker priority scenarios (up to 3 higher-priority takers), where

* team non-penalty expectation λ_team = exp(μ_comp + H + A_team − D_opp [+ league offsets cross-league]) from a
  ridge-pooled, time-decayed quasi-Poisson team model on npxG;
* λ_player = λ_team × empirical-Bayes on-pitch npxG share × minutes/90 (+ explicit penalty pathway: team attempt rate ×
  taker priority × taker conversion);
* opponent goalkeeper conversion multiplier **only when shot-stopping (PSxG) data exist** (`feature_flags.goalkeeper_adjustment`);
  absent in the 2015/16 source, so the evaluated champion ran without it;
* optional plain lane-pooled logistic calibration with **no covariates** (`pc_Eplain`).

## What is disabled (research features only)
| Feature | Status | Why |
|---|---|---|
| Recent scoring form / streaks | computed, reported, ablated; **no probability adjustment** (`feature_flags.form_adjustment: false`) | C vs B development −0.00034 Brier, CI below 0; holdout neutral |
| Tactical role covariates | computed, reported, ablated; **no probability adjustment** (`feature_flags.tactical_adjustment: false`) | not separately validated |

`assert_feature_flags` (called by `fit_bundle`) refuses any configuration that switches either adjustment on, so they
cannot be enabled silently.

## Evidence base and its limits
* StatsBomb Open Data 2015/16, EPL / La Liga / Ligue 1, late stage, 16,130 rows, 807 matches (`docs/MODEL_EVALUATION_2015_16.md`).
* Holdout fold 6 (2016-04-21 → 2016-05-19) has been examined and Model E was chosen after seeing it. It is registered as
  **CONSUMED** in `config/holdout_registry.yaml`; any backtest that overlaps it is labelled `descriptive_only` with a
  `HOLDOUT_ALREADY_CONSUMED` warning. It may not be used again for selection, tuning or promotion.
* Data licence **UNRESOLVED** (`config/data_licences.yaml`). Every bundle fitted on this source carries
  `LICENCE_UNRESOLVED:statsbomb_open_data`, which is a critical risk flag (decision forced to non-eligible) and is written
  into the handoff warnings.
* Single, ten-year-old season; no prior-season carry-over; no market prices → no EV / CLV evidence.

## Preserved artifacts
`data/archive/statsbomb_2015_16_model_e/` (gitignored, local): backtest rows and report (20261202T225539Z), conversion
report with per-match raw SHA-256, the evaluation document, `LICENCE_STATUS.md`, `SHA256SUMS`.

## Promotion requirements (none met yet)
1. Licensed modern data (2024/25+) with written permission for storage and commercial model training.
2. Fresh, untouched chronological holdout per competition; per-competition calibration slope/intercept and reliability.
3. Clean feature-timing (leakage) audit on the modern data.
4. Market benchmark on identical players / fixtures / timestamps / settlement (`docs/HISTORICAL_ATGS_ODDS_COVERAGE.md`).
5. Owner approval and Master Audit Protocol n=30/50/100 review gates in shadow.
