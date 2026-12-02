"""Converter: StatsBomb Open Data (public GitHub release) -> canonical historical tables.

Candidate authorized historical source (owner must confirm the StatsBomb Open Data user
agreement / attribution terms fit this proprietary research use before ingestion).
This module only parses files already on disk; it never downloads anything.

Known limitations (flagged in output): no post-shot xG (goalkeeper model unavailable),
kick-off times treated as UTC (timezone unverified), coverage is a few historical seasons.
"""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from .config import LANES, sha256_file

POSITION_CODES = {
    "Goalkeeper": "GK", "Right Back": "RB", "Left Back": "LB", "Right Wing Back": "RWB", "Left Wing Back": "LWB",
    "Right Center Back": "RCB", "Left Center Back": "LCB", "Center Back": "CB",
    "Right Defensive Midfield": "DM", "Left Defensive Midfield": "DM", "Center Defensive Midfield": "DM",
    "Right Center Midfield": "RCM", "Left Center Midfield": "LCM", "Center Midfield": "CM",
    "Right Midfield": "RM", "Left Midfield": "LM", "Right Wing": "RW", "Left Wing": "LW",
    "Right Attacking Midfield": "RAM", "Left Attacking Midfield": "LAM", "Center Attacking Midfield": "CAM",
    "Right Center Forward": "ST", "Left Center Forward": "ST", "Center Forward": "ST", "Secondary Striker": "SS",
}


def _mmss(s: str | None) -> float | None:
    if not s:
        return None
    mm, ss = s.split(":")[:2]
    return int(mm) + int(ss) / 60.0


def convert_match(match: dict, lineups: list, events: list, lane: str, season: str) -> tuple[dict, list[dict], list[str]]:
    flags = ["KICKOFF_TZ_UNVERIFIED"]
    mid = f"SB{match['match_id']}"
    h_id = f"SBT{match['home_team']['home_team_id']}"
    a_id = f"SBT{match['away_team']['away_team_id']}"
    reg = [e for e in events if e.get("period") in (1, 2)]
    end_min = max((e.get("minute", 0) + e.get("second", 0) / 60.0 for e in reg), default=90.0)
    shots = [e for e in reg if e.get("type", {}).get("name") == "Shot"]
    team_of = {h_id: "home", a_id: "away"}
    row = {"match_id": mid, "lane": lane, "competition": lane, "season": season,
           "kickoff_utc": pd.Timestamp(f"{match['match_date']} {(match.get('kick_off') or '12:00:00.000')[:8]}", tz="UTC"),
           "home_team_id": h_id, "away_team_id": a_id, "source": "statsbomb_open_data", "source_kind": "REAL"}
    for side in ("home", "away"):
        for k in ("np_xg", "pk_att", "pk_goals", "own_goals_for", "goals_reg", "shots"):
            row[f"{side}_{k}"] = 0.0 if k == "np_xg" else 0
    per_player: dict[str, dict] = {}
    for e in shots:
        side = team_of.get(f"SBT{e['team']['id']}")
        if side is None:
            continue
        sh = e.get("shot", {})
        pen = sh.get("type", {}).get("name") == "Penalty"
        goal = sh.get("outcome", {}).get("name") == "Goal"
        pid = f"SBP{e['player']['id']}"
        pp = per_player.setdefault(pid, {"np_xg": 0.0, "shots": 0, "goals": 0, "pk_att": 0, "pk_goals": 0})
        pp["shots"] += 1
        row[f"{side}_shots"] += 1
        if pen:
            pp["pk_att"] += 1
            row[f"{side}_pk_att"] += 1
            if goal:
                pp["pk_goals"] += 1
                row[f"{side}_pk_goals"] += 1
        else:
            xg = float(sh.get("statsbomb_xg") or 0.0)
            pp["np_xg"] += xg
            row[f"{side}_np_xg"] += xg
        if goal:
            pp["goals"] += 1
            row[f"{side}_goals_reg"] += 1
    for e in reg:
        if e.get("type", {}).get("name") == "Own Goal For":
            side = team_of.get(f"SBT{e['team']['id']}")
            if side:
                row[f"{side}_own_goals_for"] += 1
    # Regulation goals (periods 1-2) are the ATGS target; full-time score kept for reconciliation.
    row["home_goals"] = row.pop("home_goals_reg") + row["home_own_goals_for"]
    row["away_goals"] = row.pop("away_goals_reg") + row["away_own_goals_for"]
    if (row["home_goals"], row["away_goals"]) != (match.get("home_score"), match.get("away_score")):
        flags.append("SCORE_RECONCILIATION_DIFF_(extra_time_or_data)")
    apps = []
    for tl in lineups:
        tid = f"SBT{tl['team_id']}"
        for p in tl.get("lineup", []):
            pos = p.get("positions") or []
            if not pos:
                continue  # unused substitute
            start = pos[0].get("start_reason") == "Starting XI"
            t_from = _mmss(pos[0].get("from")) or 0.0
            t_to = _mmss(pos[-1].get("to"))
            if t_to is None or t_to > end_min:
                t_to = end_min
            mins = max(0.0, min(t_to, end_min) - t_from) if t_from < end_min else 0.0
            pid = f"SBP{p['player_id']}"
            pp = per_player.get(pid, {"np_xg": 0.0, "shots": 0, "goals": 0, "pk_att": 0, "pk_goals": 0})
            if mins <= 0 and pp["shots"] == 0:
                continue  # came on only in extra time
            apps.append({"match_id": mid, "player_id": pid, "player_name": p.get("player_name"), "team_id": tid,
                         "position": POSITION_CODES.get(pos[0].get("position"), "UNKNOWN"), "started": start,
                         "minutes": round(min(mins, 130.0), 2), "goals": pp["goals"], "pk_att": pp["pk_att"],
                         "pk_goals": pp["pk_goals"], "np_xg": round(pp["np_xg"], 5), "shots": pp["shots"],
                         "is_goalkeeper": pos[0].get("position") == "Goalkeeper"})
    return row, apps, flags


def convert_directory(root: Path, out: Path, competition_map: dict) -> dict:
    """competition_map: {"<competition_id>:<season_id>": {"lane": "EPL", "season": "2015/16"}}; lanes must be approved."""
    root = Path(root)
    matches, apps, flags, hashes = [], [], {}, {}
    for key, spec in (competition_map.get("map") or {}).items():
        if spec["lane"] not in LANES:
            raise ValueError(f"{spec['lane']} is not an approved lane")
        cid, sid = key.split(":")
        mf = root / "data" / "matches" / cid / f"{sid}.json"
        hashes[str(mf)] = sha256_file(mf)
        for mt in json.loads(mf.read_text(encoding="utf-8")):
            lf = root / "data" / "lineups" / f"{mt['match_id']}.json"
            ef = root / "data" / "events" / f"{mt['match_id']}.json"
            if not (lf.exists() and ef.exists()):
                flags.setdefault("MISSING_MATCH_FILES", []).append(mt["match_id"])
                continue
            r, a, f = convert_match(mt, json.loads(lf.read_text(encoding="utf-8")),
                                    json.loads(ef.read_text(encoding="utf-8")), spec["lane"], spec["season"])
            matches.append(r)
            apps.extend(a)
            for x in f:
                flags.setdefault(x, []).append(r["match_id"])
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    m = pd.DataFrame(matches)
    a = pd.DataFrame(apps)
    m.to_csv(out / "matches.csv", index=False)
    a.to_csv(out / "appearances.csv", index=False)
    rep = {"n_matches": len(m), "n_appearances": len(a), "flag_counts": {k: len(v) for k, v in flags.items()},
           "source_file_hashes": hashes, "license_note": "StatsBomb Open Data user agreement - owner confirmation required",
           "limitations": ["no PSxG -> goalkeeper model unavailable", "kick-off timezone unverified"]}
    (out / "conversion_report.json").write_text(json.dumps(rep, indent=2, default=str))
    return rep
