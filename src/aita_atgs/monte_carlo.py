"""Layers 4-5: analytic scenario-integrated baseline + seeded joint Monte Carlo.

Under identical assumptions both give the same P(score>=1):
  analytic  P_i = sum_z w_z * (1 - exp(-(lambda_np_i(z) + lambda_pk_i(z))))   (never plug mean lambda)
  MC        player np goals ~ Poisson(Lambda * s_i * m_i/90) per draw (Poisson thinning of the team
            total, so player goals + residual 'other' == team np goals exactly), penalties as explicit
            attempts at Uniform(0,90) times taken by the highest-priority taker on the pitch, converted
            Bernoulli(conv). Monte Carlo SE is reported separately from parameter uncertainty.
Assumptions (flagged): player minutes independent across players (no 11-starter constraint),
uniform within-match scoring intensity, no game-state feedback, no own-goal model (residual).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from .minutes_model import MinutesDist
from .penalty_model import T_GRID

RNG_VERSION = f"numpy-{np.__version__}-PCG64"


@dataclass
class PlayerSpec:
    player_id: str
    share: float
    share_sd: float
    minutes: MinutesDist
    pk_conv: float


@dataclass
class TeamSpec:
    team_id: str
    lambda_np: float          # expected team non-penalty GOALS (team model x conversion)
    sd_log_lambda: float      # parameter uncertainty of log(lambda)
    pk_rate: float            # expected penalty attempts per match
    pk_priority: list[str]
    players: list[PlayerSpec]
    pk_conv_residual: float = 0.0  # fitted league conversion for takers outside the priority list
    flags: list[str] = field(default_factory=list)


@dataclass
class PlayerResult:
    p_analytic: float
    p_cond_participation: float | None
    lambda_np_expected: float
    lambda_pk_expected: float
    p_mc: float | None = None
    mc_se: float | None = None
    p_low: float | None = None
    p_high: float | None = None


def _cap_shares(team: TeamSpec) -> float:
    tot = sum(p.share * p.minutes.expected_minutes / 90.0 for p in team.players)
    if tot > 0.98:
        f = 0.98 / tot
        for p in team.players:
            p.share *= f
        team.flags.append(f"SHARE_SUM_CAPPED:{tot:.3f}")
        return f
    return 1.0


def _on_curve(started: bool, m: float) -> np.ndarray:
    if m <= 0:
        return np.zeros_like(T_GRID)
    return (T_GRID < m).astype(float) if started else (T_GRID >= 90.0 - m).astype(float)


MAX_EXACT_HIGHER_TAKERS = 3


def _pk_combos(team: TeamSpec, p: PlayerSpec, started: bool, m: float) -> list[tuple[float, float]]:
    """[(weight, lambda_pk)] for player p in own scenario (started, m), integrating EXACTLY over the joint
    match-level scenarios of higher-priority takers (their availability is fixed within a match, so it
    must be mixed at match level, not per attempt). Beyond MAX_EXACT_HIGHER_TAKERS the remaining
    higher takers are averaged per attempt (flagged approximation)."""
    if p.player_id not in team.pk_priority or team.pk_rate <= 0:
        return [(1.0, 0.0)]
    own = _on_curve(started, m)
    by_id = {q.player_id: q for q in team.players}
    higher = [by_id[q] for q in team.pk_priority[: team.pk_priority.index(p.player_id)] if q in by_id]
    exact, approx = higher[:MAX_EXACT_HIGHER_TAKERS], higher[MAX_EXACT_HIGHER_TAKERS:]
    if approx and "PK_HIGHER_TAKERS_APPROX" not in team.flags:
        team.flags.append("PK_HIGHER_TAKERS_APPROX")
    base_block = np.ones_like(T_GRID)
    for q in approx:
        base_block *= 1.0 - q.minutes.p_on_pitch(T_GRID)
    combos: list[tuple[float, np.ndarray]] = [(1.0, base_block)]
    for q in exact:
        nxt = []
        for w0, blk in combos:
            for wq, sq, mq in q.minutes.scenarios:
                if wq > 0:
                    nxt.append((w0 * wq, blk * (1.0 - _on_curve(sq, mq))))
        combos = nxt
    return [(w, team.pk_rate * float(np.mean(own * blk)) * p.pk_conv) for w, blk in combos]


def analytic_team(team: TeamSpec) -> dict[str, PlayerResult]:
    _cap_shares(team)
    out = {}
    for p in team.players:
        prob = 0.0
        lnp = 0.0
        lpk = 0.0
        for w, started, m in p.minutes.scenarios:
            if m <= 0 or w <= 0:
                continue
            l_np = team.lambda_np * p.share * m / 90.0
            for wc, l_pk in _pk_combos(team, p, started, m):
                prob += w * wc * (-math.expm1(-(l_np + l_pk)))
                lpk += w * wc * l_pk
            lnp += w * l_np
        pp = p.minutes.p_participate
        out[p.player_id] = PlayerResult(
            p_analytic=prob,
            p_cond_participation=(prob / pp) if pp > 0 else None,
            lambda_np_expected=lnp,
            lambda_pk_expected=lpk,
        )
    return out


def parameter_bounds(team: TeamSpec, results: dict[str, PlayerResult], rng: np.random.Generator,
                     k: int = 4000, q: tuple[float, float] = (0.05, 0.95)) -> None:
    """5/95% bounds from team-rating covariance and share posterior (not model-specification error)."""
    lam = team.lambda_np * np.exp(rng.normal(0.0, team.sd_log_lambda, size=k))
    for p in team.players:
        if p.share > 0 and p.share_sd > 0:
            shape = (p.share / p.share_sd) ** 2
            s = rng.gamma(shape, p.share / shape, size=k)
        else:
            s = np.full(k, p.share)
        prob = np.zeros(k)
        for w, started, m in p.minutes.scenarios:
            if m <= 0 or w <= 0:
                continue
            for wc, l_pk in _pk_combos(team, p, started, m):
                prob += w * wc * (-np.expm1(-(lam * s * m / 90.0 + l_pk)))
        r = results[p.player_id]
        r.p_low, r.p_high = float(np.quantile(prob, q[0])), float(np.quantile(prob, q[1]))


def simulate_team(team: TeamSpec, n_draws: int, rng: np.random.Generator, chunk: int = 100_000,
                  results: dict[str, PlayerResult] | None = None) -> dict:
    """Joint simulation; returns per-player P(>=1), conditional P, MC SE, joint-pair matrix, coherence."""
    if n_draws <= 0:
        raise ValueError("n_draws must be positive")
    players = team.players
    npl = len(players)
    ids = [p.player_id for p in players]
    pri = [ids.index(q) for q in team.pk_priority if q in ids]
    scored = np.zeros(npl)
    part = np.zeros(npl)
    scored_and_part = np.zeros(npl)
    joint = np.zeros((npl, npl))
    team_goals_sum = 0.0
    team_goals_sq = 0.0
    np_total_sum = 0.0
    overflow = 0
    done = 0
    while done < n_draws:
        n = min(chunk, n_draws - done)
        mins = np.zeros((n, npl))
        start = np.zeros((n, npl), dtype=bool)
        for j, p in enumerate(players):
            w = np.array([s[0] for s in p.minutes.scenarios])
            cw = np.cumsum(w / w.sum())
            idx = np.minimum(np.searchsorted(cw, rng.random(n), side="right"), len(w) - 1)
            mins[:, j] = np.array([s[2] for s in p.minutes.scenarios])[idx]
            start[:, j] = np.array([s[1] for s in p.minutes.scenarios])[idx]
        shares = np.array([p.share for p in players])
        on_frac = shares[None, :] * mins / 90.0
        tot_frac = on_frac.sum(axis=1)
        overflow += int((tot_frac > 1.0).sum())
        np_goals = rng.poisson(team.lambda_np * on_frac)
        other_np = rng.poisson(team.lambda_np * np.clip(1.0 - tot_frac, 0.0, None))
        pk_goals = np.zeros((n, npl), dtype=np.int64)
        other_pk = np.zeros(n, dtype=np.int64)
        k_att = rng.poisson(team.pk_rate, size=n)
        for a in range(int(k_att.max()) if n else 0):
            active = k_att > a
            t = rng.uniform(0.0, 90.0, size=n)
            taken = np.zeros(n, dtype=bool)
            for j in pri:
                m = mins[:, j]
                on = np.where(start[:, j], t < m, t >= 90.0 - m) & (m > 0)
                take = active & on & ~taken
                conv = rng.random(n) < players[j].pk_conv
                pk_goals[:, j] += (take & conv)
                taken |= take
            other_pk += (active & ~taken & (rng.random(n) < team.pk_conv_residual)).astype(np.int64)
        goals = np_goals + pk_goals
        team_total = goals.sum(axis=1) + other_np + other_pk
        np_total_sum += float(np_goals.sum() + other_np.sum())
        ind = goals > 0
        pa = mins > 0
        scored += ind.sum(axis=0)
        part += pa.sum(axis=0)
        scored_and_part += (ind & pa).sum(axis=0)
        fi = ind.astype(np.float64)
        joint += fi.T @ fi
        team_goals_sum += float(team_total.sum())
        team_goals_sq += float((team_total.astype(float) ** 2).sum())
        done += n
    p = scored / n_draws
    se = np.sqrt(p * (1 - p) / n_draws)
    if results is not None:
        for j, pid in enumerate(ids):
            results[pid].p_mc = float(p[j])
            results[pid].mc_se = float(se[j])
    mean_team = team_goals_sum / n_draws
    return {
        "player_ids": ids,
        "p_score": p,
        "mc_se": se,
        "p_cond": np.divide(scored_and_part, part, out=np.full(npl, np.nan), where=part > 0),
        "joint_p": joint / n_draws,
        "team_goals_mean": mean_team,
        "team_goals_var": team_goals_sq / n_draws - mean_team**2,
        # coherence: E[team np goals] must equal lambda_np (unless share overflow draws occur)
        "np_goals_mean": np_total_sum / n_draws,
        "np_lambda": team.lambda_np,
        "overflow_draw_fraction": overflow / n_draws,
        "n_draws": n_draws,
        "rng": RNG_VERSION,
    }
