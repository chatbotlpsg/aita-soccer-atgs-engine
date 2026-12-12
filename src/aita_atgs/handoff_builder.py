"""Immutable trading-agent handoff ZIP: manifest + checksums, secret scan, never overwritten."""

from __future__ import annotations

import io
import json
import re
import subprocess
import zipfile
from datetime import UTC, datetime
from pathlib import Path

from . import SCHEMA_VERSION, __version__
from .config import REPO_ROOT, sha256_bytes
from .errors import FreezeViolationError, NonShadowModeError
from .ledger import atomic_write_bytes

REQUIRED_FILES = ("forecasts.csv", "odds_snapshots.csv", "pricing_board.csv", "decisions.csv", "evidence.jsonl",
                  "elite_goalscorer_board.csv")
SECRET_PATTERNS = [
    re.compile(rb"(?i)(api[_-]?key|apikey|secret|password|passwd|bearer)\s*[:=]\s*['\"]?[A-Za-z0-9_\-]{12,}"),
    re.compile(rb"(?i)authorization:\s*\S+"),
    re.compile(rb"ghp_[A-Za-z0-9]{30,}|sk-[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}"),
]

README = """# AITA ATGS handoff package (SHADOW ONLY)

Machine-readable artifacts are authoritative; this README is narrative only.
* forecasts.csv - immutable independent forecasts frozen BEFORE odds were read.
* odds_snapshots.csv - normalized AITA Odds API Agent quotes (separate from forecasts).
* pricing_board.csv - break-even, EV point/low, benchmark method per quote.
* decisions.csv - deterministic gate outcome + reason codes for EVERY forecast row.
* evidence.jsonl - provenance, applied intelligence, simulation diagnostics.
* elite_goalscorer_board.csv - ELITE_GOALSCORER_BOARD: one row per owner-designated elite player per eligible
  fixture (or NO_ELIGIBLE_FIXTURE_IN_RUN). Mandatory modelling candidates, NOT recommendations; decisions are the
  pipeline's own gates copied verbatim (PASS/BLOCKED/unavailable rows included).
* manifest.json - run lineage, hashes, seed, n_draws, mode, warnings.

Mode: shadow. Live exposure: $0. The trading agent may audit and recommend paper decisions
within these gates; it may not invent probabilities, edit records, or authorise live trades.
If manifest.data_source_kind == SYNTHETIC_TEST this package is an engineering fixture and must
never be used for any decision.
"""


def code_commit() -> str:
    try:
        out = subprocess.run(["git", "rev-parse", "HEAD"], cwd=REPO_ROOT, capture_output=True, text=True, timeout=10)
        dirty = subprocess.run(["git", "status", "--porcelain"], cwd=REPO_ROOT, capture_output=True, text=True, timeout=10)
        c = out.stdout.strip() or "UNKNOWN"
        return c + ("-dirty" if dirty.stdout.strip() else "")
    except Exception:  # noqa: BLE001
        return "UNKNOWN"


def scan_secrets(name: str, data: bytes) -> None:
    for pat in SECRET_PATTERNS:
        if pat.search(data):
            raise FreezeViolationError(f"Possible secret detected in handoff file {name}; package refused")


def build_handoff(out_dir: Path, *, run_id: str, stage: str, competition: str, slate_local_date: str,
                  files: dict[str, bytes], model_version: str, config_hash: str, input_hashes: dict,
                  data_cutoff: str, seed: int, n_draws: int, mode: str, data_source_kind: str,
                  warnings: list[str], idempotency_key: str) -> Path:
    if mode != "shadow":
        raise NonShadowModeError("handoff mode must be shadow")
    missing = [f for f in REQUIRED_FILES if f not in files]
    if missing:
        raise FreezeViolationError(f"handoff missing required files: {missing}")
    files = dict(files)
    files.setdefault("README.md", README.encode())
    for n, b in files.items():
        scan_secrets(n, b)
    manifest = {
        "schema_version": SCHEMA_VERSION, "engine_version": __version__, "run_id": run_id, "stage": stage,
        "competition": competition, "generated_at_utc": datetime.now(UTC).isoformat(),
        "slate_local_date": slate_local_date, "report_timezone": "America/Chicago", "code_commit": code_commit(),
        "model_version": model_version, "config_hash": config_hash, "input_hashes": input_hashes,
        "data_cutoff": data_cutoff, "seed": seed, "simulation_count": n_draws, "mode": mode,
        "live_exposure_usd": 0, "data_source_kind": data_source_kind, "warnings": warnings,
        "idempotency_key": idempotency_key,
        "file_checksums_sha256": {n: sha256_bytes(b) for n, b in sorted(files.items())},
    }
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for n in sorted(files):
            zi = zipfile.ZipInfo(n, date_time=(2026, 1, 1, 0, 0, 0))
            zi.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(zi, files[n])
        zi = zipfile.ZipInfo("manifest.json", date_time=(2026, 1, 1, 0, 0, 0))
        z.writestr(zi, json.dumps(manifest, indent=2, sort_keys=True))
    path = Path(out_dir) / f"AITA_ATGS_HANDOFF_{competition}_{slate_local_date}_{stage}_{run_id}.zip"
    atomic_write_bytes(path, buf.getvalue())  # refuses overwrite
    return path


def verify_handoff(path: Path) -> dict:
    with zipfile.ZipFile(path) as z:
        manifest = json.loads(z.read("manifest.json"))
        for n, h in manifest["file_checksums_sha256"].items():
            if sha256_bytes(z.read(n)) != h:
                raise FreezeViolationError(f"checksum mismatch for {n}")
        extra = set(z.namelist()) - set(manifest["file_checksums_sha256"]) - {"manifest.json"}
        if extra:
            raise FreezeViolationError(f"unlisted files in package: {sorted(extra)}")
    if manifest.get("mode") != "shadow":
        raise NonShadowModeError("package is not shadow mode")
    return manifest
