from datetime import UTC, datetime, timedelta

import pytest
import yaml

from aita_atgs.config import CONFIG_DIR, assert_shadow, load_config
from aita_atgs.errors import NonShadowModeError
from aita_atgs.schemas import Decision, DecisionRow, Fixture, ForecastRow


@pytest.mark.parametrize("mode", ["live", "LIVE", "Shadow", "paper", "", None, "shadow "])
def test_non_shadow_refused(mode):
    with pytest.raises(NonShadowModeError):
        assert_shadow(mode)


def _copy_cfg(tmp_path):
    for f in ("competitions.yaml", "model.yaml", "risk.yaml"):
        (tmp_path / f).write_text((CONFIG_DIR / f).read_text())


def test_config_refuses_live(tmp_path):
    _copy_cfg(tmp_path)
    r = yaml.safe_load((tmp_path / "risk.yaml").read_text())
    r["mode"] = "live"
    (tmp_path / "risk.yaml").write_text(yaml.safe_dump(r))
    with pytest.raises(NonShadowModeError):
        load_config(tmp_path)
    r["mode"] = "shadow"
    r["live_exposure_usd"] = 100
    (tmp_path / "risk.yaml").write_text(yaml.safe_dump(r))
    with pytest.raises(NonShadowModeError):
        load_config(tmp_path)


def test_env_mode_refused(monkeypatch):
    monkeypatch.setenv("AITA_ATGS_RISK_MODE", "live")
    with pytest.raises(NonShadowModeError):
        load_config()


def test_unapproved_competition_refused(tmp_path):
    _copy_cfg(tmp_path)
    c = yaml.safe_load((tmp_path / "competitions.yaml").read_text())
    c["lanes"]["SERIEA"] = {"status": "BLOCKED"}
    (tmp_path / "competitions.yaml").write_text(yaml.safe_dump(c))
    with pytest.raises(ValueError):
        load_config(tmp_path)


def test_all_lanes_blocked_by_default(cfg):
    assert set(cfg.competitions["lanes"]) == {"LALIGA", "UCL", "EPL", "BUNDESLIGA", "LIGUE1"}
    assert all(v["status"] == "BLOCKED" for v in cfg.competitions["lanes"].values())


def test_naive_datetime_rejected():
    with pytest.raises(ValueError):
        Fixture(fixture_id="f", lane="EPL", season="s", kickoff_utc=datetime(2026, 1, 1), home_team_id="a",
                away_team_id="b")


def test_stake_only_on_paper_candidate():
    kw = dict(decision_id="d", forecast_id="f", snapshot_id=None, lane="EPL", fixture_id="x", player_id="p",
              strategy="S", reason_codes="", decided_at_utc=datetime.now(UTC), policy_version="v")
    with pytest.raises(ValueError):
        DecisionRow(decision=Decision.PASS, hypothetical_stake_units=1.0, **kw)
    DecisionRow(decision=Decision.PAPER_CANDIDATE, hypothetical_stake_units=1.0, **kw)


def test_forecast_lookahead_rejected():
    ko = datetime(2026, 12, 9, 20, tzinfo=UTC)
    base = dict(forecast_id="f", run_id="r", stage="early", lane="UCL", fixture_id="x", kickoff_utc=ko, player_id="p",
                player_name="n", team_id="t", opponent_team_id="o", is_home=True, start_status="PROJECTED",
                p_start=0.5, p_participate=0.7, expected_minutes=50, minutes_scenarios="[]", lambda_team_np=1.2,
                player_share=0.2, lambda_np_expected=0.1, lambda_pk_expected=0.0, p_raw_analytic=0.1,
                model_version="m", config_hash="c", data_hash="d", seed=1, n_draws=1, source_kind="SYNTHETIC_TEST")
    ForecastRow(as_of_utc=ko - timedelta(hours=2), frozen_at_utc=ko - timedelta(hours=1), **base)
    with pytest.raises(ValueError):
        ForecastRow(as_of_utc=ko + timedelta(minutes=1), frozen_at_utc=ko + timedelta(minutes=2), **base)
