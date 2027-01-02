# -*- coding: utf-8 -*-
"""Regression tests for the encrypted dataset gate."""
from __future__ import annotations

import base64
import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from evidence_gate import dataset_gate  # noqa: E402
from evidence_gate.dataset_gate import DatasetGate, DatasetGateError  # noqa: E402

SOURCE = ROOT / "datasets" / "public_synthetic_7" / "claims.json"
KEK = base64.urlsafe_b64encode(bytes(range(32))).decode("ascii").rstrip("=")


@unittest.skipUnless(dataset_gate.AESGCM is not None, "optional cryptography extra is not installed")
class DatasetGateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.data_dir = Path(self.tmp.name) / "gate"
        self.now = datetime(2027, 1, 2, 0, 0, 0, tzinfo=timezone.utc)
        env = {
            "EVIDENCEGATE_VAULT_KEK": KEK,
            "EVIDENCEGATE_ENV": "development",
        }
        patcher = patch.dict(os.environ, env, clear=False)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.gate = DatasetGate(self.data_dir, now=lambda: self.now)
        self.encrypted = self.gate.encrypt_dataset(SOURCE, "public_synthetic_approved")

    def _advance(self, days: int) -> None:
        self.now = self.now + timedelta(days=days)

    def _guard(self):
        return self.assertRaises(DatasetGateError)

    def test_encrypts_with_aes_gcm_and_leaves_no_plaintext_in_vault(self) -> None:
        self.assertEqual(self.encrypted["algorithm"], "AES-256-GCM")
        self.assertEqual(self.encrypted["record_count"], 7)
        vault_path = self.gate.vault_path("public_synthetic_approved")
        vault_text = vault_path.read_text(encoding="utf-8")
        vault = json.loads(vault_text)
        self.assertIn("nonce", vault["wrapped_dek"])
        self.assertIn("ciphertext", vault["wrapped_dek"])
        self.assertNotIn("key", vault["wrapped_dek"])
        self.assertNotIn("Northridge Labs", vault_text)
        self.assertNotIn("PUB-SYN-001", vault_text)
        self.assertNotIn(KEK, vault_text)
        # A second encryption must be refused unless replacement is explicit.
        with self._guard() as ctx:
            self.gate.encrypt_dataset(SOURCE, "public_synthetic_approved")
        self.assertEqual(ctx.exception.code, "DATASET_EXISTS")
        replaced = self.gate.encrypt_dataset(SOURCE, "public_synthetic_approved", replace=True)
        self.assertTrue(replaced["replaced"])
        self.assertNotEqual(replaced["ciphertext_sha256"], self.encrypted["ciphertext_sha256"])

    def test_production_requires_env_kek_and_does_not_fall_back_to_local_file(self) -> None:
        prod_dir = Path(self.tmp.name) / "prod_gate"
        with patch.dict(os.environ, {"EVIDENCEGATE_ENV": "production"}, clear=False):
            os.environ.pop("EVIDENCEGATE_VAULT_KEK", None)
            prod = DatasetGate(prod_dir)
            with self._guard() as ctx:
                prod.encrypt_dataset(SOURCE, "prod_dataset")
        self.assertEqual(ctx.exception.code, "VAULT_KEK_REQUIRED")
        self.assertFalse((prod_dir / "vault.key").exists())

    def test_issue_key_returns_token_once_and_stores_only_hash(self) -> None:
        issued = self.gate.issue_key("public_synthetic_approved", "dev.contractor", "developer", ttl_days=7)
        token = issued["access_key"]
        self.assertTrue(token.startswith("egk_grt_"))
        grants_text = self.gate.grants_path.read_text(encoding="utf-8")
        self.assertNotIn(token, grants_text)
        self.assertNotIn(token.split(".", 1)[1], grants_text)
        listed = self.gate.list_grants("public_synthetic_approved")
        self.assertEqual(len(listed["grants"]), 1)
        self.assertNotIn("token_hash", listed["grants"][0])
        self.assertEqual(listed["grants"][0]["subject"], "dev.contractor")
        self.assertEqual(listed["grants"][0]["role"], "developer")
        self.assertEqual(listed["grants"][0]["expires_at_utc"], "2027-01-09T00:00:00Z")

    def test_fetch_returns_only_one_claim_and_whitelisted_fields(self) -> None:
        issued = self.gate.issue_key("public_synthetic_approved", "tech.contractor", "technical")
        token = issued["access_key"]
        result = self.gate.fetch_claim(
            token,
            "public_synthetic_approved",
            "PUB-SYN-001",
            fields=["claim_id", "title", "description", "amount_cny"],
        )
        self.assertTrue(result["ok"])
        self.assertEqual(result["claim_id"], "PUB-SYN-001")
        self.assertEqual(set(result["slice"]), {"claim_id", "title", "description", "amount_cny"})
        self.assertNotIn("vendor", result["slice"])
        self.assertEqual(result["slice"]["amount_cny"], 184000)
        serialised = json.dumps(result, ensure_ascii=False)
        self.assertNotIn("PUB-SYN-002", serialised)
        self.assertNotIn("Northridge Labs", serialised)
        self.assertNotIn(token, serialised)
        self.assertEqual(result["grant"]["role"], "technical")

        full = self.gate.fetch_claim(token, "public_synthetic_approved", "PUB-SYN-002")
        self.assertEqual(full["slice"]["claim_id"], "PUB-SYN-002")
        self.assertIn("documents", full["slice"])
        self.assertNotIn("PUB-SYN-001", json.dumps(full, ensure_ascii=False))

    def test_denied_requests_are_audited_without_tokens_or_claim_text(self) -> None:
        issued = self.gate.issue_key("public_synthetic_approved", "dev.contractor", "developer")
        token = issued["access_key"]
        with self._guard() as ctx:
            self.gate.fetch_claim(token, "public_synthetic_approved", "PUB-SYN-001", fields=["raw_vault_path"])
        self.assertEqual(ctx.exception.code, "FIELD_NOT_ALLOWED")
        self.gate.fetch_claim(token, "public_synthetic_approved", "PUB-SYN-001", fields=["claim_id", "title"])
        audit_text = self.gate.audit_path.read_text(encoding="utf-8")
        events = [json.loads(line) for line in audit_text.splitlines() if line.strip()]
        self.assertEqual([event["event"] for event in events], ["dataset_encrypted", "key_issued", "access_denied", "access_granted"])
        self.assertEqual(events[2]["reason"], "FIELD_NOT_ALLOWED")
        self.assertNotIn(token, audit_text)
        self.assertNotIn("Northridge Labs", audit_text)
        self.assertNotIn(KEK, audit_text)
        self.assertNotIn(KEK, self.gate.grants_path.read_text(encoding="utf-8"))

    def test_key_expiry_blocks_access_and_reissue_rotates_the_key(self) -> None:
        old = self.gate.issue_key("public_synthetic_approved", "dev.contractor", "developer", ttl_days=7)
        self._advance(8)
        with self._guard() as ctx:
            self.gate.fetch_claim(old["access_key"], "public_synthetic_approved", "PUB-SYN-001")
        self.assertEqual(ctx.exception.code, "KEY_EXPIRED")
        reused = self.gate.reissue_key(old["access_key"], ttl_days=5)
        self.assertNotEqual(reused["access_key"], old["access_key"])
        self.assertEqual(reused["grant"]["subject"], "dev.contractor")
        self.assertEqual(reused["grant"]["role"], "developer")
        with self._guard() as ctx:
            self.gate.fetch_claim(old["access_key"], "public_synthetic_approved", "PUB-SYN-001")
        self.assertEqual(ctx.exception.code, "KEY_REPLACED")
        fresh = self.gate.fetch_claim(reused["access_key"], "public_synthetic_approved", "PUB-SYN-001")
        self.assertTrue(fresh["ok"])

    def test_revoked_key_is_denied_and_cannot_be_reissued(self) -> None:
        issued = self.gate.issue_key("public_synthetic_approved", "dev.contractor", "developer")
        self.gate.revoke_key(issued["grant"]["grant_id"])
        with self._guard() as ctx:
            self.gate.fetch_claim(issued["access_key"], "public_synthetic_approved", "PUB-SYN-001")
        self.assertEqual(ctx.exception.code, "KEY_REVOKED")
        with self._guard() as ctx:
            self.gate.reissue_key(issued["access_key"])
        self.assertEqual(ctx.exception.code, "KEY_REVOKED")

    def test_wrong_dataset_and_bad_role_are_rejected(self) -> None:
        self.gate.encrypt_dataset(SOURCE, "second_dataset")
        issued = self.gate.issue_key("public_synthetic_approved", "dev.contractor", "developer")
        with self._guard() as ctx:
            self.gate.fetch_claim(issued["access_key"], "second_dataset", "PUB-SYN-001")
        self.assertEqual(ctx.exception.code, "KEY_DATASET_MISMATCH")
        with self._guard() as ctx:
            self.gate.issue_key("public_synthetic_approved", "intern", "intern")
        self.assertEqual(ctx.exception.code, "ROLE_NOT_ALLOWED")

    def test_dataset_key_rotation_keeps_access_keys_working(self) -> None:
        issued = self.gate.issue_key("public_synthetic_approved", "dev.contractor", "developer")
        rotated = self.gate.rotate_dataset_key("public_synthetic_approved")
        self.assertNotEqual(rotated["ciphertext_sha256"], self.encrypted["ciphertext_sha256"])
        self.assertNotEqual(rotated["previous_ciphertext_sha256"], rotated["ciphertext_sha256"])
        self.assertTrue(self.gate.verify_dataset("public_synthetic_approved")["ok"])
        result = self.gate.fetch_claim(issued["access_key"], "public_synthetic_approved", "PUB-SYN-001", fields=["claim_id"])
        self.assertTrue(result["ok"])
        events = [json.loads(line) for line in self.gate.audit_path.read_text(encoding="utf-8").splitlines() if line.strip()]
        self.assertIn("dataset_key_rotated", [event["event"] for event in events])

    def test_tampered_vault_fails_closed(self) -> None:
        issued = self.gate.issue_key("public_synthetic_approved", "dev.contractor", "developer")
        path = self.gate.vault_path("public_synthetic_approved")
        vault = json.loads(path.read_text(encoding="utf-8"))
        ciphertext = vault["payload"]["ciphertext"]
        vault["payload"]["ciphertext"] = ("A" if ciphertext[0] != "A" else "B") + ciphertext[1:]
        path.write_text(json.dumps(vault), encoding="utf-8")
        with self._guard() as ctx:
            self.gate.fetch_claim(issued["access_key"], "public_synthetic_approved", "PUB-SYN-001")
        self.assertEqual(ctx.exception.code, "VAULT_AUTH_FAILED")

    def test_cli_fetch_reads_key_from_stdin_and_keeps_it_out_of_stdout(self) -> None:
        issued = self.gate.issue_key("public_synthetic_approved", "dev.contractor", "developer")
        token = issued["access_key"]
        env = dict(os.environ)
        env["EVIDENCEGATE_VAULT_KEK"] = KEK
        env["EVIDENCEGATE_ENV"] = "development"
        completed = subprocess.run(
            [
                sys.executable,
                str(ROOT / "console" / "dataset_gate.py"),
                "--data-dir",
                str(self.data_dir),
                "fetch",
                "--dataset-id",
                "public_synthetic_approved",
                "--claim-id",
                "PUB-SYN-001",
                "--fields",
                "claim_id,title,amount_cny",
                "--access-key-stdin",
            ],
            input=token + "\n",
            capture_output=True,
            text=True,
            cwd=str(ROOT),
            env=env,
            timeout=30,
            check=False,
        )
        self.assertEqual(completed.returncode, 0, msg=completed.stderr)
        payload = json.loads(completed.stdout)
        self.assertEqual(payload["slice"]["claim_id"], "PUB-SYN-001")
        self.assertEqual(set(payload["slice"]), {"claim_id", "title", "amount_cny"})
        self.assertNotIn(token, completed.stdout)
        self.assertNotIn(token, completed.stderr)


if __name__ == "__main__":
    unittest.main()

