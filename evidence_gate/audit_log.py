# -*- coding: utf-8 -*-
"""Append-only JSON Lines security audit events for the local console."""
from __future__ import annotations

import json
import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from evidence_gate import auth

_LOCK = threading.Lock()


def audit_log_path(data_dir_override: Path | None = None) -> Path:
    base = Path(data_dir_override) if data_dir_override else auth.data_dir()
    return base / "audit_events.jsonl"


def append_event(event: str, data_dir_override: Path | None = None, **fields: Any) -> None:
    """Best-effort security event log; never include passwords or raw tokens."""
    path = audit_log_path(data_dir_override)
    entry = {
        "ts_utc": datetime.now(timezone.utc).isoformat(),
        "event": event,
    }
    for key, value in fields.items():
        if value is not None:
            entry[key] = value
    line = json.dumps(entry, ensure_ascii=False, sort_keys=True) + "\n"
    try:
        with _LOCK:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as handle:
                handle.write(line)
            try:
                os.chmod(path, 0o600)
            except OSError:
                pass
    except OSError:
        # Audit logging failure must not crash a request; readiness reports file access issues.
        pass
