#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Pilot feedback capture and triage for EvidenceGate.

Every pilot issue must keep its trace_id, run_id, packet hash and failure
category together, then be triaged to a root cause and tied to a reproducible
eval case before it is closed. The store is a small local JSON file suitable
for a limited pilot; it is not a multi-user issue tracker.

Examples:
  python console/feedback.py add --summary "Missed IFRS 15 gap" \
      --trace-id trace_abc --run-id durable_run_123 --packet-hash 0123abcd... \
      --category rag --severity high --reporter pilot.reviewer
  python console/feedback.py list --json
  python console/feedback.py triage --id FB-... --status triaged \
      --root-cause-category rag --owner evidence.owner
  python console/feedback.py triage --id FB-... --status fixed \
      --eval-case-id EVAL-FB-001 --notes "Added IFRS 15 to the regression set"
  python console/feedback.py export --only-eval-ready
"""
from __future__ import annotations

import argparse
import json
import os
import re
import secrets
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

CATEGORIES = ("prompt", "rag", "tool", "context", "workflow", "other")
SEVERITIES = ("low", "medium", "high", "critical")
STATUSES = ("new", "triaged", "in_progress", "fixed", "verified", "wontfix")
_HASH_RE = re.compile(r"^[0-9a-fA-F]{16,128}$")
_ID_RE = re.compile(r"^[A-Za-z0-9._:-]{4,128}$")


class FeedbackError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def default_store_path() -> Path:
    override = os.environ.get("EVIDENCEGATE_FEEDBACK_STORE", "").strip()
    if override:
        return Path(override).expanduser().resolve()
    data_dir = os.environ.get("EVIDENCEGATE_DATA_DIR", "").strip()
    if data_dir:
        return (Path(data_dir).expanduser().resolve() / "pilot_feedback.json")
    return (Path.cwd() / "pilot_feedback.json").resolve()


def _validate_required_text(value: str, field: str, *, max_length: int = 1000) -> str:
    text = (value or "").strip()
    if not text:
        raise FeedbackError("INVALID_ARGUMENTS", f"{field} is required and must not be empty.")
    if len(text) > max_length:
        raise FeedbackError("INVALID_ARGUMENTS", f"{field} must be at most {max_length} characters.")
    return text


def _validate_id_like(value: str, field: str) -> str:
    text = _validate_required_text(value, field, max_length=128)
    if not _ID_RE.fullmatch(text):
        raise FeedbackError("INVALID_ARGUMENTS", f"{field} must match {_ID_RE.pattern}.")
    return text


def _validate_packet_hash(value: str) -> str:
    text = _validate_required_text(value, "packet_hash", max_length=128)
    if not _HASH_RE.fullmatch(text):
        raise FeedbackError("INVALID_ARGUMENTS", "packet_hash must be a hex digest of 16 to 128 characters.")
    return text.lower()


def _load_store(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {"schema_version": "evidencegate_pilot_feedback_v1", "records": []}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise FeedbackError("STORE_UNREADABLE", f"Feedback store could not be read: {exc}") from exc
    if not isinstance(raw, dict) or not isinstance(raw.get("records"), list):
        raise FeedbackError("STORE_INVALID", "Feedback store must be an object with a records list.")
    return raw


def _save_store(path: Path, store: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".tmp-{os.getpid()}")
    tmp.write_text(json.dumps(store, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def _find_record(store: dict[str, Any], feedback_id: str) -> dict[str, Any]:
    for record in store["records"]:
        if isinstance(record, dict) and record.get("id") == feedback_id:
            return record
    raise FeedbackError("NOT_FOUND", f"No feedback record with id {feedback_id!r}.")


def add_feedback(
    path: Path,
    *,
    summary: str,
    trace_id: str,
    run_id: str,
    packet_hash: str,
    category: str,
    severity: str = "medium",
    source: str = "pilot",
    reporter: str = "pilot",
    notes: str = "",
) -> dict[str, Any]:
    if category not in CATEGORIES:
        raise FeedbackError("INVALID_ARGUMENTS", f"category must be one of: {', '.join(CATEGORIES)}.")
    if severity not in SEVERITIES:
        raise FeedbackError("INVALID_ARGUMENTS", f"severity must be one of: {', '.join(SEVERITIES)}.")
    store = _load_store(path)
    now = datetime.now(timezone.utc)
    record = {
        "id": f"FB-{now.strftime('%Y%m%d-%H%M%S')}-{secrets.token_hex(3).upper()}",
        "created_at_utc": utc_now(),
        "updated_at_utc": utc_now(),
        "summary": _validate_required_text(summary, "summary"),
        "trace_id": _validate_id_like(trace_id, "trace_id"),
        "run_id": _validate_id_like(run_id, "run_id"),
        "packet_hash": _validate_packet_hash(packet_hash),
        "failure_category": category,
        "severity": severity,
        "source": _validate_required_text(source, "source", max_length=120),
        "reporter": _validate_required_text(reporter, "reporter", max_length=120),
        "status": "new",
        "owner": None,
        "root_cause_category": None,
        "eval_case_id": None,
        "notes": (notes or "").strip()[:2000],
        "triage_history": [],
    }
    store["records"].append(record)
    _save_store(path, store)
    return record


def triage_feedback(
    path: Path,
    *,
    feedback_id: str,
    status: str | None = None,
    owner: str | None = None,
    root_cause_category: str | None = None,
    eval_case_id: str | None = None,
    notes: str | None = None,
) -> dict[str, Any]:
    store = _load_store(path)
    record = _find_record(store, feedback_id)
    updates: dict[str, Any] = {}
    if status is not None:
        if status not in STATUSES:
            raise FeedbackError("INVALID_ARGUMENTS", f"status must be one of: {', '.join(STATUSES)}.")
        updates["status"] = status
    if owner is not None:
        updates["owner"] = _validate_required_text(owner, "owner", max_length=120)
    if root_cause_category is not None:
        if root_cause_category not in CATEGORIES:
            raise FeedbackError("INVALID_ARGUMENTS", f"root_cause_category must be one of: {', '.join(CATEGORIES)}.")
        updates["root_cause_category"] = root_cause_category
    if eval_case_id is not None:
        updates["eval_case_id"] = _validate_id_like(eval_case_id, "eval_case_id")
    if notes is not None:
        updates["notes"] = notes.strip()[:2000]
    if not updates:
        raise FeedbackError("INVALID_ARGUMENTS", "Provide at least one field to update.")
    next_status = updates.get("status", record.get("status"))
    next_root_cause = updates.get("root_cause_category", record.get("root_cause_category"))
    next_eval_case = updates.get("eval_case_id", record.get("eval_case_id"))
    if next_status == "triaged" and not next_root_cause:
        raise FeedbackError("TRIAGE_INCOMPLETE", "A triaged issue needs --root-cause-category (prompt/rag/tool/context/workflow/other).")
    if next_status in {"fixed", "verified"} and not next_eval_case:
        raise FeedbackError("EVAL_CASE_REQUIRED", f"Status {next_status!r} requires --eval-case-id so the issue is reproducible in regression.")
    if next_status == "verified" and record.get("status") not in {"fixed"} and "eval_case_id" not in updates:
        raise FeedbackError("EVAL_CASE_REQUIRED", "Verification needs a linked eval case before it can close.")
    history_entry = {
        "ts_utc": utc_now(),
        "status": updates.get("status"),
        "owner": updates.get("owner"),
        "root_cause_category": updates.get("root_cause_category"),
        "eval_case_id": updates.get("eval_case_id"),
        "notes": updates.get("notes"),
    }
    record.update(updates)
    record["updated_at_utc"] = history_entry["ts_utc"]
    record.setdefault("triage_history", []).append(history_entry)
    _save_store(path, store)
    return record


def list_feedback(path: Path, *, status: str | None = None) -> list[dict[str, Any]]:
    store = _load_store(path)
    records = [row for row in store["records"] if isinstance(row, dict)]
    if status is not None:
        if status not in STATUSES:
            raise FeedbackError("INVALID_ARGUMENTS", f"status must be one of: {', '.join(STATUSES)}.")
        records = [row for row in records if row.get("status") == status]
    return records


def export_eval_ready(path: Path) -> list[dict[str, Any]]:
    """Return fixed/verified records that have a linked eval case."""
    records = list_feedback(path)
    return [
        row
        for row in records
        if row.get("status") in {"fixed", "verified"} and row.get("eval_case_id") and row.get("trace_id") and row.get("run_id") and row.get("packet_hash") and row.get("root_cause_category")
    ]


def _print_json(value: object) -> None:
    print(json.dumps(value, ensure_ascii=False, indent=2))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="EvidenceGate pilot feedback capture and triage")
    parser.add_argument("--store", default=None, help="feedback JSON store path (defaults to EVIDENCEGATE_DATA_DIR/pilot_feedback.json or ./pilot_feedback.json)")
    sub = parser.add_subparsers(dest="command", required=True)

    add = sub.add_parser("add", help="record a pilot issue bound to a trace, run, packet hash and failure category")
    add.add_argument("--summary", required=True)
    add.add_argument("--trace-id", required=True)
    add.add_argument("--run-id", required=True)
    add.add_argument("--packet-hash", required=True)
    add.add_argument("--category", required=True, choices=CATEGORIES)
    add.add_argument("--severity", default="medium", choices=SEVERITIES)
    add.add_argument("--source", default="pilot")
    add.add_argument("--reporter", default="pilot")
    add.add_argument("--notes", default="")

    listing = sub.add_parser("list", help="list pilot feedback")
    listing.add_argument("--status", choices=STATUSES)
    listing.add_argument("--json", action="store_true")

    triage = sub.add_parser("triage", help="update triage state, root cause and linked eval case")
    triage.add_argument("--id", required=True)
    triage.add_argument("--status", choices=STATUSES)
    triage.add_argument("--owner")
    triage.add_argument("--root-cause-category", choices=CATEGORIES)
    triage.add_argument("--eval-case-id")
    triage.add_argument("--notes")

    export = sub.add_parser("export", help="export feedback that is fixed/verified and bound to an eval case")
    export.add_argument("--out", default=None, help="write JSON array to this file; otherwise print to stdout")
    export.add_argument("--only-eval-ready", action="store_true", help="accepted for clarity; export always applies this filter")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    store_path = Path(args.store).expanduser().resolve() if args.store else default_store_path()
    try:
        if args.command == "add":
            record = add_feedback(
                store_path,
                summary=args.summary,
                trace_id=args.trace_id,
                run_id=args.run_id,
                packet_hash=args.packet_hash,
                category=args.category,
                severity=args.severity,
                source=args.source,
                reporter=args.reporter,
                notes=args.notes,
            )
            _print_json({"ok": True, "record": record, "store": str(store_path)})
            return 0
        if args.command == "list":
            records = list_feedback(store_path, status=args.status)
            if args.json:
                _print_json({"ok": True, "records": records, "count": len(records), "store": str(store_path)})
            else:
                for record in records:
                    print(f"{record['id']}  {record['status']:<10} {record['severity']:<8} {record['failure_category']:<9} {record['summary']}")
                if not records:
                    print("No pilot feedback records.")
            return 0
        if args.command == "triage":
            record = triage_feedback(
                store_path,
                feedback_id=args.id,
                status=args.status,
                owner=args.owner,
                root_cause_category=args.root_cause_category,
                eval_case_id=args.eval_case_id,
                notes=args.notes,
            )
            _print_json({"ok": True, "record": record, "store": str(store_path)})
            return 0
        if args.command == "export":
            records = export_eval_ready(store_path)
            payload = {"schema_version": "evidencegate_pilot_eval_queue_v1", "count": len(records), "records": records}
            text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
            if args.out:
                out_path = Path(args.out).expanduser().resolve()
                out_path.parent.mkdir(parents=True, exist_ok=True)
                out_path.write_text(text, encoding="utf-8")
                _print_json({"ok": True, "count": len(records), "out": str(out_path)})
            else:
                print(text, end="")
            return 0
    except FeedbackError as exc:
        print(json.dumps({"ok": False, "error": {"code": exc.code, "message": exc.message}}, ensure_ascii=False), file=sys.stderr)
        return 2
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
