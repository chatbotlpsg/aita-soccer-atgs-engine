# Football data provider comparison (Phase 4)

**Date:** 2026-12-02 · **Status:** desk research only · nothing purchased · no trial started · no keys created.
Sources: provider public pricing pages, documentation and terms as published on the research date. Prices and
coverage change; re-verify on the provider's site and in writing before any purchase decision (owner authorisation required).

## 1. Requirement checklist vs Sportmonks (Football API v3)

| ATGS input | Sportmonks endpoint / include | Plan / add-on needed | Notes |
|---|---|---|---|
| Player xG | `/v3/football/expected/lineups`, fixture include `lineups.xGLineup` (type 5304 xG) | xG add-on (Basic or Advanced) on top of a league plan | Player-level xG available |
| Player npxG | — | — | **Not offered at player level** (npxG listed as team-level metric). Must be derived: player xG − penalty xG (needs penalty shot events and the provider's own penalty xG value, which must be read from the data, never assumed) → **gap** |
| Team xG / xGA / npxG | `/v3/football/expected/fixtures`, include `xGFixture` | xG add-on | npxG team-level listed |
| Minutes | fixture include `lineups.details` (stat type 119 MINUTES_PLAYED) | base plan | |
| Lineups and substitutions | includes `lineups`, `events` (substitution events), `formations` | base plan | Confirmed XI timing (how long before kickoff) must be measured empirically |
| Expected / predicted lineups | include `expectedLineups` | listed as Growth+ / add-on | Projected-lineup validation input; licence for model use unconfirmed |
| Penalties / takers | stat types 111 PENALTIES_SCORED, 112 PENALTIES_MISSES, 115 PENALTIES_WON; `events` | base plan | Taker *order* not provided; inferred from history (current engine approach) |
| GK xGOT / goals prevented | xGOT type 5305 (team & player); Expected Goals Prevented type 9686 | xG Advanced likely | Goals-prevented documented at team level; player-keeper attribution must be verified by sample |
| Shots / shots on target | types 42, 86 | base plan | |
| Big chances | — | — | **Not listed** in statistic types → feature stays unavailable |
| Injuries / suspensions | include `sidelined` | base plan | Timestamp / as-of history of sidelined records must be verified for leakage-safe backtests |
| Formations | include `formations` | base plan | |

### Coverage (five lanes)
* xG coverage list includes Champions League (id 2), Premier League (8), Bundesliga (82), Ligue 1 (301), La Liga (564).
* Provider states xG "available from the 2024 season onward"; per-league, per-season completeness is **not guaranteed** and must be
  sampled (fixture-level null rates) before ingestion.
* 2024/25: stated covered (to verify). 2025/26: current season, expected but not stated per league. 2026/27: future; no
  commitment can be assumed.
* Historical depth for base stats is wider, but xG before 2024 is not offered → **a multi-season xG training history is not
  available from Sportmonks alone**.

### Cost and limits (list prices, EUR, excl. VAT)
| Plan | Monthly | Yearly (per month) | Leagues | Rate limit (calls / entity / hour) |
|---|---|---|---|---|
| Free | 0 | 0 | limited | 3,000 |
| Starter | 29 | 24 | 5 | 2,000 |
| Growth | 99 | 79 | 30 | 2,500 |
| Pro | 249 | 199 | 120 | 3,000 |
| Enterprise | custom | custom | all, historical included | 5,000 |

Add-ons: historical data from €29 one-time; xG Basic €19 / €69 / €99 per month (Starter / Growth / Pro); xG Advanced
€199 / €299 / €399; xG & Pressure Index bundle €29 / €24; Premium Odds €129/month; extra leagues from €4. 14-day trial (once).
Includes do not cost extra calls; pagination does; HTTP 429 above the limit.
**Indicative minimum for the five lanes with player xG:** Starter (5 leagues) + xG Basic ≈ €48/month list (yearly ≈ €39) — but
xGOT / goals prevented may require xG Advanced (≈ €199+/month). To be confirmed with Sportmonks sales in writing.

### Licence / commercial model training — **BLOCKER**
* Terms art. 6.3: use of data "permitted only for personal and non-commercial purposes" (general terms).
* Art. 6.2: storing data requires written consent; no redistribution via APIs or MCP. Art. 5.4: no reselling. Art. 5.6: single domain.
* Art. 2.3: subscription-specific terms prevail over the general terms.
* Machine-learning / model training is not addressed explicitly.
* **Required before purchase:** written confirmation from Sportmonks that (a) storing historical data locally, (b) training and
  operating a proprietary probability model, and (c) commercial use of derived probabilities are permitted on the chosen plan.
  Status recorded as `UNRESOLVED` in `config/data_licences.yaml`.

## 2. StatsBomb

| Item | Open Data (currently used) | Commercial StatsBomb (Hudl) |
|---|---|---|
| Coverage | 2015/16 EPL, La Liga, Ligue 1 (+ partial others); no current seasons | Current seasons, all five lanes (sales-confirmed) |
| Fields | Event-level xG, positions, lineups, subs, penalties; no PSxG in the converted set | Full event data incl. shot-stopping models |
| Licence | Open Data user agreement — **commercial use / training UNRESOLVED**; attribution required | Commercial licence by contract |
| Status | 2015/16 artifacts preserved under `data/archive/statsbomb_2015_16_model_e/` with checksums; no redistribution; no expanded training | Not contacted |

## 3. Other candidates (not yet investigated in depth — listed for owner decision)
| Provider | Likely strengths | Open questions |
|---|---|---|
| Opta / Stats Perform | Gold-standard event data, xG, lineups, all five lanes | Enterprise pricing; licence for model training |
| Hudl StatsBomb (commercial) | Event data with xG/PSxG, current seasons | Pricing; licence |
| API-Football (api-sports) | Low cost, lineups, injuries, events | No native xG (as far as published) → weak for npxG share model |
| FBref / Understat (web) | Public xG tables | Terms prohibit or restrict scraping/commercial use → **not acceptable** without written permission |

## 4. Recommendation (for owner decision — not a purchase instruction)
1. Ask Sportmonks in writing for the model-training / storage / commercial-use permission on Starter + xG (Basic vs Advanced),
   and for per-league, per-season xG completeness for 2024/25 and 2025/26.
2. In parallel request a quote from a commercial event-data provider (Hudl StatsBomb or Stats Perform) — the only route
   to multi-season xG history and PSxG with an explicit commercial licence.
3. Only after a written licence: run a 14-day Sportmonks trial limited to a coverage audit (null rates per field, lineup timing,
   sidelined timestamps), not model training.
4. Lanes stay BLOCKED; player npxG and big chances remain recorded gaps until a source provides them.

## 5. Phase 5 — Sportmonks Starter + xG evaluation (2026-12-03, desk research; nothing purchased)
Sources: sportmonks.com plans-pricing, xG page, FAQ, expected-lineups page, Terms of Service, docs.sportmonks.com
(squads, sidelined). "Not stated" means the published page does not say. These items must be confirmed in writing.

| Requirement | Finding | Status |
|---|---|---|
| Price | Starter €29/month (€24/month billed yearly) + "xG & Pressure Index" bundle from €29 (€24 yearly) → **≈ €58/month list**, matching the owner's estimate, before VAT and other charges. Whether the bundle price applies on Starter is not stated. The xG page also lists xG Basic €15 and Advanced €159 per month on yearly billing. | Confirm with sales |
| All five competitions | "Pick any 5 leagues worldwide". UCL id 2 and La Liga id 564 are confirmed in the FAQ; EPL 8, Bundesliga 82 and Ligue 1 301 come from the earlier docs read. **Whether UCL counts as one of the 5 is not stated.** League swaps have an unstated monthly limit. | Confirm with sales |
| Player xG | Listed at player level (with xGoT) | Expected PASS |
| Player npxG | **Not offered.** npxG is listed at team level only. | **GAP**: derive from player xG minus penalty xG only if penalty-shot xG is exposed per event (to verify) |
| Team xG / xGA | Team-level npxG, xGA and others are listed | Expected PASS |
| GK xGOT / goals prevented | Player xGoT listed. "Expected goals prevented" is listed as a defensive metric; its level (player or team) is unclear. | Verify in trial |
| xG history | "Available from the 2024 season onward" | 2024/25+ only |
| Basic vs Advanced | Same metrics; Advanced is live (≤ 5-min updates), Basic is post-match | Basic suffices for pre-match model |
| Starting lineups | "Confirmed starting lineup, formations" on all plans | Expected PASS |
| Expected minutes / predicted lineups | **Expected Lineups is an add-on for Growth and Pro only (€159–199/month); not available on Starter.** | **GAP on Starter**: minutes must come from our own model |
| Substitutions, penalties | Events incl. "substitutions and penalties" on all plans | Expected PASS |
| Injuries / suspensions | `sidelined` include on fixtures and teams (plus `sidelinedHistory`), "Included in All Plans" | Expected PASS; as-of timing to verify |
| Current squads | "GET Team Squad by Team ID" (current domestic squad); by season: `/v3/football/squads/seasons/{seasonID}/teams/{teamID}` | Expected PASS |
| Transfer history | Transfers endpoints listed (all, latest, by team, by player); paths not captured | Verify in trial |
| Historical data | Data older than three seasons is a one-time add-on (from €29); 2024/25 appears to fall inside the included window (implied, not stated) | Confirm |
| Rate limit | 2,000 calls per entity per hour (Starter) | OK for pilot |
| **Commercial model training / derived output** | ToS art. 6(3): "personal and non-commercial purposes" only. Art. 6(2): storage needs prior written consent. Art. 5(4): no reselling. Art. 5(6): single domain. **No ML or model-training clause.** Art. 2(3): subscription terms prevail. | **BLOCKER**: written permission required |
| Trial | 14 days on paid plans; one per user; must cancel within 14 days to avoid charge (art. 3(3)); auto-renews (art. 3(11)); no refunds for the remaining period (art. 3(11), 3(13)); card required per ToS art. 3(2), though the FAQ conflicts; trial league scope not stated | Owner decision; calendar the cancellation date |

**Data-contract acceptance test:** `scripts/sportmonks_trial_acceptance.py`.
- Dry run by default. `--execute` needs `--max-calls`.
- The trial token is read from `.env` (`sportmonks`) or `SPORTMONKS_API_TOKEN`.
- It refuses to keep raw samples unless storage consent is recorded; otherwise use `--evidence-only-no-storage`.
- Checks C1–C14: entitlement per lane, seasons, 11 starters, minutes, player xG, team xG, xGOT, goals prevented,
  substitution and penalty events, sidelined, squads, transfers, player npxG (expected GAP) and written licence.
- Overall `REJECT` while any check is FAIL, NO_SAMPLE or UNVERIFIED_PATH, or while the licence is not CONFIRMED.
- Type IDs (119, 5304, 5305, 9686, lineup type 11) come from published docs and must be re-checked against
  `/v3/core/types` in the trial.

**Owner questions for Sportmonks (in writing, before any trial):**
1. Does UCL count as one of Starter's 5 leagues?
2. Does the xG bundle on Starter include goals prevented at goalkeeper level?
3. Is per-shot penalty xG exposed?
4. Is 2024/25 history included?
5. **Do you permit local storage, training a proprietary model, and commercial use of derived probabilities (not
   redistribution of raw data) on Starter?**
