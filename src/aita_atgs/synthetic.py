"""SYNTHETIC TEST FIXTURE GENERATOR - engineering tests only.

Every table produced here is tagged source_kind=SYNTHETIC_TEST. Synthetic rows are
BLOCKED by the risk engine and flagged in every handoff manifest. Nothing here is a
real team, player, price, coefficient or outcome.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from .historical import HistoricalData, validate

ROLES = ["GK", "CB", "CB", "LB", "RB", "DM", "CM", "AM", "LW", "RW", "ST",  # starters
         "GK", "CB", "CM", "LW", "ST", "AM"]                                 # bench
TRUE_SHARE = {"GK": 0.0, "CB": 0.03, "LB": 0.03, "RB": 0.03, "DM": 0.04, "CM": 0.06, "AM": 0.12,
              "LW": 0.13, "RW": 0.13, "ST": 0.25}


def generate(seed: int = 7, leagues: tuple[str, ...] = ("EPL", "LALIGA"), teams_per_league: int = 8,
             rounds: int = 2, ucl_per_round: int = 4, start: str = "2024-08-10") -> tuple[HistoricalData, dict]:
    rng = np.random.default_rng(seed)
    truth: dict = {"attack": {}, "defense": {}, "league_attack": {}, "home": 0.2, "mu": np.log(1.25)}
    team_league = {}
    players = []
    for lg in leagues:
        la = rng.normal(0, 0.15)
        truth["league_attack"][lg] = la
        for t in range(teams_per_league):
            tid = f"SYN_{lg}_T{t:02d}"
            team_league[tid] = lg
            truth["attack"][tid] = rng.normal(0, 0.25) + la
            truth["defense"][tid] = rng.normal(0, 0.25) + la
            for k, role in enumerate(ROLES):
                skill = rng.lognormal(0, 0.35)
                players.append({"player_id": f"{tid}_P{k:02d}", "team_id": tid, "role": role,
                                "starter": k < 11, "share_raw": TRUE_SHARE[role] * skill,
                                "pk_rank": {"ST": 1, "AM": 2, "LW": 3}.get(role, 9) + (0 if k < 11 else 5)})
    P = pd.DataFrame(players)
    P["share"] = P["share_raw"] / P.groupby("team_id")["share_raw"].transform("sum") * 0.92
    truth["share"] = P.set_index("player_id")["share"].to_dict()
    teams = sorted(team_league)
    matches, apps = [], []
    day = pd.Timestamp(start, tz="UTC")
    mid = 0
    fixtures = []
    for _ in range(rounds):
        for lg in leagues:
            lt = [t for t in teams if team_league[t] == lg]
            for i, h in enumerate(lt):
                for a in lt[i + 1:]:
                    fixtures.append((lg, h, a) if rng.random() < 0.5 else (lg, a, h))
    rng.shuffle(fixtures)
    per_day = max(1, len(teams) // 2)
    for i, (lg, h, a) in enumerate(fixtures):
        if i % per_day == 0:
            day += pd.Timedelta(days=3 if (i // per_day) % 2 else 4)
            for _ in range(ucl_per_round if (i // per_day) % 3 == 0 else 0):
                x, y = rng.choice(teams, 2, replace=False)
                if team_league[x] != team_league[y]:
                    mid = _play(rng, "UCL", x, y, day + pd.Timedelta(hours=1), P, truth, matches, apps, mid)
        mid = _play(rng, lg, h, a, day, P, truth, matches, apps, mid)
    m = pd.DataFrame(matches)
    ap = pd.DataFrame(apps)
    m["source_kind"] = "SYNTHETIC_TEST"
    hist = validate(m, ap, team_league, source_kind="SYNTHETIC_TEST")
    truth["players"] = P
    return hist, truth


def _play(rng, comp, h, a, when, P, truth, matches, apps, mid) -> int:
    mid += 1
    match_id = f"SYN_M{mid:05d}"
    row = {"match_id": match_id, "lane": comp, "competition": comp, "season": "SYN-2024",
           "kickoff_utc": when, "home_team_id": h, "away_team_id": a}
    for side, team, opp, home in (("home", h, a, 1), ("away", a, h, 0)):
        lam = np.exp(truth["mu"] + truth["attack"][team] - truth["defense"][opp] + truth["home"] * home)
        npxg = rng.gamma(4.0, lam / 4.0)
        np_goals = rng.poisson(npxg)
        pk_att = rng.poisson(0.25)
        sq = P[P["team_id"] == team].copy()
        mins = np.where(sq["starter"], np.clip(rng.normal(80, 12, len(sq)), 30, 90), 0.0)
        subs = sq.index[~sq["starter"].to_numpy()]
        for s in rng.choice(subs, 3, replace=False):
            mins[sq.index.get_loc(s)] = rng.uniform(5, 35)
        w = sq["share"].to_numpy() * mins / 90.0
        resid = max(0.0, 1.0 - w.sum())
        alloc = rng.multinomial(np_goals, np.append(w, resid) / (w.sum() + resid))
        xg_alloc = npxg * w / max(w.sum() + resid, 1e-9)
        order = sq.sort_values("pk_rank").index
        pk_goals = np.zeros(len(sq), dtype=int)
        pk_att_p = np.zeros(len(sq), dtype=int)
        for _ in range(pk_att):
            t = rng.uniform(0, 90)
            for o in order:
                j = sq.index.get_loc(o)
                st = bool(sq["starter"].iat[j])
                on = mins[j] > 0 and ((t < mins[j]) if st else (t >= 90 - mins[j]))
                if on:
                    pk_att_p[j] += 1
                    pk_goals[j] += int(rng.random() < 0.78)  # synthetic ground truth only
                    break
        row[f"{side}_np_xg"] = round(float(npxg), 4)
        row[f"{side}_pk_att"] = int(pk_att_p.sum())
        row[f"{side}_pk_goals"] = int(pk_goals.sum())
        row[f"{side}_goals"] = int(alloc.sum() + pk_goals.sum())
        row[f"{side}_own_goals_for"] = int(alloc[-1])  # residual goals labelled as 'other/own' in synthetic data
        for j, (_pid, rr) in enumerate(sq.iterrows()):
            if mins[j] <= 0:
                continue
            apps.append({
                "match_id": match_id, "player_id": rr["player_id"], "player_name": rr["player_id"],
                "team_id": team, "position": rr["role"], "started": bool(rr["starter"]), "minutes": round(float(mins[j]), 1),
                "goals": int(alloc[j] + pk_goals[j]), "pk_att": int(pk_att_p[j]), "pk_goals": int(pk_goals[j]),
                "np_xg": round(float(xg_alloc[j]), 4), "shots": int(rng.poisson(xg_alloc[j] * 9)),
                "is_goalkeeper": rr["role"] == "GK",
            })
    matches.append(row)
    return mid
