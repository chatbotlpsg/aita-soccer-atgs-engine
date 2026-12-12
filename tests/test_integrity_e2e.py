import json
import zipfile
from datetime import UTC, datetime, timedelta

import pandas as pd
import pytest

from aita_atgs.backtest import walk_forward
from aita_atgs.errors import FreezeViolationError, NonShadowModeError
from aita_atgs.handoff_builder import build_handoff, verify_handoff
from aita_atgs.ledger import AppendOnlyLedger, freeze_forecasts, verify_freeze
from aita_atgs.lineup_intelligence import apply_intelligence
from aita_atgs.schemas import IntelligenceItem, StartStatus
from aita_atgs.statsbomb_open import convert_match

FILES = {n: b"a,b\n1,2\n" for n in ("forecasts.csv", "odds_snapshots.csv", "pricing_board.csv", "decisions.csv")}
FILES["evidence.jsonl"] = b'{"x": 1}\n'
FILES["elite_goalscorer_board.csv"] = b"board\nELITE_GOALSCORER_BOARD\n"
HKW = dict(run_id="R1", stage="early", competition="UCL", slate_local_date="2026-12-09", model_version="m",
           config_hash="c", input_hashes={}, data_cutoff="x", seed=1, n_draws=10, data_source_kind="SYNTHETIC_TEST",
           warnings=[], idempotency_key="k")


def test_freeze_immutable_and_tamper_detected(tmp_path):
    freeze_forecasts([{"a": 1, "b": 0.5}], tmp_path, "R1")
    with pytest.raises(FreezeViolationError):
        freeze_forecasts([{"a": 2, "b": 0.6}], tmp_path, "R1")
    verify_freeze(tmp_path / "forecasts_R1.freeze.json")
    p = tmp_path / "forecasts_R1.csv"
    p.write_text(p.read_text().replace("0.5", "0.9"))
    with pytest.raises(FreezeViolationError):
        verify_freeze(tmp_path / "forecasts_R1.freeze.json")


def test_ledger_idempotent_and_chain(tmp_path):
    lg = AppendOnlyLedger(tmp_path / "l.jsonl")
    assert lg.append({"x": 1}, "k1") is True
    assert lg.append({"x": 1}, "k1") is False  # idempotent retry
    lg.append({"x": 2, "correction_of": "k1", "reason": "official result corrected"}, "k2")
    assert lg.verify_chain() == 2
    lines = (tmp_path / "l.jsonl").read_text().splitlines()
    (tmp_path / "l.jsonl").write_text(lines[1] + "\n")  # silent removal of first record
    with pytest.raises(FreezeViolationError):
        lg.verify_chain()


def test_handoff_build_verify_and_refusals(tmp_path):
    p = build_handoff(tmp_path, files=FILES, mode="shadow", **HKW)
    m = verify_handoff(p)
    assert m["mode"] == "shadow" and m["live_exposure_usd"] == 0 and "README.md" in m["file_checksums_sha256"]
    with pytest.raises(FreezeViolationError):
        build_handoff(tmp_path, files=FILES, mode="shadow", **HKW)  # never overwritten
    with pytest.raises(NonShadowModeError):
        build_handoff(tmp_path / "x", files=FILES, mode="live", **HKW)
    with pytest.raises(FreezeViolationError):
        build_handoff(tmp_path / "y", files={**FILES, "evidence.jsonl": b"api_" + b'key = "abcdef1234567890XYZ"'},
                      mode="shadow", **HKW)
    with pytest.raises(FreezeViolationError):
        build_handoff(tmp_path / "z", files={"forecasts.csv": b""}, mode="shadow", **HKW)
    # tamper
    t = tmp_path / "t.zip"
    with zipfile.ZipFile(p) as zin, zipfile.ZipFile(t, "w") as zout:
        for n in zin.namelist():
            zout.writestr(n, b"tampered" if n == "decisions.csv" else zin.read(n))
    with pytest.raises(FreezeViolationError):
        verify_handoff(t)


def _item(i, verification, observed, feature="start_status", new="CONFIRMED_OUT", player="P1"):
    return IntelligenceItem(item_id=i, fixture_id="F1", claim="c", source_url="https://example.invalid/x",
                            published_at=observed, observed_at=observed, verification=verification,
                            affected_player_id=player, affected_team_id="T1", feature=feature, new_value=new)


def test_intelligence_rules():
    ko = datetime(2026, 12, 9, 20, tzinfo=UTC)
    as_of = ko - timedelta(hours=1)
    st = apply_intelligence([
        _item("1", "OFFICIAL", ko - timedelta(hours=2)),
        _item("2", "UNVERIFIED", ko - timedelta(hours=2), player="P2"),
        _item("3", "OFFICIAL", ko - timedelta(minutes=30), player="P3"),  # after as_of: not known yet
        _item("4", "VERIFIED", ko - timedelta(hours=2), feature="penalty_order", new="P5,P6", player=None),
        _item("5", "CONFLICTING", ko - timedelta(hours=2), player="P7"),
    ], as_of, ko)
    assert st.status == {"P1": StartStatus.CONFIRMED_OUT}
    assert "P2" in st.watch and "P3" not in st.status and "P7" in st.watch
    assert st.penalty_order["T1"] == ["P5", "P6"]
    assert len(st.applied) == 2


def test_statsbomb_converter_minimal():
    match = {"match_id": 1, "match_date": "2015-08-08", "kick_off": "14:00:00.000",
             "home_team": {"home_team_id": 10}, "away_team": {"away_team_id": 20}, "home_score": 2, "away_score": 0}
    shot = lambda p, t, xg, typ, out, minute, period=1: {  # noqa: E731
        "type": {"name": "Shot"}, "team": {"id": t}, "player": {"id": p}, "period": period, "minute": minute, "second": 0,
        "shot": {"statsbomb_xg": xg, "type": {"name": typ}, "outcome": {"name": out}}}
    events = [shot(1, 10, 0.3, "Open Play", "Goal", 10), shot(1, 10, 0.78, "Penalty", "Goal", 50),
              shot(2, 20, 0.1, "Open Play", "Saved", 70), shot(1, 10, 0.5, "Open Play", "Goal", 100, period=3),
              {"type": {"name": "Pass"}, "team": {"id": 10}, "period": 2, "minute": 93, "second": 0}]
    lineups = [
        {"team_id": 10, "lineup": [
            {"player_id": 1, "player_name": "A", "positions": [{"position": "Center Forward", "from": "00:00", "to": None,
                                                                 "start_reason": "Starting XI"}]},
            {"player_id": 3, "player_name": "C", "positions": []}]},
        {"team_id": 20, "lineup": [
            {"player_id": 2, "player_name": "B", "positions": [{"position": "Left Wing", "from": "60:00", "to": None,
                                                                 "start_reason": "Substitution - On (Tactical)"}]}]},
    ]
    row, apps, flags = convert_match(match, lineups, events, "EPL", "2015/16")
    assert row["home_goals"] == 2 and row["home_pk_att"] == 1 and row["home_np_xg"] == pytest.approx(0.3)
    a = {x["player_id"]: x for x in apps}
    assert set(a) == {"SBP1", "SBP2"}  # unused sub excluded
    assert a["SBP1"]["goals"] == 2 and a["SBP1"]["pk_goals"] == 1 and a["SBP1"]["started"]
    assert a["SBP1"]["minutes"] == pytest.approx(93.0) and a["SBP2"]["minutes"] == pytest.approx(33.0)
    assert a["SBP1"]["position"] == "ST" and "KICKOFF_TZ_UNVERIFIED" in flags


def test_synthetic_end_to_end(tmp_path):
    from aita_atgs.demo import run_synthetic_demo
    out = run_synthetic_demo(n_draws=20_000, out_root=tmp_path / "data", n_fixtures=2)
    assert out["data_source_kind"] == "SYNTHETIC_TEST"
    assert set(out["price"]["decision_counts"]) == {"BLOCKED"}
    assert out["price"]["n_decisions"] == out["freeze"]["n_rows"]  # every forecast row gets a decision
    assert out["price"]["n_pricing"] == out["price"]["n_snapshots"]  # every valid quote priced
    assert out["grade"]["n_graded_forecasts"] == out["freeze"]["n_rows"]
    assert out["grade"]["promotion_authorized"] is False
    z = zipfile.ZipFile(out["handoff_zip"])
    names = set(z.namelist())
    assert {"manifest.json", "forecasts.csv", "odds_snapshots.csv", "pricing_board.csv", "decisions.csv",
            "evidence.jsonl", "README.md"} <= names
    man = json.loads(z.read("manifest.json"))
    assert man["mode"] == "shadow" and man["simulation_count"] == 20_000 and man["seed"]
    fc = pd.read_csv(z.open("forecasts.csv"))
    assert (pd.to_datetime(fc["frozen_at_utc"]) <= pd.to_datetime(fc["kickoff_utc"])).all()
    # determinism: rerun gives identical probabilities
    out2 = run_synthetic_demo(n_draws=20_000, out_root=tmp_path / "data2", n_fixtures=2)
    fc2 = pd.read_csv(out2["freeze"]["path"])
    assert fc["p_raw_mc"].tolist() == fc2["p_raw_mc"].tolist()


def test_walk_forward_ablation(synth, cfg):
    hist, _ = synth
    df, rep = walk_forward(hist, cfg, stage="late", max_folds=4, min_train_days=40, fold_days=14)
    assert {"p_A", "p_B", "p_C", "p_D", "p_E", "pc_A"} <= set(df.columns)
    first = df["fold"].min()
    f0 = df[df["fold"] == first]
    assert (f0["pc_B"] == f0["p_B"]).all()  # no past folds -> calibration cannot have seen the future
    assert rep["market_benchmark"].startswith("UNAVAILABLE")
    seg = rep["segments"].get("development") or rep["segments"]["holdout"]
    assert set(seg["variants"]) == {"A", "B", "C", "D", "E"}
    assert df["cutoff"].le(pd.to_datetime(df["match_id"].map(
        hist.matches.set_index("match_id")["kickoff_utc"]))).all()
