# -*- coding: utf-8 -*-
"""Dataset access gate for approved evaluation claims.

This module is deliberately separate from the deterministic review core.  It
adds a local envelope-encryption layer for a restricted evaluation dataset:

* the dataset is encrypted with a random data-encryption key (DEK) using
  AES-256-GCM;
* the DEK is wrapped by a key-encryption key (KEK) read from
  ``EVIDENCEGATE_VAULT_KEK`` in production (development may create a local
  ``vault.key`` file under the gate's data directory);
* a developer or technical user receives a short-lived access key, not the
  KEK or the raw dataset;
* the only read path is a single-claim, field-whitelisted slice;
* every issue, renewal, rotation, grant and denial is appended to a JSONL
  audit file without keys or claim text.

It requires the optional ``cryptography`` package
(``pip install -e ".[vault]"``).  The rest of EvidenceGate stays stdlib-only.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

try:  # optional dependency; core EvidenceGate remains stdlib-only
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
except ImportError:  # pragma: no cover - exercised by environment without extra
    AESGCM = None  # type: ignore[assignment]


VAULT_VERSION = "eg-dataset-vault/v1"
GRANT_VERSION = "eg-dataset-grant/v1"
GRANTS_FILE = "dataset_grants.json"
AUDIT_FILE = "dataset_gate_audit.jsonl"
VAULTS_DIR = "vaults"
ALGORITHM = "AES-256-GCM"
ALLOWED_ROLES = ("developer", "technical")
DEFAULT_TTL_DAYS = 7
MAX_TTL_DAYS = 90
ALLOWED_CLAIM_FIELDS = frozenset(
    {
        "claim_id",
        "title",
        "vendor",
        "amount_cny",
        "category",
        "description",
        "submitted_by",
        "approver",
        "po",
        "approval",
        "documents",
        "missing_documents",
        "invoices",
        "nights",
        "nightly_rate_cny",
        "city_tier",
        "related_party",
        "related_party_disclosed",
        "common_director",
    }
)
_DATASET_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


class DatasetGateError(Exception):
    """Structured error returned by the dataset gate and its CLI."""

    def __init__(self, code: str, message: str, **details: Any) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details

    def to_dict(self) -> dict[str, Any]:
        value: dict[str, Any] = {"ok": False, "code": self.code, "message": self.message}
        if self.details:
            value["details"] = self.details
        return value


def _b64e(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _b64d(value: str) -> bytes:
    padding = "=" * (-len(value) % 4)
    return base64.urlsafe_b64decode(value + padding)


def _utc_iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_utc(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _validate_dataset_id(dataset_id: str) -> str:
    if not isinstance(dataset_id, str) or not _DATASET_ID_RE.match(dataset_id):
        raise DatasetGateError(
            "INVALID_DATASET_ID",
            "dataset_id must be 1-64 characters of letters, digits, dot, dash or underscore.",
        )
    return dataset_id


def _require_crypto() -> None:
    if AESGCM is None:
        raise DatasetGateError(
            "VAULT_CRYPTO_MISSING",
            "Dataset encryption requires the optional 'cryptography' package: pip install -e \".[vault]\".",
        )


class DatasetGate:
    """Local encrypted vault, short-lived access keys and audited slice reads."""

    def __init__(
        self,
        data_dir: Path | str | None = None,
        *,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        if data_dir is None:
            env_dir = os.environ.get("EVIDENCEGATE_DATA_DIR", "").strip()
            base = Path(env_dir).expanduser().resolve() if env_dir else (
                Path(__file__).resolve().parents[1] / ".tmp" / "console_data"
            )
            data_dir = base / "dataset_gate"
        self.data_dir = Path(data_dir).expanduser().resolve()
        self._now = now or (lambda: datetime.now(timezone.utc))

    # ------------------------------------------------------------------ paths
    @property
    def vaults_dir(self) -> Path:
        return self.data_dir / VAULTS_DIR

    @property
    def grants_path(self) -> Path:
        return self.data_dir / GRANTS_FILE

    @property
    def audit_path(self) -> Path:
        return self.data_dir / AUDIT_FILE

    def vault_path(self, dataset_id: str) -> Path:
        return self.vaults_dir / f"{_validate_dataset_id(dataset_id)}.vault.json"

    # ------------------------------------------------------------------- KEK
    def _kek(self) -> bytes:
        """Resolve the 32-byte key-encryption key without writing it to logs."""
        _require_crypto()
        raw = os.environ.get("EVIDENCEGATE_VAULT_KEK", "").strip()
        mode = os.environ.get("EVIDENCEGATE_ENV", "development").strip().lower() or "development"
        if raw:
            try:
                key = _b64d(raw)
            except Exception:  # noqa: BLE001 - invalid user input boundary
                raise DatasetGateError(
                    "INVALID_VAULT_KEK",
                    "EVIDENCEGATE_VAULT_KEK must be a URL-safe base64 32-byte key.",
                ) from None
            if len(key) != 32:
                raise DatasetGateError(
                    "INVALID_VAULT_KEK",
                    "EVIDENCEGATE_VAULT_KEK must decode to exactly 32 bytes.",
                )
            return key
        if mode == "production":
            raise DatasetGateError(
                "VAULT_KEK_REQUIRED",
                "EVIDENCEGATE_VAULT_KEK is required when EVIDENCEGATE_ENV=production.",
            )
        key_path = self.data_dir / "vault.key"
        if key_path.is_file():
            value = key_path.read_text(encoding="utf-8").strip()
            try:
                key = _b64d(value)
            except Exception:  # noqa: BLE001
                raise DatasetGateError("INVALID_VAULT_KEK", "Local vault.key is not valid base64.") from None
            if len(key) != 32:
                raise DatasetGateError("INVALID_VAULT_KEK", "Local vault.key must decode to 32 bytes.")
            return key
        self.data_dir.mkdir(parents=True, exist_ok=True)
        key = secrets.token_bytes(32)
        key_path.write_text(_b64e(key) + "\n", encoding="utf-8")
        try:
            os.chmod(key_path, 0o600)
        except OSError:  # best effort on platforms without POSIX permissions
            pass
        return key

    @staticmethod
    def _key_id(kek: bytes) -> str:
        return hashlib.sha256(kek).hexdigest()[:12]

    # -------------------------------------------------------------- crypto
    @staticmethod
    def _encrypt(key: bytes, plaintext: bytes, aad: bytes) -> tuple[str, str]:
        nonce = secrets.token_bytes(12)
        ciphertext = AESGCM(key).encrypt(nonce, plaintext, aad)
        return _b64e(nonce), _b64e(ciphertext)

    @staticmethod
    def _decrypt(key: bytes, nonce_b64: str, ciphertext_b64: str, aad: bytes) -> bytes:
        try:
            return AESGCM(key).decrypt(_b64d(nonce_b64), _b64d(ciphertext_b64), aad)
        except Exception:  # noqa: BLE001 - do not leak cryptographic details
            raise DatasetGateError(
                "VAULT_AUTH_FAILED",
                "The vault could not be authenticated. Check the KEK and whether the file was modified.",
            ) from None

    def _atomic_write_json(self, path: Path, value: Any) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + f".tmp-{secrets.token_hex(4)}")
        tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        os.replace(tmp, path)

    def _load_json(self, path: Path, missing_code: str, missing_message: str) -> Any:
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            raise DatasetGateError(missing_code, missing_message) from None
        except json.JSONDecodeError as exc:
            raise DatasetGateError("INVALID_JSON", f"Invalid JSON in {path.name}: {exc}") from None

    # --------------------------------------------------------------- audit
    def _audit(self, event: str, **fields: Any) -> None:
        """Append an audit event. Callers must never pass keys or plaintext."""
        self.data_dir.mkdir(parents=True, exist_ok=True)
        record = {"ts": _utc_iso(self._now()), "event": event}
        record.update(fields)
        line = json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n"
        with self.audit_path.open("a", encoding="utf-8") as handle:
            handle.write(line)
        try:
            os.chmod(self.audit_path, 0o600)
        except OSError:
            pass

    # ------------------------------------------------------------- vault IO
    def _load_vault(self, dataset_id: str) -> dict[str, Any]:
        path = self.vault_path(dataset_id)
        vault = self._load_json(
            path,
            "DATASET_NOT_FOUND",
            f"No encrypted vault exists for dataset '{dataset_id}'.",
        )
        if not isinstance(vault, dict) or vault.get("version") != VAULT_VERSION:
            raise DatasetGateError("INVALID_VAULT", "Vault file has an unsupported format.")
        if vault.get("dataset_id") != dataset_id:
            raise DatasetGateError("INVALID_VAULT", "Vault dataset_id does not match its filename.")
        return vault

    def _decrypt_payload(self, dataset_id: str, vault: dict[str, Any], kek: bytes) -> dict[str, Any]:
        key_id = self._key_id(kek)
        if not hmac.compare_digest(str(vault.get("key_id", "")), key_id):
            raise DatasetGateError(
                "VAULT_KEY_MISMATCH",
                "The configured KEK does not match the KEK that wrapped this vault.",
            )
        aad_wrap = f"{VAULT_VERSION}|{dataset_id}|dek|{key_id}".encode("utf-8")
        wrapped = vault.get("wrapped_dek")
        if not isinstance(wrapped, dict) or not {"nonce", "ciphertext"} <= set(wrapped):
            raise DatasetGateError("INVALID_VAULT", "Vault is missing wrapped DEK fields.")
        dek = self._decrypt(kek, wrapped["nonce"], wrapped["ciphertext"], aad_wrap)
        aad_data = f"{VAULT_VERSION}|{dataset_id}|data".encode("utf-8")
        payload = vault.get("payload")
        if not isinstance(payload, dict) or not {"nonce", "ciphertext"} <= set(payload):
            raise DatasetGateError("INVALID_VAULT", "Vault is missing payload fields.")
        plaintext = self._decrypt(dek, payload["nonce"], payload["ciphertext"], aad_data)
        if vault.get("ciphertext_sha256") and hashlib.sha256(
            _b64d(payload["ciphertext"])
        ).hexdigest() != vault["ciphertext_sha256"]:
            raise DatasetGateError("VAULT_CHECKSUM_MISMATCH", "Vault ciphertext checksum does not match.")
        try:
            data = json.loads(plaintext.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise DatasetGateError("INVALID_VAULT", "Decrypted vault payload is not valid JSON.") from None
        return data

    def _envelope_payload(self, dataset_id: str, data: dict[str, Any], dek: bytes) -> dict[str, Any]:
        plaintext = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
        aad_data = f"{VAULT_VERSION}|{dataset_id}|data".encode("utf-8")
        nonce, ciphertext = self._encrypt(dek, plaintext, aad_data)
        return {
            "nonce": nonce,
            "ciphertext": ciphertext,
            "ciphertext_sha256": hashlib.sha256(_b64d(ciphertext)).hexdigest(),
            "plaintext_bytes": len(plaintext),
        }

    def _public_vault_metadata(self, dataset_id: str, vault: dict[str, Any]) -> dict[str, Any]:
        return {
            "dataset_id": dataset_id,
            "version": vault["version"],
            "algorithm": vault["algorithm"],
            "key_id": vault["key_id"],
            "record_count": vault["record_count"],
            "created_at_utc": vault["created_at_utc"],
            "rotated_at_utc": vault.get("rotated_at_utc"),
            "ciphertext_sha256": vault["ciphertext_sha256"],
            "vault_file": str(self.vault_path(dataset_id)),
        }

    def encrypt_dataset(
        self,
        source: Path | str,
        dataset_id: str,
        *,
        replace: bool = False,
    ) -> dict[str, Any]:
        """Encrypt a claims JSON file into an AES-256-GCM envelope vault."""
        _require_crypto()
        _validate_dataset_id(dataset_id)
        source_path = Path(source).expanduser().resolve()
        try:
            raw = source_path.read_bytes()
            data = json.loads(raw.decode("utf-8"))
        except FileNotFoundError:
            raise DatasetGateError("SOURCE_NOT_FOUND", f"Source file not found: {source_path}") from None
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise DatasetGateError("INVALID_SOURCE", f"Source must be UTF-8 JSON: {exc}") from None
        if not isinstance(data, dict) or not isinstance(data.get("claims"), list) or not data["claims"]:
            raise DatasetGateError(
                "INVALID_SOURCE",
                "Source JSON must contain a non-empty 'claims' list.",
            )
        for record in data["claims"]:
            if not isinstance(record, dict) or not isinstance(record.get("claim_id"), str):
                raise DatasetGateError("INVALID_SOURCE", "Every claim must have a string claim_id.")
        path = self.vault_path(dataset_id)
        existed = path.exists()
        if existed and not replace:
            raise DatasetGateError(
                "DATASET_EXISTS",
                f"Dataset '{dataset_id}' is already encrypted; use replace=true to overwrite it.",
            )
        kek = self._kek()
        key_id = self._key_id(kek)
        dek = secrets.token_bytes(32)
        aad_wrap = f"{VAULT_VERSION}|{dataset_id}|dek|{key_id}".encode("utf-8")
        wrap_nonce, wrap_ciphertext = self._encrypt(kek, dek, aad_wrap)
        payload = self._envelope_payload(dataset_id, data, dek)
        now = _utc_iso(self._now())
        vault = {
            "version": VAULT_VERSION,
            "dataset_id": dataset_id,
            "algorithm": ALGORITHM,
            "key_id": key_id,
            "record_count": len(data["claims"]),
            "created_at_utc": now,
            "rotated_at_utc": None,
            "wrapped_dek": {"nonce": wrap_nonce, "ciphertext": wrap_ciphertext},
            "payload": {
                "nonce": payload["nonce"],
                "ciphertext": payload["ciphertext"],
                "plaintext_bytes": payload["plaintext_bytes"],
            },
            "ciphertext_sha256": payload["ciphertext_sha256"],
        }
        self._atomic_write_json(path, vault)
        self._audit(
            "dataset_encrypted",
            dataset_id=dataset_id,
            record_count=len(data["claims"]),
            key_id=key_id,
            ciphertext_sha256=payload["ciphertext_sha256"],
        )
        result = self._public_vault_metadata(dataset_id, vault)
        result.update({"ok": True, "replaced": bool(replace and existed)})
        return result

    def rotate_dataset_key(self, dataset_id: str) -> dict[str, Any]:
        """Re-encrypt the dataset under a fresh DEK; existing access keys remain valid."""
        _require_crypto()
        _validate_dataset_id(dataset_id)
        vault = self._load_vault(dataset_id)
        kek = self._kek()
        data = self._decrypt_payload(dataset_id, vault, kek)
        old_hash = vault["ciphertext_sha256"]
        dek = secrets.token_bytes(32)
        key_id = self._key_id(kek)
        aad_wrap = f"{VAULT_VERSION}|{dataset_id}|dek|{key_id}".encode("utf-8")
        wrap_nonce, wrap_ciphertext = self._encrypt(kek, dek, aad_wrap)
        payload = self._envelope_payload(dataset_id, data, dek)
        vault["key_id"] = key_id
        vault["wrapped_dek"] = {"nonce": wrap_nonce, "ciphertext": wrap_ciphertext}
        vault["payload"] = {
            "nonce": payload["nonce"],
            "ciphertext": payload["ciphertext"],
            "plaintext_bytes": payload["plaintext_bytes"],
        }
        vault["ciphertext_sha256"] = payload["ciphertext_sha256"]
        vault["rotated_at_utc"] = _utc_iso(self._now())
        self._atomic_write_json(self.vault_path(dataset_id), vault)
        self._audit(
            "dataset_key_rotated",
            dataset_id=dataset_id,
            key_id=key_id,
            old_ciphertext_sha256=old_hash,
            new_ciphertext_sha256=payload["ciphertext_sha256"],
        )
        result = self._public_vault_metadata(dataset_id, vault)
        result.update({"ok": True, "previous_ciphertext_sha256": old_hash})
        return result

    def verify_dataset(self, dataset_id: str) -> dict[str, Any]:
        vault = self._load_vault(dataset_id)
        data = self._decrypt_payload(dataset_id, vault, self._kek())
        return {
            "ok": True,
            "dataset_id": dataset_id,
            "record_count": len(data.get("claims", [])),
            "algorithm": vault["algorithm"],
            "key_id": vault["key_id"],
            "ciphertext_sha256": vault["ciphertext_sha256"],
            "rotated_at_utc": vault.get("rotated_at_utc"),
        }

    # -------------------------------------------------------------- grants
    def _load_grants(self) -> list[dict[str, Any]]:
        if not self.grants_path.is_file():
            return []
        value = self._load_json(self.grants_path, "GRANTS_NOT_FOUND", "Grants store missing.")
        if not isinstance(value, dict) or not isinstance(value.get("grants"), list):
            raise DatasetGateError("INVALID_GRANTS", "Grants store has an unsupported format.")
        return value["grants"]

    def _save_grants(self, grants: list[dict[str, Any]]) -> None:
        self._atomic_write_json(
            self.grants_path,
            {"version": GRANT_VERSION, "grants": grants},
        )

    @staticmethod
    def _token_hash(token: str) -> str:
        return hashlib.sha256(token.encode("utf-8")).hexdigest()

    def issue_key(
        self,
        dataset_id: str,
        subject: str,
        role: str,
        *,
        ttl_days: int = DEFAULT_TTL_DAYS,
    ) -> dict[str, Any]:
        """Issue a one-time-displayed short-lived access key for one dataset."""
        _validate_dataset_id(dataset_id)
        if role not in ALLOWED_ROLES:
            raise DatasetGateError(
                "ROLE_NOT_ALLOWED",
                f"role must be one of: {', '.join(ALLOWED_ROLES)}.",
            )
        if not subject or not subject.strip():
            raise DatasetGateError("INVALID_SUBJECT", "subject is required.")
        if not isinstance(ttl_days, int) or ttl_days < 1 or ttl_days > MAX_TTL_DAYS:
            raise DatasetGateError("INVALID_TTL", f"ttl_days must be between 1 and {MAX_TTL_DAYS}.")
        self._load_vault(dataset_id)  # fail before creating a grant for a missing dataset
        now = self._now()
        grant_id = "grt_" + secrets.token_hex(8)
        secret = secrets.token_urlsafe(32)
        token = f"egk_{grant_id}.{secret}"
        grant = {
            "version": GRANT_VERSION,
            "grant_id": grant_id,
            "subject": subject.strip(),
            "role": role,
            "dataset_id": dataset_id,
            "token_hash": self._token_hash(token),
            "issued_at_utc": _utc_iso(now),
            "expires_at_utc": _utc_iso(now + timedelta(days=ttl_days)),
            "ttl_days": ttl_days,
            "status": "active",
            "last_used_at_utc": None,
        }
        grants = self._load_grants()
        grants.append(grant)
        self._save_grants(grants)
        self._audit(
            "key_issued",
            dataset_id=dataset_id,
            grant_id=grant_id,
            subject=grant["subject"],
            role=role,
            expires_at_utc=grant["expires_at_utc"],
        )
        public = {key: value for key, value in grant.items() if key != "token_hash"}
        return {"ok": True, "access_key": token, "grant": public}

    def _find_grant(self, grants: list[dict[str, Any]], access_key: str) -> dict[str, Any]:
        if not isinstance(access_key, str) or not access_key.startswith("egk_"):
            raise DatasetGateError("KEY_INVALID", "Access key is not recognised.")
        candidate = self._token_hash(access_key)
        for grant in grants:
            stored = str(grant.get("token_hash", ""))
            if stored and hmac.compare_digest(stored, candidate):
                return grant
        raise DatasetGateError("KEY_INVALID", "Access key is not recognised.")

    def _authorize(
        self,
        access_key: str,
        dataset_id: str,
        *,
        allow_expired: bool = False,
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        _validate_dataset_id(dataset_id)
        grants = self._load_grants()
        grant = self._find_grant(grants, access_key)
        if grant.get("dataset_id") != dataset_id:
            raise DatasetGateError(
                "KEY_DATASET_MISMATCH",
                "This access key is not valid for the requested dataset.",
            )
        now = self._now()
        status = grant.get("status")
        expired = now >= _parse_utc(str(grant["expires_at_utc"]))
        if status == "active" and expired:
            grant["status"] = "expired"
            self._save_grants(grants)
            if not allow_expired:
                raise DatasetGateError(
                    "KEY_EXPIRED",
                    "Access key expired. Request a new key with reissue-key using the expired key.",
                )
        if allow_expired:
            return grant, grants
        if status == "revoked" or grant.get("status") == "revoked":
            raise DatasetGateError("KEY_REVOKED", "Access key has been revoked.")
        if grant.get("status") == "renewed":
            raise DatasetGateError("KEY_REPLACED", "Access key was replaced by a newer key.")
        if grant.get("status") != "active":
            raise DatasetGateError("KEY_EXPIRED", "Access key is not active.")
        if grant.get("role") not in ALLOWED_ROLES:
            raise DatasetGateError("ROLE_NOT_ALLOWED", "Access key role is not permitted.")
        return grant, grants

    def reissue_key(self, old_access_key: str, *, ttl_days: int = DEFAULT_TTL_DAYS) -> dict[str, Any]:
        """Self-service replacement after expiry: old key stops working, new one is shown once."""
        grant, grants = self._authorize(old_access_key, self._dataset_for_key(old_access_key), allow_expired=True)
        if grant.get("status") == "revoked":
            raise DatasetGateError("KEY_REVOKED", "A revoked key cannot be renewed.")
        if grant.get("status") == "renewed":
            raise DatasetGateError("KEY_REPLACED", "This key was already replaced; use the newer key.")
        old_status = grant.get("status")
        grant["status"] = "renewed"
        grant["replaced_at_utc"] = _utc_iso(self._now())
        self._save_grants(grants)
        issued = self.issue_key(
            grant["dataset_id"],
            grant["subject"],
            grant["role"],
            ttl_days=ttl_days,
        )
        self._audit(
            "key_reissued",
            dataset_id=grant["dataset_id"],
            old_grant_id=grant["grant_id"],
            new_grant_id=issued["grant"]["grant_id"],
            subject=grant["subject"],
            role=grant["role"],
            previous_status=old_status,
        )
        return issued

    def _dataset_for_key(self, access_key: str) -> str:
        grants = self._load_grants()
        grant = self._find_grant(grants, access_key)
        return str(grant.get("dataset_id", ""))

    def revoke_key(self, grant_id: str) -> dict[str, Any]:
        grants = self._load_grants()
        for grant in grants:
            if grant.get("grant_id") == grant_id:
                grant["status"] = "revoked"
                grant["revoked_at_utc"] = _utc_iso(self._now())
                self._save_grants(grants)
                self._audit(
                    "key_revoked",
                    dataset_id=grant["dataset_id"],
                    grant_id=grant_id,
                    subject=grant["subject"],
                    role=grant["role"],
                )
                public = {key: value for key, value in grant.items() if key != "token_hash"}
                return {"ok": True, "grant": public}
        raise DatasetGateError("GRANT_NOT_FOUND", f"No grant exists with id '{grant_id}'.")

    def list_grants(self, dataset_id: str | None = None) -> dict[str, Any]:
        grants = self._load_grants()
        if dataset_id is not None:
            _validate_dataset_id(dataset_id)
            grants = [grant for grant in grants if grant.get("dataset_id") == dataset_id]
        public = [
            {key: value for key, value in grant.items() if key != "token_hash"}
            for grant in grants
        ]
        return {"ok": True, "grants": public}

    # ------------------------------------------------------------ read slice
    def fetch_claim(
        self,
        access_key: str,
        dataset_id: str,
        claim_id: str,
        *,
        fields: list[str] | None = None,
    ) -> dict[str, Any]:
        """Return one claim slice, recorded in the gate audit log."""
        base_audit: dict[str, Any] = {"dataset_id": dataset_id, "claim_id": claim_id}
        try:
            grant, _grants = self._authorize(access_key, dataset_id)
            if not isinstance(claim_id, str) or not claim_id:
                raise DatasetGateError("CLAIM_ID_REQUIRED", "A single claim_id is required; bulk reads are not allowed.")
            selected = list(fields) if fields is not None else sorted(ALLOWED_CLAIM_FIELDS)
            if not selected:
                raise DatasetGateError("FIELDS_REQUIRED", "At least one field must be requested.")
            unknown = sorted(set(selected) - ALLOWED_CLAIM_FIELDS)
            if unknown:
                raise DatasetGateError(
                    "FIELD_NOT_ALLOWED",
                    "Requested fields are not in the claim-slice allowlist: " + ", ".join(unknown),
                )
            if "claim_id" not in selected:
                selected.append("claim_id")
            vault = self._load_vault(dataset_id)
            data = self._decrypt_payload(dataset_id, vault, self._kek())
            claim = next(
                (
                    record
                    for record in data.get("claims", [])
                    if isinstance(record, dict) and record.get("claim_id") == claim_id
                ),
                None,
            )
            if claim is None:
                raise DatasetGateError("CLAIM_NOT_FOUND", f"No claim '{claim_id}' exists in dataset '{dataset_id}'.")
            slice_value = {field: claim.get(field) for field in selected}
        except DatasetGateError as exc:
            self._audit("access_denied", **base_audit, reason=exc.code)
            raise
        grants = self._load_grants()
        for item in grants:
            if item.get("grant_id") == grant["grant_id"]:
                item["last_used_at_utc"] = _utc_iso(self._now())
                break
        self._save_grants(grants)
        self._audit(
            "access_granted",
            **base_audit,
            grant_id=grant["grant_id"],
            subject=grant["subject"],
            role=grant["role"],
            fields=selected,
            slice_mode="single_claim",
        )
        return {
            "ok": True,
            "dataset_id": dataset_id,
            "claim_id": claim_id,
            "slice": slice_value,
            "grant": {
                "grant_id": grant["grant_id"],
                "subject": grant["subject"],
                "role": grant["role"],
                "expires_at_utc": grant["expires_at_utc"],
            },
            "access": "single-claim field-whitelisted slice; raw vault is never returned",
        }

