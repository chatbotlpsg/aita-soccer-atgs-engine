"""Lightweight secret scan of repository text files (excludes virt/, .git/, data/, handoff/).

Exit 1 if a likely credential is found. Complements, not replaces, GitHub secret scanning.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKIP_DIRS = {".git", "virt", "data", "handoff", "logs", ".pytest_cache", ".ruff_cache", "__pycache__"}
PATTERNS = [
    re.compile(r"(?i)(api[_-]?key|apikey|secret|password|passwd|token)\s*[:=]\s*['\"][A-Za-z0-9_\-]{16,}['\"]"),
    re.compile(r"ghp_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}|sk-[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}"),
    re.compile(r"-----BEGIN (RSA |EC |OPENSSH )?PRIVATE KEY-----"),
]
TEXT_EXT = {".py", ".md", ".yaml", ".yml", ".txt", ".json", ".toml", ".cfg", ".ini", ".env", ".example", ".csv"}


def main() -> int:
    hits = []
    for p in ROOT.rglob("*"):
        if p.is_dir() or any(part in SKIP_DIRS for part in p.relative_to(ROOT).parts):
            continue
        if p.suffix.lower() not in TEXT_EXT and not p.name.startswith(".env"):
            continue
        if p.name == "secret_scan.py":
            continue
        try:
            text = p.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for pat in PATTERNS:
            for m in pat.finditer(text):
                hits.append(f"{p.relative_to(ROOT)}: {m.group(0)[:12]}...")
    if p_env := [x for x in ROOT.glob(".env*") if x.name != ".env.example"]:
        hits += [f"{x.name}: local env file present (ensure git-ignored, never committed)" for x in p_env]
    for h in hits:
        print("POSSIBLE SECRET:", h)
    print(f"secret scan: {len(hits)} finding(s)")
    return 1 if hits else 0


if __name__ == "__main__":
    sys.exit(main())
