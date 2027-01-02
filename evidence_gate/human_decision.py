# -*- coding: utf-8 -*-
"""Human decision records for the EvidenceGate live console.

The deterministic core returns an evidence packet, never an approval. This
module is the local, file-backed ledger that records a named human's decision
*after* the packet is frozen. It does not change the packet, change the
suggested gate status, post an accounting entry, or mark anything as
system-approved.

Production hardening in this module:
- every record is part of a SHA-256 hash chain (sequence + previous hash);
- every record hash carries an HMAC-SHA256 integrity tag (tamper-evident);
- writes are serialised with a thread lock plus a cross-process file lock and
  committed with an atomic replace;
- reads verify the chain before returning records (fail closed);
- backup and restore verify the manifest, file digest and ledger signature;
- legacy v1 records can only be sealed through an explicit migration command.

Design grounding (Small Zhe Agent course):
- 01-24 Interrupt: show the request, the evidence packet and the risk reason,
  then offer explicit choices and return a structured result.
- MyBuddy lesson 5-6: human confirmation and tool governance keep approval
  outside the model/tool boundary.
- MyBuddy lesson 13: task verification means a review is recorded and can be
  checked afterwards, not merely narrated by the model.
"""
from __future__ import annotations

import contextlib
import copy
import hashlib
import hmac
import json
import os
import shutil
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from evidence_gate import auth

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_STORE_PATH = ROOT / "omega_agent" / ".omega" / "human_decisions.json"
_REPO_DEFAULT_STORE_PATH = DEFAULT_STORE_PATH
LEDGER_VERSION = "2.0"
ZERO_HASH = "0" * 64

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

_STORE_LOCK = threading.RLock()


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


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _utc_stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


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
    if store_path is not None:
        return Path(store_path)
    explicit = os.environ.get("EVIDENCEGATE_DECISIONS_PATH", "").strip()
    if explicit:
        return Path(explicit).expanduser().resolve()
    # Tests and embedders may patch the module-level default directly.
    if DEFAULT_STORE_PATH != _REPO_DEFAULT_STORE_PATH:
        return Path(DEFAULT_STORE_PATH)
    return auth.data_dir() / "human_decisions.json"


def _resolve_secret(store_path: Path, secret: str | bytes | None, *, allow_create: bool) -> bytes:
    if secret is not None:
        key = secret.encode("utf-8") if isinstance(secret, str) else bytes(secret)
        if len(key) < 32:
            raise DecisionError("WEAK_SIGNING_KEY", "The ledger signing key must be at least 32 bytes.", 500)
        return key
    try:
        return auth.signing_key(store_path, allow_create=allow_create)
    except auth.AuthError as exc:
        raise DecisionError(exc.code, exc.message, exc.status) from None


@contextlib.contextmanager
def _file_lock(path: Path, timeout: float = 10.0) -> Iterator[None]:
    """Cross-process lock file beside the ledger (works on Windows and POSIX)."""
    lock_path = path.with_name(path.name + ".lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    handle = lock_path.open("a+b")
    try:
        if os.name == "nt":
            import msvcrt  # type: ignore

            handle.seek(0, os.SEEK_END)
            if handle.tell() == 0:
                handle.write(b"0")
                handle.flush()
            handle.seek(0)
            deadline = time.time() + timeout
            while True:
                try:
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError:
                    if time.time() >= deadline:
                        raise DecisionError("STORE_BUSY", "The human-decision ledger is locked by another operation.", 503) from None
                    time.sleep(0.05)
            try:
                yield
            finally:
                try:
                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
                except OSError:
                    pass
        else:
            import fcntl  # type: ignore

            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
    finally:
        handle.close()


def _read_store(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {"store_version": LEDGER_VERSION, "records": []}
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
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    os.replace(tmp, path)


def _record_body(record: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in record.items() if k not in {"record_hash", "integrity"}}


def _record_hash(record: dict[str, Any]) -> str:
    return _sha256_text(_canonical_json(_record_body(record)))


def _signature(record_hash: str, key: bytes) -> str:
    return hmac.new(key, record_hash.encode("ascii"), hashlib.sha256).hexdigest()


def _seal_record(record: dict[str, Any], key: bytes) -> dict[str, Any]:
    sealed = dict(record)
    digest = _record_hash(sealed)
    sealed["record_hash"] = digest
    sealed["integrity"] = {
        "algorithm": "HMAC-SHA256",
        "key_id": auth.signing_key_id(key),
        "signature": _signature(digest, key),
    }
    return sealed


def _verify_raw(raw: dict[str, Any] | None, path: Path, secret: str | bytes | None = None) -> dict[str, Any]:
    base: dict[str, Any] = {
        "ok": True,
        "store": path.name,
        "ledger_version": LEDGER_VERSION,
        "records": 0,
        "last_sequence": 0,
        "head_hash": None,
        "key_id": None,
        "legacy_unsigned": 0,
        "empty": True,
        "algorithms": ["SHA-256 chain", "HMAC-SHA256 record integrity"],
        "errors": [],
    }
    if raw is None:
        return base
    records = raw.get("records") if isinstance(raw, dict) else None
    if not isinstance(records, list):
        base["ok"] = False
        base["errors"] = ["STORE_INVALID: records must be a list"]
        return base
    base["records"] = len(records)
    if not records:
        base["ledger_version"] = str(raw.get("store_version") or LEDGER_VERSION)
        return base
    base["empty"] = False

    legacy = [r for r in records if isinstance(r, dict) and not r.get("record_hash") and not r.get("integrity")]
    if legacy:
        base["legacy_unsigned"] = len(legacy)
        base["ok"] = False
        base["errors"] = [
            "LEGACY_UNSIGNED: one or more v1 records have no hash chain or signature; run console/ops.py migrate-ledger."
        ]
        return base

    try:
        key = _resolve_secret(path, secret, allow_create=False)
    except DecisionError as exc:
        base["ok"] = False
        base["errors"] = [f"{exc.code}: {exc.message}"]
        return base
    expected_key_id = auth.signing_key_id(key)
    base["key_id"] = expected_key_id

    errors: list[str] = []
    if str(raw.get("store_version") or "") != LEDGER_VERSION:
        errors.append(f"UNSUPPORTED_STORE_VERSION: expected {LEDGER_VERSION}")
    previous = ZERO_HASH
    last_hash: str | None = None
    for index, record in enumerate(records, start=1):
        if not isinstance(record, dict):
            errors.append(f"record {index}: NOT_AN_OBJECT")
            continue
        if record.get("sequence") != index:
            errors.append(f"record {index}: SEQUENCE_MISMATCH")
        if record.get("previous_record_hash") != previous:
            errors.append(f"record {index}: PREVIOUS_HASH_MISMATCH")
        expected_hash = _record_hash(record)
        actual_hash = record.get("record_hash")
        if not isinstance(actual_hash, str) or not hmac.compare_digest(str(actual_hash), expected_hash):
            errors.append(f"record {index}: RECORD_HASH_MISMATCH")
        integrity = record.get("integrity") if isinstance(record.get("integrity"), dict) else {}
        if integrity.get("algorithm") != "HMAC-SHA256":
            errors.append(f"record {index}: INTEGRITY_ALGORITHM_INVALID")
        if integrity.get("key_id") != expected_key_id:
            errors.append(f"record {index}: KEY_ID_MISMATCH")
        signature = integrity.get("signature")
        expected_signature = _signature(str(actual_hash or ""), key)
        if not isinstance(signature, str) or not hmac.compare_digest(signature, expected_signature):
            errors.append(f"record {index}: SIGNATURE_INVALID")
        previous = str(actual_hash or "")
        last_hash = previous

    chain_head = raw.get("chain_head")
    if not isinstance(chain_head, dict):
        errors.append("CHAIN_HEAD_MISSING")
    else:
        if chain_head.get("sequence") != len(records):
            errors.append("CHAIN_HEAD_SEQUENCE_MISMATCH")
        if chain_head.get("record_hash") != last_hash:
            errors.append("CHAIN_HEAD_HASH_MISMATCH")

    base["ok"] = not errors
    base["errors"] = errors
    base["last_sequence"] = len(records)
    base["head_hash"] = last_hash
    return base


def verify_decision_store(store_path: Path | None = None, secret: str | bytes | None = None) -> dict[str, Any]:
    """Verify the hash chain and HMAC tags of the local decision ledger."""
    path = _store_path(store_path)
    with _STORE_LOCK:
        with _file_lock(path):
            raw = _read_store(path) if path.exists() else None
            return _verify_raw(raw, path, secret)


def _assert_valid(report: dict[str, Any]) -> None:
    if not report.get("ok"):
        detail = "; ".join(report.get("errors") or ["unknown ledger integrity error"])
        raise DecisionError("LEDGER_INTEGRITY_FAILED", f"Human-decision ledger integrity check failed: {detail}", 500)


def list_human_decisions(store_path: Path | None = None, secret: str | bytes | None = None, verify: bool = True) -> list[dict[str, Any]]:
    path = _store_path(store_path)
    with _STORE_LOCK:
        with _file_lock(path):
            if not path.exists():
                return []
            raw = _read_store(path)
            if verify:
                _assert_valid(_verify_raw(raw, path, secret))
            return [copy.deepcopy(r) for r in raw.get("records", []) if isinstance(r, dict)]


def find_decision(
    packet_hash: str,
    store_path: Path | None = None,
    secret: str | bytes | None = None,
    verify: bool = False,
) -> dict[str, Any] | None:
    path = _store_path(store_path)
    with _STORE_LOCK:
        with _file_lock(path):
            if not path.exists():
                return None
            raw = _read_store(path)
            if verify:
                _assert_valid(_verify_raw(raw, path, secret))
            for record in raw.get("records", []):
                if isinstance(record, dict) and record.get("packet_sha256") == packet_hash:
                    return dict(record)
    return None


def record_human_decision(
    packet: dict[str, Any],
    decision: str,
    reviewer: str = "",
    note: str = "",
    expected_packet_hash: str | None = None,
    store_path: Path | None = None,
    *,
    actor: dict[str, Any] | None = None,
    secret: str | bytes | None = None,
) -> dict[str, Any]:
    """Append one named human decision bound to one frozen packet.

    When ``actor`` is supplied by the authenticated console, the reviewer name
    and user id come from the session rather than the request body. Direct
    callers (tests or offline tools) may omit it and supply ``reviewer``.

    The same packet, decision, reviewer and actor is an idempotent replay. A
    different reviewer, actor or decision for the same frozen packet is
    rejected rather than overwriting or misattributing the earlier record.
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

    if actor is not None:
        if not isinstance(actor, dict):
            raise DecisionError("INVALID_ACTOR", "Actor metadata must be an object.", 500)
        actor_username = str(actor.get("username") or "").strip().lower()
        actor_display = " ".join(str(actor.get("display_name") or "").split())
        actor_role = str(actor.get("role") or "").strip().lower()
        if not actor_username or not actor_display or actor_role not in auth.ROLES:
            raise DecisionError("INVALID_ACTOR", "Actor metadata needs username, display_name and a valid role.", 500)
        if len(actor_display) > 120:
            raise DecisionError("REVIEWER_TOO_LONG", "Reviewer name or alias must be 120 characters or fewer.", 400)
        reviewer_clean = actor_display
    else:
        actor_username = "direct-local"
        actor_role = "local-direct"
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
        with _file_lock(path):
            raw = _read_store(path) if path.exists() else {"store_version": LEDGER_VERSION, "records": []}
            report = _verify_raw(raw, path, secret)
            _assert_valid(report)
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
                existing_actor = str(existing.get("recorded_by_user") or "direct-local")
                if (
                    existing.get("decision") == decision
                    and existing_reviewer == reviewer_clean
                    and existing_actor == actor_username
                ):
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

            key = _resolve_secret(path, secret, allow_create=True)
            sequence = len(records) + 1
            previous_hash = str(records[-1].get("record_hash") or ZERO_HASH) if records else ZERO_HASH
            record = {
                "record_version": LEDGER_VERSION,
                "record_type": "EvidenceGate live console human decision record",
                "sequence": sequence,
                "previous_record_hash": previous_hash,
                "packet_sha256": actual_hash,
                "claim_id": context.get("claim_id"),
                "title": context.get("title"),
                "suggested_status": context.get("suggested_status"),
                "decision": decision,
                "decision_label": DECISION_LABELS.get(decision, decision),
                "decision_note": DECISION_NOTES.get(decision, ""),
                "reviewer": reviewer_clean,
                "recorded_by_user": actor_username,
                "recorded_by_role": actor_role,
                "note": note_clean,
                "recorded_at_utc": _utc_now(),
                "auto_approve_blocked": True,
                "human_decision_required": True,
                "system_approved": False,
                "gate_status_changed": False,
                "record_note": (
                    "This is a named human's local decision record. It does not change the frozen gate status, "
                    "does not auto-approve the claim, and does not post an accounting entry."
                ),
            }
            sealed = _seal_record(record, key)
            records.append(sealed)
            raw["records"] = records
            raw["store_version"] = LEDGER_VERSION
            raw["integrity_algorithm"] = "HMAC-SHA256"
            raw["chain_head"] = {"sequence": sequence, "record_hash": sealed["record_hash"]}
            _write_store(path, raw)
            fresh = dict(copy.deepcopy(sealed))
            fresh["idempotent_replay"] = False
            return fresh


def migrate_legacy_store(
    store_path: Path | None = None,
    secret: str | bytes | None = None,
) -> dict[str, Any]:
    """Seal legacy v1 records into the v2 hash-chained, HMAC-signed ledger.

    This is an explicit operator action. Existing timestamps and content are
    preserved; the new chain attests to the content at migration time, not to
    an earlier independent timestamp.
    """
    path = _store_path(store_path)
    with _STORE_LOCK:
        with _file_lock(path):
            if not path.exists():
                raise DecisionError("STORE_NOT_FOUND", "No human-decision store exists to migrate.", 404)
            raw = _read_store(path)
            records = raw.get("records", [])
            if not records:
                raw["store_version"] = LEDGER_VERSION
                raw["integrity_algorithm"] = "HMAC-SHA256"
                raw.pop("chain_head", None)
                _write_store(path, raw)
                return {"ok": True, "migrated": 0, "ledger_version": LEDGER_VERSION}
            report = _verify_raw(raw, path, secret)
            if report.get("ok"):
                return {"ok": True, "migrated": 0, "ledger_version": LEDGER_VERSION, "already_current": True}
            if report.get("legacy_unsigned") and len(report.get("errors") or []) == 1:
                key = _resolve_secret(path, secret, allow_create=True)
                sealed_records: list[dict[str, Any]] = []
                previous = ZERO_HASH
                migrated_at = _utc_now()
                for index, record in enumerate(records, start=1):
                    if not isinstance(record, dict) or record.get("record_hash") or record.get("integrity"):
                        raise DecisionError("LEDGER_INTEGRITY_FAILED", "The store mixes legacy and signed records; refusing to migrate.", 500)
                    updated = dict(record)
                    updated["record_version"] = LEDGER_VERSION
                    updated["sequence"] = index
                    updated["previous_record_hash"] = previous
                    updated["recorded_by_user"] = updated.get("recorded_by_user") or "legacy-unknown"
                    updated["recorded_by_role"] = updated.get("recorded_by_role") or "legacy-unknown"
                    updated["migrated_from_v1_at_utc"] = migrated_at
                    sealed = _seal_record(updated, key)
                    sealed_records.append(sealed)
                    previous = sealed["record_hash"]
                raw["records"] = sealed_records
                raw["store_version"] = LEDGER_VERSION
                raw["integrity_algorithm"] = "HMAC-SHA256"
                raw["chain_head"] = {"sequence": len(sealed_records), "record_hash": previous}
                _write_store(path, raw)
                final = _verify_raw(raw, path, secret)
                _assert_valid(final)
                return {
                    "ok": True,
                    "migrated": len(sealed_records),
                    "ledger_version": LEDGER_VERSION,
                    "migrated_at_utc": migrated_at,
                    "head_hash": previous,
                    "key_id": final.get("key_id"),
                }
            _assert_valid(report)
            raise DecisionError("LEDGER_INTEGRITY_FAILED", "Unreachable ledger verification state.", 500)


# Files beside the ledger that a console host needs for a full disaster restore.
# The signing key and dev audit key are deliberately excluded: production keys
# come from the environment/secret manager, not from a backup archive.
BACKUP_AUXILIARY_FILES = ("users.json", "audit_events.jsonl")


def create_backup(
    backup_dir: Path,
    store_path: Path | None = None,
    secret: str | bytes | None = None,
) -> dict[str, Any]:
    """Create a verified, self-contained ledger backup with a manifest.

    The signed ledger stays the integrity anchor. When present beside the
    ledger, ``users.json`` and ``audit_events.jsonl`` are copied into the same
    directory so a second host can restore identity and audit context without a
    manual side-copy. Each auxiliary file carries its SHA-256 in the manifest.
    """
    path = _store_path(store_path)
    dest = Path(backup_dir)
    with _STORE_LOCK:
        with _file_lock(path):
            if not path.exists():
                raise DecisionError("STORE_NOT_FOUND", "No human-decision store exists to back up.", 404)
            raw = _read_store(path)
            report = _verify_raw(raw, path, secret)
            _assert_valid(report)
            if dest.exists() and any(dest.iterdir()):
                raise DecisionError("BACKUP_DIR_NOT_EMPTY", "Backup directory already exists and is not empty.", 409)
            dest.mkdir(parents=True, exist_ok=True)
            created_at = _utc_now()
            filename = f"human_decisions_{_utc_stamp()}.json"
            backup_file = dest / filename
            data = path.read_bytes()
            backup_file.write_bytes(data)
            auxiliary_files: list[dict[str, Any]] = []
            for name in BACKUP_AUXILIARY_FILES:
                source = path.parent / name
                if not source.is_file():
                    continue
                auxiliary_data = source.read_bytes()
                (dest / name).write_bytes(auxiliary_data)
                auxiliary_files.append(
                    {
                        "name": name,
                        "sha256": hashlib.sha256(auxiliary_data).hexdigest(),
                        "bytes": len(auxiliary_data),
                    }
                )
            manifest = {
                "backup_version": "1.1",
                "created_at_utc": created_at,
                "source_store": path.name,
                "backup_file": filename,
                "sha256": hashlib.sha256(data).hexdigest(),
                "bytes": len(data),
                "ledger_version": LEDGER_VERSION,
                "record_count": report.get("records", 0),
                "head_hash": report.get("head_hash"),
                "key_id": report.get("key_id"),
                "verification": "ok",
                "auxiliary_files": auxiliary_files,
            }
            (dest / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            return {"ok": True, "backup_dir": str(dest), "manifest": manifest}


def _read_auxiliary_backups(src: Path, manifest: dict[str, Any]) -> list[tuple[str, bytes]]:
    entries = manifest.get("auxiliary_files") or []
    if not isinstance(entries, list):
        raise DecisionError("BACKUP_INVALID", "Backup manifest auxiliary_files must be a list.", 400)
    verified: list[tuple[str, bytes]] = []
    seen: set[str] = set()
    for entry in entries:
        if not isinstance(entry, dict):
            raise DecisionError("BACKUP_INVALID", "Backup manifest contains an invalid auxiliary file entry.", 400)
        name = str(entry.get("name") or "")
        if name not in BACKUP_AUXILIARY_FILES or name in seen:
            raise DecisionError("BACKUP_INVALID", f"Unsupported or duplicate auxiliary file: {name!r}", 400)
        seen.add(name)
        source = src / name
        if not source.is_file():
            raise DecisionError("BACKUP_INVALID", f"Auxiliary file named in the manifest is missing: {name}", 400)
        data = source.read_bytes()
        if hashlib.sha256(data).hexdigest() != entry.get("sha256"):
            raise DecisionError("BACKUP_CHECKSUM_MISMATCH", f"Auxiliary file digest does not match manifest.json: {name}", 409)
        if "bytes" in entry and len(data) != entry.get("bytes"):
            raise DecisionError("BACKUP_CHECKSUM_MISMATCH", f"Auxiliary file size does not match manifest.json: {name}", 409)
        verified.append((name, data))
    return verified


def restore_backup(
    backup_dir: Path,
    store_path: Path | None = None,
    secret: str | bytes | None = None,
) -> dict[str, Any]:
    """Verify a backup manifest and ledger, keep pre-restore copies, then replace.

    Ledger verification (hash chain + HMAC) remains mandatory. Auxiliary files
    from a v1.1 backup are digest-checked against the manifest and restored
    beside the ledger after the same pre-restore copy is kept. Legacy v1.0
    backups contain only the ledger and continue to restore unchanged.
    """
    src = Path(backup_dir)
    manifest_path = src / "manifest.json"
    if not manifest_path.is_file():
        raise DecisionError("BACKUP_INVALID", "Backup manifest.json was not found.", 400)
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise DecisionError("BACKUP_INVALID", f"Could not read backup manifest: {exc}", 400) from None
    filename = Path(str(manifest.get("backup_file") or "")).name
    backup_file = src / filename
    if not filename or not backup_file.is_file():
        raise DecisionError("BACKUP_INVALID", "The backup ledger file named in the manifest is missing.", 400)
    data = backup_file.read_bytes()
    if hashlib.sha256(data).hexdigest() != manifest.get("sha256"):
        raise DecisionError("BACKUP_CHECKSUM_MISMATCH", "Backup file digest does not match manifest.json.", 409)
    try:
        raw = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise DecisionError("BACKUP_INVALID", "Backup ledger is not valid JSON.", 400) from None

    target = _store_path(store_path)
    report = _verify_raw(raw, target, secret)
    _assert_valid(report)
    auxiliary = _read_auxiliary_backups(src, manifest)

    with _STORE_LOCK:
        with _file_lock(target):
            pre_restore: str | None = None
            pre_restore_copies: dict[str, str] = {}
            if target.exists():
                pre_restore_path = target.with_name(f"{target.stem}.pre_restore_{_utc_stamp()}{target.suffix}")
                shutil.copy2(target, pre_restore_path)
                pre_restore = str(pre_restore_path)
            for name, _ in auxiliary:
                aux_target = target.parent / name
                if aux_target.exists():
                    aux_pre = aux_target.with_name(f"{aux_target.stem}.pre_restore_{_utc_stamp()}{aux_target.suffix}")
                    shutil.copy2(aux_target, aux_pre)
                    pre_restore_copies[name] = str(aux_pre)
            target.parent.mkdir(parents=True, exist_ok=True)
            staged: list[tuple[Path, Path]] = []
            try:
                tmp = target.with_name(target.name + f".restore.{os.getpid()}.{threading.get_ident()}")
                tmp.write_bytes(data)
                try:
                    os.chmod(tmp, 0o600)
                except OSError:
                    pass
                staged.append((tmp, target))
                for name, aux_data in auxiliary:
                    aux_tmp = target.parent / (name + f".restore.{os.getpid()}.{threading.get_ident()}")
                    aux_tmp.write_bytes(aux_data)
                    try:
                        os.chmod(aux_tmp, 0o600)
                    except OSError:
                        pass
                    staged.append((aux_tmp, target.parent / name))
                for source_tmp, destination in staged:
                    os.replace(source_tmp, destination)
            finally:
                for source_tmp, _ in staged:
                    if source_tmp.exists():
                        try:
                            source_tmp.unlink()
                        except OSError:
                            pass
    final = verify_decision_store(target, secret)
    _assert_valid(final)
    return {
        "ok": True,
        "restored_from": str(src),
        "target": str(target),
        "pre_restore_copy": pre_restore,
        "pre_restore_copies": pre_restore_copies,
        "auxiliary_restored": [name for name, _ in auxiliary],
        "records": final.get("records", 0),
        "head_hash": final.get("head_hash"),
        "key_id": final.get("key_id"),
    }
