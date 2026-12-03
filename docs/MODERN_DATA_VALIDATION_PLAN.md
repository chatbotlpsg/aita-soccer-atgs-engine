# Modern data and market validation plan (Phase 4)

**Date:** 2026-12-02 · shadow only · $0 live capital · zero Muse · all five lanes **BLOCKED**.

## 1. Descriptive re-analysis of 2015/16 — already examined, NO tuning
The 2015/16 holdout (fold 6) was consumed when Model E was chosen. The runs below use the new Phase 4 validation
harness on the same data **only to describe** the champion's behaviour. Nothing here was used to change the model, and
the reports carry `descriptive_only: true` and `HOLDOUT_ALREADY_CONSUMED`.

Runs: `reports/generated/backtest_report_20261202T233416Z.json` (late, confirmed starters) and
`…T234031Z.json` (early, projected squads). 7 folds, first cutoff 90 days after season start, 28-day folds. Raw = `p_E`;
calibrated = `pc_Eplain` (lane-pooled logistic, no covariates, earlier folds only).

### 1a. Confirmed-starter (late) validation — 16,130 rows, 807 matches
| Segment / lane | n | Brier raw | Brier cal | Log loss raw | Slope raw | Intercept raw | CITL raw |
|---|---|---|---|---|---|---|---|
| Development, all | 13,670 | 0.07935 | 0.07936 | 0.2767 | 1.039 | 0.071 | 0.000 |
| Holdout, all (consumed) | 2,460 | 0.08145 | 0.08119 | 0.2814 | 1.102 | 0.221 | 0.039 |
| All folds — EPL | 5,390 | 0.08241 | 0.08245 | 0.2872 | 0.947 | −0.127 | −0.029 |
| All folds — LALIGA | 5,600 | 0.07844 | 0.07842 | 0.2722 | 1.122 | 0.198 | −0.014 |
| All folds — LIGUE1 | 5,140 | 0.07815 | 0.07801 | 0.2728 | 1.081 | 0.226 | 0.070 |

Slope > 1 means raw probabilities are slightly *under-dispersed*: too cautious at the extremes. It shows in La Liga and
Ligue 1, not EPL.

**High-probability players (all folds, late):**
| Segment | Raw: n / mean p / observed | Calibrated: n / mean p / observed |
|---|---|---|
| p ≥ 0.30 | 878 / 0.383 / 0.409 | 913 / 0.395 / 0.402 |
| p ≥ 0.45 | 140 / 0.498 / 0.543 | 199 / 0.517 / 0.533 |

The raw model under-predicts the top tail, which matches the earlier finding. Plain calibration removes most of the gap
at these sample sizes. Holdout cells are small: n = 29 raw and 33 calibrated at p ≥ 0.45.

**Component increments, all folds, late.** Each value is the Brier of the ablated model minus the full champion, so a
positive value means the component helps. 95 % match-clustered bootstrap CIs. These are counterfactual removals inside
each fold's fitted model, not refits.
| Component removed | Pooled | EPL | LALIGA | LIGUE1 |
|---|---|---|---|---|
| Attacking strength (A_team = 0) | **+0.00094** [+0.00058, +0.00133] | +0.00043 [−0.00002, +0.00099] | **+0.00159** | **+0.00077** |
| Defensive strength (D_opp = 0) | **+0.00028** [+0.00004, +0.00051] | +0.00023 (CI spans 0) | +0.00032 (spans 0) | +0.00030 (spans 0) |
| Individual scoring share → role mean | **+0.00069** [+0.00039, +0.00099] | +0.00012 (spans 0) | **+0.00131** | **+0.00060** |
| Penalty pathway | **+0.00036** [+0.00012, +0.00057] | +0.00020 (spans 0) | +0.00026 (spans 0) | **+0.00063** |
| Tactical role covariates (calibrated, E-role vs E-plain) | −0.00001 [−0.00028, +0.00024] | ≈0 | ≈0 | ≈0 |
| Form covariates (calibrated, E-form vs E-plain) | −0.00025 [−0.00060, +0.00008] | ≈0 | ≈0 | ≈0 |

### 1b. Projected-lineup (early) validation — 33,434 rows (recent-appearance squads)
| Segment | n | Brier raw | Brier cal | Slope raw | Intercept raw | Mean p / observed |
|---|---|---|---|---|---|---|
| Development | 28,391 | 0.04595 | 0.04592 | 1.105 | 0.270 | 0.0525 / 0.0533 |
| Holdout (consumed) | 5,043 | 0.04978 | 0.04949 | 1.142 | 0.432 | 0.0543 / 0.0589 |

* The universe includes players who did not play, settled as "no goal" with no void. Brier is therefore not comparable
  with the late stage; compare models within a stage only.
* High tail, all folds: raw p ≥ 0.30 n = 377, mean 0.361 vs observed 0.446. Calibrated: 553, mean 0.393 vs 0.405.
  Projected-stage under-prediction at the top is larger than in the late stage.
* Increments (all folds): attack +0.00037, defense +0.00016, share +0.00026 and penalties +0.00023, all CIs above 0.
  Form −0.00035 (CI below 0, harmful) and tactical role −0.00006 (CI below 0, harmful), so both stay disabled.

### 1c. Feature-timing (leakage) audit
* **Method:** `aita_atgs.cli leakage-audit` scrambles every numeric outcome and performance field on or after the audited
  fold's cutoff: goals, xG, minutes, penalties and shots, in both matches and appearances. It keeps the schedule,
  starters, positions and goalkeeper designation, because those are known before kickoff from a confirmed lineup. It
  then re-runs the walk-forward.
* **Real data (late, fold 1, cutoff 2015-12-03):** 708 future matches scrambled and 545 home-goal values changed. The
  maximum absolute change in p_A, p_B, p_D, p_E, every ablation and p_participate was **0.0** over 2,380 rows → **PASSED**.
* A synthetic-fixture test enforces the same audit in CI (`tests/test_phase4_governance.py`).
* **Fixed in this phase:** the projected-stage goalkeeper exclusion used goalkeeper flags from the whole data set,
  including future matches. It now uses only pre-cutoff history. The late stage uses the confirmed lineup's own
  designation.
* **Timing assumptions still to verify on modern data:**
  1. Confirmed XI and positions must be timestamped before the forecast freeze. StatsBomb lineups carry no publication
     time.
  2. Tactical positions are those of the starting lineup, not in-match positions.
  3. Penalty taker order comes from pre-cutoff history only.
  4. Expected minutes come from pre-cutoff appearances only (confirmed by the audit).
  5. Injuries and suspensions need as-of history: a provider's current sidelined list must not be joined to past
     fixtures.

## 2. Modern data validation (to run once licensed data exist)
1. **Data:** 2024/25 + 2025/26 for EPL, LALIGA, BUNDESLIGA, LIGUE1 and UCL from a source with written commercial
   training permission (`docs/FOOTBALL_DATA_PROVIDER_COMPARISON.md`). Register it in `config/data_licences.yaml` as
   `CONFIRMED` only on receipt of that permission.
2. **Pre-registration:** before looking at outcomes, fix the champion (config/champion.yaml), the hyperparameters and
   the holdout: the final 20 % of folds per competition, plus 2025/26 matchdays after a fixed date. Record the holdout
   in `config/holdout_registry.yaml` as `RESERVED`. Opening it changes the status to `CONSUMED`.
3. **Development:** walk-forward with prior-season carry-over. Any hyperparameter search uses development folds only.
4. **Per competition:** n, Brier, log loss, slope, intercept, CITL, reliability buckets, high-probability segments
   (≥ 0.30, ≥ 0.45), and clustered paired CIs against the frozen champion. The `champion_report` harness produces all of
   these.
5. **Stages:** confirmed-starter and projected-lineup are reported separately, never pooled. The projected stage adds
   minutes-uncertainty and non-participation diagnostics.
6. **Incremental features** (each needs its own evidence before it can affect probabilities):
   - goalkeeper xGOT or goals prevented;
   - big chances (only if a source provides them);
   - injuries and suspensions (as-of);
   - tactical matchup.

   Each is tested as a pre-registered ablation on development folds.
7. **Leakage audit:** run `leakage-audit` on every new data source and stage.

## 3. Market comparison (once modern data and historical prices exist)
* Identical rows only: same player, fixture and settlement rules. The model forecast must be frozen before the odds
  snapshot used for the comparison.
* **Benchmark labels:**
  - `DEVIGGED_YES_NO`: the same book offers both sides.
  - `YES_ONLY_IMPLIED (includes margin)`: no NO price, so no fair market probability exists. The benchmark is labelled
    as such.

  YES prices are **never normalised to 100 %** across a team's or a match's players.
* Three reports, kept separate:
  1. Forecast accuracy: Brier and log loss against the benchmark, with a clustered paired CI.
  2. Simulated shadow profitability: EV gates from `config/risk.yaml`, flat stake, void rules.
  3. CLV against the close. CLV measures process quality, not profit.
* **Prerequisites:**
  - the Odds API coverage test has been run (`docs/HISTORICAL_ATGS_ODDS_COVERAGE.md`);
  - book settlement rules are verified (`config/book_rules.yaml`);
  - the odds adapter mapping is verified (`config/odds_adapter_mapping.yaml`).

## 4. Lane status
All lanes remain BLOCKED. Each lane needs licensed modern data, a fresh-holdout validation, a passed leakage audit, a
market benchmark, verified book rules, the Master Audit Protocol V2.0 gates, and owner approval.
