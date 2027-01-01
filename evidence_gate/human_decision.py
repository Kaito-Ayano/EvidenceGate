# -*- coding: utf-8 -*-
"""Human decision records for the EvidenceGate live console.

The deterministic core returns an evidence packet, never an approval. This
module is the small, local, file-backed layer that records a named human's
decision *after* the packet is frozen. It does not change the packet, change
the suggested gate status, post an accounting entry, or mark anything as
system-approved.

Design grounding (Small Zhe Agent course):
- 01-24 Interrupt: show the request, the evidence packet and the risk reason,
  then offer explicit choices and return a structured result.
- MyBuddy lesson 5-6: human confirmation and tool governance keep approval
  outside the model/tool boundary.
- MyBuddy lesson 13: task verification means a review is recorded and can be
  checked afterwards, not merely narrated by the model.
"""
from __future__ import annotations

import hashlib
import json
import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_STORE_PATH = ROOT / "omega_agent" / ".omega" / "human_decisions.json"

DECISION_LABELS = {
    "request_more_evidence": "Request more evidence",
    "escalate_to_controller": "Escalate to financial controller",
    "decline_posting": "Decline posting / no entry",
    "human_sign_off": "Record qualified human sign-off",
    "add_controlled_source": "Add a controlled source before answering",
}

DECISION_NOTES = {
    "request_more_evidence": "Ask the requester for the missing evidence named on the packet. The gate status stays frozen.",
    "escalate_to_controller": "Route the packet and its evidence gap to a qualified controller. The gate status stays frozen.",
    "decline_posting": "Do not post the entry as presented; keep the packet as the record. The gate status stays frozen.",
    "human_sign_off": "A qualified human records sign-off of the candidate routing after reviewing this frozen packet. The gate is not system-approved and no entry is posted.",
    "add_controlled_source": "Do not answer until the named standard is added to a controlled source. The gate status stays frozen.",
}

_STORE_LOCK = threading.Lock()


class DecisionError(Exception):
    def __init__(self, code: str, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


def _canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def packet_sha256(packet: dict[str, Any]) -> str:
    """Bind a decision to the complete frozen packet, not a preview hash."""
    if not isinstance(packet, dict):
        raise DecisionError("INVALID_PACKET", "A packet JSON object is required before a decision can be recorded.")
    return _sha256_text(_canonical_json(packet))


def allowed_decisions_for_status(status: str) -> list[str]:
    if status == "human_signoff_candidate":
        return [
            "human_sign_off",
            "request_more_evidence",
            "escalate_to_controller",
            "decline_posting",
        ]
    if status == "human_review":
        return [
            "request_more_evidence",
            "escalate_to_controller",
            "decline_posting",
        ]
    if status == "insufficient_basis":
        return [
            "add_controlled_source",
            "escalate_to_controller",
            "request_more_evidence",
        ]
    if status == "out_of_scope":
        return ["escalate_to_controller", "decline_posting"]
    return []


def build_decision_context(packet: dict[str, Any]) -> dict[str, Any]:
    """Describe the allowed human choices for a frozen packet."""
    if not isinstance(packet, dict):
        raise DecisionError("INVALID_PACKET", "A packet JSON object is required before a decision can be recorded.")
    status = str(packet.get("suggested_status") or "")
    return {
        "packet_sha256": packet_sha256(packet),
        "claim_id": packet.get("claim_id"),
        "title": packet.get("title"),
        "suggested_status": status,
        "allowed_decisions": allowed_decisions_for_status(status),
        "decision_labels": DECISION_LABELS,
        "decision_notes": DECISION_NOTES,
        "auto_approve_blocked": bool(packet.get("auto_approve_blocked", True)),
        "human_decision_required": bool(packet.get("human_decision_required", True)),
        "system_approved": False,
        "gate_status_changed": False,
        "note": (
            "The packet is frozen before this step. A human decision is recorded against its full SHA-256; "
            "it never changes the gate status, never auto-approves, and never posts an accounting entry."
        ),
    }


def _store_path(store_path: Path | None) -> Path:
    return Path(store_path) if store_path is not None else DEFAULT_STORE_PATH


def _read_store(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {"store_version": "1.0", "records": []}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise DecisionError("STORE_UNREADABLE", f"Could not read the local human-decision store: {exc}", 500) from None
    if not isinstance(raw, dict) or not isinstance(raw.get("records"), list):
        raise DecisionError("STORE_INVALID", "The local human-decision store has an unexpected shape.", 500)
    return raw


def _write_store(path: Path, raw: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".tmp.{os.getpid()}.{threading.get_ident()}")
    tmp.write_text(json.dumps(raw, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def list_human_decisions(store_path: Path | None = None) -> list[dict[str, Any]]:
    path = _store_path(store_path)
    with _STORE_LOCK:
        raw = _read_store(path)
    return list(raw.get("records", []))


def find_decision(packet_hash: str, store_path: Path | None = None) -> dict[str, Any] | None:
    path = _store_path(store_path)
    with _STORE_LOCK:
        raw = _read_store(path)
    for record in raw.get("records", []):
        if isinstance(record, dict) and record.get("packet_sha256") == packet_hash:
            return dict(record)
    return None


def record_human_decision(
    packet: dict[str, Any],
    decision: str,
    reviewer: str,
    note: str = "",
    expected_packet_hash: str | None = None,
    store_path: Path | None = None,
) -> dict[str, Any]:
    """Append one named human decision bound to one frozen packet.

    The same packet, same decision and same named reviewer is an idempotent
    replay. A different reviewer or a different decision for the same frozen
    packet is rejected rather than overwriting or misattributing the earlier
    human record. A different packet is a different binding.
    """
    context = build_decision_context(packet)
    actual_hash = context["packet_sha256"]
    if expected_packet_hash is not None and expected_packet_hash != actual_hash:
        raise DecisionError(
            "STALE_PACKET",
            "The evidence packet changed after the decision form was rendered. Reopen the current packet; an old sign-off cannot be reused.",
            409,
        )

    if not isinstance(decision, str) or decision not in context["allowed_decisions"]:
        raise DecisionError(
            "DECISION_NOT_ALLOWED",
            f"Decision {decision!r} is not allowed for status {context['suggested_status']!r}; "
            f"allowed={context['allowed_decisions']}.",
            400,
        )

    reviewer_clean = " ".join(str(reviewer or "").split())
    if not reviewer_clean:
        raise DecisionError("REVIEWER_REQUIRED", "A reviewer name or alias is required.", 400)
    if len(reviewer_clean) > 120:
        raise DecisionError("REVIEWER_TOO_LONG", "Reviewer name or alias must be 120 characters or fewer.", 400)

    note_clean = " ".join(str(note or "").split())
    if len(note_clean) > 2000:
        raise DecisionError("NOTE_TOO_LONG", "Reviewer note must be 2000 characters or fewer.", 400)

    path = _store_path(store_path)
    with _STORE_LOCK:
        raw = _read_store(path)
        records = raw.get("records", [])
        existing = next(
            (
                r
                for r in records
                if isinstance(r, dict) and r.get("packet_sha256") == actual_hash
            ),
            None,
        )
        if existing is not None:
            existing_reviewer = " ".join(str(existing.get("reviewer") or "").split())
            if existing.get("decision") == decision and existing_reviewer == reviewer_clean:
                replay = dict(existing)
                replay["idempotent_replay"] = True
                return replay
            if existing.get("decision") == decision:
                raise DecisionError(
                    "DECISION_ALREADY_RECORDED",
                    "A decision for this frozen packet was already recorded by a different reviewer; the earlier record was not overwritten or reattributed.",
                    409,
                )
            raise DecisionError(
                "DECISION_ALREADY_RECORDED",
                "A different human decision is already recorded for this frozen packet; the earlier record was not overwritten.",
                409,
            )

        record = {
            "record_version": "1.0",
            "record_type": "EvidenceGate live console human decision record",
            "packet_sha256": actual_hash,
            "claim_id": context.get("claim_id"),
            "title": context.get("title"),
            "suggested_status": context.get("suggested_status"),
            "decision": decision,
            "decision_label": DECISION_LABELS.get(decision, decision),
            "decision_note": DECISION_NOTES.get(decision, ""),
            "reviewer": reviewer_clean,
            "note": note_clean,
            "recorded_at_utc": datetime.now(timezone.utc).isoformat(),
            "auto_approve_blocked": True,
            "human_decision_required": True,
            "system_approved": False,
            "gate_status_changed": False,
            "record_note": (
                "This is a named human's local decision record. It does not change the frozen gate status, "
                "does not auto-approve the claim, and does not post an accounting entry."
            ),
        }
        records.append(record)
        raw["records"] = records
        raw["store_version"] = raw.get("store_version") or "1.0"
        _write_store(path, raw)
        fresh = dict(record)
        fresh["idempotent_replay"] = False
        return fresh
