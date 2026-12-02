"""Typed schemas for every persisted / handed-off record.

Every external observation carries provenance. Missing values are explicit
``None`` plus an availability flag; nothing is silently imputed.
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from . import SCHEMA_VERSION


class Lane(StrEnum):
    LALIGA = "LALIGA"
    UCL = "UCL"
    EPL = "EPL"
    BUNDESLIGA = "BUNDESLIGA"
    LIGUE1 = "LIGUE1"


class Stage(StrEnum):
    EARLY = "early"
    LATE = "late"


class StartStatus(StrEnum):
    CONFIRMED_STARTER = "CONFIRMED_STARTER"
    CONFIRMED_BENCH = "CONFIRMED_BENCH"
    CONFIRMED_OUT = "CONFIRMED_OUT"
    PROJECTED = "PROJECTED"          # no official lineup yet


class Decision(StrEnum):
    PAPER_CANDIDATE = "PAPER_CANDIDATE"
    WATCH = "WATCH"
    PASS = "PASS"
    BLOCKED = "BLOCKED"
    RESEARCH_ONLY = "RESEARCH_ONLY"


class Settlement(StrEnum):
    WIN = "WIN"
    LOSS = "LOSS"
    VOID = "VOID"
    PENDING = "PENDING"


class CloseQuality(StrEnum):
    VALID_CLOSE = "VALID_CLOSE"
    STALE_CLOSE = "STALE_CLOSE"
    MISSING_CLOSE = "MISSING_CLOSE"
    SUSPENDED = "SUSPENDED"
    RULE_MISMATCH = "RULE_MISMATCH"
    UNKNOWN_TIMESTAMP = "UNKNOWN_TIMESTAMP"


class DataSourceKind(StrEnum):
    REAL = "REAL"
    SYNTHETIC_TEST = "SYNTHETIC_TEST"  # never eligible for any decision or handoff trade use


def _utc(v: datetime | None) -> datetime | None:
    if v is None:
        return None
    if v.tzinfo is None:
        raise ValueError("naive datetime not allowed; all stored timestamps must be timezone-aware UTC")
    return v.astimezone(UTC)


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Provenance(Strict):
    source: str
    source_kind: DataSourceKind = DataSourceKind.REAL
    retrieved_at: datetime
    known_at: datetime | None = None
    effective_at: datetime | None = None
    quality: str = "UNASSESSED"
    license: str | None = None
    raw_hash: str | None = None

    _v = field_validator("retrieved_at", "known_at", "effective_at")(lambda cls, v: _utc(v))


class Fixture(Strict):
    fixture_id: str
    lane: Lane
    season: str
    kickoff_utc: datetime
    home_team_id: str
    away_team_id: str
    status: str = "SCHEDULED"
    actual_kickoff_utc: datetime | None = None

    _v = field_validator("kickoff_utc", "actual_kickoff_utc")(lambda cls, v: _utc(v))


class IntelligenceItem(Strict):
    """Public, timestamped pre-match information (official lineups, press conferences...)."""

    item_id: str
    fixture_id: str
    claim: str
    source_url: str
    published_at: datetime
    observed_at: datetime
    verification: str = Field(pattern="^(OFFICIAL|VERIFIED|UNVERIFIED|CONFLICTING)$")
    affected_player_id: str | None = None
    affected_team_id: str | None = None
    feature: str  # e.g. start_status, penalty_order, role, goalkeeper
    old_value: str | None = None
    new_value: str | None = None
    expires_at: datetime | None = None

    _v = field_validator("published_at", "observed_at", "expires_at")(lambda cls, v: _utc(v))


class OddsSnapshot(Strict):
    """Normalized quote snapshot (schema proposed in ODDS_API_INTEGRATION spec)."""

    schema_version: str = SCHEMA_VERSION
    snapshot_id: str
    run_id: str
    lane: Lane
    season: str | None = None
    fixture_id: str | None
    provider_event_id: str
    kickoff_utc: datetime
    player_id: str | None
    provider_player_id: str | None = None
    player_name: str
    team_id: str | None = None
    bookmaker_id: str
    market_id: str | None = None
    market_type: str
    side: str = "YES"
    line: float | None = None
    odds_american: float | None = None
    odds_decimal: float
    source_updated_at_utc: datetime | None
    fetched_at_utc: datetime
    published_at_utc: datetime | None = None
    status: str = "OPEN"
    region: str | None = None
    rules_id: str | None = None
    raw_hash: str
    mapping_status: str
    freshness_status: str

    _v = field_validator(
        "kickoff_utc", "source_updated_at_utc", "fetched_at_utc", "published_at_utc"
    )(lambda cls, v: _utc(v))

    @field_validator("odds_decimal")
    @classmethod
    def _dec(cls, v: float) -> float:
        if not v > 1.0:
            raise ValueError("decimal odds must be > 1")
        return v


class ForecastRow(Strict):
    forecast_id: str
    run_id: str
    stage: Stage
    lane: Lane
    fixture_id: str
    kickoff_utc: datetime
    player_id: str
    player_name: str
    team_id: str
    opponent_team_id: str
    is_home: bool
    as_of_utc: datetime
    frozen_at_utc: datetime
    start_status: StartStatus
    p_start: float = Field(ge=0, le=1)
    p_participate: float = Field(ge=0, le=1)
    expected_minutes: float = Field(ge=0, le=130)
    minutes_scenarios: str  # JSON list of [weight, started, minutes]
    lambda_team_np: float = Field(ge=0)
    player_share: float = Field(ge=0, le=1)
    lambda_np_expected: float = Field(ge=0)
    lambda_pk_expected: float = Field(ge=0)
    dsi_opponent: float | None = None
    dsi_display_0_100: float | None = None
    opp_keeper_rating: float | None = None
    form_goals_last5: float | None = None
    form_npxg_last5: float | None = None
    form_streak: int | None = None
    p_raw_analytic: float = Field(ge=0, le=1)
    p_raw_mc: float | None = None
    mc_se: float | None = None
    p_calibrated: float | None = None
    p_conditional_participation: float | None = None
    p_low: float | None = None
    p_high: float | None = None
    fair_decimal: float | None = None
    fair_american: float | None = None
    quality_flags: str = ""
    feature_availability: str = "{}"  # JSON
    model_version: str
    config_hash: str
    data_hash: str
    seed: int
    n_draws: int
    source_kind: DataSourceKind

    _v = field_validator("kickoff_utc", "as_of_utc", "frozen_at_utc")(lambda cls, v: _utc(v))

    @model_validator(mode="after")
    def _no_lookahead(self) -> ForecastRow:
        if self.as_of_utc > self.kickoff_utc:
            raise ValueError("as_of after kickoff: post-kickoff lookahead is forbidden")
        if self.frozen_at_utc < self.as_of_utc:
            raise ValueError("frozen_at before as_of")
        if self.p_participate + 1e-12 < self.p_start:
            raise ValueError("p_participate < p_start")
        return self


class PricingRow(Strict):
    forecast_id: str
    forecast_hash: str
    snapshot_id: str
    lane: Lane
    fixture_id: str
    player_id: str
    bookmaker_id: str
    odds_decimal: float
    odds_american: float | None
    quote_source_updated_at_utc: datetime | None
    quote_fetched_at_utc: datetime
    rules_id: str | None
    p_model: float
    p_model_low: float | None
    break_even: float
    ev_pct: float
    ev_low_pct: float | None
    benchmark_p: float | None
    benchmark_method: str
    signal_tags: str
    quote_validation: str


class DecisionRow(Strict):
    decision_id: str
    forecast_id: str
    snapshot_id: str | None
    lane: Lane
    fixture_id: str
    player_id: str
    strategy: str
    decision: Decision
    reason_codes: str
    hypothetical_stake_units: float = Field(ge=0)
    label: str = "paper_quote"
    decided_at_utc: datetime
    policy_version: str

    _v = field_validator("decided_at_utc")(lambda cls, v: _utc(v))

    @model_validator(mode="after")
    def _stake(self) -> DecisionRow:
        if self.decision != Decision.PAPER_CANDIDATE and self.hypothetical_stake_units != 0:
            raise ValueError("only PAPER_CANDIDATE rows may carry a hypothetical stake")
        return self


class AuditRow(Strict):
    entry_id: str
    decision_id: str
    forecast_id: str
    official_source: str | None
    player_scored: bool | None
    actual_participated: bool | None
    actual_minutes: float | None
    settlement: Settlement
    close_snapshot_id: str | None
    close_quality: CloseQuality
    clv_pct: float | None
    prob_move_pp: float | None
    pnl_units: float | None
    brier: float | None
    logloss: float | None
    graded_at_utc: datetime
    correction_of: str | None = None
    correction_reason: str | None = None

    _v = field_validator("graded_at_utc")(lambda cls, v: _utc(v))
