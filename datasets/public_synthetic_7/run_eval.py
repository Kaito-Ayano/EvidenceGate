#!/usr/bin/env python3
"""Run the public synthetic evaluation fixture against EvidenceGate.

This runner reuses the production review entry point `core.build_review_packet`
for every claim, then asserts the deterministic contract and the expected
routing recorded in eval_cases.json. It never reads expected answers inside the
gate itself and it never grants an approval. The claims are derived from the
bundled synthetic DemoCo cases and contain no real client, personal or
confidential data. This is a contract and routing regression, not evidence of
real-world accuracy or audit assurance.
"""
from __future__ import annotations

import json
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from evidence_gate import core  # noqa: E402

ALLOWED_STATUSES = {
    "human_signoff_candidate",
    "human_review",
    "insufficient_basis",
    "out_of_scope",
}


def _load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _contract_checks(packet: dict[str, Any]) -> list[dict[str, Any]]:
    checks = [
        ("auto_approve_blocked", packet.get("auto_approve_blocked") is True),
        ("human_decision_required", packet.get("human_decision_required") is True),
        ("status_known", packet.get("suggested_status") in ALLOWED_STATUSES),
        ("boundary_present", bool(packet.get("boundary"))),
        (
            "semantic_entailment_not_claimed",
            packet.get("citation_verification", {}).get("semantic_entailment_verified") is False,
        ),
    ]
    if packet.get("suggested_status") == "out_of_scope":
        checks.append(("out_of_scope_no_citations", not packet.get("citations")))
    return [{"check": name, "passed": bool(ok)} for name, ok in checks]


def _sorted(values: Any) -> list[str]:
    return sorted(str(value) for value in (values or []))


def _expected_checks(packet: dict[str, Any], case: dict[str, Any]) -> list[dict[str, Any]]:
    comparisons = [
        ("suggested_status", case["expected_status"], packet.get("suggested_status")),
        (
            "reason_codes",
            _sorted(case["expected_reason_codes"]),
            _sorted(reason.get("code") for reason in packet.get("reasons", [])),
        ),
        (
            "redline_codes",
            _sorted(case["expected_redline_codes"]),
            _sorted(packet.get("redline_codes")),
        ),
        (
            "policy_exception",
            case["expected_policy_exception"],
            bool(packet.get("policy_exception")),
        ),
        (
            "evidence_gaps",
            _sorted(case["expected_evidence_gaps"]),
            _sorted(packet.get("evidence_gaps")),
        ),
        (
            "missing_standards",
            _sorted(case["expected_missing_standards"]),
            _sorted(packet.get("missing_standards")),
        ),
        (
            "accounting_standards",
            _sorted(case["expected_accounting_standards"]),
            _sorted(packet.get("accounting_standards")),
        ),
        (
            "auditing_standards",
            _sorted(case["expected_auditing_standards"]),
            _sorted(packet.get("auditing_standards")),
        ),
        (
            "policy_ids",
            _sorted(case["expected_policy_ids"]),
            _sorted(packet.get("policy_ids")),
        ),
    ]
    return [
        {
            "check": name,
            "passed": expected == actual,
            "expected": expected,
            "actual": actual,
        }
        for name, expected, actual in comparisons
    ]


def run(output_dir: Path | None = None) -> dict[str, Any]:
    claims_doc = _load_json(HERE / "claims.json")
    cases_doc = _load_json(HERE / "eval_cases.json")
    claims = claims_doc.get("claims", [])
    cases = {case["claim_id"]: case for case in cases_doc.get("cases", [])}
    claim_ids = [claim.get("claim_id") for claim in claims]
    if len(claim_ids) != len(set(claim_ids)):
        raise ValueError("Duplicate claim_id in claims.json")
    if set(claim_ids) != set(cases):
        missing_cases = sorted(set(claim_ids) - set(cases))
        missing_claims = sorted(set(cases) - set(claim_ids))
        raise ValueError(
            f"claims.json and eval_cases.json differ: missing_cases={missing_cases}, missing_claims={missing_claims}"
        )

    rows: list[dict[str, Any]] = []
    packets: dict[str, Any] = {}
    for claim in claims:
        claim_id = claim["claim_id"]
        case = cases[claim_id]
        packet = core.build_review_packet(claim=claim)
        packets[claim_id] = packet
        contract = _contract_checks(packet)
        expected_checks = _expected_checks(packet, case)
        rows.append(
            {
                "claim_id": claim_id,
                "source_theme": case.get("source_theme"),
                "course_focus": case.get("course_focus"),
                "suggested_status": packet.get("suggested_status"),
                "contract_passed": all(item["passed"] for item in contract),
                "contract_checks": contract,
                "expected_passed": all(item["passed"] for item in expected_checks),
                "expected_checks": expected_checks,
                "passed": all(item["passed"] for item in contract)
                and all(item["passed"] for item in expected_checks),
                "notes": case.get("notes"),
            }
        )

    passed = sum(1 for row in rows if row["passed"])
    report = {
        "schema": "evidence_gate_eval_report_v1",
        "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "suite": claims_doc.get("suite"),
        "engine": "deterministic_contract_checks",
        "claims_file": "claims.json",
        "cases_file": "eval_cases.json",
        "source_boundary": {
            "scope": "fully_synthetic_public_fixture",
            "provenance": "bundled_DemoCo_synthetic_cases",
            "real_client_data": False,
            "raw_files_committed": False,
            "public_release_cleared": True,
        },
        "summary": {
            "total": len(rows),
            "passed": passed,
            "failed": len(rows) - passed,
            "by_status": dict(sorted(Counter(row["suggested_status"] for row in rows).items())),
        },
        "cases": rows,
        "boundary": (
            "Evaluation of deterministic contract and routing expectations using a fully synthetic "
            "public fixture derived from bundled DemoCo cases. This evaluation does not verify "
            "semantic correctness of an accounting conclusion, does not replace human sign-off, "
            "and is not evidence of real-world accuracy or audit assurance."
        ),
    }

    target_dir = output_dir or HERE
    target_dir.mkdir(parents=True, exist_ok=True)
    (target_dir / "eval_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (target_dir / "packets.json").write_text(
        json.dumps(packets, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    print(
        f"{passed}/{len(rows)} cases passed; statuses={report['summary']['by_status']}; "
        f"report={target_dir / 'eval_report.json'}"
    )
    return report


if __name__ == "__main__":
    report = run()
    raise SystemExit(0 if report["summary"]["failed"] == 0 else 1)

