# -*- coding: utf-8 -*-
"""Authentication, role-based access control and local session support.

EvidenceGate's live console is a single-tenant, self-hosted application. This
module supplies the production controls that sit outside the deterministic core:

* local user accounts with PBKDF2-HMAC-SHA256 password hashes;
* three deliberately separated roles (viewer, operator, reviewer);
* opaque, in-memory sessions stored as SHA-256 digests with idle expiry;
* per-session CSRF tokens and login throttling;
* production configuration checks.

The deterministic core remains untouched: authentication protects the console
and human-decision ledger, it never changes a packet or auto-approves a claim.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DATA_DIR = ROOT / "omega_agent" / ".omega"

USERNAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{2,31}$")
ROLES = ("viewer", "operator", "reviewer")
ROLE_PERMISSIONS: dict[str, frozenset[str]] = {
    "viewer": frozenset({"read", "review"}),
    "operator": frozenset({"read", "review", "run_agent", "run_durable"}),
    "reviewer": frozenset({"read", "review", "record_decision"}),
}
PBKDF2_ITERATIONS = 600_000
MIN_PASSWORD_LENGTH = 12
MAX_PASSWORD_LENGTH = 256
DEFAULT_SESSION_TTL_SECONDS = 8 * 60 * 60
DEFAULT_LOGIN_WINDOW_SECONDS = 300
DEFAULT_LOGIN_MAX_ATTEMPTS = 5
COOKIE_NAME = "eg_session"


class AuthError(Exception):
    def __init__(self, code: str, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def env_mode() -> str:
    return os.environ.get("EVIDENCEGATE_ENV", "development").strip().lower() or "development"


def is_production() -> bool:
    return env_mode() == "production"


def data_dir() -> Path:
    raw = os.environ.get("EVIDENCEGATE_DATA_DIR", "").strip()
    return Path(raw).expanduser().resolve() if raw else DEFAULT_DATA_DIR


def users_store_path(data_dir_override: Path | None = None) -> Path:
    return (Path(data_dir_override) if data_dir_override else data_dir()) / "users.json"


def cookie_secure() -> bool:
    # Production cookies are always Secure; TLS is terminated by the reverse proxy.
    if is_production():
        return True
    raw = os.environ.get("EVIDENCEGATE_COOKIE_SECURE", "").strip().lower()
    return raw in {"1", "true", "yes", "on"}


def session_ttl_seconds() -> int:
    try:
        value = int(os.environ.get("EVIDENCEGATE_SESSION_TTL_SECONDS", str(DEFAULT_SESSION_TTL_SECONDS)))
    except ValueError:
        value = DEFAULT_SESSION_TTL_SECONDS
    return max(300, min(value, 7 * 24 * 60 * 60))


def login_max_attempts() -> int:
    try:
        value = int(os.environ.get("EVIDENCEGATE_LOGIN_MAX_ATTEMPTS", str(DEFAULT_LOGIN_MAX_ATTEMPTS)))
    except ValueError:
        value = DEFAULT_LOGIN_MAX_ATTEMPTS
    return max(2, min(value, 20))


def login_window_seconds() -> int:
    try:
        value = int(os.environ.get("EVIDENCEGATE_LOGIN_WINDOW_SECONDS", str(DEFAULT_LOGIN_WINDOW_SECONDS)))
    except ValueError:
        value = DEFAULT_LOGIN_WINDOW_SECONDS
    return max(30, min(value, 3600))


def role_can(role: str, permission: str) -> bool:
    return permission in ROLE_PERMISSIONS.get(role, frozenset())


# ---------------------------------------------------------------------------
# Password hashing and user store
# ---------------------------------------------------------------------------

def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _unb64(text: str) -> bytes:
    return base64.b64decode(text.encode("ascii"))


def hash_password(password: str, iterations: int = PBKDF2_ITERATIONS) -> str:
    if not isinstance(password, str):
        raise AuthError("PASSWORD_REQUIRED", "A password string is required.")
    if len(password) < MIN_PASSWORD_LENGTH:
        raise AuthError("PASSWORD_TOO_SHORT", f"Password must be at least {MIN_PASSWORD_LENGTH} characters.")
    if len(password) > MAX_PASSWORD_LENGTH:
        raise AuthError("PASSWORD_TOO_LONG", f"Password must be {MAX_PASSWORD_LENGTH} characters or fewer.")
    salt = os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return f"pbkdf2_sha256${iterations}${_b64(salt)}${_b64(digest)}"


def verify_password(password: str, stored: str) -> bool:
    if not isinstance(password, str) or not isinstance(stored, str):
        return False
    try:
        algorithm, iterations_text, salt_text, digest_text = stored.split("$", 3)
        if algorithm != "pbkdf2_sha256":
            return False
        iterations = int(iterations_text)
        if iterations < 100_000 or iterations > 5_000_000:
            return False
        salt = _unb64(salt_text)
        expected = _unb64(digest_text)
    except (ValueError, TypeError):
        return False
    actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return hmac.compare_digest(actual, expected)


# Precomputed dummy hash used to equalise timing for unknown usernames.
_DUMMY_PASSWORD_HASH = hash_password("not-a-real-password-value", PBKDF2_ITERATIONS)


def _normalise_username(username: str) -> str:
    value = str(username or "").strip().lower()
    if not USERNAME_RE.fullmatch(value):
        raise AuthError(
            "INVALID_USERNAME",
            "Username must be 3–32 characters: lower-case letters, digits, dot, underscore or hyphen, starting with a letter or digit.",
        )
    return value


def _normalise_display_name(display_name: str) -> str:
    value = " ".join(str(display_name or "").split())
    if not value:
        raise AuthError("DISPLAY_NAME_REQUIRED", "A display name is required.")
    if len(value) > 120:
        raise AuthError("DISPLAY_NAME_TOO_LONG", "Display name must be 120 characters or fewer.")
    return value


def _read_users(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {"store_version": "1.0", "users": []}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise AuthError("USERS_UNREADABLE", f"Could not read the local user store: {exc}", 500) from None
    if not isinstance(raw, dict) or not isinstance(raw.get("users"), list):
        raise AuthError("USERS_INVALID", "The local user store has an unexpected shape.", 500)
    return raw


def _write_users(path: Path, raw: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".tmp.{os.getpid()}.{threading.get_ident()}")
    tmp.write_text(json.dumps(raw, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    os.replace(tmp, path)


_USER_LOCK = threading.Lock()


def public_user(user: dict[str, Any]) -> dict[str, Any]:
    return {
        "username": user.get("username"),
        "display_name": user.get("display_name"),
        "role": user.get("role"),
        "disabled": bool(user.get("disabled", False)),
    }


def _credential_stamp(user: dict[str, Any]) -> str:
    """Opaque digest of the stored password hash; never sent to clients."""
    return hashlib.sha256(str(user.get("password_hash") or "").encode("utf-8")).hexdigest()


def list_users(users_path: Path | None = None) -> list[dict[str, Any]]:
    path = users_path or users_store_path()
    with _USER_LOCK:
        raw = _read_users(path)
    return [public_user(u) for u in raw["users"] if isinstance(u, dict)]


def _load_users_internal(users_path: Path | None = None) -> dict[str, Any]:
    path = users_path or users_store_path()
    with _USER_LOCK:
        return _read_users(path)


def add_user(
    username: str,
    display_name: str,
    role: str,
    password: str,
    users_path: Path | None = None,
    *,
    disabled: bool = False,
) -> dict[str, Any]:
    username = _normalise_username(username)
    display_name = _normalise_display_name(display_name)
    role = str(role or "").strip().lower()
    if role not in ROLES:
        raise AuthError("INVALID_ROLE", f"Role must be one of: {', '.join(ROLES)}.")
    password_hash = hash_password(password)
    path = users_path or users_store_path()
    with _USER_LOCK:
        raw = _read_users(path)
        if any(isinstance(u, dict) and u.get("username") == username for u in raw["users"]):
            raise AuthError("USER_EXISTS", f"User {username!r} already exists.", 409)
        raw["users"].append(
            {
                "username": username,
                "display_name": display_name,
                "role": role,
                "password_hash": password_hash,
                "disabled": bool(disabled),
                "created_at_utc": utc_now(),
            }
        )
        raw["store_version"] = "1.0"
        _write_users(path, raw)
    return {"username": username, "display_name": display_name, "role": role, "disabled": bool(disabled)}


def set_user_password(username: str, password: str, users_path: Path | None = None) -> dict[str, Any]:
    username = _normalise_username(username)
    password_hash = hash_password(password)
    path = users_path or users_store_path()
    with _USER_LOCK:
        raw = _read_users(path)
        for user in raw["users"]:
            if isinstance(user, dict) and user.get("username") == username:
                user["password_hash"] = password_hash
                user["password_changed_at_utc"] = utc_now()
                _write_users(path, raw)
                return public_user(user)
    raise AuthError("USER_NOT_FOUND", f"User {username!r} was not found.", 404)


def set_user_disabled(username: str, disabled: bool, users_path: Path | None = None) -> dict[str, Any]:
    username = _normalise_username(username)
    path = users_path or users_store_path()
    with _USER_LOCK:
        raw = _read_users(path)
        for user in raw["users"]:
            if isinstance(user, dict) and user.get("username") == username:
                user["disabled"] = bool(disabled)
                _write_users(path, raw)
                return public_user(user)
    raise AuthError("USER_NOT_FOUND", f"User {username!r} was not found.", 404)


def authenticate(username: str, password: str, users_path: Path | None = None) -> dict[str, Any] | None:
    candidate = str(username or "").strip().lower()
    stored: dict[str, Any] | None = None
    if USERNAME_RE.fullmatch(candidate):
        raw = _load_users_internal(users_path)
        for user in raw["users"]:
            if isinstance(user, dict) and user.get("username") == candidate:
                stored = user
                break
    if stored is None or stored.get("disabled"):
        # Still run a PBKDF2 round so unknown and disabled users do not finish faster.
        verify_password(password if isinstance(password, str) else "", _DUMMY_PASSWORD_HASH)
        return None
    if not verify_password(password if isinstance(password, str) else "", str(stored.get("password_hash") or "")):
        return None
    user = public_user(stored)
    # Internal field used to bind the session to this password; server responses
    # pass the result through public_user() again before rendering it.
    user["credential_stamp"] = _credential_stamp(stored)
    return user


# ---------------------------------------------------------------------------
# Sessions and login throttling
# ---------------------------------------------------------------------------

def _token_digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class SessionStore:
    """In-memory, single-process session store with login throttling.

    The production deployment target is one console process behind a reverse
    proxy. Restarting the process invalidates sessions by design; multi-worker
    deployments must move this store to a shared backend first.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._sessions: dict[str, dict[str, Any]] = {}
        self._failures: dict[str, list[float]] = {}

    def reset(self) -> None:
        with self._lock:
            self._sessions.clear()
            self._failures.clear()

    def create_session(self, user: dict[str, Any]) -> dict[str, Any]:
        raw_token = secrets.token_urlsafe(32)
        csrf_token = secrets.token_urlsafe(32)
        now = time.time()
        session = {
            "token_digest": _token_digest(raw_token),
            "username": user["username"],
            "csrf_token": csrf_token,
            "created_at": now,
            "expires_at": now + session_ttl_seconds(),
            "credential_stamp": user.get("credential_stamp"),
        }
        with self._lock:
            # Opportunistically prune expired sessions.
            for key in [k for k, v in self._sessions.items() if v["expires_at"] <= now]:
                self._sessions.pop(key, None)
            self._sessions[session["token_digest"]] = session
        return {"token": raw_token, "csrf_token": csrf_token, "expires_at": session["expires_at"]}

    def resolve_session(self, raw_token: str | None, users_path: Path | None = None) -> dict[str, Any] | None:
        if not raw_token or not isinstance(raw_token, str) or len(raw_token) > 256:
            return None
        digest = _token_digest(raw_token)
        now = time.time()
        with self._lock:
            session = self._sessions.get(digest)
            if not session:
                return None
            if session["expires_at"] <= now:
                self._sessions.pop(digest, None)
                return None
        raw = _load_users_internal(users_path)
        for user in raw["users"]:
            if isinstance(user, dict) and user.get("username") == session["username"]:
                if user.get("disabled"):
                    self.revoke_session(raw_token)
                    return None
                expected_stamp = session.get("credential_stamp")
                if expected_stamp is not None and not hmac.compare_digest(str(expected_stamp), _credential_stamp(user)):
                    # Password was reset after this session was issued.
                    self.revoke_session(raw_token)
                    return None
                return {
                    "user": public_user(user),
                    "csrf_token": session["csrf_token"],
                    "expires_at": session["expires_at"],
                }
        self.revoke_session(raw_token)
        return None

    def revoke_session(self, raw_token: str | None) -> None:
        if not raw_token:
            return
        with self._lock:
            self._sessions.pop(_token_digest(raw_token), None)

    def _prune_failures(self, key: str, now: float) -> list[float]:
        window = login_window_seconds()
        entries = [ts for ts in self._failures.get(key, []) if now - ts <= window]
        if entries:
            self._failures[key] = entries
        else:
            self._failures.pop(key, None)
        return entries

    def retry_after(self, key: str) -> int:
        now = time.time()
        with self._lock:
            entries = self._prune_failures(key, now)
            if len(entries) < login_max_attempts():
                return 0
            return max(1, int(login_window_seconds() - (now - entries[0])))

    def record_login_failure(self, key: str) -> None:
        now = time.time()
        with self._lock:
            entries = self._prune_failures(key, now)
            entries.append(now)
            self._failures[key] = entries

    def clear_login_failures(self, key: str) -> None:
        with self._lock:
            self._failures.pop(key, None)


SESSIONS = SessionStore()


# ---------------------------------------------------------------------------
# Signing key
# ---------------------------------------------------------------------------

def signing_key(store_path: Path | None = None, *, allow_create: bool = True) -> bytes:
    """Load the ledger HMAC key.

    Priority: EVIDENCEGATE_SECRET_KEY, then a local key file beside the store
    in development mode. Production mode requires the environment variable so
    containers cannot silently create a new key on restart.
    """
    raw = os.environ.get("EVIDENCEGATE_SECRET_KEY", "").strip()
    if raw:
        key = raw.encode("utf-8")
        if len(key) < 32:
            raise AuthError("WEAK_SECRET_KEY", "EVIDENCEGATE_SECRET_KEY must be at least 32 bytes.")
        return key
    if is_production():
        raise AuthError(
            "SIGNING_KEY_REQUIRED",
            "EVIDENCEGATE_SECRET_KEY is required when EVIDENCEGATE_ENV=production.",
            503,
        )
    key_path = (Path(store_path).parent if store_path else data_dir()) / "audit_signing.key"
    if key_path.exists():
        try:
            key = bytes.fromhex(key_path.read_text(encoding="utf-8").strip())
        except (OSError, ValueError):
            raise AuthError("SIGNING_KEY_UNREADABLE", "The local signing key file is unreadable.", 500) from None
        if len(key) < 32:
            raise AuthError("SIGNING_KEY_UNREADABLE", "The local signing key file is too short.", 500)
        return key
    if not allow_create:
        raise AuthError("SIGNING_KEY_MISSING", "No signing key is configured.", 503)
    key = os.urandom(32)
    key_path.parent.mkdir(parents=True, exist_ok=True)
    key_path.write_text(key.hex(), encoding="utf-8")
    try:
        os.chmod(key_path, 0o600)
    except OSError:
        pass
    return key


def signing_key_id(key: bytes) -> str:
    return hashlib.sha256(key).hexdigest()[:12]


# ---------------------------------------------------------------------------
# Readiness checks
# ---------------------------------------------------------------------------

def production_config_errors() -> list[str]:
    errors: list[str] = []
    if not os.environ.get("EVIDENCEGATE_SECRET_KEY", "").strip():
        errors.append("EVIDENCEGATE_SECRET_KEY is not set.")
    else:
        try:
            signing_key(allow_create=False)
        except AuthError as exc:
            errors.append(exc.message)
    try:
        users = list_users()
        if not any(u.get("role") == "reviewer" and not u.get("disabled") for u in users):
            errors.append("No enabled reviewer account exists.")
    except AuthError as exc:
        errors.append(exc.message)
    return errors
