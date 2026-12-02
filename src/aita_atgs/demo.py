"""Deterministic SYNTHETIC end-to-end run: forecast -> freeze -> (synthetic) odds -> price -> decide
-> handoff ZIP -> settle/grade. All data and prices are synthetic test fixtures; every decision is
BLOCKED (SYNTHETIC_DATA_NOT_ELIGIBLE) and the manifest is tagged SYNTHETIC_TEST.
"""

from __future__ import annotations

import csv
import io
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from .audit_engine import OfficialResult
from .config import REPO_ROOT, load_config, sha256_file
from .handoff_builder import verify_handoff
from .lineup_intelligence import LineupState
from .odds_adapter import Crosswalk
from .pipeline import fit_bundle
from .risk_engine import BookRule
from .schemas import Fixture, Lane, Stage, StartStatus
from .synthetic import generate
from .workflow import run_forecast, run_grade, run_handoff, run_price

SYNTH_MAPPING = {
    "verified": True, "format": "csv",
    "columns": {"provider_event_id": "event", "provider_player_id": None, "player_name": "player",
                "bookmaker_id": "book", "market_type": "market", "side": "side", "line": None,
                "odds_american": "american", "odds_decimal": "decimal", "source_updated_at_utc": "updated",
                "fetched_at_utc": "fetched", "status": "status", "region": None},
}
SYNTH_RULE = BookRule("SYNTH-RULE-VOID-NONPARTICIPANT", void_if_no_participation=True, verified=True)


def run_synthetic_demo(n_draws: int = 500_000, out_root: Path | None = None, seed: int = 11, n_fixtures: int = 2) -> dict:
    cfg = load_config()
    hist, _ = generate(seed=seed)
    m = hist.matches[hist.matches["lane"] == "EPL"]
    target = m.iloc[int(len(m) * 0.85):].head(n_fixtures)
    first_ko = target["kickoff_utc"].min()
    cutoff = first_ko - pd.Timedelta(hours=12)
    as_of = (first_ko - pd.Timedelta(hours=1)).to_pydatetime()
    bundle = fit_bundle(hist, cutoff, cfg)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    run_id = f"synthetic-demo-{stamp}"
    root = Path(out_root) if out_root else REPO_ROOT / "data"
    run_dir = root / "runs" / run_id
    fixtures, lineups, squads = [], {}, {}
    apps = hist.appearances
    for r in target.itertuples():
        fx = Fixture(fixture_id=r.match_id, lane=Lane.EPL, season=r.season, kickoff_utc=r.kickoff_utc.to_pydatetime(),
                     home_team_id=r.home_team_id, away_team_id=r.away_team_id)
        fixtures.append(fx)
        a = apps[apps["match_id"] == r.match_id]
        st = a[a["started"] & ~a["is_goalkeeper"]]
        lineups[fx.fixture_id] = LineupState(status={p: StartStatus.CONFIRMED_STARTER for p in st["player_id"]})
        squads[fx.fixture_id] = {t: [(p, p, pos) for p, pos in zip(g["player_id"], g["position"], strict=True)]
                                 for t, g in st.groupby("team_id")}
    # late as_of may precede later fixtures; all target fixtures are after as_of by construction
    as_of = min(as_of, min(f.kickoff_utc for f in fixtures) - timedelta(minutes=30))
    freeze = run_forecast(bundle, fixtures, Stage.LATE, as_of, cfg, run_dir, run_id, lineups=lineups,
                          squads=squads, n_draws=n_draws)
    # ---- synthetic odds export, created only AFTER the freeze ----
    fc = pd.read_csv(freeze["path"])
    rng = np.random.default_rng(seed)
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["event", "player", "book", "market", "side", "american", "decimal", "updated", "fetched", "status"])
    decision_time = as_of + timedelta(minutes=1)
    for row in fc.itertuples():
        for book in ("SYNTHETIC_BOOK_A", "SYNTHETIC_BOOK_B"):
            p = max(min(row.p_raw_mc * float(np.exp(rng.normal(0, 0.15))) * 1.08, 0.95), 0.01)
            dec = round(1.0 / p, 2)
            if dec <= 1.01:
                continue
            am = round(100 * (dec - 1)) if dec >= 2 else round(-100 / (dec - 1))
            ts = (decision_time - timedelta(seconds=30)).isoformat()
            w.writerow([f"SYN_EVT_{row.fixture_id}", row.player_name, book, "ATGS", "YES", am, dec, ts, ts, "OPEN"])
    export = run_dir / f"SYNTHETIC_odds_export_{run_id}.csv"
    export.write_text(buf.getvalue(), encoding="utf-8")
    events = {f"SYN_EVT_{f.fixture_id}": {"fixture_id": f.fixture_id, "kickoff_utc": f.kickoff_utc, "season": f.season}
              for f in fixtures}
    cw = Crosswalk(events, {}, {f.fixture_id: [(r.player_id, r.player_name, r.team_id)
                                               for r in fc[fc["fixture_id"] == f.fixture_id].itertuples()]
                                for f in fixtures})
    price = run_price(Path(freeze["path"]).with_suffix(".freeze.json"), export, SYNTH_MAPPING, cw, cfg, lane=Lane.EPL,
                      decision_time=decision_time, run_dir=run_dir, book_rules={},
                      uncertainty_validated=False)
    zpath = run_handoff(run_dir, run_id, cfg, stage="late", competition="EPL", slate_date=fixtures[0].kickoff_utc,
                        out_dir=root.parent / "handoff" / "synthetic" if out_root else REPO_ROOT / "handoff" / "synthetic")
    manifest = verify_handoff(zpath)
    # ---- settlement with synthetic official results ----
    results = {}
    for f in fixtures:
        a = apps[apps["match_id"] == f.fixture_id].set_index("player_id")
        for pid in fc[fc["fixture_id"] == f.fixture_id]["player_id"]:
            part = pid in a.index
            results[(f.fixture_id, pid)] = OfficialResult(
                f.fixture_id, pid, part, float(a.at[pid, "minutes"]) if part else 0.0,
                int(a.at[pid, "goals"]) if part else 0, source="SYNTHETIC_TEST")
    grade = run_grade(run_dir, run_id, results, closes={}, book_rules={SYNTH_RULE.rules_id: SYNTH_RULE},
                      graded_at=fixtures[-1].kickoff_utc + timedelta(hours=3))
    return {"run_id": run_id, "freeze": freeze, "price": price, "handoff_zip": str(zpath),
            "handoff_sha256": sha256_file(zpath), "manifest_warnings": manifest["warnings"],
            "data_source_kind": manifest["data_source_kind"], "grade": {k: grade[k] for k in (
                "n_forecast_rows", "n_graded_forecasts", "brier_all", "logloss_all", "gates", "promotion_authorized")}}
