"""Append-only audit log. One JSON line per question, whatever the outcome.

Each record carries the hash of the previous record, so an edited or deleted line breaks the
chain and `verify()` reports it. The assistant's database account cannot write to MySQL at all,
so the log lives in a file that only the application writes to.
"""
from __future__ import annotations

import hashlib
import json
import threading
from datetime import datetime, timezone
from pathlib import Path

from .config import settings

_LOCK = threading.Lock()
_GENESIS = "0" * 64


def _last_hash(path: Path) -> str:
    if not path.exists() or path.stat().st_size == 0:
        return _GENESIS
    with path.open("rb") as f:
        last = f.read().splitlines()[-1]
    return json.loads(last)["hash"]


def log(record: dict, path: Path | None = None) -> dict:
    path = path or settings().audit_log
    path.parent.mkdir(parents=True, exist_ok=True)
    with _LOCK:
        entry = {"ts": datetime.now(timezone.utc).isoformat(timespec="seconds"), **record,
                 "prev_hash": _last_hash(path)}
        entry["hash"] = hashlib.sha256(json.dumps(entry, sort_keys=True, default=str).encode()).hexdigest()
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, default=str) + "\n")
    return entry


def read(path: Path | None = None, last: int | None = None) -> list[dict]:
    path = path or settings().audit_log
    if not path.exists():
        return []
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    return rows[-last:] if last else rows


def verify(path: Path | None = None) -> tuple[bool, str]:
    """Checks the hash chain. Returns (ok, message)."""
    prev = _GENESIS
    for n, entry in enumerate(read(path), start=1):
        body = {k: v for k, v in entry.items() if k != "hash"}
        expected = hashlib.sha256(json.dumps(body, sort_keys=True, default=str).encode()).hexdigest()
        if entry.get("prev_hash") != prev or entry.get("hash") != expected:
            return False, f"Audit log altered at record {n}."
        prev = entry["hash"]
    return True, "Audit log intact."
