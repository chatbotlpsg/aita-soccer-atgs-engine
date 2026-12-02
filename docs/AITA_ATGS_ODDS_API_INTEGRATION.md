# AITA Odds API Agent — Integration contract (proposed)

The existing Odds API Agent is the only sportsbook odds infrastructure in scope. No Muse calls, new paid keys, duplicate collectors or key borrowing without approval. The exact export format, authentication, paths, endpoints, market keys, regional access, book rules and quota floors have NOT been verified. Discover them from the owner/agent before activating each lane. Do not invent provider identifiers; internal LALIGA, EPL, BUNDESLIGA, LIGUE1, UCL are not asserted to be provider keys.

## Discovery checklist
- Confirm ATGS availability for each competition, supported books, regions, exact market key and pricing format, event/player IDs, quote update semantics, API quota/cost, rate limits, and ownership/allocation of keys. Prior reports of 8 books and 1 credit/event/region are hypotheses pending current verification.
- Determine how Python obtains immutable odds exports (file, approved API, shared storage), how close capture is scheduled, and whether separate complementary NO prices exist. Prefer consuming existing exports over duplicating provider calls.
- Verify each book's market definition: regulation plus stoppage vs extra time, penalty shootouts, own goals, nonstarter/substitute, no appearance, cancellations/abandonments, and market suspension. Version rules per book/jurisdiction/time.
- Confirm authorized data access, retention, time zones, and credits. Do not expose tokens or store credentials in Git or handoff ZIP.

## Proposed normalized snapshot schema
`schema_version, snapshot_id, run_id, lane, season, fixture_id, provider_event_id, kickoff_utc, player_id, provider_player_id, player_name, team_id, bookmaker_id, market_id, market_type, side, line, odds_american, odds_decimal, source_updated_at_utc, fetched_at_utc, published_at_utc, status, region, rules_id, raw_hash, mapping_status, freshness_status`.
Store raw source bytes securely where allowed, hash and normalize. Record nulls explicitly. Validate American/decimal agreement within rounding, timezone offsets, event identity, player/team as-of, market eligibility, suspended quotes, timestamps strictly pre-kickoff, and source update age. Never infer availability solely from a cached quote. Quote equality requires same player/event/market/rules. Conflicting book prices are data-quality checks first, not automatic value or arbitrage. Log duplicates and reject ambiguous mapping.

## Snapshot policy
Early quotes after independent freeze, late quotes after late freeze and verified starters, close via separate collector. Proposed pilot freshness: decision quote source age <=120 seconds where source timestamp available, otherwise `FRESHNESS_UNKNOWN` and pass; close capture target T-5 to T-1 minutes, with quote no older than 5 minutes and strictly before actual kickoff. These are engineering defaults to test/approve, not universal book behavior or existing master protocol. Store scheduled vs actual kickoff. Never upgrade last-seen stale/missing close. Tag `VALID_CLOSE`, `STALE_CLOSE`, `MISSING_CLOSE`, `SUSPENDED`, `RULE_MISMATCH`, `UNKNOWN_TIMESTAMP`. Same-book entry-to-close is primary price CLV; consensus close separately tagged; no silently substituted book.

Deduplicate requests, estimate credits before run, keep close reserve, bounded backoff, respect provider retry-after and quota floors. No retries after useful pre-match window. Log planned/actual calls, credits, errors, expected/delivered coverage and missed close reason. If provider response unavailable, fail closed, retain forecast and log blocked stage. No fabricated prices.

## Consensus benchmark
Prefer matched YES/NO prices under identical settlement rules from same book/time; proportional de-vig `p_yes = (1/d_yes)/((1/d_yes)+(1/d_no))` is a baseline assumption, not truth. Aggregate qualified books robustly (predeclared median or trained weights); exclude candidate book for price-shopping evaluation when enough alternatives exist. YES-only ATGS markets cannot be de-vigged by normalizing player YES prices to 100% because multiple scorers can win. If no defensible fair baseline, label raw implied consensus and keep it distinct; exclude from fair-market Brier gate or report unavailable. No future close used as entry-time forecast benchmark. Track raw quote spreads, reference book count and method.

## Integration deliverable
A tested adapter contract and fixture sample (redacted); CLI for ingestion, normalization, snapshots and QC; mocks for missing/duplicate/stale/ambiguous/late/invalid data; live-data dry run with authorized agent export before activating lane. No production endpoint or schema is presumed known by this handoff.
