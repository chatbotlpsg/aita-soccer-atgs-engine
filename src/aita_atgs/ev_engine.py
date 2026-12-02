"""Expected-value math per risk unit (EV% = expected profit per 1 unit staked x 100)."""

from __future__ import annotations

from .fair_odds import _check_p


def ev_pct(p: float, d: float) -> float:
    """All outcomes actionable: EV = 100*(p*d - 1)."""
    _check_p(p)
    if not d > 1.0:
        raise ValueError("decimal odds must be > 1")
    return 100.0 * (p * d - 1.0)


def ev_pct_with_void(p_win: float, p_loss: float, p_void: float, d: float, tol: float = 1e-9) -> float:
    """Void-aware EV: 100*(P(win)*(d-1) - P(loss)); requires P(win)+P(loss)+P(void)=1."""
    for p in (p_win, p_loss, p_void):
        _check_p(p)
    if abs(p_win + p_loss + p_void - 1.0) > tol:
        raise ValueError("P(win)+P(loss)+P(void) must equal 1")
    if not d > 1.0:
        raise ValueError("decimal odds must be > 1")
    return 100.0 * (p_win * (d - 1.0) - p_loss)


def conditional_ev_pct_given_action(p_win: float, p_loss: float, d: float) -> float | None:
    """EV among actionable (non-void) bets; None if action probability is 0."""
    act = p_win + p_loss
    if act <= 0:
        return None
    return ev_pct(p_win / act, d)


def void_aware_probs(p_score: float, p_participate: float, void_if_no_participation: bool) -> tuple[float, float, float]:
    """Map model probabilities to settlement probabilities under a verified book rule.

    p_score is unconditional (includes zero-scoring no-participation scenarios).
    If the book voids non-participants, P(void)=1-p_participate and P(loss)=p_participate-p_score.
    """
    _check_p(p_score)
    _check_p(p_participate)
    if p_score > p_participate + 1e-12:
        raise ValueError("p_score cannot exceed p_participate")
    if void_if_no_participation:
        return p_score, max(0.0, p_participate - p_score), 1.0 - p_participate
    return p_score, 1.0 - p_score, 0.0
