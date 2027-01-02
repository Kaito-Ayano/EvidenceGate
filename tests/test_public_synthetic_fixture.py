# -*- coding: utf-8 -*-
"""Regression tests for the public synthetic DemoCo-derived evaluation fixture."""
from __future__ import annotations

import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATASET = ROOT / "datasets" / "public_synthetic_7"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(DATASET) not in sys.path:
    sys.path.insert(0, str(DATASET))

from evidence_gate import core  # noqa: E402
import run_eval as public_eval  # noqa: E402


class PublicSyntheticFixtureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.claims = json.loads((DATASET / "claims.json").read_text(encoding="utf-8"))["claims"]
        cls.cases = {
            case["claim_id"]: case
            for case in json.loads((DATASET / "eval_cases.json").read_text(encoding="utf-8"))["cases"]
        }

    def test_expected_gate_outcomes_and_contract(self) -> None:
        self.assertEqual(len(self.claims), 7)
        self.assertEqual({claim["claim_id"] for claim in self.claims}, set(self.cases))
        for claim in self.claims:
            packet = core.build_review_packet(claim=claim)
            contract = public_eval._contract_checks(packet)
            self.assertTrue(
                all(item["passed"] for item in contract),
                msg=f"{claim['claim_id']} contract checks failed: {contract}",
            )
            expectations = public_eval._expected_checks(packet, self.cases[claim["claim_id"]])
            self.assertTrue(
                all(item["passed"] for item in expectations),
                msg=f"{claim['claim_id']} expectation checks failed: "
                f"{[item for item in expectations if not item['passed']]}",
            )

    def test_synthetic_boundary_has_no_raw_identifiers_or_paths(self) -> None:
        text = (DATASET / "claims.json").read_text(encoding="utf-8") + (
            DATASET / "eval_cases.json"
        ).read_text(encoding="utf-8")
        self.assertIsNone(re.search(r"[\u4e00-\u9fff]", text))
        for marker in (".xlsx", ".pptx", ".pdf", "C:\\", "D:\\", "/Users/"):
            self.assertNotIn(marker, text)
        for claim in self.claims:
            self.assertRegex(claim["claim_id"], r"^PUB-SYN-\d{3}$")
            self.assertTrue(claim["title"] and claim["description"] and claim["vendor"])


if __name__ == "__main__":
    unittest.main()


