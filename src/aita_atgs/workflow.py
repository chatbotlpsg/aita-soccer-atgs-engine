"""Stage workflows shared by the CLI and tests: forecast -> freeze -> price -> decide -> handoff -> grade.

Run artefacts live in data/runs/<run_id>/ (git-ignored). Frozen forecasts are written once
and verified by hash before any odds file is opened (forecast first, odds second).
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd

from .audit_engine import OfficialResult, gate_report, grade_row
from .config import REPO_ROOT, EngineConfig, load_yaml, sha256_file, sha256_obj
from .elite import EliteHistory, build_board, load_elite_config
from .errors import DataBlockedError, FreezeViolationError
from .handoff_builder import build_handoff
from .identity_registry import IdentityRegistry
from .ledger import AppendOnlyLedger, atomic_write_bytes, freeze_forecasts, rows_to_csv_bytes, verify_freeze
from .lineup_intelligence import LineupState
from .odds_adapter import Crosswalk, consensus, latest_per_book, normalize, read_export
from .pipeline import ModelBundle, forecast_fixture
from .risk_engine import BookRule, decide, model_probability, price_row
from .schemas import Fixture, Lane, OddsSnapshot, Stage

CHI = ZoneInfo("America/Chicago")


def load_book_rules(path: Path | None = None) -> dict[str, BookRule]:
    p = path or (REPO_ROOT / "config" / "book_rules.yaml")
    data = load_yaml(p)
    out = {}
    for r in data.get("rules") or []:
        out[r["rules_id"]] = BookRule(r["rules_id"], bool(r["void_if_no_participation"]),
                                      bool(r.get("includes_extra_time", False)), bool(r.get("own_goals_count", False)),
                                      bool(r.get("verified", False)))
    return out


def run_forecast(bundle: ModelBundle, fixtures: list[Fixture], stage: Stage, as_of: datetime, cfg: EngineConfig,
                 run_dir: Path, run_id: str, lineups: dict[str, LineupState] | None = None,
                 squads: dict[str, dict] | None = None, n_draws: int | None = None) -> dict:
    rows, evidence = [], []
    for fx in fixtures:
        lu = (lineups or {}).get(fx.fixture_id, LineupState())
        fr, info = forecast_fixture(bundle, fx, stage, as_of, lu, cfg, run_id=run_id, n_draws=n_draws,
                                    squads=(squads or {}).get(fx.fixture_id))
        rows += [r.model_dump(mode="json") for r in fr]
        evidence.append({"type": "simulation", **json.loads(json.dumps(info, default=str))})
        evidence.append({"type": "intelligence_applied", "fixture_id": fx.fixture_id, "items": lu.applied,
                         "watch": lu.watch})
    elite_cfg = load_elite_config()  # mandatory watchlist; fails closed if registry/config invalid
    present = {r["player_id"] for r in rows}
    evidence.append({"type": "elite_coverage", "stage": stage.value,
                     "elite_in_forecasts": sorted(p.elite_id for p in elite_cfg.players if p.player_id in present),
                     "elite_absent": sorted(p.elite_id for p in elite_cfg.players if p.player_id not in present),
                     "note": "absent elite players appear on the ELITE_GOALSCORER_BOARD as BLOCKED/unavailable"})
    run_dir.mkdir(parents=True, exist_ok=True)
    freeze = freeze_forecasts(rows, run_dir, run_id)
    # Phase A elite board: forecast-only (written after the freeze, no market data read)
    reg = IdentityRegistry.load()
    board_a = build_board(elite_cfg, reg, phase=f"{stage.value.upper()}_A", run_id=run_id,
                          fixtures=[{"fixture_id": fx.fixture_id, "lane": fx.lane.value, "kickoff_utc": fx.kickoff_utc,
                                     "home_team_id": fx.home_team_id, "away_team_id": fx.away_team_id} for fx in fixtures],
                          forecasts=pd.DataFrame(rows), lane_status={k: v.get("status") for k, v in
                                                                      cfg.competitions["lanes"].items()},
                          feature_flags=cfg.model.get("feature_flags", {}))
    atomic_write_bytes(run_dir / f"elite_board_A_{run_id}.csv", rows_to_csv_bytes(board_a))
    EliteHistory(run_dir.parent.parent / "ledger" / "elite_history.jsonl").record_board(board_a)
    evidence.append({"type": "model_lineage", "cutoff": bundle.cutoff.isoformat(), "data_hash": bundle.data_hash,
                     "team_model_flags": bundle.team.flags, "bundle_flags": bundle.flags,
                     "source_kind": bundle.hist.source_kind})
    atomic_write_bytes(run_dir / f"evidence_forecast_{run_id}.jsonl",
                       "\n".join(json.dumps(e, sort_keys=True, default=str) for e in evidence).encode())
    return freeze


def run_price(freeze_record: Path, odds_export: Path, mapping: dict, crosswalk: Crosswalk, cfg: EngineConfig,
              *, lane: Lane, decision_time: datetime, run_dir: Path, book_rules: dict[str, BookRule] | None = None,
              uncertainty_validated: bool = False) -> dict:
    rec = verify_freeze(freeze_record)  # hash intact BEFORE any odds file is read
    frozen_at = datetime.fromisoformat(rec["frozen_at_utc"])
    odds_read_at = datetime.now(UTC)
    if odds_read_at < frozen_at:  # wall-clock invariant: odds are read only after the freeze is written
        raise FreezeViolationError("odds read before forecast freeze")
    forecasts = pd.read_csv(rec["path"], dtype=str, keep_default_na=False).to_dict("records")
    if forecasts and decision_time < max(datetime.fromisoformat(f["as_of_utc"]) for f in forecasts):
        raise FreezeViolationError("decision time precedes forecast as-of time")
    records, raw = read_export(odds_export, mapping)
    if any(str(r.get("research_label", "")) == "MARKET_ONLY_RESEARCH" for r in records):
        raise DataBlockedError("MARKET_ONLY_RESEARCH collection files cannot be priced against model forecasts")
    snaps, rejects = normalize(records, raw, mapping, crosswalk, run_id=rec["run_id"], lane=lane,
                               decision_time=decision_time,
                               max_age_s=cfg.risk["thresholds"]["decision_quote_max_age_s"])
    rules = book_rules if book_rules is not None else load_book_rules()
    latest = latest_per_book(snaps)
    lane_status = cfg.competitions["lanes"][lane.value]["status"]
    pricing, decisions = [], []
    for f in forecasts:
        for k in ("p_raw_analytic", "p_participate", "p_start"):
            f[k] = float(f[k])
        player_q = [s for (fid, pid, _, _), s in latest.items() if pid == f["player_id"] and fid == f["fixture_id"]]
        yes_q = [s for s in player_q if s.side == "YES"]
        if not yes_q:
            decisions.append(decide(f, None, None, risk_cfg=cfg.risk, lane_status=lane_status,
                                    decided_at=decision_time, uncertainty_validated=uncertainty_validated))
            continue
        # deterministic predeclared selection: best (highest) decimal price, ties -> bookmaker id
        best = sorted(yes_q, key=lambda s: (-s.odds_decimal, s.bookmaker_id))[0]
        for s in sorted(yes_q, key=lambda s: s.bookmaker_id):
            bench = consensus(player_q, exclude_book=s.bookmaker_id)
            rule = rules.get(s.rules_id) if s.rules_id else None
            pr = price_row(f, s, rule, bench, signal_tags=["ATGS-00"])
            pricing.append(pr.model_dump(mode="json"))
            if s is best:
                decisions.append(decide(f, pr, s, risk_cfg=cfg.risk, lane_status=lane_status, decided_at=decision_time,
                                        uncertainty_validated=uncertainty_validated))
    rid = rec["run_id"]
    atomic_write_bytes(run_dir / f"odds_snapshots_{rid}.csv", rows_to_csv_bytes([s.model_dump(mode="json") for s in snaps]))
    atomic_write_bytes(run_dir / f"odds_rejects_{rid}.csv", rows_to_csv_bytes(rejects) or b"row,reason\n")
    atomic_write_bytes(run_dir / f"pricing_board_{rid}.csv", rows_to_csv_bytes(pricing) or b"forecast_id\n")
    atomic_write_bytes(run_dir / f"decisions_{rid}.csv", rows_to_csv_bytes([d.model_dump(mode="json") for d in decisions]))
    ledger = AppendOnlyLedger(run_dir.parent.parent / "ledger" / "decisions.jsonl")
    for d in decisions:
        ledger.append(d.model_dump(mode="json"), idempotency_key=d.decision_id)
    stage_v = str(forecasts[0]["stage"]) if forecasts else "early"
    board_b = elite_board_for_run(run_dir, rid, cfg, pd.read_csv(rec["path"], dtype=str, keep_default_na=False),
                                  stage=stage_v)
    atomic_write_bytes(run_dir / f"elite_board_B_{rid}.csv", rows_to_csv_bytes(board_b))
    EliteHistory(run_dir.parent.parent / "ledger" / "elite_history.jsonl").record_board(board_b)
    return {"run_id": rid, "n_forecasts": len(forecasts), "n_snapshots": len(snaps), "n_rejects": len(rejects),
            "n_pricing": len(pricing), "n_decisions": len(decisions), "odds_read_at_utc": odds_read_at.isoformat(),
            "frozen_at_utc": rec["frozen_at_utc"], "export_sha256": sha256_file(odds_export),
            "decision_counts": pd.Series([d.decision.value for d in decisions]).value_counts().to_dict()}


def run_handoff(run_dir: Path, run_id: str, cfg: EngineConfig, *, stage: str, competition: str,
                slate_date: datetime, out_dir: Path, extra_warnings: list[str] | None = None) -> Path:
    rec = verify_freeze(run_dir / f"forecasts_{run_id}.freeze.json")
    files = {
        "forecasts.csv": Path(rec["path"]).read_bytes(),
        "odds_snapshots.csv": (run_dir / f"odds_snapshots_{run_id}.csv").read_bytes(),
        "pricing_board.csv": (run_dir / f"pricing_board_{run_id}.csv").read_bytes(),
        "decisions.csv": (run_dir / f"decisions_{run_id}.csv").read_bytes(),
        "evidence.jsonl": (run_dir / f"evidence_forecast_{run_id}.jsonl").read_bytes(),
    }
    fc = pd.read_csv(rec["path"], dtype=str, keep_default_na=False)
    board = elite_board_for_run(run_dir, run_id, cfg, fc, stage=stage)
    files["elite_goalscorer_board.csv"] = rows_to_csv_bytes(board)
    EliteHistory(run_dir.parent.parent / "ledger" / "elite_history.jsonl").record_board(board)
    kind = fc["source_kind"].iat[0] if len(fc) else "UNKNOWN"
    warnings = list(extra_warnings or [])
    if kind == "SYNTHETIC_TEST":
        warnings.insert(0, "SYNTHETIC_TEST_DATA: engineering fixture, not eligible for any decision")
    if "quality_flags" in fc.columns:
        lic = sorted({t for q in fc["quality_flags"] for t in str(q).split("|") if t.startswith("LICENCE_UNRESOLVED")})
        warnings += [f"{t}: research only - no commercial training or redistribution" for t in lic]
    lane_status = cfg.competitions["lanes"].get(competition, {}).get("status")
    if lane_status != "ACTIVE":
        warnings.append(f"LANE_{lane_status}")
    local_date = slate_date.astimezone(CHI).date().isoformat()
    return build_handoff(
        out_dir, run_id=run_id, stage=stage, competition=competition, slate_local_date=local_date, files=files,
        model_version=cfg.model["model_version"], config_hash=cfg.config_hash,
        input_hashes={"forecasts_sha256": rec["sha256"], "data_hash": fc["data_hash"].iat[0] if len(fc) else None},
        data_cutoff=str(fc["as_of_utc"].min()) if len(fc) else "", seed=cfg.seed,
        n_draws=int(fc["n_draws"].iat[0]) if len(fc) else 0, mode=cfg.risk["mode"], data_source_kind=kind,
        warnings=warnings, idempotency_key=sha256_obj([run_id, stage, competition, rec["sha256"]]),
    )


def _read(p: Path) -> pd.DataFrame:
    if not p.exists() or p.stat().st_size == 0:
        return pd.DataFrame()
    return pd.read_csv(p, dtype=str, keep_default_na=False)


def elite_board_for_run(run_dir: Path, run_id: str, cfg: EngineConfig, fc: pd.DataFrame, *, stage: str,
                        phase: str | None = None, grades: list[dict] | None = None) -> list[dict]:
    """Phase B (default) or POST_MATCH elite board for a run. Never filters, decides or alters frozen probabilities."""
    reg = IdentityRegistry.load()
    ecfg = load_elite_config(registry=reg)
    fixtures = {}
    for r in fc.to_dict("records"):
        home = str(r.get("is_home")).lower() == "true"
        fixtures[r["fixture_id"]] = {"fixture_id": r["fixture_id"], "lane": r["lane"], "kickoff_utc": r["kickoff_utc"],
                                     "home_team_id": r["team_id"] if home else r["opponent_team_id"],
                                     "away_team_id": r["opponent_team_id"] if home else r["team_id"]}
    lanes = {k: v.get("status") for k, v in cfg.competitions["lanes"].items()}
    common = dict(run_id=run_id, fixtures=list(fixtures.values()), forecasts=fc,
                  decisions=_read(run_dir / f"decisions_{run_id}.csv"), lane_status=lanes,
                  feature_flags=cfg.model.get("feature_flags", {}))
    if phase == "POST_MATCH":
        return build_board(ecfg, reg, phase="POST_MATCH", grades=pd.DataFrame(grades or []), **common)
    return build_board(ecfg, reg, phase=f"{str(stage).upper()}_B", pricing=_read(run_dir / f"pricing_board_{run_id}.csv"),
                       quotes=_read(run_dir / f"odds_snapshots_{run_id}.csv"), **common)


def run_grade(run_dir: Path, run_id: str, results: dict[tuple[str, str], OfficialResult],
              closes: dict[str, dict], book_rules: dict[str, BookRule], graded_at: datetime) -> dict:
    """Grade EVERY forecast row (passes get forecast-quality grades, no P&L). Append-only audit ledger."""
    fc = {r["forecast_id"]: r for r in pd.read_csv(run_dir / f"forecasts_{run_id}.csv", dtype=str,
                                                   keep_default_na=False).to_dict("records")}
    dec = pd.read_csv(run_dir / f"decisions_{run_id}.csv", dtype=str, keep_default_na=False).to_dict("records")
    snaps = {}
    p_snap = run_dir / f"odds_snapshots_{run_id}.csv"
    if p_snap.exists() and p_snap.stat().st_size > 0:
        snaps = {s["snapshot_id"]: s for s in pd.read_csv(p_snap, dtype=str, keep_default_na=False).to_dict("records")}
    ledger = AppendOnlyLedger(run_dir.parent.parent / "ledger" / "audit.jsonl")
    rows = []
    for d in dec:
        f = fc[d["forecast_id"]]
        f2 = {**f, **{k: float(f[k]) for k in ("p_raw_analytic",)}}
        p, _ = model_probability(f2)
        snap = snaps.get(d["snapshot_id"]) if d.get("snapshot_id") else None
        d_entry = float(snap["odds_decimal"]) if snap else None
        rule = book_rules.get(snap["rules_id"]) if snap and snap.get("rules_id") else None
        res = results.get((f["fixture_id"], f["player_id"]))
        d2 = {**d, "hypothetical_stake_units": float(d["hypothetical_stake_units"] or 0)}
        ar = grade_row(entry_id=f"{d['decision_id']}:grade", decision=d2, forecast=f, result=res, rule=rule,
                       d_entry=d_entry, close=closes.get(d["decision_id"]), graded_at=graded_at, p_model=p)
        rec = {**ar.model_dump(mode="json"), "decision": d["decision"], "fixture_id": f["fixture_id"],
               "player_id": f["player_id"], "p_model": p,
               "hypothetical_stake_units": d2["hypothetical_stake_units"]}
        # key covers the graded CONTENT, so a later official result or correction is appended (never lost) even while
        # book settlement stays PENDING under unverified rules; identical re-grades remain idempotent.
        content = sha256_obj([ar.settlement.value, ar.player_scored, ar.actual_participated, ar.actual_minutes,
                              ar.official_source, ar.close_quality.value, ar.clv_pct])[:16]
        ledger.append(rec, idempotency_key=f"{ar.entry_id}:{ar.settlement.value}:{content}")
        rows.append(rec)
    rep = gate_report(rows)
    hist = EliteHistory(run_dir.parent.parent / "ledger" / "elite_history.jsonl")
    hist.record_grades(rows, load_elite_config())
    fc_df = pd.read_csv(run_dir / f"forecasts_{run_id}.csv", dtype=str, keep_default_na=False)
    stage_v = str(fc_df["stage"].iat[0]) if len(fc_df) else "late"
    post = elite_board_for_run(run_dir, run_id, cfg_for_grade(), fc_df, stage=stage_v, phase="POST_MATCH", grades=rows)
    stamp = graded_at.strftime('%Y%m%dT%H%M%SZ')
    atomic_write_bytes(run_dir / f"elite_board_POST_MATCH_{run_id}_{stamp}.csv", rows_to_csv_bytes(post))
    hist.record_board([{**r, "observation_id": f"{r['observation_id']}:{stamp}"} for r in post])
    rep["elite_post_match_rows"] = len(post)
    atomic_write_bytes(run_dir / f"audit_{run_id}_{graded_at.strftime('%Y%m%dT%H%M%SZ')}.csv", rows_to_csv_bytes(rows))
    return rep


def cfg_for_grade() -> EngineConfig:
    from .config import load_config
    return load_config()


def snapshots_from_csv(path: Path) -> list[OddsSnapshot]:
    return [OddsSnapshot(**{k: (None if v == "" else v) for k, v in r.items()})
            for r in pd.read_csv(path, dtype=str, keep_default_na=False).to_dict("records")]
