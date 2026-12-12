# Football Identity Registry (Phase 5)

**Date:** 2026-12-03 · module `src/aita_atgs/identity_registry.py` · data `config/identity/*.csv` (tracked; public facts
only, no secrets) · tests `tests/test_identity_registry.py`.

## Why
Phase 4 raised two false data-quality alarms: Marmoush in Tottenham v Fulham, and Viking v Feyenoord in the UCL. Both
came from the assistant's outdated internal knowledge. Rule since then: **rosters, transfers, loans, competition
membership and fixture eligibility come only from registry records with source provenance**. Model knowledge is never a
source.

## Tables (CSV, all columns required)
Every row carries `source_url`, `verified_utc`, `verified_by` and `verification_status`. The status is one of:
- `OFFICIAL_VERIFIED`: verified directly from an official club, league or UEFA source.
- `OWNER_VERIFIED`: the owner checked an official source.
- `PROVIDER_LISTED`: seen in a data or odds provider feed only.

Dated tables use half-open validity `[valid_from, valid_to)`. An empty `valid_to` means "open until a sourced end date".

| Table | Key fields | Purpose |
|---|---|---|
| `teams` | team_id (permanent `AITA-T-…`), canonical_name | club identity |
| `team_aliases` | alias → team_id, validity | exact provider/book team names |
| `players` | player_id (permanent `AITA-P-NNNNNN`), canonical_name, provider_ids | person identity, stable across clubs |
| `player_aliases` | alias → player_id, validity | **explicitly approved** exact names |
| `memberships` | player_id, team_id, kind `PERMANENT`/`LOAN`, parent_team_id (loans), validity | squad history: transfers, loans, returns |
| `competition_membership` | team_id, lane, season, validity | promotion, relegation, European entry |
| `fixtures` | fixture_id, lane, season, teams, kickoff_utc, official_ref (e.g. `UEFA:2049651`), provider_refs (e.g. `oddsapi:<event id>`) | official fixture identity and provider crosswalk |

## Resolution rules (fail closed)
1. **Name matching:** a book name is normalised (accents, case and punctuation folded) and compared for **exact
   equality** with approved aliases valid at the as-of time. No edit distance, initials or surname-only matching.
2. **Squad membership:** a match needs a membership record valid at the as-of time with one of the fixture's two teams.
3. **Outcomes:**
   - `MATCHED_EXACT_ALIAS`: exactly one qualifying player.
   - `MATCHED_EXACT_ALIAS_SQUAD_DISAMBIGUATED`: the alias is shared, but only one holder is in the fixture squad.
   - **Quarantined:**
     - `UNKNOWN_ALIAS`
     - `NOT_IN_FIXTURE_SQUAD_AT_DATE` (e.g. a loanee checked against his parent club)
     - `AMBIGUOUS_ALIAS` (two holders in the same fixture)
4. **Fixture check:** `check_fixture` requires both teams to have competition membership at kickoff
   (`TEAM_NOT_IN_COMPETITION_AT_KICKOFF:<team>`). Non-official fixtures are flagged `FIXTURE_PROVIDER_LISTED`.
5. **Load-time validation:** these refuse to load:
   - missing provenance;
   - an invalid status;
   - a missing `valid_from`, or `valid_to` ≤ `valid_from`;
   - unknown IDs or duplicate keys;
   - overlapping club spells for one player;
   - a loan without a parent club.
6. The existing odds-adapter crosswalk keeps its own exact-match and reject rules. The registry is the source of truth
   for prospective collection.

## Current contents (seed)
| Record | Status | Source |
|---|---|---|
| Omar Marmoush `AITA-P-000001`; alias "Omar Marmoush" from 2026-08-27; LOAN at Tottenham (parent Manchester City) from 2026-08-27, end date open ("season-long", exact end not sourced) | OWNER_VERIFIED | tottenhamhotspur.com/news/1087177/omar-marmoush-arrives-on-loan |
| Fixture Viking FK v Feyenoord, UCL, 2026-12-08 17:45Z, `UEFA:2049651`; both clubs' UCL membership | OWNER_VERIFIED | uefa.com/uefachampionsleague/match/2049651/ |
| 4 domestic pilot fixtures, 8 clubs, team aliases, domestic competition membership | PROVIDER_LISTED | The Odds API event listing, 2026-12-03 01:49Z |

* Competition-membership windows are **evidence-bounded**: they cover only the evidenced fixture day. They must be widened
  only from a sourced season entry list (league or UEFA).
* **Everything else is unknown → quarantined.** In the preserved early snapshots, 6 of 565 quotes matched (Marmoush at
  six books). The other 559 are quarantined as `UNKNOWN_ALIAS`.

## How the registry gets populated (blocker)
* It needs a licensed squad and transfer source with permission to store data, e.g. the Sportmonks squads and transfers
  endpoints, which are trial-gated (see `docs/FOOTBALL_DATA_PROVIDER_COMPARISON.md`). Official club, league and UEFA
  pages are an alternative.
* Each import must write source, verification time and validity.
* Aliases for sportsbook spellings are approved one by one; there is no bulk fuzzy import.

## Regression tests
Covered:
- transfer on an effective date;
- a loan, plus return to the parent club;
- a promoted club (in competition from its promotion season only);
- European entry window;
- a shared name at different clubs (disambiguated) and at the same club (quarantined);
- misspellings, initials and surname-only names (quarantined);
- accent and case folding (allowed);
- eight fail-closed load errors;
- the seed registry (Marmoush loan match and UEFA fixture).
