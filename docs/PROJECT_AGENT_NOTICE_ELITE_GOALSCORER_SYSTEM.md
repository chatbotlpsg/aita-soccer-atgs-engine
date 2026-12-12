# Notice to the Claude Project creation agent — permanent requirement (2026-12-04)

**From:** AITA ATGS engine (Claude Code), on the owner's instruction. Manual handoff: no supported programmatic
interface to the Project is confirmed. The owner forwards this notice (or runs `/send-to-project`).

**Permanent requirement:** the trading-agent Project must support the **Mandatory Elite Goalscorer System**.

1. **Watchlist (permanent, owner-designated):**
   - ATGS-ELITE-001 Lamine Yamal
   - ATGS-ELITE-002 Erling Haaland
   - ATGS-ELITE-003 Kylian Mbappé

   Club, squad and competition come from the engine's dated identity registry, never from the agent's own knowledge.
2. **Handoff file:** every handoff ZIP contains a required `elite_goalscorer_board.csv` (ELITE_GOALSCORER_BOARD).
   - One row per elite player per eligible fixture, or a `NO_ELIGIBLE_FIXTURE_IN_RUN` row.
   - The agent must render the board in full for EARLY and LATE workflows, including PASS, BLOCKED, unavailable and
     negative-EV rows.
3. **No override:** the board's `decision` / `reason_codes` are the pipeline's deterministic gates, copied verbatim.
   The agent must not:
   - upgrade, re-rank as recommendations, or stake elite rows because of elite status;
   - invent probabilities or EV;
   - de-vig or normalise raw YES prices;
   - treat MARKET_ONLY_RESEARCH quotes as model evidence.
4. **Cohort:** elite rows belong to the ATGS-00 established-goalscorer research cohort. Report them separately from
   ATGS-01 to ATGS-04, without double counting.
5. **Per-player records:** the engine keeps per-player cumulative history (forecasts, outcomes, Brier, log loss, EV,
   valid-close CLV, hypothetical ROI) via `aita_atgs.cli elite-history`. The agent reads it; it never edits it.
6. **Phases:** EARLY_A / EARLY_B / LATE_A / LATE_B. The working definition is A = frozen forecast before odds and
   B = pricing and decision. This awaits owner confirmation.
7. **Unchanged constraints:**
   - shadow only, $0 live capital, zero Muse;
   - all five lanes BLOCKED until validated;
   - Git under owner control;
   - the agent is created only after pipeline acceptance tests pass.

**Reference:** `docs/AITA_ELITE_GOALSCORER_SYSTEM.md`, `config/elite_goalscorers.yaml`.
