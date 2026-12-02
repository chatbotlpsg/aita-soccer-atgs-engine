"""Append-only, atomic, hash-verified storage for frozen forecasts, decisions and audit events."""

from __future__ import annotations

import csv
import io
import json
import os
import tempfile
from datetime import UTC, datetime
from pathlib import Path

from .config import sha256_bytes, sha256_file
from .errors import FreezeViolationError


def atomic_write_bytes(path: Path, data: bytes, *, overwrite: bool = False) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and not overwrite:
        raise FreezeViolationError(f"Refusing to overwrite existing immutable artifact: {path}")
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp_", suffix=path.suffix)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        if path.exists() and not overwrite:
            raise FreezeViolationError(f"Artifact appeared concurrently: {path}")
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def rows_to_csv_bytes(rows: list[dict]) -> bytes:
    if not rows:
        return b""
    cols = list(rows[0].keys())
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=cols, lineterminator="\n")
    w.writeheader()
    for r in rows:
        w.writerow({k: ("" if r.get(k) is None else r.get(k)) for k in cols})
    return buf.getvalue().encode("utf-8")


def freeze_forecasts(rows: list[dict], out_dir: Path, run_id: str) -> dict:
    """Write forecasts once; returns freeze record {path, sha256, frozen_at}. Never overwrites."""
    data = rows_to_csv_bytes(rows)
    path = Path(out_dir) / f"forecasts_{run_id}.csv"
    atomic_write_bytes(path, data)
    rec = {"run_id": run_id, "path": str(path), "sha256": sha256_bytes(data), "n_rows": len(rows),
           "frozen_at_utc": datetime.now(UTC).isoformat()}
    atomic_write_bytes(Path(out_dir) / f"forecasts_{run_id}.freeze.json",
                       json.dumps(rec, indent=2, sort_keys=True).encode())
    return rec


def verify_freeze(freeze_record_path: Path) -> dict:
    rec = json.loads(Path(freeze_record_path).read_text(encoding="utf-8"))
    actual = sha256_file(Path(rec["path"]))
    if actual != rec["sha256"]:
        raise FreezeViolationError(f"Frozen forecast hash mismatch for {rec['path']}")
    return rec


class AppendOnlyLedger:
    """JSONL ledger. Each line carries prev-hash chaining so silent edits/removals are detectable."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def _last_hash(self) -> str:
        if not self.path.exists():
            return "GENESIS"
        last = None
        with open(self.path, encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    last = line
        return json.loads(last)["entry_hash"] if last else "GENESIS"

    def keys(self) -> set[str]:
        if not self.path.exists():
            return set()
        with open(self.path, encoding="utf-8") as f:
            return {json.loads(line)["idempotency_key"] for line in f if line.strip()}

    def append(self, record: dict, idempotency_key: str) -> bool:
        """Append once per idempotency key; returns False if already present (idempotent retry)."""
        if idempotency_key in self.keys():
            return False
        body = {"idempotency_key": idempotency_key, "recorded_at_utc": datetime.now(UTC).isoformat(),
                "prev_hash": self._last_hash(), "record": record}
        body["entry_hash"] = sha256_bytes(json.dumps(body, sort_keys=True, default=str).encode())
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(json.dumps(body, sort_keys=True, default=str) + "\n")
            f.flush()
            os.fsync(f.fileno())
        return True

    def verify_chain(self) -> int:
        prev = "GENESIS"
        n = 0
        if not self.path.exists():
            return 0
        with open(self.path, encoding="utf-8") as f:
            for line in f:
                if not line.strip():
                    continue
                e = json.loads(line)
                h = e.pop("entry_hash")
                if e["prev_hash"] != prev or sha256_bytes(json.dumps(e, sort_keys=True, default=str).encode()) != h:
                    raise FreezeViolationError(f"Ledger chain broken at entry {n} in {self.path}")
                prev = h
                n += 1
        return n

    def records(self) -> list[dict]:
        if not self.path.exists():
            return []
        with open(self.path, encoding="utf-8") as f:
            return [json.loads(line)["record"] for line in f if line.strip()]
