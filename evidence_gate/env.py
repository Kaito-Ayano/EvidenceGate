# -*- coding: utf-8 -*-
"""Load local key=value configuration from the repository-root .env.

Shell environment variables take precedence. The .env file is gitignored and
values are never printed. This keeps local runs reproducible without putting
credentials in committed files.
"""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def load_project_env(root: Path | None = None) -> None:
    env_path = (root or ROOT) / ".env"
    if not env_path.is_file():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if key.startswith("export "):
            key = key[len("export ") :].strip()
        if not key or not all(part.isidentifier() for part in key.split(".")):
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        os.environ.setdefault(key, value)