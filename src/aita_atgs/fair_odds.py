"""Probability <-> price conversion. Pure, deterministic, boundary-safe."""

from __future__ import annotations

import math

AMERICAN_DECIMAL_TOLERANCE = 0.011  # rounding tolerance when checking agreement


def american_to_decimal(a: float) -> float:
    """+a -> 1 + a/100 ; -a -> 1 + 100/|a| . Valid American odds satisfy |a| >= 100."""
    if a is None or not math.isfinite(a):
        raise ValueError("American odds must be finite")
    if a >= 100:
        return 1.0 + a / 100.0
    if a <= -100:
        return 1.0 + 100.0 / abs(a)
    raise ValueError(f"Invalid American odds {a}: |a| must be >= 100")


def decimal_to_american(d: float) -> float:
    if d is None or not math.isfinite(d) or d <= 1.0:
        raise ValueError("decimal odds must be finite and > 1")
    if d >= 2.0:
        return 100.0 * (d - 1.0)
    return -100.0 / (d - 1.0)


def break_even(d: float) -> float:
    if not d > 1.0:
        raise ValueError("decimal odds must be > 1")
    return 1.0 / d


def fair_decimal(p: float) -> float | None:
    """Fair decimal = 1/p. p=0 -> None (no finite price: represented explicitly as None)."""
    _check_p(p)
    if p == 0.0:
        return None
    return 1.0 / p


def fair_american(p: float) -> float | None:
    """p<=0.5: +100(1-p)/p ; p>0.5: -100p/(1-p). p=0 or p=1 -> None (unbounded)."""
    _check_p(p)
    if p == 0.0 or p == 1.0:
        return None
    if p <= 0.5:
        return 100.0 * (1.0 - p) / p
    return -100.0 * p / (1.0 - p)


def odds_agree(american: float | None, decimal: float, tol: float = AMERICAN_DECIMAL_TOLERANCE) -> bool:
    """True when supplied American and decimal prices describe the same price within rounding."""
    if american is None:
        return True
    try:
        return abs(american_to_decimal(american) - decimal) <= tol * max(1.0, decimal / 2)
    except ValueError:
        return False


def poisson_p_score(lam: float) -> float:
    """P(N>=1) for N~Poisson(lam), numerically stable."""
    if lam < 0 or not math.isfinite(lam):
        raise ValueError("lambda must be finite and >= 0")
    return -math.expm1(-lam)


def _check_p(p: float) -> None:
    if p is None or not (0.0 <= p <= 1.0) or not math.isfinite(p):
        raise ValueError(f"probability must be in [0,1], got {p}")
