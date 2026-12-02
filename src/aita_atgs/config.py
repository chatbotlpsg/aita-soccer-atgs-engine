"""Configuration loading with fail-closed validation and deterministic hashing."""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from .errors import NonShadowModeError

LANES = ("LALIGA", "UCL", "EPL", "BUNDESLIGA", "LIGUE1")
REPO_ROOT = Path(__file__).resolve().parents[2]
CONFIG_DIR = REPO_ROOT / "config"


def canonical_json(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str)


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def sha256_obj(obj: Any) -> str:
    return sha256_bytes(canonical_json(obj).encode("utf-8"))


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def load_yaml(path: Path) -> dict:
    with open(path, encoding="utf-8") as f:
        data = yaml.safe_load(f)
    if not isinstance(data, dict):
        raise ValueError(f"Config {path} is not a mapping")
    return data


def assert_shadow(mode: str | None) -> None:
    """Refuse any runtime mode other than 'shadow' (case-sensitive, exact)."""
    if mode != "shadow":
        raise NonShadowModeError(f"Refusing non-shadow runtime mode: {mode!r}. Only 'shadow' is permitted.")


@dataclass(frozen=True)
class EngineConfig:
    competitions: dict
    model: dict
    risk: dict
    config_hash: str

    @property
    def seed(self) -> int:
        return int(self.model["seed"])


def load_config(config_dir: Path | None = None) -> EngineConfig:
    cdir = Path(config_dir) if config_dir else CONFIG_DIR
    comps = load_yaml(cdir / "competitions.yaml")
    model = load_yaml(cdir / "model.yaml")
    risk = load_yaml(cdir / "risk.yaml")
    assert_shadow(risk.get("mode"))
    env_mode = os.environ.get("AITA_ATGS_RISK_MODE")
    if env_mode is not None:
        assert_shadow(env_mode)
    if float(risk.get("live_exposure_usd", 0)) != 0.0:
        raise NonShadowModeError("live_exposure_usd must be 0 in shadow mode")
    lanes = comps.get("lanes", {})
    unknown = set(lanes) - set(LANES)
    if unknown:
        raise ValueError(f"Unapproved competitions in config: {sorted(unknown)} (owner approval required)")
    h = sha256_obj({"competitions": comps, "model": model, "risk": risk})
    return EngineConfig(competitions=comps, model=model, risk=risk, config_hash=h)
