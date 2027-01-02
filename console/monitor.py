#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""External health, readiness, ledger and security-signal monitor for EvidenceGate.

This script is intentionally independent of the console process. It probes the
public health/readiness endpoints, optionally verifies the local ledger and
scans the append-only audit log on the same host, writes JSONL alerts, and can
POST a chat webhook payload (Slack-compatible by default; Feishu/Lark, DingTalk
and WeCom incoming-bot envelopes are detected from the URL host).

Examples:
  python console/monitor.py --once --base-url http://127.0.0.1:8765
  python console/monitor.py --once --base-url https://eg.example.org \
      --data-dir D:\\EvidenceGate\\data --webhook-url https://hooks.example.org/...
"""
from __future__ import annotations

import argparse
import json
import os
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

AUDIT_EVENTS = {
    "login_failed",
    "login_throttled",
    "access_denied",
    "csrf_failed",
    "origin_rejected",
    "internal_error",
}


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def parse_iso(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


@dataclass
class MonitorConfig:
    base_url: str = "http://127.0.0.1:8765"
    state_file: Path = Path("monitor_state.json")
    alert_log: Path = Path("monitor_alerts.jsonl")
    data_dir: Path | None = None
    webhook_url: str | None = None
    ca_cert: Path | None = None
    timeout_seconds: float = 5.0
    ready_fail_threshold: int = 2
    login_fail_threshold: int = 5
    access_denied_threshold: int = 3
    audit_window_seconds: int = 300
    cooldown_seconds: int = 900
    fail_on_alert: bool = False
    once: bool = True
    interval_seconds: int = 60


@dataclass
class ProbeResult:
    url: str
    status: int | None
    body: Any
    error: str | None = None


@dataclass
class MonitorState:
    ready_failures: int = 0
    last_ready_ok: bool | None = None
    last_alert_at: dict[str, str] = field(default_factory=dict)
    audit_offset: int = 0
    audit_window: list[dict[str, Any]] = field(default_factory=list)

    @classmethod
    def load(cls, path: Path) -> "MonitorState":
        if not path.is_file():
            return cls()
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return cls()
        if not isinstance(raw, dict):
            return cls()
        state = cls()
        state.ready_failures = int(raw.get("ready_failures") or 0)
        last_ready_ok = raw.get("last_ready_ok")
        state.last_ready_ok = last_ready_ok if isinstance(last_ready_ok, bool) else None
        last_alert_at = raw.get("last_alert_at")
        state.last_alert_at = dict(last_alert_at) if isinstance(last_alert_at, dict) else {}
        state.audit_offset = int(raw.get("audit_offset") or 0)
        audit_window = raw.get("audit_window")
        state.audit_window = [row for row in audit_window if isinstance(row, dict)] if isinstance(audit_window, list) else []
        return state

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "ready_failures": self.ready_failures,
            "last_ready_ok": self.last_ready_ok,
            "last_alert_at": self.last_alert_at,
            "audit_offset": self.audit_offset,
            "audit_window": self.audit_window,
        }
        tmp = path.with_name(path.name + f".tmp-{os.getpid()}")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, path)


def probe_json(url: str, timeout_seconds: float, ca_cert: Path | None = None) -> ProbeResult:
    request = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "evidencegate-monitor/1"})
    status: int | None = None
    body: Any = None
    context = None
    if ca_cert and url.lower().startswith("https://"):
        try:
            context = ssl.create_default_context(cafile=str(ca_cert))
        except (OSError, ssl.SSLError) as exc:
            return ProbeResult(url=url, status=None, body=None, error=f"CA certificate error: {exc}")
    try:
        if context is not None:
            with urllib.request.urlopen(request, timeout=timeout_seconds, context=context) as response:
                status = int(response.status)
                raw = response.read()
        else:
            with urllib.request.urlopen(request, timeout=timeout_seconds) as response:
                status = int(response.status)
                raw = response.read()
    except urllib.error.HTTPError as exc:
        status = int(exc.code)
        raw = exc.read()
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return ProbeResult(url=url, status=None, body=None, error=f"{type(exc).__name__}: {exc}")
    if raw:
        try:
            body = json.loads(raw.decode("utf-8", errors="replace"))
        except ValueError:
            body = raw.decode("utf-8", errors="replace")[:500]
    return ProbeResult(url=url, status=status, body=body, error=None)


def _cooldown_active(state: MonitorState, kind: str, now: datetime, cooldown_seconds: int) -> bool:
    last = parse_iso(state.last_alert_at.get(kind))
    return bool(last and (now - last).total_seconds() < cooldown_seconds)


def _maybe_alert(
    alerts: list[dict[str, Any]],
    suppressed: list[str],
    state: MonitorState,
    *,
    kind: str,
    severity: str,
    message: str,
    details: dict[str, Any],
    now: datetime,
    cooldown_seconds: int,
) -> None:
    if _cooldown_active(state, kind, now, cooldown_seconds):
        suppressed.append(kind)
        return
    state.last_alert_at[kind] = iso(now)
    alerts.append(
        {
            "schema_version": "evidencegate_alert_v1",
            "ts_utc": iso(now),
            "kind": kind,
            "severity": severity,
            "message": message,
            "details": details,
            "source": "console/monitor.py",
        }
    )


def _scan_audit_log(config: MonitorConfig, state: MonitorState, now: datetime) -> dict[str, int]:
    if not config.data_dir:
        return {}
    path = config.data_dir / "audit_events.jsonl"
    if not path.is_file():
        return {}
    try:
        size = path.stat().st_size
    except OSError:
        return {}
    if size < state.audit_offset:
        state.audit_offset = 0
    if size == state.audit_offset:
        return {}
    try:
        with path.open("rb") as handle:
            handle.seek(state.audit_offset)
            chunk = handle.read()
        state.audit_offset += len(chunk)
    except OSError:
        return {}
    for line in chunk.decode("utf-8", errors="replace").splitlines():
        if not line.strip():
            continue
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if not isinstance(entry, dict) or entry.get("event") not in AUDIT_EVENTS:
            continue
        state.audit_window.append(
            {
                "ts_utc": entry.get("ts_utc") or iso(now),
                "event": entry["event"],
                "username": entry.get("username"),
                "role": entry.get("role"),
                "path": entry.get("path"),
            }
        )
    cutoff = now - timedelta(seconds=max(1, config.audit_window_seconds))
    kept: list[dict[str, Any]] = []
    for entry in state.audit_window:
        stamp = parse_iso(entry.get("ts_utc"))
        if stamp is None or stamp >= cutoff:
            kept.append(entry)
    state.audit_window = kept[-500:]
    counts: dict[str, int] = {}
    for entry in state.audit_window:
        event = str(entry.get("event"))
        counts[event] = counts.get(event, 0) + 1
    return counts


def _check_local_ledger(config: MonitorConfig) -> dict[str, Any] | None:
    if not config.data_dir:
        return None
    previous = os.environ.get("EVIDENCEGATE_DATA_DIR")
    os.environ["EVIDENCEGATE_DATA_DIR"] = str(config.data_dir)
    try:
        from evidence_gate import human_decision  # local import keeps public-only mode light

        report = human_decision.verify_decision_store()
    except Exception as exc:  # noqa: BLE001 - monitoring must report, not crash
        return {"ok": False, "errors": [f"{type(exc).__name__}: {exc}"]}
    finally:
        if previous is None:
            os.environ.pop("EVIDENCEGATE_DATA_DIR", None)
        else:
            os.environ["EVIDENCEGATE_DATA_DIR"] = previous
    return {
        "ok": bool(report.get("ok")),
        "records": report.get("records"),
        "last_sequence": report.get("last_sequence"),
        "errors": list(report.get("errors") or []),
    }


def build_webhook_payload(webhook_url: str, alert: dict[str, Any]) -> dict[str, Any]:
    """Build a chat-provider payload without leaking the alert only to Slack.

    Slack-compatible receivers get the original ``text`` + structured ``alert``
    payload. Feishu/Lark, DingTalk and WeCom incoming bots expect their own
    simple text envelope; detecting the host means one monitor binary can post
    to the channel an on-call team actually reads.
    """
    text = f"EvidenceGate [{alert['severity']}] {alert['kind']}: {alert['message']}"
    host = (urllib.parse.urlparse(webhook_url).hostname or "").lower()
    if host.endswith("feishu.cn") or host.endswith("larksuite.com"):
        return {"msg_type": "text", "content": {"text": text}}
    if host.endswith("dingtalk.com"):
        return {"msgtype": "text", "text": {"content": text}}
    if host.endswith("qyapi.weixin.qq.com") or host.endswith("weixin.qq.com"):
        return {"msgtype": "text", "text": {"content": text}}
    return {"text": text, "alert": alert}


def _deliver_webhook(webhook_url: str, alert: dict[str, Any], timeout_seconds: float) -> str | None:
    payload = build_webhook_payload(webhook_url, alert)
    request = urllib.request.Request(
        webhook_url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json", "User-Agent": "evidencegate-monitor/1"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout_seconds) as response:
            response.read()
        return None
    except Exception as exc:  # noqa: BLE001 - delivery failure is recorded in the cycle summary
        return f"{type(exc).__name__}: {exc}"


def _append_alerts(path: Path, alerts: list[dict[str, Any]]) -> None:
    if not alerts:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        for alert in alerts:
            handle.write(json.dumps(alert, ensure_ascii=False, sort_keys=True) + "\n")


def run_cycle(config: MonitorConfig, state: MonitorState, now: datetime | None = None) -> dict[str, Any]:
    now = now or utc_now()
    base = config.base_url.rstrip("/")
    health = probe_json(f"{base}/api/health", config.timeout_seconds, config.ca_cert)
    ready = probe_json(f"{base}/api/ready", config.timeout_seconds, config.ca_cert)
    alerts: list[dict[str, Any]] = []
    suppressed: list[str] = []

    if health.status != 200:
        _maybe_alert(
            alerts,
            suppressed,
            state,
            kind="health_unavailable",
            severity="critical",
            message="GET /api/health did not return HTTP 200.",
            details={"status": health.status, "error": health.error},
            now=now,
            cooldown_seconds=config.cooldown_seconds,
        )

    ready_ok = ready.status == 200 and isinstance(ready.body, dict) and ready.body.get("ok") is True
    if ready_ok:
        if state.last_ready_ok is False:
            _maybe_alert(
                alerts,
                suppressed,
                state,
                kind="readiness_recovered",
                severity="info",
                message="GET /api/ready returned to HTTP 200 / ok=true.",
                details={"status": ready.status, "checks": ready.body.get("checks") if isinstance(ready.body, dict) else None},
                now=now,
                cooldown_seconds=0,
            )
        state.ready_failures = 0
        state.last_ready_ok = True
    else:
        state.ready_failures += 1
        state.last_ready_ok = False
        if state.ready_failures >= config.ready_fail_threshold:
            failed_checks = []
            if isinstance(ready.body, dict) and isinstance(ready.body.get("checks"), list):
                failed_checks = [
                    row.get("name")
                    for row in ready.body["checks"]
                    if isinstance(row, dict) and row.get("ok") is False
                ]
            _maybe_alert(
                alerts,
                suppressed,
                state,
                kind="readiness_failed",
                severity="critical",
                message=(
                    f"GET /api/ready failed {state.ready_failures} consecutive time(s) "
                    f"(threshold {config.ready_fail_threshold})."
                ),
                details={"status": ready.status, "ready_failures": state.ready_failures, "failed_checks": failed_checks},
                now=now,
                cooldown_seconds=config.cooldown_seconds,
            )

    ledger = _check_local_ledger(config)
    if ledger is not None and not ledger.get("ok"):
        _maybe_alert(
            alerts,
            suppressed,
            state,
            kind="ledger_integrity_failed",
            severity="critical",
            message="Local human-decision ledger verification failed.",
            details=ledger,
            now=now,
            cooldown_seconds=config.cooldown_seconds,
        )

    audit_counts = _scan_audit_log(config, state, now)
    if audit_counts.get("login_throttled", 0) >= 1:
        _maybe_alert(
            alerts,
            suppressed,
            state,
            kind="login_throttled",
            severity="high",
            message="One or more login attempts were throttled in the audit window.",
            details={"count": audit_counts.get("login_throttled"), "window_seconds": config.audit_window_seconds},
            now=now,
            cooldown_seconds=config.cooldown_seconds,
        )
    if audit_counts.get("csrf_failed", 0) >= 1:
        _maybe_alert(
            alerts,
            suppressed,
            state,
            kind="csrf_failed",
            severity="high",
            message="One or more CSRF token failures were recorded in the audit window.",
            details={"count": audit_counts.get("csrf_failed"), "window_seconds": config.audit_window_seconds},
            now=now,
            cooldown_seconds=config.cooldown_seconds,
        )
    if audit_counts.get("origin_rejected", 0) >= 1:
        _maybe_alert(
            alerts,
            suppressed,
            state,
            kind="origin_rejected",
            severity="high",
            message="One or more cross-origin POST requests were rejected in the audit window.",
            details={"count": audit_counts.get("origin_rejected"), "window_seconds": config.audit_window_seconds},
            now=now,
            cooldown_seconds=config.cooldown_seconds,
        )
    if audit_counts.get("login_failed", 0) >= config.login_fail_threshold:
        _maybe_alert(
            alerts,
            suppressed,
            state,
            kind="login_failed_spike",
            severity="high",
            message=f"Failed logins reached {audit_counts.get('login_failed')} in the audit window.",
            details={"count": audit_counts.get("login_failed"), "threshold": config.login_fail_threshold},
            now=now,
            cooldown_seconds=config.cooldown_seconds,
        )
    if audit_counts.get("access_denied", 0) >= config.access_denied_threshold:
        _maybe_alert(
            alerts,
            suppressed,
            state,
            kind="access_denied_spike",
            severity="medium",
            message=f"Access-denied events reached {audit_counts.get('access_denied')} in the audit window.",
            details={"count": audit_counts.get("access_denied"), "threshold": config.access_denied_threshold},
            now=now,
            cooldown_seconds=config.cooldown_seconds,
        )
    if audit_counts.get("internal_error", 0) >= 1:
        _maybe_alert(
            alerts,
            suppressed,
            state,
            kind="internal_error",
            severity="high",
            message="The console logged one or more internal errors in the audit window.",
            details={"count": audit_counts.get("internal_error"), "window_seconds": config.audit_window_seconds},
            now=now,
            cooldown_seconds=config.cooldown_seconds,
        )

    _append_alerts(config.alert_log, alerts)
    webhook_errors: list[str] = []
    if config.webhook_url and alerts:
        for alert in alerts:
            error = _deliver_webhook(config.webhook_url, alert, config.timeout_seconds)
            if error:
                webhook_errors.append(error)

    state.save(config.state_file)
    return {
        "schema_version": "evidencegate_monitor_cycle_v1",
        "ts_utc": iso(now),
        "ok": health.status == 200 and ready_ok and (ledger is None or bool(ledger.get("ok"))),
        "health": {"status": health.status, "error": health.error},
        "ready": {
            "status": ready.status,
            "ok": ready_ok,
            "consecutive_failures": state.ready_failures,
            "failed_checks": [
                row.get("name")
                for row in (ready.body.get("checks") if isinstance(ready.body, dict) and isinstance(ready.body.get("checks"), list) else [])
                if isinstance(row, dict) and row.get("ok") is False
            ],
        },
        "ledger": ledger,
        "audit_counts": audit_counts,
        "alerts_emitted": alerts,
        "alerts_suppressed_by_cooldown": suppressed,
        "webhook_errors": webhook_errors,
        "state_file": str(config.state_file),
        "alert_log": str(config.alert_log),
    }


def build_config(args: argparse.Namespace) -> MonitorConfig:
    data_dir = Path(args.data_dir).expanduser().resolve() if args.data_dir else None
    state_file = Path(args.state_file).expanduser().resolve()
    alert_log = Path(args.alert_log).expanduser().resolve() if args.alert_log else state_file.with_name("monitor_alerts.jsonl")
    return MonitorConfig(
        base_url=args.base_url,
        state_file=state_file,
        alert_log=alert_log,
        data_dir=data_dir,
        webhook_url=args.webhook_url or os.environ.get("EVIDENCEGATE_ALERT_WEBHOOK") or None,
        ca_cert=Path(args.ca_cert).expanduser().resolve() if args.ca_cert else None,
        timeout_seconds=args.timeout_seconds,
        ready_fail_threshold=args.ready_fail_threshold,
        login_fail_threshold=args.login_fail_threshold,
        access_denied_threshold=args.access_denied_threshold,
        audit_window_seconds=args.audit_window_seconds,
        cooldown_seconds=args.cooldown_seconds,
        fail_on_alert=args.fail_on_alert,
        once=args.once,
        interval_seconds=args.interval_seconds,
    )


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="EvidenceGate external monitor and alert loop")
    parser.add_argument("--base-url", default="http://127.0.0.1:8765", help="console base URL (public TLS endpoint in production)")
    parser.add_argument("--state-file", default="monitor_state.json", help="JSON state file; keep outside the repository checkout in production")
    parser.add_argument("--alert-log", default=None, help="JSONL alert log; defaults to monitor_alerts.jsonl beside the state file")
    parser.add_argument("--data-dir", default=None, help="optional EvidenceGate data directory for local ledger and audit-log checks")
    parser.add_argument("--webhook-url", default=None, help="optional Slack-compatible webhook; env EVIDENCEGATE_ALERT_WEBHOOK is also read")
    parser.add_argument("--ca-cert", default=None, help="optional PEM CA certificate for a private/self-signed TLS endpoint")
    parser.add_argument("--timeout-seconds", type=float, default=5.0)
    parser.add_argument("--ready-fail-threshold", type=int, default=2)
    parser.add_argument("--login-fail-threshold", type=int, default=5)
    parser.add_argument("--access-denied-threshold", type=int, default=3)
    parser.add_argument("--audit-window-seconds", type=int, default=300)
    parser.add_argument("--cooldown-seconds", type=int, default=900)
    parser.add_argument("--fail-on-alert", action="store_true", help="exit 1 when the cycle emits any alert")
    parser.add_argument("--once", action="store_true", help="run one cycle and exit (default when --interval-seconds is 0)")
    parser.add_argument("--interval-seconds", type=int, default=0, help="when > 0 and --once is omitted, loop every N seconds")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    config = build_config(args)
    config.once = args.once or args.interval_seconds <= 0
    state = MonitorState.load(config.state_file)
    exit_code = 0
    try:
        while True:
            result = run_cycle(config, state)
            print(json.dumps(result, ensure_ascii=False, sort_keys=True))
            if config.fail_on_alert and any(alert.get("severity") in {"critical", "high", "medium"} for alert in result["alerts_emitted"]):
                exit_code = 1
            if config.once:
                break
            time.sleep(max(1, config.interval_seconds))
    except KeyboardInterrupt:
        exit_code = 130
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
