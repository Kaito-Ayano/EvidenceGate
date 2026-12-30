# -*- coding: utf-8 -*-
"""Command-line interface for EvidenceGate.

Commands:
  review  Build a deterministic pre-audit evidence packet from a bundled or
          caller-supplied claim.
  eval    Run deterministic contract checks and optional Future AGI
          faithfulness evaluation.

`review` prints JSON to stdout. It writes a file only when --out is supplied.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from . import core
from .env import load_project_env
from .eval_runner import run_eval, write_report
from .futureagi_observe import trace_review


def load_claim_file(path: str | Path) -> tuple[dict[str, Any], str | None]:
    """Load a direct claim object or a wrapper with a nested claim object."""
    file_path = Path(path)
    try:
        payload = json.loads(file_path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise core.CoreError("CLAIM_FILE_UNREADABLE", f"Cannot read claim file: {exc}") from None
    except json.JSONDecodeError as exc:
        raise core.CoreError("INVALID_JSON", f"Claim file is not valid JSON: {exc}") from None
    if isinstance(payload, dict) and isinstance(payload.get("claim"), dict):
        return payload["claim"], payload.get("case_type")
    if isinstance(payload, dict):
        return payload, None
    raise core.CoreError("INVALID_ARGUMENTS", "Claim file must contain a JSON object.")


def load_claim_json(raw: str) -> tuple[dict[str, Any], str | None]:
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise core.CoreError("INVALID_JSON", f"--claim-json is not valid JSON: {exc}") from None
    if isinstance(payload, dict) and isinstance(payload.get("claim"), dict):
        return payload["claim"], payload.get("case_type")
    if isinstance(payload, dict):
        return payload, None
    raise core.CoreError("INVALID_ARGUMENTS", "--claim-json must contain a JSON object.")


def _write_packet(packet: dict[str, Any], out: str | None) -> None:
    if not out:
        return
    path = Path(out)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(packet, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _cmd_review(args: argparse.Namespace) -> int:
    claim: dict[str, Any] | None = None
    case_type: str | None = args.case_type
    try:
        sources = [bool(args.claim_id), bool(args.claim_file), bool(args.claim_json)]
        if sum(sources) != 1:
            raise core.CoreError(
                "INVALID_ARGUMENTS",
                "Provide exactly one of --claim-id, --claim-file or --claim-json.",
            )
        claim_id = args.claim_id
        if args.claim_file:
            claim, file_case_type = load_claim_file(args.claim_file)
            case_type = case_type or file_case_type
        elif args.claim_json:
            claim, inline_case_type = load_claim_json(args.claim_json)
            case_type = case_type or inline_case_type

        if args.trace:
            packet = trace_review(claim_id=claim_id, claim=claim, case_type=case_type)
        else:
            packet = core.build_review_packet(
                claim_id=claim_id, claim=claim, case_type=case_type
            )
        _write_packet(packet, args.out)
        print(json.dumps(packet, ensure_ascii=False, indent=2))
        return 0
    except core.CoreError as exc:
        print(json.dumps(exc.to_dict(), ensure_ascii=False, indent=2), file=sys.stderr)
        return 2


def _cmd_eval(args: argparse.Namespace) -> int:
    try:
        report = run_eval(
            engine=args.engine,
            include_bundled=not args.examples_only,
            include_examples=not args.bundled_only,
            limit=args.limit,
        )
    except Exception as exc:  # noqa: BLE001 - CLI boundary
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2
    if args.out:
        write_report(report, args.out)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    failed = report.get("contract_failed", 0) > 0
    if report.get("engine") == "futureagi":
        failed = failed or report.get("futureagi_guard_failed", 0) > 0
        evaluated = report.get("futureagi_faithfulness_evaluated", 0)
        if evaluated and report.get("futureagi_faithfulness_passed", 0) < evaluated:
            failed = True
    return 1 if failed else 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="evidence-gate",
        description="Deterministic pre-audit evidence gate for finance and audit claims.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    review = sub.add_parser("review", help="Build an evidence packet for a claim.")
    review.add_argument("--claim-id", help="Bundled synthetic claim id, e.g. EXP-0001.")
    review.add_argument("--claim-file", help="Path to a caller-supplied claim JSON file.")
    review.add_argument("--claim-json", help="Caller-supplied claim JSON as a string.")
    review.add_argument(
        "--case-type",
        choices=["claim", "audit_procedure", "request"],
        help="Override the case type for a caller-supplied claim.",
    )
    review.add_argument("--out", help="Optional path to write the packet JSON.")
    review.add_argument(
        "--trace",
        action="store_true",
        help="Export this review to Future AGI Observe (requires FI_API_KEY and FI_SECRET_KEY).",
    )
    review.set_defaults(func=_cmd_review)

    ev = sub.add_parser("eval", help="Run contract checks and optional Future AGI evals.")
    ev.add_argument("--engine", choices=["auto", "local", "futureagi"], default="local")
    ev.add_argument("--bundled-only", action="store_true")
    ev.add_argument("--examples-only", action="store_true")
    ev.add_argument("--limit", type=int)
    ev.add_argument("--out", help="Optional path to write the evaluation report JSON.")
    ev.set_defaults(func=_cmd_eval)
    return parser


def main(argv: list[str] | None = None) -> int:
    load_project_env()
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())