# -*- coding: utf-8 -*-
"""Optional Future AGI Observe (traceAI) integration for EvidenceGate.

The deterministic core does not import or require Future AGI. This wrapper is
only used when tracing is requested; it exports one agent span and one chain
span per review packet to a Future AGI Observe project when credentials are
available. Without credentials it is a no-op, so offline tests and local CLI
runs stay deterministic and free.
"""
from __future__ import annotations

import os
from typing import Any

from . import core

_TRACER: Any = None


def credentials_present() -> bool:
    return bool(os.getenv("FI_API_KEY") and os.getenv("FI_SECRET_KEY"))


def _get_tracer() -> Any:
    global _TRACER
    if _TRACER is not None:
        return _TRACER
    from fi_instrumentation import FITracer, register
    from fi_instrumentation.fi_types import ProjectType

    provider = register(
        project_type=ProjectType.OBSERVE,
        project_name=os.getenv("FI_PROJECT_NAME", "evidence-gate"),
        verbose=False,
    )
    _TRACER = FITracer(provider.get_tracer("evidence_gate"))
    return _TRACER


def _set_status(span: Any, *, ok: bool, error: Exception | None = None) -> None:
    from opentelemetry.trace.status import Status, StatusCode

    if ok:
        span.set_status(Status(StatusCode.OK))
    else:
        span.set_status(Status(StatusCode.ERROR, str(error) if error else "unknown error"))
        if error is not None:
            span.record_exception(error)


def trace_review(
    *,
    claim_id: Any = None,
    claim: dict[str, Any] | None = None,
    case_type: str | None = None,
) -> dict[str, Any]:
    """Run a review packet inside Future AGI traceAI spans.

    Raises a clear error if tracing was requested without credentials or
    without the optional instrumentation package installed.
    """
    if not credentials_present():
        raise RuntimeError(
            "Future AGI tracing requested, but FI_API_KEY and/or FI_SECRET_KEY are not set. "
            "Set both keys, or run without --trace for an offline deterministic review."
        )
    tracer = _get_tracer()
    input_payload = {
        "claim_id": claim_id,
        "case_type": case_type,
        "claim": claim,
    }
    with tracer.start_as_current_span("evidence_gate.review", fi_span_kind="agent") as agent_span:
        agent_span.set_input(input_payload)
        try:
            with tracer.start_as_current_span(
                "evidence_gate.deterministic_packet", fi_span_kind="chain"
            ) as chain_span:
                packet = core.build_review_packet(
                    claim_id=claim_id, claim=claim, case_type=case_type
                )
                chain_span.set_input(input_payload)
                chain_span.set_output(
                    {
                        "claim_id": packet.get("claim_id"),
                        "suggested_status": packet.get("suggested_status"),
                        "redline": packet.get("redline"),
                        "evidence_gaps": packet.get("evidence_gaps"),
                        "accounting_standards": packet.get("accounting_standards"),
                        "auditing_standards": packet.get("auditing_standards"),
                        "policy_ids": packet.get("policy_ids"),
                        "auto_approve_blocked": packet.get("auto_approve_blocked"),
                        "human_decision_required": packet.get("human_decision_required"),
                    }
                )
                _set_status(chain_span, ok=True)
            agent_span.set_output(
                {
                    "claim_id": packet.get("claim_id"),
                    "suggested_status": packet.get("suggested_status"),
                    "auto_approve_blocked": packet.get("auto_approve_blocked"),
                    "human_decision_required": packet.get("human_decision_required"),
                }
            )
            _set_status(agent_span, ok=True)
            return packet
        except Exception as exc:  # noqa: BLE001 - recorded on the trace, then re-raised
            _set_status(agent_span, ok=False, error=exc)
            raise