# AITA ATGS V2.1 — Probability and oddsmaking specification

## 1. Required feature matrix
Implement typed feature families, with availability flags, source, timestamps, window definitions, shrinkage and as-of cutoff. No arbitrary coefficient presented as a trained model. Features are research candidates, not guaranteed predictors; validate via time-split ablation.

| Family | Inputs |
|---|---|
| Player scoring ability | goals/90, xG/90, non-penalty xG/90, finishing residual with shrinkage, shots/90, shots on target, box attempts, xG/shot, big chances, shot locations |
| Recent form | last 3/5/10 appearances goals and npxG, scoring streak in appearances, last 5/10 shots and big chances, starts/minutes, goals minus xG, current/prior season, opponent-adjusted history |
| Team attack | team npxG, goals, attacking efficiency, lineup creation, home/away and opponent quality |
| Opposition defense (DSI) | npxGA/90, conceded goals/shots/big chances, xGA/shot, clean sheets, venue splits, last 5/10 xGA, starting defender availability, set-piece/transition xGA, schedule strength |
| Goalkeeper | availability, post-shot xG minus goals conceded (where supported), goals prevented, shrinkage and replacement uncertainty |
| Availability | confirmed lineup, start probability, minute distribution, substitutions, fitness, injuries and suspensions, rest/travel/fixture congestion |
| Role | striker, false nine, winger, attacking midfield, formation, central/wide/aerial/transition matchup, teammates and competing scorers, creative players |
| Penalties | award rate, first/backup takers, on-pitch overlap, conversion, uncertainty |
| Context | home/away, competition strength, qualification/match importance, weather/pitch if material, head-to-head only with adequate shrinkage |
| Market layer only | multi-book consensus, odds movement, team-total movement, opening/late/close; no independent model contamination |

DSI is a dedicated module; higher means stronger defense. Optional display scale 0–100 (proposed categories 85–100 elite, 70–84 strong, 50–69 average, 30–49 weak, 0–29 very weak); learn scale/cutoffs or keep display descriptive. Do not hardcode these categories as model adjustments. Distinguish shot quality already embedded in vendor xG from additional defensible signals. Avoid correlated duplicate adjustments for defense, keeper, lineup or home advantage.

## 2. Mathematical baseline
For match scenario z, estimate team non-penalty scoring expectation:
`log(lambda_team_np(z)) = mu_league + attack_team - defense_opponent + home_effect + beta^T X(z)`.
Fit coefficients on historical data only; use regularization/partial pooling, identifiable attack and defense ratings, opponent adjustment, and competition-specific baseline. Positive defense means stronger defense and decreases expected goals. UCL cross-league effects need validated ratings, not raw domestic xG comparisons. Team non-penalty goals exclude own goals or handle own-goal residual explicitly.

Allocate team non-penalty goals via player shares `s_i(z)`, derived from role, opponent-adjusted npxG, minutes and chance creation. `lambda_i_np(z) = lambda_team_np(z) * s_i(z)`; shares nonnegative and total <=1 with residual for other eligible players. Inactive players receive zero; use on-pitch allocation across time intervals and ensure no double counting. Do not multiply minutes twice if embedded in shares. Simple direct baseline `npxG_per90 * minutes/90` serves as an independent comparison, not a second multiplier on team share.

Penalty expectation: `lambda_i_pk(z) = expected_team_penalty_attempts(z) * taker_share_i(z) * conversion_i(z)`. Share conditional on actual on-pitch availability; penalty attempts distributed coherently across players, conversion bounded [0,1]. Remove penalties from non-penalty input; no double counting.

Total `lambda_i = lambda_i_np + lambda_i_pk`. Conditional Poisson baseline `P(score >=1 | z) = -expm1(-lambda_i(z))`. For random minutes/lineup integrate `P(score>=1) = sum_z w_z P(score>=1 | z)` or Monte Carlo average; do not plug mean lambda into nonlinear expression. For explicit penalty events, simulate Bernoulli attempts/conversions or use the documented Poisson approximation, not both. Distinguish unconditional scoring probability from conditional probability given participation for book rules. For no participation scenarios score probability =0. Confirmed starters can still have minutes uncertainty.

If needed, test overdispersion/negative binomial, match-state simulation, or calibrated hierarchical alternatives against simple Poisson. Scoring probabilities not mutually exclusive across players; do not normalize to 1. Calibrate out-of-sample (e.g. regularized logistic calibration; isotonic only with sufficient data), record raw and calibrated p, uncertainty and fit lineage. Joint simulation must maintain player goals coherent with team totals, penalties and correlated game states; track own goals/residual. Compare analytic and simulation values under identical simple assumptions.

## 3. Public pre-match intelligence
Official club/competition lineups, announcements, press conferences, licensed/public data and credible timestamped reporting only. Record claim, source URL/id, publication/observation time, verification status, affected feature, old/new values, expiry and conflict resolution. No fabricated or improperly obtained nonpublic information. Starter absent -> redistribute minutes and shares; penalty taker absent -> reassign; center-back/keeper absent -> reevaluate defense; creative teammate or positional change -> update role/team output; rotation or congestion -> update minutes; return from injury -> uncertainty. Unconfirmed rumors are not confirmed inputs. If conflicting or missing required lineup/role data, watch/pass. Preserve previous frozen forecast and issue new snapshot.

## 4. Form and defense discipline
Report raw streak and underlying xG separately; regression-to-mean, schedule strength and minutes are mandatory. Test whether streak adds predictive power after npxG and shots, do not assume hot-hand persistence or automatic rebound. DSI must be opponent adjusted; current vs long-run defense, keeper and injuries are distinct where data supports. Use as-of historical rosters, not present-day transfers. Advanced features may require licensed sources; no synthetic production replacement.

## 5. Simulation and uncertainty
Default capacity 500,000 seeded draws when joint/scenario model warrants; analytic computation for simple Poisson. Simulate correlated team goals, starting status/minutes, role share, defensive/keeper uncertainty, penalties, game state, finishing and joint player outcomes. Record seed, RNG version, n_draws, Monte Carlo SE separately from parameter uncertainty. Use scenario distributions/bootstraps or credible intervals for model uncertainty; 500k draws do not eliminate model error. Test deterministic repeatability, zero/min/max limits, monotonic simple cases and conservation of team/player counts. Do not force full simulation when exact analytic answer suffices.

## 6. Pricing and validation
For decimal odds d>1, break-even q=1/d; fair decimal=1/p (for p>0); fair American=100*(1-p)/p for p<=0.5, else -100*p/(1-p). Boundaries p=0 or 1 need explicit representation, not divide by zero. American +a -> d=1+a/100; -a -> d=1+100/a (a>=100). If all outcomes actionable, EV=100*(p*d-1). If possible void, use 100*(P(win)*(d-1)-P(loss)), with P(win)+P(loss)+P(void)=1; conditional EV among actionable bets is separate. For uncertainty report conservative EV using justified lower probability or scenario bounds, not an invented confidence value. Fair odds for voidable market are conditional on action. Fees/friction if applicable explicitly separate. See audit spec for thresholds.

Walk-forward chronological folds, fit only pre-cutoff features, reserve untouched test, calibrate without leakage. Compare A (xG/minutes), B (+ team attack/defense), C (+ form), D (+ keeper/lineups), E (+ tactics/penalties), full validated model; report Brier/log loss with paired market benchmark on same eligible cohort, calibration bins and uncertainty. Compare by lane, odds bucket, starter/role and signal. Train separately or partially pool where appropriate; no random row split across matches. Model outputs carry all feature availability and adjustments for traceability.
