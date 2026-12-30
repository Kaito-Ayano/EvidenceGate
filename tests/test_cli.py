# -*- coding: utf-8 -*-
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from evidence_gate.futureagi_observe import trace_review  # noqa: E402


class CliTests(unittest.TestCase):
    def test_cli_reviews_unseen_claim_file(self) -> None:
        claim_file = ROOT / "examples" / "claim_unseen_missing_standard.json"
        proc = subprocess.run(
            [
                sys.executable,
                "-m",
                "evidence_gate.cli",
                "review",
                "--claim-file",
                str(claim_file),
            ],
            cwd=ROOT,
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        packet = json.loads(proc.stdout)
        self.assertEqual(packet["claim_id"], "JUDGE-0002")
        self.assertEqual(packet["suggested_status"], "insufficient_basis")
        self.assertEqual(packet["missing_standards"], ["IFRS 15"])
        self.assertTrue(packet["auto_approve_blocked"])

    def test_cli_rejects_ambiguous_source(self) -> None:
        proc = subprocess.run(
            [
                sys.executable,
                "-m",
                "evidence_gate.cli",
                "review",
                "--claim-id",
                "EXP-0001",
                "--claim-file",
                "examples/claim_unseen_clean_server.json",
            ],
            cwd=ROOT,
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )
        self.assertEqual(proc.returncode, 2)
        error = json.loads(proc.stderr)
        self.assertEqual(error["error"]["code"], "INVALID_ARGUMENTS")

    def test_trace_refuses_without_credentials(self) -> None:
        with mock.patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(RuntimeError) as ctx:
                trace_review(claim_id="EXP-0001")
        self.assertIn("FI_API_KEY", str(ctx.exception))


if __name__ == "__main__":
    unittest.main(verbosity=2)