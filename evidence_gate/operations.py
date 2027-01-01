# -*- coding: utf-8 -*-
"""Operational readiness checks for the self-hosted EvidenceGate console."""
from __future__ import annotations

import json
import os
import secrets
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from evidence_gate import __version__, auth, human_decision

SERVICE_NAME = "evidencegate-console"


def _check(name: str, ok: bool, detail: str, *, required: bool = True) -> dict[str, Any]:
    return {"name": name, "ok": bool(ok), "required": bool(required), "detail": detail}


def data_dir_writable(data_dir: Path | None = None) -> tuple[bool, str]:
    base = Path(data_dir) if data_dir else auth.data_dir()
    try:
        base.mkdir(parents=True, exist_ok=True)
        probe = base / f".readiness_probe_{os.getpid()}_{secrets.token_hex(4)}"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
        return True, f"{base} is writable"
    except OSError as exc:
        return False, f"{base} is not writable: {exc}"


def readiness_report() -> dict[str, Any]:
    production = auth.is_production()
    checks: list[dict[str, Any]] = []

    writable, detail = data_dir_writable()
    checks.append(_check("data_dir_writable", writable, detail))

    # Signing key: production requires an explicit environment secret; local
    # development may generate a persistent key file beside the ledger.
    try:
        key = auth.signing_key(allow_create=not production)
        checks.append(
            _check(
                "ledger_signing_key",
                True,
                f"HMAC-SHA256 key id {auth.signing_key_id(key)} ({'environment' if os.environ.get('EVIDENCEGATE_SECRET_KEY') else 'local key file'})",
            )
        )
    except auth.AuthError as exc:
        checks.append(_check("ledger_signing_key", False, exc.message))

    try:
        users = auth.list_users()
        enabled = [u for u in users if not u.get("disabled")]
        reviewers = [u for u in enabled if u.get("role") == "reviewer"]
        checks.append(_check("user_store", True, f"{len(enabled)} enabled user(s), {len(reviewers)} reviewer(s)"))
        checks.append(
            _check(
                "reviewer_available",
                bool(reviewers),
                "At least one enabled reviewer is required for human decisions." if not reviewers else f"{len(reviewers)} enabled reviewer(s)",
            )
        )
    except auth.AuthError as exc:
        checks.append(_check("user_store", False, exc.message))
        checks.append(_check("reviewer_available", False, "User store could not be read."))

    ledger: dict[str, Any] | None = None
    try:
        report = human_decision.verify_decision_store()
        ledger = {
            "ok": report.get("ok"),
            "records": report.get("records"),
            "head_hash": report.get("head_hash"),
            "key_id": report.get("key_id"),
            "errors": report.get("errors"),
        }
        checks.append(
            _check(
                "decision_ledger",
                bool(report.get("ok")),
                f"{report.get('records', 0)} record(s), hash chain + HMAC verified" if report.get("ok") else "; ".join(report.get("errors") or ["verification failed"]),
            )
        )
    except human_decision.DecisionError as exc:
        checks.append(_check("decision_ledger", False, f"{exc.code}: {exc.message}"))

    if production:
        checks.append(
            _check(
                "secure_cookie",
                auth.cookie_secure(),
                "Session cookie is Secure." if auth.cookie_secure() else "EVIDENCEGATE_COOKIE_SECURE must not be disabled in production.",
            )
        )
        checks.append(
            _check(
                "explicit_secret",
                bool(os.environ.get("EVIDENCEGATE_SECRET_KEY", "").strip()),
                "EVIDENCEGATE_SECRET_KEY is set." if os.environ.get("EVIDENCEGATE_SECRET_KEY", "").strip() else "EVIDENCEGATE_SECRET_KEY must be set in production.",
            )
        )

    ok = all(c["ok"] for c in checks if c["required"])
    return {
        "ok": ok,
        "status": "ready" if ok else "not_ready",
        "service": SERVICE_NAME,
        "version": __version__,
        "mode": auth.env_mode(),
        "checked_at_utc": datetime.now(timezone.utc).isoformat(),
        "checks": checks,
        "ledger": ledger,
    }


def public_readiness_report() -> dict[str, Any]:
    """Sanitised readiness payload for the unauthenticated /api/ready probe.

    Load balancers need a pass/fail signal, not filesystem paths, user counts
    or ledger error details. Operators needing the full report use
    ``python console/ops.py readiness --json``.
    """
    report = readiness_report()
    return {
        "ok": report["ok"],
        "status": report["status"],
        "service": report["service"],
        "version": report["version"],
        "mode": report["mode"],
        "checked_at_utc": report["checked_at_utc"],
        "checks": [
            {"name": item["name"], "ok": item["ok"], "required": item["required"]}
            for item in report["checks"]
        ],
        "ledger": {"ok": report["ledger"]["ok"]} if report.get("ledger") else None,
    }


def health_payload() -> dict[str, Any]:
    return {
        "ok": True,
        "status": "alive",
        "service": SERVICE_NAME,
        "version": __version__,
        "checked_at_utc": datetime.now(timezone.utc).isoformat(),
    }
