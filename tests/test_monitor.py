# -*- coding: utf-8 -*-
"""Tests for the external EvidenceGate monitor and alert loop."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import unittest
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from console import monitor  # noqa: E402

SECRET = "unit-test-secret-key-0123456789abcdef"


class _MockConsole:
    def __init__(self) -> None:
        self.health_status = 200
        self.ready_status = 200
        self.webhook_payloads: list[dict] = []
        self._lock = threading.Lock()
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):  # noqa: D401
                return

            def _send(self, status: int, body: dict) -> None:
                raw = json.dumps(body).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self):  # noqa: N802
                with outer._lock:
                    status = outer.health_status if self.path == "/api/health" else outer.ready_status
                if self.path == "/api/health":
                    self._send(status, {"service": "evidencegate-live-console", "version": "0.4.0"})
                elif self.path == "/api/ready":
                    self._send(status, {"ok": status == 200, "checks": [{"name": "decision_ledger", "ok": status == 200}]})
                else:
                    self._send(404, {"ok": False})

            def do_POST(self):  # noqa: N802
                length = int(self.headers.get("Content-Length", "0"))
                payload = json.loads(self.rfile.read(length).decode("utf-8"))
                with outer._lock:
                    outer.webhook_payloads.append(payload)
                self._send(200, {"ok": True})

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base_url = f"http://127.0.0.1:{self.server.server_address[1]}"

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


class MonitorTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.mock = _MockConsole()
        self.addCleanup(self.mock.close)

    def _config(self, **overrides) -> monitor.MonitorConfig:
        values = dict(
            base_url=self.mock.base_url,
            state_file=self.root / "state.json",
            alert_log=self.root / "alerts.jsonl",
            data_dir=None,
            ready_fail_threshold=2,
            cooldown_seconds=0,
            timeout_seconds=2.0,
        )
        values.update(overrides)
        return monitor.MonitorConfig(**values)

    def test_readiness_requires_two_consecutive_failures_then_recovers(self) -> None:
        config = self._config()
        state = monitor.MonitorState()
        self.mock.ready_status = 503
        first = monitor.run_cycle(config, state)
        self.assertEqual(first["alerts_emitted"], [])
        self.assertEqual(first["ready"]["consecutive_failures"], 1)
        self.assertFalse(first["ok"])

        second = monitor.run_cycle(config, state)
        self.assertEqual([a["kind"] for a in second["alerts_emitted"]], ["readiness_failed"])
        self.assertEqual(second["alerts_emitted"][0]["severity"], "critical")

        self.mock.ready_status = 200
        third = monitor.run_cycle(config, state)
        self.assertTrue(third["ok"])
        self.assertEqual(third["ready"]["consecutive_failures"], 0)
        self.assertEqual([a["kind"] for a in third["alerts_emitted"]], ["readiness_recovered"])
        self.assertEqual(third["alerts_emitted"][0]["severity"], "info")
        self.assertTrue(config.alert_log.is_file())
        self.assertEqual(config.alert_log.read_text(encoding="utf-8").count("readiness_failed"), 1)

    def test_audit_security_events_and_ledger_tamper_alert(self) -> None:
        data_dir = self.root / "data"
        data_dir.mkdir()
        audit = data_dir / "audit_events.jsonl"
        events = [
            {"ts_utc": "2027-01-01T10:00:00Z", "event": "login_failed", "username": "a"},
            {"ts_utc": "2027-01-01T10:00:01Z", "event": "login_failed", "username": "a"},
            {"ts_utc": "2027-01-01T10:00:02Z", "event": "login_failed", "username": "a"},
            {"ts_utc": "2027-01-01T10:00:03Z", "event": "login_failed", "username": "a"},
            {"ts_utc": "2027-01-01T10:00:04Z", "event": "login_failed", "username": "a"},
            {"ts_utc": "2027-01-01T10:00:05Z", "event": "csrf_failed", "username": "reviewer"},
            {"ts_utc": "2027-01-01T10:00:06Z", "event": "login_throttled", "username": "a"},
        ]
        audit.write_text("\n".join(json.dumps(row) for row in events) + "\n", encoding="utf-8")
        (data_dir / "human_decisions.json").write_text("not-json", encoding="utf-8")
        config = self._config(data_dir=data_dir, alert_log=self.root / "alerts.jsonl")
        state = monitor.MonitorState()
        now = datetime(2027, 1, 1, 10, 0, 10, tzinfo=timezone.utc)
        with mock.patch.dict(os.environ, {"EVIDENCEGATE_SECRET_KEY": SECRET}, clear=False):
            result = monitor.run_cycle(config, state, now=now)
        kinds = {alert["kind"] for alert in result["alerts_emitted"]}
        self.assertIn("csrf_failed", kinds)
        self.assertIn("login_throttled", kinds)
        self.assertIn("login_failed_spike", kinds)
        self.assertIn("ledger_integrity_failed", kinds)
        self.assertEqual(result["audit_counts"]["login_failed"], 5)
        self.assertFalse(result["ok"])
        self.assertEqual(state.audit_offset, audit.stat().st_size)

    def test_health_alert_delivers_webhook_payload(self) -> None:
        self.mock.health_status = 503
        config = self._config(webhook_url=f"{self.mock.base_url}/hook")
        result = monitor.run_cycle(config, monitor.MonitorState())
        self.assertEqual([a["kind"] for a in result["alerts_emitted"]], ["health_unavailable"])
        self.assertEqual(result["webhook_errors"], [])
        self.assertEqual(len(self.mock.webhook_payloads), 1)
        self.assertIn("health_unavailable", self.mock.webhook_payloads[0]["text"])
        self.assertEqual(result["alerts_emitted"][0]["severity"], "critical")

    def test_chat_webhook_payload_formats(self) -> None:
        alert = {"severity": "critical", "kind": "readiness_failed", "message": "GET /api/ready failed"}
        slack = monitor.build_webhook_payload("https://hooks.slack.com/services/x", alert)
        self.assertIn("readiness_failed", slack["text"])
        self.assertEqual(slack["alert"], alert)
        feishu = monitor.build_webhook_payload("https://open.feishu.cn/open-apis/bot/v2/hook/x", alert)
        self.assertEqual(feishu["msg_type"], "text")
        self.assertIn("readiness_failed", feishu["content"]["text"])
        dingtalk = monitor.build_webhook_payload("https://oapi.dingtalk.com/robot/send?access_token=x", alert)
        self.assertEqual(dingtalk["msgtype"], "text")
        self.assertIn("readiness_failed", dingtalk["text"]["content"])
        wecom = monitor.build_webhook_payload("https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=x", alert)
        self.assertEqual(wecom["msgtype"], "text")
        self.assertIn("readiness_failed", wecom["text"]["content"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
