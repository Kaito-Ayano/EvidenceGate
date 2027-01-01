# -*- coding: utf-8 -*-
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from evidence_gate import auth, core, human_decision  # noqa: E402
from console import server as console_server  # noqa: E402


class HumanDecisionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = Path(self.tmp.name) / "human_decisions.json"
        self.candidate = core.build_review_packet(claim_id="EXP-0002")
        self.review = core.build_review_packet(claim_id="EXP-0001")

    def test_context_binds_full_packet_and_human_only_choices(self) -> None:
        ctx = human_decision.build_decision_context(self.candidate)
        self.assertEqual(ctx["suggested_status"], "human_signoff_candidate")
        self.assertIn("human_sign_off", ctx["allowed_decisions"])
        self.assertEqual(ctx["packet_sha256"], human_decision.packet_sha256(self.candidate))
        self.assertTrue(ctx["auto_approve_blocked"])
        self.assertFalse(ctx["system_approved"])
        self.assertFalse(ctx["gate_status_changed"])
        # Canonical hash ignores dict insertion order but changes with content.
        reordered = dict(reversed(list(self.candidate.items())))
        self.assertEqual(human_decision.packet_sha256(reordered), ctx["packet_sha256"])
        changed = dict(self.candidate, title="changed")
        self.assertNotEqual(human_decision.packet_sha256(changed), ctx["packet_sha256"])

    def test_record_persists_decision_without_changing_gate(self) -> None:
        record = human_decision.record_human_decision(
            self.candidate,
            decision="human_sign_off",
            reviewer="A. Reviewer",
            note="Reviewed the frozen packet and controlled citations.",
            store_path=self.store,
        )
        self.assertFalse(record["idempotent_replay"])
        self.assertEqual(record["decision"], "human_sign_off")
        self.assertEqual(record["suggested_status"], "human_signoff_candidate")
        self.assertTrue(record["auto_approve_blocked"])
        self.assertTrue(record["human_decision_required"])
        self.assertFalse(record["system_approved"])
        self.assertFalse(record["gate_status_changed"])
        self.assertEqual(record["packet_sha256"], human_decision.packet_sha256(self.candidate))
        saved = json.loads(self.store.read_text(encoding="utf-8"))
        self.assertEqual(len(saved["records"]), 1)

    def test_same_packet_and_decision_is_idempotent_replay(self) -> None:
        first = human_decision.record_human_decision(
            self.candidate, "human_sign_off", "A. Reviewer", "first", store_path=self.store
        )
        second = human_decision.record_human_decision(
            self.candidate, "human_sign_off", "A. Reviewer", "first", store_path=self.store
        )
        self.assertFalse(first["idempotent_replay"])
        self.assertTrue(second["idempotent_replay"])
        self.assertEqual(first["recorded_at_utc"], second["recorded_at_utc"])
        self.assertEqual(len(human_decision.list_human_decisions(self.store)), 1)
        with self.assertRaises(human_decision.DecisionError) as ctx:
            human_decision.record_human_decision(
                self.candidate, "human_sign_off", "B. Reviewer", "second reviewer", store_path=self.store
            )
        self.assertEqual(ctx.exception.code, "DECISION_ALREADY_RECORDED")
        self.assertEqual(ctx.exception.status, 409)
        stored = human_decision.find_decision(human_decision.packet_sha256(self.candidate), self.store)
        self.assertEqual(stored["reviewer"], "A. Reviewer")

    def test_different_decision_for_same_packet_is_rejected(self) -> None:
        human_decision.record_human_decision(
            self.candidate, "human_sign_off", "A. Reviewer", store_path=self.store
        )
        with self.assertRaises(human_decision.DecisionError) as ctx:
            human_decision.record_human_decision(
                self.candidate, "decline_posting", "A. Reviewer", store_path=self.store
            )
        self.assertEqual(ctx.exception.code, "DECISION_ALREADY_RECORDED")
        self.assertEqual(len(human_decision.list_human_decisions(self.store)), 1)

    def test_signoff_not_allowed_for_human_review_or_missing_basis(self) -> None:
        with self.assertRaises(human_decision.DecisionError) as ctx:
            human_decision.record_human_decision(
                self.review, "human_sign_off", "A. Reviewer", store_path=self.store
            )
        self.assertEqual(ctx.exception.code, "DECISION_NOT_ALLOWED")
        insufficient = core.build_review_packet(claim_id="EXP-0006")
        with self.assertRaises(human_decision.DecisionError) as ctx2:
            human_decision.record_human_decision(
                insufficient, "human_sign_off", "A. Reviewer", store_path=self.store
            )
        self.assertEqual(ctx2.exception.code, "DECISION_NOT_ALLOWED")

    def test_reviewer_required_and_stale_packet_rejected(self) -> None:
        with self.assertRaises(human_decision.DecisionError) as ctx:
            human_decision.record_human_decision(
                self.candidate, "human_sign_off", "   ", store_path=self.store
            )
        self.assertEqual(ctx.exception.code, "REVIEWER_REQUIRED")
        with self.assertRaises(human_decision.DecisionError) as ctx2:
            human_decision.record_human_decision(
                self.candidate,
                "human_sign_off",
                "A. Reviewer",
                expected_packet_hash="0" * 64,
                store_path=self.store,
            )
        self.assertEqual(ctx2.exception.code, "STALE_PACKET")

    def test_different_packets_can_have_separate_records(self) -> None:
        other = core.build_review_packet(claim_id="EXP-0003")
        human_decision.record_human_decision(self.candidate, "human_sign_off", "A. Reviewer", store_path=self.store)
        human_decision.record_human_decision(other, "request_more_evidence", "B. Reviewer", store_path=self.store)
        self.assertEqual(len(human_decision.list_human_decisions(self.store)), 2)

    def test_http_record_and_list_endpoints(self) -> None:
        env_patch = mock.patch.dict(
            os.environ,
            {
                "EVIDENCEGATE_DATA_DIR": self.tmp.name,
                "EVIDENCEGATE_ENV": "development",
                "EVIDENCEGATE_SECRET_KEY": "",
            },
        )
        env_patch.start()
        self.addCleanup(env_patch.stop)
        auth.SESSIONS.reset()
        self.addCleanup(auth.SESSIONS.reset)
        auth.add_user("http.reviewer", "HTTP Reviewer", "reviewer", "correct-horse-battery-staple")
        with mock.patch.object(human_decision, "DEFAULT_STORE_PATH", self.store):
            httpd = ThreadingHTTPServer(("127.0.0.1", 0), console_server.ConsoleHandler)
            thread = threading.Thread(target=httpd.serve_forever, daemon=True)
            thread.start()
            self.addCleanup(httpd.server_close)
            self.addCleanup(httpd.shutdown)
            base = f"http://127.0.0.1:{httpd.server_address[1]}"
            login_req = urllib.request.Request(
                base + "/api/auth/login",
                data=json.dumps({"username": "http.reviewer", "password": "correct-horse-battery-staple"}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(login_req, timeout=5) as response:
                login = json.loads(response.read().decode("utf-8"))
                cookie = response.headers.get("Set-Cookie", "").split(";", 1)[0]
            self.assertTrue(login["authenticated"])
            headers = {
                "Content-Type": "application/json",
                "Cookie": cookie,
                "X-CSRF-Token": login["csrf_token"],
            }
            payload = {
                "packet": self.candidate,
                "packet_hash": human_decision.packet_sha256(self.candidate),
                "decision": "human_sign_off",
                # The client-supplied value is ignored in favour of the session identity.
                "reviewer": "Spoofed Name",
                "note": "Recorded from the real local console API.",
            }
            req = urllib.request.Request(
                base + "/api/decisions/record",
                data=json.dumps(payload).encode("utf-8"),
                headers=headers,
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=5) as response:
                body = json.loads(response.read().decode("utf-8"))
            self.assertTrue(body["ok"])
            self.assertEqual(body["record"]["reviewer"], "HTTP Reviewer")
            self.assertEqual(body["record"]["recorded_by_user"], "http.reviewer")
            self.assertEqual(body["record"]["recorded_by_role"], "reviewer")
            self.assertEqual(body["record"]["sequence"], 1)
            self.assertTrue(body["record"]["record_hash"])
            self.assertEqual(body["record"]["integrity"]["algorithm"], "HMAC-SHA256")
            list_req = urllib.request.Request(base + "/api/decisions", headers={"Cookie": cookie})
            with urllib.request.urlopen(list_req, timeout=5) as response:
                listed = json.loads(response.read().decode("utf-8"))
            self.assertEqual(len(listed["records"]), 1)
            self.assertEqual(listed["records"][0]["decision"], "human_sign_off")
            self.assertTrue(listed["ledger"]["verified"])
            self.assertEqual(listed["ledger"]["records"], 1)

            conflict = dict(payload, decision="decline_posting")
            req2 = urllib.request.Request(
                base + "/api/decisions/record",
                data=json.dumps(conflict).encode("utf-8"),
                headers=headers,
                method="POST",
            )
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(req2, timeout=5)
            self.assertEqual(ctx.exception.code, 409)
            err = json.loads(ctx.exception.read().decode("utf-8"))
            self.assertEqual(err["error"]["code"], "DECISION_ALREADY_RECORDED")


if __name__ == "__main__":
    unittest.main(verbosity=2)
