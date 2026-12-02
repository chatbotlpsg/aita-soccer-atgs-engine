"""Fail-closed error types."""


class AtgsError(Exception):
    """Base error."""


class NonShadowModeError(AtgsError):
    """Raised whenever any non-shadow runtime mode is requested."""


class DataBlockedError(AtgsError):
    """Required input missing/invalid: the affected stage or row is BLOCKED."""


class FreezeViolationError(AtgsError):
    """Forecast-before-odds discipline violated, or attempt to mutate a frozen artifact."""


class AdapterNotVerifiedError(AtgsError):
    """Odds export mapping/format has not been verified by the owner."""


class IdentityError(AtgsError):
    """Ambiguous or unmatched fixture/player identity (never fuzzy-matched)."""
