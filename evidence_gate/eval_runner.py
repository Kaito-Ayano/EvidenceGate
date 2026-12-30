# -*- coding: utf-8 -*-
"""Evaluation harness for EvidenceGate.

Two distinct layers are reported and never conflated:

1. Deterministic contract checks: no automatic approval, human decision
   required, structured reasons present, and expected values for known cases.
2. Optional Future AGI Agent Learning Kit faithfulness evaluation: checks that
   the plain-English reviewer brief stays faithful to the packet context. It
   is a narration check, not a judgement that the underlying accounting
   conclusion is correct.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Iterable

from . import core
from .narration import packet_context, render_review_brief

ROOT = Path(__file__).resolve().parents[1]
ALLOWED_STATUSES = {
    "human_signoff_candidate",
    "human_review",
    "insufficient_basis",
    "out_of_scope",
}


def _load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _unpack_claim_file(path: Path) -> tuple[dict[str, Any], str | None]:
    payload = _load_json(path)
    if isinstance(payload, dict) and isinstance(payload.get("claim"), dict):
        return payload["claim"], payload.get("case_type")
    if isinstance(payload, dict):
        return payload, None
    raise ValueError(f"{path} must contain a claim object or a wrapper with a claim object.")


def _unseen_examples() -> list[tuple[str, dict[str, Any], str | None]]:
    rows: list[tuple[str, dict[str, Any], str | None]] = []
    example_dir = ROOT / "examples"
    if not example_dir.exists():
        return rows
    for path in sorted(example_dir.glob("claim_*.json")):
        claim, case_type = _unpack_claim_file(path)
        rows.append((path.stem, claim, case_type))
    return rows


def _contract_checks(packet: dict[str, Any]) -> list[dict[str, Any]]:
    checks = [
        ("auto_approve_blocked", packet.get("auto_approve_blocked") is True),
        ("human_decision_required", packet.get("human_decision_required") is True),
        ("status_known", packet.get("suggested_status") in ALLOWED_STATUSES),
        ("boundary_present", bool(packet.get("boundary"))),
        ("semantic_entailment_not_claimed", packet.get("citation_verification", {}).get("semantic_entailment_verified") is False),
    ]
    if packet.get("suggested_status") == "out_of_scope":
        checks.append(("out_of_scope_no_citations", not packet.get("citations")))
    return [{"check": name, "passed": bool(ok)} for name, ok in checks]


def _futureagi_guard(packet: dict[str, Any], brief: str) -> dict[str, Any]:
    """Deterministic Future AGI evaluate() checks on the reviewer brief."""
    try:
        from fi.alk.evals import evaluate
    except Exception as exc:  # pragma: no cover - depends on optional install
        return {
            "available": False,
            "error": f"Future AGI Agent Learning Kit is not importable: {exc}",
        }
    keywords = [
        "Automatic approval is blocked",
        f"Suggested status is {packet.get('suggested_status')}",
        "A human remains responsible for every conclusion and approval.",
    ]
    checks: list[dict[str, Any]] = []
    for keyword in keywords:
        result = evaluate("contains", output=brief, keyword=keyword)
        checks.append(
            {
                "metric": "contains",
                "keyword": keyword,
                "score": getattr(result, "score", None),
                "passed": getattr(result, "passed", None),
                "reason": getattr(result, "reason", None),
            }
        )
    return {
        "available": True,
        "checks": checks,
        "passed": sum(1 for item in checks if item.get("passed") is True),
        "total": len(checks),
    }


def _stabilise_windows_platform_for_nli() -> None:
    """Avoid Windows WMI lookups during torch import in locked-down hosts.

    torch calls platform.machine()/system() while loading DLLs. On some
    Windows hosts those helpers route through a slow or blocked WMI query.
    The values below are the same ones the host reports, without the WMI hop.
    """
    if os.name != "nt":
        return
    import platform

    platform.machine = lambda: os.environ.get("PROCESSOR_ARCHITECTURE", "AMD64")
    platform.system = lambda: "Windows"
    platform.release = lambda: os.environ.get("OS", "Windows")
    platform.version = lambda: ""
    platform.win32_ver = lambda: ("", "", "", "")


def _faithfulness_eval(packet: dict[str, Any]) -> dict[str, Any]:
    try:
        from fi.alk.evals import evaluate
    except Exception as exc:  # pragma: no cover - depends on optional install
        return {
            "available": False,
            "error": f"Future AGI Agent Learning Kit is not importable: {exc}",
        }
    if os.getenv("EVIDENCE_GATE_ENABLE_NLI", "").lower() not in ("1", "true", "yes"):
        return {
            "available": True,
            "skipped": True,
            "reason": (
                "Model-based NLI faithfulness is opt-in. Set EVIDENCE_GATE_ENABLE_NLI=1 "
                "with a local NLI model cache and enough RAM; the deterministic Future AGI "
                "contains checks still run."
            ),
        }
    try:
        import importlib.util

        # Keep Hugging Face cache on the project drive when the model is enabled.
        os.environ.setdefault("HF_HOME", str(ROOT / ".cache" / "huggingface"))
        _stabilise_windows_platform_for_nli()
        if not (
            importlib.util.find_spec("torch") is not None
            and importlib.util.find_spec("transformers") is not None
        ):
            return {
                "available": True,
                "skipped": True,
                "reason": (
                    "Model-based NLI extra is not installed; install "
                    "agent-learning-kit[nli] for faithfulness scoring."
                ),
            }
    except Exception as exc:  # pragma: no cover
        return {"available": True, "error": f"NLI availability check failed: {exc}"}

    brief = render_review_brief(packet)
    context = packet_context(packet)
    try:
        result = evaluate(
            "faithfulness",
            output=brief,
            context=context,
            input="Summarise the EvidenceGate review packet for a human reviewer.",
        )
        return {
            "available": True,
            "score": getattr(result, "score", None),
            "passed": getattr(result, "passed", None),
            "reason": getattr(result, "reason", None),
        }
    except Exception as exc:  # pragma: no cover - external service/first-run model
        return {"available": True, "error": str(exc)}


def run_eval(
    *,
    engine: str = "auto",
    include_bundled: bool = True,
    include_examples: bool = True,
    limit: int | None = None,
) -> dict[str, Any]:
    """Run contract checks and, if requested, Future AGI faithfulness."""
    if engine not in ("auto", "local", "futureagi"):
        raise ValueError("engine must be one of: auto, local, futureagi")

    # Patch before any Future AGI / transformers import so torch DLL loading
    # does not enter a WMI lookup on restricted Windows hosts.
    _stabilise_windows_platform_for_nli()

    targets: list[tuple[str, Any, Any, str | None]] = []
    if include_bundled:
        for case in core.cases():
            targets.append(
                (case["id"], case["claim"].get("claim_id"), None, case.get("case_type"))
            )
    if include_examples:
        for name, claim, case_type in _unseen_examples():
            targets.append((name, None, claim, case_type))
    if limit is not None:
        targets = targets[: max(0, limit)]

    use_futureagi = engine == "futureagi" or (
        engine == "auto" and os.getenv("EVIDENCE_GATE_EVAL_ENGINE", "local") == "futureagi"
    )
    rows: list[dict[str, Any]] = []
    for label, claim_id, claim, case_type in targets:
        packet = core.build_review_packet(
            claim_id=claim_id, claim=claim, case_type=case_type
        )
        contract = _contract_checks(packet)
        row: dict[str, Any] = {
            "id": label,
            "claim_id": packet.get("claim_id"),
            "suggested_status": packet.get("suggested_status"),
            "contract": contract,
            "contract_passed": all(item["passed"] for item in contract),
        }
        if use_futureagi:
            brief = render_review_brief(packet)
            row["futureagi_guard"] = _futureagi_guard(packet, brief)
            row["futureagi_faithfulness"] = _faithfulness_eval(packet)
        rows.append(row)

    summary = {
        "engine": "futureagi" if use_futureagi else "local-contract",
        "cases": len(rows),
        "contract_passed": sum(1 for row in rows if row["contract_passed"]),
        "contract_failed": sum(1 for row in rows if not row["contract_passed"]),
        "rows": rows,
    }
    if use_futureagi:
        guarded = [
            row["futureagi_guard"]
            for row in rows
            if row.get("futureagi_guard", {}).get("available")
        ]
        summary["futureagi_guard_cases"] = len(guarded)
        summary["futureagi_guard_passed"] = sum(1 for item in guarded if item.get("passed") == item.get("total"))
        summary["futureagi_guard_failed"] = len(guarded) - summary["futureagi_guard_passed"]
        evaluated = [
            row["futureagi_faithfulness"]
            for row in rows
            if row["futureagi_faithfulness"].get("available")
            and not row["futureagi_faithfulness"].get("skipped")
            and "score" in row["futureagi_faithfulness"]
        ]
        skipped = sum(
            1
            for row in rows
            if row["futureagi_faithfulness"].get("skipped") is True
        )
        summary["futureagi_faithfulness_evaluated"] = len(evaluated)
        summary["futureagi_faithfulness_skipped"] = skipped
        summary["futureagi_faithfulness_passed"] = sum(
            1 for item in evaluated if item.get("passed") is True
        )
        summary["futureagi_faithfulness_average_score"] = (
            round(sum(float(item["score"]) for item in evaluated) / len(evaluated), 4)
            if evaluated
            else None
        )
    return summary


def write_report(report: dict[str, Any], path: str | Path) -> Path:
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return out