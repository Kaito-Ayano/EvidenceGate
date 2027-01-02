# -*- coding: utf-8 -*-
"""Production-hardening tests: auth/RBAC, tamper-evident ledger, backup/restore."""
from __future__ import annotations

import json
import os
import shutil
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

from evidence_gate import auth, core, human_decision, operations  # noqa: E402
from console import server as console_server  # noqa: E402

SECRET = "unit-test-secret-key-0123456789abcdef"
PASSWORD = "correct-horse-battery-staple"


class AuthAndSessionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.users = Path(self.tmp.name) / "users.json"
        auth.SESSIONS.reset()
        self.addCleanup(auth.SESSIONS.reset)

    def test_password_hash_verify_and_validation(self) -> None:
        stored = auth.hash_password(PASSWORD)
        self.assertTrue(stored.startswith("pbkdf2_sha256$"))
        self.assertTrue(auth.verify_password(PASSWORD, stored))
        self.assertFalse(auth.verify_password("wrong-password-123", stored))
        with self.assertRaises(auth.AuthError) as ctx:
            auth.hash_password("short")
        self.assertEqual(ctx.exception.code, "PASSWORD_TOO_SHORT")
        self.assertFalse(auth.verify_password(PASSWORD, "not-a-valid-hash"))

    def test_user_store_roles_disable_and_duplicate(self) -> None:
        created = auth.add_user("alice", "Alice Chen", "reviewer", PASSWORD, users_path=self.users)
        self.assertEqual(created["role"], "reviewer")
        self.assertNotIn("password_hash", created)
        with self.assertRaises(auth.AuthError) as dup:
            auth.add_user("alice", "Alice Again", "viewer", PASSWORD, users_path=self.users)
        self.assertEqual(dup.exception.code, "USER_EXISTS")
        stored_text = self.users.read_text(encoding="utf-8")
        self.assertNotIn(PASSWORD, stored_text)
        self.assertTrue(auth.role_can("reviewer", "record_decision"))
        self.assertFalse(auth.role_can("operator", "record_decision"))
        self.assertFalse(auth.role_can("viewer", "run_agent"))
        self.assertTrue(auth.role_can("operator", "run_agent"))
        self.assertIsNotNone(auth.authenticate("alice", PASSWORD, users_path=self.users))
        self.assertIsNone(auth.authenticate("alice", "wrong-password-123", users_path=self.users))
        auth.set_user_disabled("alice", True, users_path=self.users)
        self.assertIsNone(auth.authenticate("alice", PASSWORD, users_path=self.users))

    def test_session_lifecycle_and_disabled_user_rejection(self) -> None:
        auth.add_user("bob", "Bob Reviewer", "reviewer", PASSWORD, users_path=self.users)
        raw = auth._load_users_internal(self.users)
        bob = next(u for u in raw["users"] if u["username"] == "bob")
        session = auth.SESSIONS.create_session(auth.public_user(bob))
        resolved = auth.SESSIONS.resolve_session(session["token"], users_path=self.users)
        self.assertIsNotNone(resolved)
        self.assertEqual(resolved["user"]["display_name"], "Bob Reviewer")
        self.assertEqual(resolved["csrf_token"], session["csrf_token"])
        self.assertIsNone(auth.SESSIONS.resolve_session("not-a-real-token", users_path=self.users))
        auth.set_user_disabled("bob", True, users_path=self.users)
        self.assertIsNone(auth.SESSIONS.resolve_session(session["token"], users_path=self.users))
        auth.set_user_disabled("bob", False, users_path=self.users)
        session2 = auth.SESSIONS.create_session(auth.public_user(bob))
        self.assertIsNotNone(auth.SESSIONS.resolve_session(session2["token"], users_path=self.users))
        auth.SESSIONS.revoke_session(session2["token"])
        self.assertIsNone(auth.SESSIONS.resolve_session(session2["token"], users_path=self.users))

    def test_password_reset_invalidates_existing_sessions(self) -> None:
        auth.add_user("carol", "Carol Reviewer", "reviewer", PASSWORD, users_path=self.users)
        user = auth.authenticate("carol", PASSWORD, users_path=self.users)
        self.assertIn("credential_stamp", user)
        self.assertNotIn("credential_stamp", auth.public_user(user))
        session = auth.SESSIONS.create_session(user)
        self.assertIsNotNone(auth.SESSIONS.resolve_session(session["token"], users_path=self.users))
        auth.set_user_password("carol", "a-brand-new-passphrase-2027", users_path=self.users)
        self.assertIsNone(auth.SESSIONS.resolve_session(session["token"], users_path=self.users))
        self.assertIsNone(auth.authenticate("carol", PASSWORD, users_path=self.users))
        fresh = auth.authenticate("carol", "a-brand-new-passphrase-2027", users_path=self.users)
        self.assertIsNotNone(fresh)
        self.assertEqual(auth.public_user(fresh)["username"], "carol")

    def test_login_throttling(self) -> None:
        key = "127.0.0.1|alice"
        with mock.patch.dict(os.environ, {"EVIDENCEGATE_LOGIN_MAX_ATTEMPTS": "3"}):
            for _ in range(3):
                self.assertEqual(auth.SESSIONS.retry_after(key), 0)
                auth.SESSIONS.record_login_failure(key)
            self.assertGreater(auth.SESSIONS.retry_after(key), 0)
            auth.SESSIONS.clear_login_failures(key)
            self.assertEqual(auth.SESSIONS.retry_after(key), 0)


class LedgerIntegrityTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = Path(self.tmp.name) / "human_decisions.json"
        self.candidate = core.build_review_packet(claim_id="EXP-0002")
        self.review = core.build_review_packet(claim_id="EXP-0001")

    def _record(self, packet: dict, decision: str, reviewer: str = "A. Reviewer") -> dict:
        return human_decision.record_human_decision(
            packet, decision, reviewer, store_path=self.store, secret=SECRET
        )

    def test_hash_chain_links_records_and_verifies(self) -> None:
        first = self._record(self.candidate, "human_sign_off")
        second = self._record(self.review, "decline_posting", "B. Reviewer")
        self.assertEqual(first["sequence"], 1)
        self.assertEqual(first["previous_record_hash"], "0" * 64)
        self.assertEqual(second["sequence"], 2)
        self.assertEqual(second["previous_record_hash"], first["record_hash"])
        self.assertEqual(first["integrity"]["algorithm"], "HMAC-SHA256")
        report = human_decision.verify_decision_store(self.store, secret=SECRET)
        self.assertTrue(report["ok"], report["errors"])
        self.assertEqual(report["records"], 2)
        self.assertEqual(report["last_sequence"], 2)
        self.assertEqual(report["head_hash"], second["record_hash"])

    def test_tampered_record_content_fails_verification(self) -> None:
        self._record(self.candidate, "human_sign_off")
        raw = json.loads(self.store.read_text(encoding="utf-8"))
        raw["records"][0]["reviewer"] = "Mallory"
        self.store.write_text(json.dumps(raw, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        report = human_decision.verify_decision_store(self.store, secret=SECRET)
        self.assertFalse(report["ok"])
        self.assertTrue(any("RECORD_HASH_MISMATCH" in e for e in report["errors"]))
        with self.assertRaises(human_decision.DecisionError) as ctx:
            human_decision.list_human_decisions(self.store, secret=SECRET)
        self.assertEqual(ctx.exception.code, "LEDGER_INTEGRITY_FAILED")

    def test_rehash_without_signing_key_fails_signature(self) -> None:
        self._record(self.candidate, "human_sign_off")
        raw = json.loads(self.store.read_text(encoding="utf-8"))
        raw["records"][0]["note"] = "rewritten"
        raw["records"][0]["record_hash"] = human_decision._record_hash(raw["records"][0])
        self.store.write_text(json.dumps(raw, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        report = human_decision.verify_decision_store(self.store, secret=SECRET)
        self.assertFalse(report["ok"])
        self.assertTrue(any("SIGNATURE_INVALID" in e for e in report["errors"]))
        self.assertFalse(any("RECORD_HASH_MISMATCH" in e for e in report["errors"]))

    def test_naive_truncation_fails_chain_head(self) -> None:
        self._record(self.candidate, "human_sign_off")
        self._record(self.review, "decline_posting", "B. Reviewer")
        raw = json.loads(self.store.read_text(encoding="utf-8"))
        raw["records"] = raw["records"][:1]
        self.store.write_text(json.dumps(raw, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        report = human_decision.verify_decision_store(self.store, secret=SECRET)
        self.assertFalse(report["ok"])
        self.assertTrue(any("CHAIN_HEAD_SEQUENCE_MISMATCH" in e for e in report["errors"]))

    def test_wrong_signing_key_fails_verification(self) -> None:
        self._record(self.candidate, "human_sign_off")
        report = human_decision.verify_decision_store(self.store, secret="another-secret-key-0123456789abcdef")
        self.assertFalse(report["ok"])
        self.assertTrue(any("KEY_ID_MISMATCH" in e for e in report["errors"]))
        self.assertTrue(any("SIGNATURE_INVALID" in e for e in report["errors"]))

    def test_legacy_v1_records_require_and_pass_explicit_migration(self) -> None:
        legacy = {
            "store_version": "1.0",
            "records": [
                {
                    "record_version": "1.0",
                    "record_type": "EvidenceGate live console human decision record",
                    "packet_sha256": human_decision.packet_sha256(self.candidate),
                    "claim_id": "EXP-0002",
                    "title": "Primary database server cluster — data centre expansion",
                    "suggested_status": "human_signoff_candidate",
                    "decision": "human_sign_off",
                    "decision_label": "Record qualified human sign-off",
                    "decision_note": "legacy",
                    "reviewer": "Legacy Reviewer",
                    "note": "legacy note",
                    "recorded_at_utc": "2026-12-31T00:00:00+00:00",
                    "auto_approve_blocked": True,
                    "human_decision_required": True,
                    "system_approved": False,
                    "gate_status_changed": False,
                    "record_note": "legacy",
                }
            ],
        }
        self.store.write_text(json.dumps(legacy, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        report = human_decision.verify_decision_store(self.store, secret=SECRET)
        self.assertFalse(report["ok"])
        self.assertEqual(report["legacy_unsigned"], 1)
        with self.assertRaises(human_decision.DecisionError):
            self._record(self.candidate, "human_sign_off")
        migrated = human_decision.migrate_legacy_store(self.store, secret=SECRET)
        self.assertEqual(migrated["migrated"], 1)
        report = human_decision.verify_decision_store(self.store, secret=SECRET)
        self.assertTrue(report["ok"], report["errors"])
        records = human_decision.list_human_decisions(self.store, secret=SECRET)
        self.assertEqual(records[0]["reviewer"], "Legacy Reviewer")
        self.assertEqual(records[0]["sequence"], 1)
        self.assertTrue(records[0].get("migrated_from_v1_at_utc"))

    def test_backup_restore_and_tampered_backup_rejection(self) -> None:
        record = self._record(self.candidate, "human_sign_off")
        backup_dir = Path(self.tmp.name) / "backup"
        created = human_decision.create_backup(backup_dir, self.store, secret=SECRET)
        manifest = created["manifest"]
        self.assertEqual(manifest["record_count"], 1)
        self.assertEqual(manifest["head_hash"], record["record_hash"])
        self.assertEqual(len(manifest["sha256"]), 64)

        self.store.write_text("{broken", encoding="utf-8")
        restored = human_decision.restore_backup(backup_dir, self.store, secret=SECRET)
        self.assertEqual(restored["records"], 1)
        self.assertTrue(restored["pre_restore_copy"])
        self.assertTrue(Path(restored["pre_restore_copy"]).exists())
        report = human_decision.verify_decision_store(self.store, secret=SECRET)
        self.assertTrue(report["ok"])

        bad_backup = Path(self.tmp.name) / "bad_backup"
        shutil.copytree(backup_dir, bad_backup)
        backup_file = bad_backup / manifest["backup_file"]
        backup_file.write_text(backup_file.read_text(encoding="utf-8") + " ", encoding="utf-8")
        with self.assertRaises(human_decision.DecisionError) as ctx:
            human_decision.restore_backup(bad_backup, self.store, secret=SECRET)
        self.assertEqual(ctx.exception.code, "BACKUP_CHECKSUM_MISMATCH")

    def test_backup_rejects_non_empty_directory(self) -> None:
        self._record(self.candidate, "human_sign_off")
        dest = Path(self.tmp.name) / "occupied"
        dest.mkdir()
        (dest / "existing.txt").write_text("keep", encoding="utf-8")
        with self.assertRaises(human_decision.DecisionError) as ctx:
            human_decision.create_backup(dest, self.store, secret=SECRET)
        self.assertEqual(ctx.exception.code, "BACKUP_DIR_NOT_EMPTY")

    def test_backup_restores_host_state_files_and_rejects_tampering(self) -> None:
        self._record(self.candidate, "human_sign_off")
        users = self.store.parent / "users.json"
        audit = self.store.parent / "audit_events.jsonl"
        users_text = '{"users":[{"username":"pilot.reviewer"}]}\n'
        audit_text = '{"event":"login_succeeded","username":"pilot.reviewer"}\n'
        users.write_text(users_text, encoding="utf-8")
        audit.write_text(audit_text, encoding="utf-8")

        backup_dir = Path(self.tmp.name) / "full_backup"
        created = human_decision.create_backup(backup_dir, self.store, secret=SECRET)
        manifest = created["manifest"]
        self.assertEqual(manifest["backup_version"], "1.1")
        self.assertEqual([row["name"] for row in manifest["auxiliary_files"]], ["users.json", "audit_events.jsonl"])

        users.write_text("changed users", encoding="utf-8")
        audit.write_text("changed audit", encoding="utf-8")
        restored = human_decision.restore_backup(backup_dir, self.store, secret=SECRET)
        self.assertEqual(restored["auxiliary_restored"], ["users.json", "audit_events.jsonl"])
        self.assertEqual(users.read_text(encoding="utf-8"), users_text)
        self.assertEqual(audit.read_text(encoding="utf-8"), audit_text)
        self.assertIn("users.json", restored["pre_restore_copies"])
        self.assertTrue(Path(restored["pre_restore_copies"]["users.json"]).exists())

        bad_backup = Path(self.tmp.name) / "bad_full_backup"
        shutil.copytree(backup_dir, bad_backup)
        (bad_backup / "users.json").write_text("tampered", encoding="utf-8")
        with self.assertRaises(human_decision.DecisionError) as ctx:
            human_decision.restore_backup(bad_backup, self.store, secret=SECRET)
        self.assertEqual(ctx.exception.code, "BACKUP_CHECKSUM_MISMATCH")

    def test_legacy_ledger_only_manifest_restores(self) -> None:
        self._record(self.candidate, "human_sign_off")
        backup_dir = Path(self.tmp.name) / "legacy_backup"
        human_decision.create_backup(backup_dir, self.store, secret=SECRET)
        manifest_path = backup_dir / "manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest["backup_version"] = "1.0"
        manifest.pop("auxiliary_files", None)
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        restored = human_decision.restore_backup(backup_dir, self.store, secret=SECRET)
        self.assertEqual(restored["records"], 1)
        self.assertEqual(restored["auxiliary_restored"], [])


class ConsoleProductionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.data = Path(self.tmp.name) / "data"
        self.users = self.data / "users.json"
        self.store = self.data / "human_decisions.json"
        self.env_patch = mock.patch.dict(
            os.environ,
            {
                "EVIDENCEGATE_DATA_DIR": str(self.data),
                "EVIDENCEGATE_ENV": "development",
                "EVIDENCEGATE_SECRET_KEY": SECRET,
                "EVIDENCEGATE_COOKIE_SECURE": "0",
                "EVIDENCEGATE_LOGIN_MAX_ATTEMPTS": "20",
            },
        )
        self.env_patch.start()
        self.addCleanup(self.env_patch.stop)
        auth.SESSIONS.reset()
        self.addCleanup(auth.SESSIONS.reset)
        auth.add_user("viewer.one", "Viewer One", "viewer", PASSWORD, users_path=self.users)
        auth.add_user("operator.one", "Operator One", "operator", PASSWORD, users_path=self.users)
        auth.add_user("reviewer.one", "Reviewer One", "reviewer", PASSWORD, users_path=self.users)
        self.candidate = core.build_review_packet(claim_id="EXP-0002")
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), console_server.ConsoleHandler)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.httpd.shutdown)
        self.base = f"http://127.0.0.1:{self.httpd.server_address[1]}"

    def _request(
        self,
        method: str,
        path: str,
        payload: dict | None = None,
        *,
        cookie: str | None = None,
        csrf: str | None = None,
        origin: str | None = None,
    ) -> tuple[int, dict, dict]:
        headers = {"Content-Type": "application/json"}
        if cookie:
            headers["Cookie"] = cookie
        if csrf:
            headers["X-CSRF-Token"] = csrf
        if origin:
            headers["Origin"] = origin
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        req = urllib.request.Request(self.base + path, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=10) as response:
                raw = response.read().decode("utf-8")
                return response.status, json.loads(raw) if raw else {}, dict(response.headers)
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8")
            return exc.code, json.loads(raw) if raw else {}, dict(exc.headers)

    def _login(self, username: str, password: str = PASSWORD) -> tuple[str, str, dict]:
        status, body, headers = self._request("POST", "/api/auth/login", {"username": username, "password": password})
        self.assertEqual(status, 200, body)
        cookie = headers.get("Set-Cookie", "").split(";", 1)[0]
        return cookie, body["csrf_token"], body

    def test_public_health_ready_and_security_headers(self) -> None:
        status, body, headers = self._request("GET", "/api/health")
        self.assertEqual(status, 200)
        self.assertEqual(body["status"], "alive")
        self.assertEqual(headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(headers.get("X-Frame-Options"), "DENY")
        self.assertIn("frame-ancestors 'none'", headers.get("Content-Security-Policy", ""))
        self.assertTrue(headers.get("X-Request-Id"))
        ready_status, ready, _ = self._request("GET", "/api/ready")
        self.assertEqual(ready_status, 200, ready)
        self.assertTrue(ready["ok"])
        self.assertEqual(ready["status"], "ready")
        self.assertTrue(any(c["name"] == "reviewer_available" and c["ok"] for c in ready["checks"]))
        self.assertTrue(any(c["name"] == "decision_ledger" and c["ok"] for c in ready["checks"]))
        self.assertTrue(all("detail" not in c for c in ready["checks"]))
        self.assertNotIn("head_hash", json.dumps(ready))
        self.assertNotIn("users.json", json.dumps(ready))

    def test_authentication_and_role_permissions(self) -> None:
        status, body, _ = self._request("GET", "/api/cases")
        self.assertEqual(status, 401)
        self.assertEqual(body["error"]["code"], "AUTH_REQUIRED")
        status, body, _ = self._request("GET", "/api/auth/me")
        self.assertEqual(status, 200)
        self.assertFalse(body["authenticated"])

        viewer_cookie, viewer_csrf, viewer_login = self._login("viewer.one")
        self.assertEqual(viewer_login["user"]["role"], "viewer")
        self.assertNotIn("credential_stamp", viewer_login["user"])
        self.assertNotIn("password_hash", viewer_login["user"])
        status, body, _ = self._request("GET", "/api/cases", cookie=viewer_cookie)
        self.assertEqual(status, 200)
        self.assertEqual(len(body["examples"]), 5)
        status, body, _ = self._request(
            "POST",
            "/api/review",
            {"sample": "bundled:EXP-0002"},
            cookie=viewer_cookie,
            csrf=viewer_csrf,
        )
        self.assertEqual(status, 200)
        self.assertEqual(body["packet"]["suggested_status"], "human_signoff_candidate")
        status, body, _ = self._request(
            "POST",
            "/api/decisions/record",
            {"packet": self.candidate, "decision": "human_sign_off", "packet_hash": human_decision.packet_sha256(self.candidate)},
            cookie=viewer_cookie,
            csrf=viewer_csrf,
        )
        self.assertEqual(status, 403)
        self.assertEqual(body["error"]["code"], "FORBIDDEN")

        operator_cookie, operator_csrf, operator_login = self._login("operator.one")
        self.assertEqual(operator_login["permissions"], ["read", "review", "run_agent", "run_durable"])
        status, body, _ = self._request(
            "POST",
            "/api/decisions/record",
            {"packet": self.candidate, "decision": "human_sign_off", "packet_hash": human_decision.packet_sha256(self.candidate)},
            cookie=operator_cookie,
            csrf=operator_csrf,
        )
        self.assertEqual(status, 403)
        self.assertEqual(body["error"]["code"], "FORBIDDEN")

        reviewer_cookie, reviewer_csrf, reviewer_login = self._login("reviewer.one")
        self.assertEqual(reviewer_login["permissions"], ["read", "record_decision", "review"])
        payload = {
            "packet": self.candidate,
            "decision": "human_sign_off",
            "packet_hash": human_decision.packet_sha256(self.candidate),
            "reviewer": "Spoofed Name",
            "note": "Reviewed in the authenticated console.",
        }
        status, body, _ = self._request("POST", "/api/decisions/record", payload, cookie=reviewer_cookie)
        self.assertEqual(status, 403)
        self.assertEqual(body["error"]["code"], "CSRF_INVALID")
        status, body, _ = self._request(
            "POST", "/api/decisions/record", payload, cookie=reviewer_cookie, csrf=reviewer_csrf
        )
        self.assertEqual(status, 200, body)
        record = body["record"]
        self.assertEqual(record["reviewer"], "Reviewer One")
        self.assertEqual(record["recorded_by_user"], "reviewer.one")
        self.assertEqual(record["sequence"], 1)
        self.assertTrue(record["record_hash"])

        status, listed, _ = self._request("GET", "/api/decisions", cookie=reviewer_cookie)
        self.assertEqual(status, 200)
        self.assertTrue(listed["ledger"]["verified"])
        self.assertEqual(len(listed["records"]), 1)
        status, ledger, _ = self._request("GET", "/api/ledger/verify", cookie=reviewer_cookie)
        self.assertEqual(status, 200)
        self.assertTrue(ledger["verified"])

    def test_origin_check_logout_and_audit_events(self) -> None:
        status, body, headers = self._request(
            "POST", "/api/auth/login", {"username": "reviewer.one", "password": PASSWORD}, origin="https://evil.example"
        )
        self.assertEqual(status, 403)
        self.assertEqual(body["error"]["code"], "ORIGIN_REJECTED")
        self.assertEqual(headers.get("Connection"), "close")
        bad_status, bad_body, _ = self._request(
            "POST", "/api/auth/login", {"username": "reviewer.one", "password": "wrong-password-123"}
        )
        self.assertEqual(bad_status, 401)
        self.assertEqual(bad_body["error"]["code"], "INVALID_CREDENTIALS")
        cookie, csrf, _ = self._login("reviewer.one")
        csrf_status, csrf_body, _ = self._request("POST", "/api/review", {"claim_id": "EXP-0001"}, cookie=cookie)
        self.assertEqual(csrf_status, 403)
        self.assertEqual(csrf_body["error"]["code"], "CSRF_INVALID")
        status, body, headers = self._request("POST", "/api/auth/logout", {}, cookie=cookie, csrf=csrf)
        self.assertEqual(status, 200)
        self.assertFalse(body["authenticated"])
        self.assertIn("Max-Age=0", headers.get("Set-Cookie", ""))
        status, body, _ = self._request("GET", "/api/cases", cookie=cookie)
        self.assertEqual(status, 401)
        log_path = self.data / "audit_events.jsonl"
        events = [json.loads(line) for line in log_path.read_text(encoding="utf-8").splitlines() if line.strip()]
        names = [e["event"] for e in events]
        self.assertIn("login_failed", names)
        self.assertIn("login_succeeded", names)
        self.assertIn("logout", names)
        self.assertIn("origin_rejected", names)
        self.assertIn("csrf_failed", names)
        self.assertNotIn(PASSWORD, log_path.read_text(encoding="utf-8"))

    def test_tampered_ledger_fails_closed_on_api_and_readiness(self) -> None:
        cookie, csrf, _ = self._login("reviewer.one")
        status, body, _ = self._request(
            "POST",
            "/api/decisions/record",
            {
                "packet": self.candidate,
                "decision": "human_sign_off",
                "packet_hash": human_decision.packet_sha256(self.candidate),
            },
            cookie=cookie,
            csrf=csrf,
        )
        self.assertEqual(status, 200, body)
        raw = json.loads(self.store.read_text(encoding="utf-8"))
        raw["records"][0]["decision"] = "decline_posting"
        self.store.write_text(json.dumps(raw, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        status, body, _ = self._request("GET", "/api/decisions", cookie=cookie)
        self.assertEqual(status, 503)
        self.assertEqual(body["error"]["code"], "LEDGER_INTEGRITY_FAILED")
        status, ready, _ = self._request("GET", "/api/ready")
        self.assertEqual(status, 503)
        self.assertFalse(ready["ok"])
        ledger_check = next(c for c in ready["checks"] if c["name"] == "decision_ledger")
        self.assertFalse(ledger_check["ok"])

    def test_login_throttling_http(self) -> None:
        with mock.patch.dict(os.environ, {"EVIDENCEGATE_LOGIN_MAX_ATTEMPTS": "2", "EVIDENCEGATE_LOGIN_WINDOW_SECONDS": "60"}):
            for _ in range(2):
                status, _, _ = self._request(
                    "POST", "/api/auth/login", {"username": "viewer.one", "password": "wrong-password-123"}
                )
                self.assertEqual(status, 401)
            status, body, headers = self._request(
                "POST", "/api/auth/login", {"username": "viewer.one", "password": PASSWORD}
            )
            self.assertEqual(status, 429)
            self.assertEqual(body["error"]["code"], "LOGIN_THROTTLED")
            self.assertTrue(headers.get("Retry-After"))

    def test_production_configuration_guards(self) -> None:
        with mock.patch.dict(os.environ, {"EVIDENCEGATE_ENV": "production", "EVIDENCEGATE_SECRET_KEY": ""}):
            self.assertTrue(auth.is_production())
            errors = console_server.startup_errors("127.0.0.1")
            self.assertTrue(any("EVIDENCEGATE_SECRET_KEY" in e for e in errors))
        with mock.patch.dict(os.environ, {"EVIDENCEGATE_ENV": "production", "EVIDENCEGATE_SECRET_KEY": SECRET}):
            self.assertTrue(auth.cookie_secure())
            self.assertEqual(console_server.startup_errors("127.0.0.1"), [])
            self.assertTrue(console_server.startup_errors("0.0.0.0") == [])
        with mock.patch.dict(os.environ, {"EVIDENCEGATE_ENV": "development", "EVIDENCEGATE_SECRET_KEY": SECRET}):
            errors = console_server.startup_errors("0.0.0.0")
            self.assertTrue(any("non-loopback" in e for e in errors))
        report = operations.readiness_report()
        self.assertEqual(report["service"], "evidencegate-console")
        self.assertIn("checks", report)


if __name__ == "__main__":
    unittest.main(verbosity=2)
