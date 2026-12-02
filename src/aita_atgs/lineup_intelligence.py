"""Public pre-match intelligence: only OFFICIAL / VERIFIED items change model inputs.

UNVERIFIED items are recorded but never applied (row -> WATCH); CONFLICTING items block
the affected player (WATCH/PASS). Every applied change is returned as an audit record.
Previous frozen forecasts are never modified; a new snapshot is issued instead.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from .schemas import IntelligenceItem, StartStatus

APPLICABLE = {"OFFICIAL", "VERIFIED"}
_STATUS = {
    "CONFIRMED_STARTER": StartStatus.CONFIRMED_STARTER,
    "CONFIRMED_BENCH": StartStatus.CONFIRMED_BENCH,
    "CONFIRMED_OUT": StartStatus.CONFIRMED_OUT,
}


@dataclass
class LineupState:
    status: dict[str, StartStatus] = field(default_factory=dict)        # player -> status
    penalty_order: dict[str, list[str]] = field(default_factory=dict)  # team -> priority
    goalkeeper: dict[str, str] = field(default_factory=dict)           # team -> keeper player_id
    role: dict[str, str] = field(default_factory=dict)                 # player -> position code
    watch: dict[str, list[str]] = field(default_factory=dict)          # player/team -> reasons
    applied: list[dict] = field(default_factory=list)

    def add_watch(self, key: str, reason: str) -> None:
        self.watch.setdefault(key, []).append(reason)


def apply_intelligence(items: list[IntelligenceItem], as_of: datetime, kickoff: datetime) -> LineupState:
    st = LineupState()
    for it in sorted(items, key=lambda i: (i.observed_at, i.item_id)):
        if it.observed_at > as_of or it.published_at > as_of:
            continue  # not yet known at forecast time: no lookahead
        if it.observed_at >= kickoff:
            continue
        if it.expires_at is not None and it.expires_at <= as_of:
            continue
        key = it.affected_player_id or it.affected_team_id or it.fixture_id
        if it.verification == "UNVERIFIED":
            st.add_watch(key, f"UNVERIFIED_INTEL:{it.item_id}")
            continue
        if it.verification == "CONFLICTING":
            st.add_watch(key, f"CONFLICTING_INTEL:{it.item_id}")
            continue
        if it.verification not in APPLICABLE:
            continue
        rec = {"item_id": it.item_id, "feature": it.feature, "player": it.affected_player_id,
               "team": it.affected_team_id, "old": it.old_value, "new": it.new_value, "source": it.source_url,
               "published_at": it.published_at.isoformat()}
        if it.feature == "start_status" and it.affected_player_id and it.new_value in _STATUS:
            st.status[it.affected_player_id] = _STATUS[it.new_value]
        elif it.feature == "penalty_order" and it.affected_team_id and it.new_value:
            st.penalty_order[it.affected_team_id] = [p.strip() for p in it.new_value.split(",") if p.strip()]
        elif it.feature == "goalkeeper" and it.affected_team_id and it.new_value:
            st.goalkeeper[it.affected_team_id] = it.new_value
        elif it.feature == "role" and it.affected_player_id and it.new_value:
            st.role[it.affected_player_id] = it.new_value
        else:
            st.add_watch(key, f"UNSUPPORTED_INTEL_FEATURE:{it.feature}")
            continue
        st.applied.append(rec)
    return st
