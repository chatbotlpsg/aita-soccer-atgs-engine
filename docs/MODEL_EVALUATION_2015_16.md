# AITA ATGS — First real-data walk-forward evaluation (StatsBomb Open Data 2015/16)

**Date:** 2026-12-02 · **Status:** research evidence only · shadow mode · no market benchmark · not a performance claim.

## Data
| Item | Value |
|---|---|
| Source | StatsBomb Open Data (github.com/statsbomb/open-data), streamed; per-match raw SHA-256 in `data/historical/statsbomb_2015_16/conversion_report.json` |
| Coverage | EPL 380, La Liga 380, Ligue 1 377 matches (2015/16); 31,498 appearances |
| Integrity | 0 download failures; all regulation scores reconcile with official scores; data contract validation passed |
| Not covered | Bundesliga (34 matches only in source), UCL (1 match), any other season |
| Unavailable fields | PSxG / keeper shot-stopping (goalkeeper model off), shots on target, big chances, set-piece / transition xGA |
| Flags | `KICKOFF_TZ_UNVERIFIED` on all matches (date-level ordering unaffected) |
| Licence | StatsBomb Open Data user agreement — **owner confirmation still required** |

## Protocol
Chronological walk-forward, late stage (forecast universe = confirmed outfield starters; minutes still uncertain),
first cutoff 90 days after season start, 28-day folds, 7 folds; final fold = untouched holdout. Every fold
refits all components on data strictly before its cutoff; calibrators use earlier folds only. Analytic
scenario-integrated probabilities (identical to MC under the same assumptions). Match-cluster bootstrap, 500 reps.
Target: player scores ≥1 goal in regulation (incl. penalties). Rows 16,130 (807 matches); base rate 10.0%.

## Ablation results (Brier, lower is better)
| Variant | Dev raw | Dev cal | Holdout raw | Holdout cal |
|---|---|---|---|---|
| A npxG/90 × minutes | 0.08135 | 0.08248 | 0.08390 | 0.08575 |
| B + team attack/defense × share | 0.07960 | 0.07946 | 0.08241 | 0.08190 |
| C + form/streak covariates | — (= B raw) | 0.07979 | — | 0.08187 |
| D + goalkeeper | identical to C (no PSxG in source) | | | |
| E + penalties + role | **0.07935** | 0.07962 | **0.08145** | 0.08142 |

Paired differences (positive = second model better, 95% CI):
* B vs A (calibrated): dev +0.0030 [0.0022, 0.0038]; holdout +0.0038 [0.0020, 0.0058] → **team strength + share model clearly beats the direct xG×minutes baseline.**
* E vs B (raw): dev +0.00025 [0.00001, 0.00049]; holdout +0.00096 [0.00031, 0.00163]; holdout log loss +0.0030 [0.0006, 0.0056] → **penalty pathway adds value.**
* C vs B (form/streak): dev −0.00034 [−0.00063, −0.00003]; holdout +0.00003 [−0.00053, +0.00061] → **no evidence that recent scoring form / streaks add value beyond npxG, minutes and team context; slight harm in development. Keep out of the model.**
* E with plain logistic calibration vs raw E: dev 0.0000 [−0.00014, 0.00014]; holdout +0.00026 [−0.00009, 0.00066] → neutral; raw E is already well calibrated (ECE 0.6% dev, 0.7% holdout).

Raw E reliability (all rows): predicted 4.3% → observed 3.9%; 14.3% → 15.3%; 24.2% → 23.7%; 34.3% → 35.8%;
44.1% → 47.7% (n=241); 53.2% → 61.8% (n=55) — mild under-prediction in the thin top tail.

## Interpretation and limits
* Best validated configuration on this data: **E (team model × on-pitch share × minutes + penalties), no form covariates**, optional plain calibration.
* One season, in-season training only (first folds have ~90 days of history); no prior-season carry-over.
* **No historical player-market prices → no comparison with the market, no EV or CLV evidence.** This shows forecasting skill relative to simpler internal baselines only, not betting value.
* Goalkeeper, tactical-vulnerability and big-chance features could not be tested (fields unavailable).
* 2015/16 is ten seasons old; current-season behaviour must be re-validated on current licensed data before any lane activation.
* Hyperparameters (shrinkage, ridge, half-life) were config defaults, not tuned; tuning must use development folds only.
