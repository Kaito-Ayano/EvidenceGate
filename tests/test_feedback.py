# -*- coding: utf-8 -*-
"""Tests for pilot feedback capture and triage."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from console import feedback  # noqa: E402

HASH = "a" * 64


class FeedbackTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = Path(self.tmp.name) / "pilot_feedback.json"

    def _add(self, **overrides):
        values = dict(
            summary="Reviewer could not see the missing-standard evidence gap.",
            trace_id="trace_abc123",
            run_id="durable_run_123",
            packet_hash=HASH,
            category="rag",
            severity="high",
            reporter="pilot.reviewer",
        )
        values.update(overrides)
        return feedback.add_feedback(self.store, **values)

    def test_add_binds_trace_run_packet_and_category(self) -> None:
        record = self._add()
        self.assertTrue(record["id"].startswith("FB-"))
        self.assertEqual(record["trace_id"], "trace_abc123")
        self.assertEqual(record["run_id"], "durable_run_123")
        self.assertEqual(record["packet_hash"], HASH)
        self.assertEqual(record["failure_category"], "rag")
        self.assertEqual(record["status"], "new")
        records = feedback.list_feedback(self.store)
        self.assertEqual(len(records), 1)

    def test_required_fields_and_hash_validation(self) -> None:
        with self.assertRaises(feedback.FeedbackError) as ctx:
            self._add(trace_id="")
        self.assertEqual(ctx.exception.code, "INVALID_ARGUMENTS")
        with self.assertRaises(feedback.FeedbackError):
            self._add(packet_hash="not-a-hash")
        with self.assertRaises(feedback.FeedbackError):
            self._add(category="vibes")

    def test_triage_requires_root_cause_and_eval_case(self) -> None:
        record = self._add()
        with self.assertRaises(feedback.FeedbackError) as ctx:
            feedback.triage_feedback(self.store, feedback_id=record["id"], status="triaged", owner="owner.a")
        self.assertEqual(ctx.exception.code, "TRIAGE_INCOMPLETE")
        triaged = feedback.triage_feedback(
            self.store,
            feedback_id=record["id"],
            status="triaged",
            owner="owner.a",
            root_cause_category="rag",
        )
        self.assertEqual(triaged["status"], "triaged")
        self.assertEqual(triaged["root_cause_category"], "rag")
        with self.assertRaises(feedback.FeedbackError) as ctx:
            feedback.triage_feedback(self.store, feedback_id=record["id"], status="fixed", notes="patched")
        self.assertEqual(ctx.exception.code, "EVAL_CASE_REQUIRED")
        fixed = feedback.triage_feedback(
            self.store,
            feedback_id=record["id"],
            status="fixed",
            eval_case_id="EVAL-FB-001",
            notes="Pinned to the regression set.",
        )
        self.assertEqual(fixed["status"], "fixed")
        self.assertEqual(fixed["eval_case_id"], "EVAL-FB-001")
        self.assertEqual(len(fixed["triage_history"]), 2)
        verified = feedback.triage_feedback(
            self.store,
            feedback_id=record["id"],
            status="verified",
            notes="Regression run passed.",
        )
        self.assertEqual(verified["status"], "verified")

    def test_export_only_includes_eval_ready_records(self) -> None:
        fixed = self._add(summary="fixed issue")
        feedback.triage_feedback(self.store, feedback_id=fixed["id"], status="triaged", root_cause_category="tool")
        feedback.triage_feedback(self.store, feedback_id=fixed["id"], status="fixed", eval_case_id="EVAL-TOOL-001")
        self._add(summary="still new")
        exported = feedback.export_eval_ready(self.store)
        self.assertEqual([row["id"] for row in exported], [fixed["id"]])
        self.assertEqual(exported[0]["eval_case_id"], "EVAL-TOOL-001")
        self.assertEqual(exported[0]["root_cause_category"], "tool")

    def test_cli_add_and_list_round_trip(self) -> None:
        proc = feedback.main(
            [
                "--store",
                str(self.store),
                "add",
                "--summary",
                "CLI issue",
                "--trace-id",
                "trace_cli1",
                "--run-id",
                "run_cli1",
                "--packet-hash",
                HASH,
                "--category",
                "workflow",
            ]
        )
        self.assertEqual(proc, 0)
        data = json.loads(self.store.read_text(encoding="utf-8"))
        self.assertEqual(len(data["records"]), 1)
        self.assertEqual(data["records"][0]["failure_category"], "workflow")


if __name__ == "__main__":
    unittest.main(verbosity=2)
