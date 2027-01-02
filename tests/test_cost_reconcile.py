# -*- coding: utf-8 -*-
"""Tests for provider-rate cost estimation and invoice-pending labelling."""
from __future__ import annotations

import json
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from console import cost_reconcile  # noqa: E402


class CostReconcileTests(unittest.TestCase):
    def setUp(self) -> None:
        self.rate_card = json.loads(cost_reconcile.DEFAULT_RATE_CARD.read_text(encoding="utf-8"))
        self.summary = {
            "schema_version": "cost_summary_v1",
            "model": "deepseek-v4-pro",
            "usage_reported": True,
            "input_tokens": 1000,
            "output_tokens": 100,
            "reasoning_tokens": 50,
            "cache_read_input_tokens": 200,
            "cost_usd": None,
            "provider_reported_cost_usd": None,
        }

    def test_peak_rate_uses_uncached_input_and_reasoning_output(self) -> None:
        result = cost_reconcile.estimate_cost(
            self.summary,
            datetime(2027, 1, 1, 0, 0, tzinfo=timezone.utc),
            self.rate_card,
        )
        self.assertEqual(result["rate_period"], "peak")
        self.assertEqual(result["inputs"]["uncached_input_tokens"], 800)
        self.assertEqual(result["inputs"]["billable_output_tokens"], 150)
        self.assertAlmostEqual(result["estimated_cost_cny"], 0.01131, places=10)
        self.assertAlmostEqual(result["estimated_cost_usd_indicative"], 0.01131 / 7.2, places=10)
        self.assertEqual(result["invoice_reconciliation"]["status"], "pending_provider_invoice")
        self.assertIsNone(result["summary_cost_usd"])

    def test_off_peak_rates_are_half_of_peak(self) -> None:
        result = cost_reconcile.estimate_cost(
            self.summary,
            datetime(2027, 1, 1, 14, 0, tzinfo=timezone.utc),
            self.rate_card,
        )
        self.assertEqual(result["rate_period"], "off_peak")
        self.assertAlmostEqual(result["estimated_cost_cny"], 0.005655, places=10)

    def test_shanghai_peak_window_boundaries(self) -> None:
        cases = [
            ("2026-12-31T23:59:00Z", "off_peak"),
            ("2027-01-01T00:00:00Z", "peak"),
            ("2027-01-01T13:59:00Z", "peak"),
            ("2027-01-01T14:00:00Z", "off_peak"),
        ]
        for stamp, expected in cases:
            with self.subTest(stamp=stamp):
                self.assertEqual(cost_reconcile.rate_period(cost_reconcile.parse_iso(stamp), self.rate_card), expected)

    def test_nested_report_and_model_override(self) -> None:
        report = {
            "generated_at_utc": "2027-01-01T15:15:43Z",
            "resumed_snapshot": {"cost_summary": dict(self.summary, model="gateway")},
        }
        found = cost_reconcile.find_cost_summary(report)
        self.assertEqual(found["schema_version"], "cost_summary_v1")
        result = cost_reconcile.estimate_cost(
            found,
            cost_reconcile.parse_iso(report["generated_at_utc"]),
            self.rate_card,
            model_override="deepseek-v4-pro",
        )
        self.assertEqual(result["model"], "deepseek-v4-pro")
        self.assertEqual(result["model_in_summary"], "gateway")
        self.assertEqual(result["rate_period"], "off_peak")

    def test_find_cost_summary_inside_list(self) -> None:
        report = {"runs": [{"ok": True}, {"cost_summary": dict(self.summary)}]}
        found = cost_reconcile.find_cost_summary(report)
        self.assertEqual(found["schema_version"], "cost_summary_v1")

    def test_cache_read_cannot_exceed_input(self) -> None:
        bad = dict(self.summary, cache_read_input_tokens=1001)
        with self.assertRaises(cost_reconcile.CostReconcileError):
            cost_reconcile.estimate_cost(bad, datetime(2027, 1, 1, tzinfo=timezone.utc), self.rate_card)

    def test_missing_token_field_fails_closed(self) -> None:
        bad = dict(self.summary)
        bad.pop("reasoning_tokens")
        with self.assertRaises(cost_reconcile.CostReconcileError):
            cost_reconcile.estimate_cost(bad, datetime(2027, 1, 1, tzinfo=timezone.utc), self.rate_card)

    def test_invoice_amount_records_delta_and_requires_review(self) -> None:
        result = cost_reconcile.estimate_cost(
            self.summary,
            datetime(2027, 1, 1, 14, 0, tzinfo=timezone.utc),
            self.rate_card,
            invoice_cny=0.006,
            invoice_reference="INV-TEST-001",
        )
        reconciliation = result["invoice_reconciliation"]
        self.assertEqual(reconciliation["status"], "provider_invoice_recorded")
        self.assertAlmostEqual(reconciliation["provider_invoice_amount_cny"], 0.006, places=10)
        self.assertAlmostEqual(reconciliation["provider_invoice_delta_cny"], 0.000345, places=10)
        self.assertEqual(reconciliation["provider_invoice_reference"], "INV-TEST-001")
        self.assertTrue(reconciliation["requires_owner_review"])

    def test_negative_invoice_amount_is_rejected(self) -> None:
        with self.assertRaises(cost_reconcile.CostReconcileError):
            cost_reconcile.estimate_cost(
                self.summary,
                datetime(2027, 1, 1, tzinfo=timezone.utc),
                self.rate_card,
                invoice_cny=-0.01,
            )


if __name__ == "__main__":
    unittest.main()
