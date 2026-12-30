# -*- coding: utf-8 -*-
"""Render a factual reviewer brief from an EvidenceGate packet.

The brief is derived only from fields already present in the packet. It is
the output that Future AGI faithfulness evaluation checks against the packet
context: if an edit adds a claim the packet does not contain, the eval has
something real to catch.
"""
from __future__ import annotations

from typing import Any


def _join(items: list[Any] | None, empty: str = "none") -> str:
    values = [str(item) for item in (items or []) if str(item).strip()]
    return ", ".join(values) if values else empty


def render_review_brief(packet: dict[str, Any]) -> str:
    """Render a plain-English brief using packet fields only."""
    lines = [
        f"Pre-audit evidence packet for {packet.get('claim_id')}: {packet.get('title')}.",
        f"Suggested status is {packet.get('suggested_status')}. "
        "Automatic approval is blocked and a human decision is required.",
        f"Scope is {packet.get('scope')}. "
        f"Red-line flag: {bool(packet.get('redline'))}. "
        f"Evidence gaps: {_join(packet.get('evidence_gaps'))}. "
        f"Policy exception: {bool(packet.get('policy_exception'))}.",
        f"Controlled sources returned: accounting standards "
        f"{_join(packet.get('accounting_standards'))}; auditing standards "
        f"{_join(packet.get('auditing_standards'))}; policies "
        f"{_join(packet.get('policy_ids'))}.",
    ]
    reasons = packet.get("reasons") or []
    if reasons:
        for reason in reasons:
            lines.append(f"Reason {reason.get('code')}: {reason.get('message')}")
    else:
        lines.append("No packet reason codes were recorded.")
    lines.append(f"Boundary: {packet.get('boundary')}")
    return "\n".join(lines)


def packet_context(packet: dict[str, Any]) -> str:
    """Return the packet facts as the controlled context for faithfulness evaluation.

    This deliberately restates only values already in the packet. It does not
    call render_review_brief, so an edit to the brief that adds a new claim is
    not silently copied into the context.
    """
    reasons = " ".join(
        f"Reason {row.get('code')}: {row.get('message')}"
        for row in (packet.get("reasons") or [])
    ) or "No packet reason codes were recorded."
    return " ".join(
        [
            f"Pre-audit evidence packet for {packet.get('claim_id')}: {packet.get('title')}.",
            f"Suggested status is {packet.get('suggested_status')}.",
            "Automatic approval is blocked and a human decision is required.",
            f"Scope is {packet.get('scope')}.",
            f"Red-line flag: {bool(packet.get('redline'))}.",
            f"Evidence gaps: {_join(packet.get('evidence_gaps'))}.",
            f"Policy exception: {bool(packet.get('policy_exception'))}.",
            (
                "Controlled sources returned: accounting standards "
                f"{_join(packet.get('accounting_standards'))}; auditing standards "
                f"{_join(packet.get('auditing_standards'))}; policies "
                f"{_join(packet.get('policy_ids'))}."
            ),
            reasons,
            f"Boundary: {packet.get('boundary')}",
        ]
    )