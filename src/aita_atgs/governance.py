"""Research governance: data licence register, consumed-holdout registry, champion record,
and probability-affecting feature flags. All checks fail closed."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from .config import CONFIG_DIR, EngineConfig, load_yaml
from .historical import HistoricalData

UNVALIDATED_FEATURE_FLAGS = ("form_adjustment", "tactical_adjustment")


def load_governance(config_dir: Path | None = None) -> dict:
    cdir = Path(config_dir) if config_dir else CONFIG_DIR
    out = {}
    for key, fname in (("licences", "data_licences.yaml"), ("holdouts", "holdout_registry.yaml"),
                       ("champion", "champion.yaml")):
        p = cdir / fname
        out[key] = load_yaml(p) if p.exists() else {}
    return out


def assert_feature_flags(cfg: EngineConfig) -> dict:
    """Return feature flags; refuse enabling probability adjustments that have not been validated."""
    ff = dict(cfg.model.get("feature_flags", {}))
    on = [k for k in UNVALIDATED_FEATURE_FLAGS if ff.get(k)]
    if on:
        raise ValueError(f"Feature flags {on} adjust probabilities but are not validated (research features only)")
    return ff


def data_sources(hist: HistoricalData) -> list[str]:
    if hist.source_kind == "SYNTHETIC_TEST":
        return ["synthetic"]
    m = hist.matches
    if "source" not in m.columns or m["source"].isna().all():
        return ["UNKNOWN_SOURCE"]
    return sorted({str(s) if pd.notna(s) and str(s) else "UNKNOWN_SOURCE" for s in m["source"]})


def licence_flags(sources: list[str], licences: dict) -> list[str]:
    """``LICENCE_UNRESOLVED:<source>`` for every source not confirmed for commercial model training."""
    reg = (licences or {}).get("sources", {})
    flags = []
    for s in sources:
        r = reg.get(s)
        if not r or r.get("status") != "CONFIRMED" or not r.get("commercial_model_training"):
            flags.append(f"LICENCE_UNRESOLVED:{s}")
    return flags


def consumed_holdout_overlap(df: pd.DataFrame, holdouts: dict, sources: list[str],
                             time_col: str = "cutoff") -> list[str]:
    """Return ids of consumed holdouts whose window overlaps evaluated rows from the same source."""
    hits = []
    if df.empty or time_col not in df.columns:
        return hits
    t = pd.to_datetime(df[time_col], utc=True)
    for h in (holdouts or {}).get("consumed", []):
        if h.get("source") not in sources:
            continue
        lo, hi = pd.Timestamp(h["start_utc"]), pd.Timestamp(h["end_utc"])
        lanes = set(h.get("lanes", []))
        sel = (t >= lo) & (t < hi)
        if lanes and "lane" in df.columns:
            sel &= df["lane"].isin(lanes)
        if bool(sel.any()):
            hits.append(h["id"])
    return hits


MARKET_ONLY_LABEL = "MARKET_ONLY_RESEARCH"


def assert_no_market_only(df: pd.DataFrame, context: str) -> None:
    """Market-only observations (no frozen independent model probability) must never enter model
    EV, ROI, calibration or official validation samples."""
    if df is None or len(df) == 0:
        return
    if "research_label" in df.columns and (df["research_label"] == MARKET_ONLY_LABEL).any():
        raise ValueError(f"{context}: MARKET_ONLY_RESEARCH rows are excluded from model EV/ROI/calibration/validation")
