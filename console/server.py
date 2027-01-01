#!/usr/bin/env python3
"""Local live console server for EvidenceGate.

This is a deliberately small, stdlib-only HTTP bridge between the static
console page and the existing EvidenceGate runtime:

  * deterministic previews call evidence_gate.core directly;
  * live agent runs invoke the existing Omega CLI (`npm run agent`);
  * durable controls invoke the existing Omega durable CLI;
  * evidence summaries read the reports already produced by the repo.

It binds to localhost only. It never exposes .env values or arbitrary shell
commands, and it only accepts the repo's allow-listed synthetic examples,
bundled case ids, or caller-supplied claim JSON.
"""
from __future__ import annotations

import argparse
import atexit
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from evidence_gate import core, human_decision  # noqa: E402
from evidence_gate.cli import load_claim_file, load_claim_json  # noqa: E402
from evidence_gate.env import load_project_env  # noqa: E402

load_project_env(ROOT)

CONSOLE_DIR = Path(__file__).resolve().parent
INDEX_PATH = CONSOLE_DIR / "index.html"
EXAMPLES_DIR = ROOT / "examples"
EVIDENCE_DIR = ROOT / "docs" / "evidence"
REPORTS_DIR = ROOT / "reports"
OMEGA_DIR = ROOT / "omega_agent"

EXAMPLE_ORDER = [
    "claim_unseen_redline.json",
    "claim_unseen_missing_standard.json",
    "claim_unseen_out_of_scope.json",
    "claim_unseen_clean_server.json",
    "claim_unseen_unknown_category.json",
]
ALLOWED_CASE_TYPES = {"claim", "audit_procedure", "request"}
MAX_BODY_BYTES = 1024 * 1024
SUBPROCESS_TIMEOUT_SECONDS = 300


class ApiError(Exception):
    def __init__(self, status: int, message: str, code: str = "API_ERROR") -> None:
        super().__init__(message)
        self.status = status
        self.message = message
        self.code = code


def npm_executable() -> str:
    if os.name == "nt":
        return shutil.which("npm.cmd") or shutil.which("npm") or "npm.cmd"
    return shutil.which("npm") or "npm"


def project_environment() -> dict[str, str]:
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    existing = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = str(ROOT) + (os.pathsep + existing if existing else "")
    env["EVIDENCE_GATE_PYTHON"] = sys.executable
    return env


def run_process(args: list[str], cwd: Path, timeout: int = SUBPROCESS_TIMEOUT_SECONDS) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            args,
            cwd=str(cwd),
            env=project_environment(),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
    except FileNotFoundError as exc:
        raise ApiError(HTTPStatus.SERVICE_UNAVAILABLE, f"Executable not found: {exc}", "EXECUTABLE_MISSING") from None
    except subprocess.TimeoutExpired:
        raise ApiError(HTTPStatus.GATEWAY_TIMEOUT, f"Command timed out after {timeout}s", "TIMEOUT") from None


def extract_json_payload(text: str) -> Any:
    """Decode the first JSON object or array printed by a CLI."""
    match = re.search(r"(?m)^[\[{]", text)
    if not match:
        raise ValueError("No JSON payload found in command output.")
    decoder = json.JSONDecoder()
    value, _ = decoder.raw_decode(text[match.start():])
    return value


def allowed_examples() -> list[Path]:
    if not EXAMPLES_DIR.is_dir():
        return []
    found = {p.name: p for p in EXAMPLES_DIR.glob("claim_unseen_*.json") if p.is_file()}
    ordered: list[Path] = []
    for name in EXAMPLE_ORDER:
        if name in found:
            ordered.append(found.pop(name))
    ordered.extend(sorted(found.values(), key=lambda p: p.name))
    return ordered


def resolve_sample(payload: dict[str, Any]) -> tuple[str, Any, str | None]:
    """Return (kind, value, case_type_override).

    Accepted inputs:
      {"sample": "unseen:<filename>"}
      {"sample": "bundled:<claim_id>"}
      {"claim_json": "<json object string>"}
    """
    sample = payload.get("sample")
    case_type = payload.get("case_type")
    if case_type is not None and case_type not in ALLOWED_CASE_TYPES:
        raise ApiError(HTTPStatus.BAD_REQUEST, "Unsupported case_type.", "INVALID_CASE_TYPE")

    if isinstance(sample, str) and sample.startswith("unseen:"):
        filename = sample.split(":", 1)[1]
        matches = {p.name: p for p in allowed_examples()}
        if filename not in matches:
            raise ApiError(HTTPStatus.BAD_REQUEST, "Sample file is not allow-listed.", "UNKNOWN_SAMPLE")
        return "file", matches[filename], case_type

    if isinstance(sample, str) and sample.startswith("bundled:"):
        claim_id = sample.split(":", 1)[1]
        known = {str(get_bundled_claim_id(case)) for case in core.cases()}
        if claim_id not in known:
            raise ApiError(HTTPStatus.BAD_REQUEST, "Bundled claim id is not known.", "UNKNOWN_CASE")
        return "id", claim_id, case_type

    claim_json = payload.get("claim_json")
    if isinstance(claim_json, str) and claim_json.strip():
        try:
            parsed = json.loads(claim_json)
        except json.JSONDecodeError as exc:
            raise ApiError(HTTPStatus.BAD_REQUEST, f"claim_json is not valid JSON: {exc}", "INVALID_JSON") from None
        if not isinstance(parsed, dict):
            raise ApiError(HTTPStatus.BAD_REQUEST, "claim_json must be a JSON object.", "INVALID_JSON")
        return "json", json.dumps(parsed, ensure_ascii=False), case_type

    raise ApiError(HTTPStatus.BAD_REQUEST, "Provide an allow-listed sample or claim_json.", "MISSING_INPUT")


def review_cli_args(payload: dict[str, Any]) -> list[str]:
    kind, value, case_type = resolve_sample(payload)
    if kind == "file":
        args = ["--claim-file", str(value)]
    elif kind == "id":
        args = ["--claim-id", str(value)]
    else:
        args = ["--claim-json", str(value)]
    if case_type:
        args.extend(["--case-type", case_type])
    return args


def get_bundled_claim_id(case: dict[str, Any]) -> str:
    claim = case.get("claim") if isinstance(case.get("claim"), dict) else {}
    return str(claim.get("claim_id") or case.get("case_id") or case.get("claim_id") or "")


def get_bundled_title(case: dict[str, Any]) -> str:
    claim = case.get("claim") if isinstance(case.get("claim"), dict) else {}
    return str(claim.get("title") or case.get("title") or "Untitled claim")


def public_case_list() -> dict[str, Any]:
    examples: list[dict[str, Any]] = []
    for path in allowed_examples():
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        claim = raw.get("claim") if isinstance(raw.get("claim"), dict) else raw
        examples.append(
            {
                "key": f"unseen:{path.name}",
                "kind": "file",
                "filename": path.name,
                "claim_id": claim.get("claim_id") or "UNSEEN",
                "title": claim.get("title") or path.stem,
                "category": claim.get("category") or "",
                "note": "Unseen synthetic claim JSON shipped with the repo",
                "preview": raw,
            }
        )

    bundled: list[dict[str, Any]] = []
    for case in core.cases():
        claim_id = get_bundled_claim_id(case)
        claim = case.get("claim") if isinstance(case.get("claim"), dict) else {}
        bundled.append(
            {
                "key": f"bundled:{claim_id}",
                "kind": "bundled",
                "id": case.get("id") or "",
                "claim_id": claim_id,
                "title": get_bundled_title(case),
                "category": claim.get("category") or "",
                "case_type": case.get("case_type") or "claim",
                "note": "Bundled synthetic DemoCo case (read-only)",
            }
        )
    return {"ok": True, "examples": examples, "bundled": bundled, "default": examples[0]["key"] if examples else ""}


def runtime_status() -> dict[str, Any]:
    model = os.environ.get("OMEGA_MODEL", "").strip()
    return {
        "ok": True,
        "runtime": "local_console",
        "synthetic_only": True,
        "model": {"configured": bool(model), "name": model or "echo / not configured"},
        "future_agi": {
            "keys_configured": bool(os.environ.get("FI_API_KEY") and os.environ.get("FI_SECRET_KEY")),
            "trace_export_enabled": os.environ.get("EVIDENCE_GATE_TRACE") == "1",
        },
        "omega": {
            "node_modules_present": (OMEGA_DIR / "node_modules").is_dir(),
            "cli": "npm run agent / npm run durable",
        },
        "core": {"deterministic": True, "network": False, "writes": False},
        "durable_store": "omega_agent/.omega/durable_runs.json",
        "decision_store": "omega_agent/.omega/human_decisions.json",
        "decision_layer": {"human_only": True, "system_approved": False, "gate_status_changed": False},
        "python": Path(sys.executable).name,
    }


def read_json(path: Path) -> Any | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def evidence_summary() -> dict[str, Any]:
    trace_doc = read_json(REPORTS_DIR / "observe_trace_run.json")
    eval_doc = read_json(REPORTS_DIR / "eval_futureagi.json")
    live_doc = read_json(REPORTS_DIR / "live_omega_run.json")

    trace: dict[str, Any] | None = None
    if isinstance(trace_doc, dict):
        raw_trace = trace_doc.get("trace") if isinstance(trace_doc.get("trace"), dict) else {}
        platform = trace_doc.get("platform") if isinstance(trace_doc.get("platform"), dict) else {}
        spans = raw_trace.get("spans") if isinstance(raw_trace.get("spans"), list) else []
        screenshots = []
        for name in ("observe_trace_list.png", "observe_trace_parent.png", "observe_trace_child.png"):
            if (EVIDENCE_DIR / name).is_file():
                screenshots.append({"name": name, "url": f"/evidence/{name}"})
        trace = {
            "ok": bool(trace_doc.get("ok")),
            "kind": trace_doc.get("evidence_kind"),
            "generated_at_utc": trace_doc.get("generated_at_utc"),
            "mode": platform.get("mode"),
            "project_name": platform.get("project_name"),
            "ui_url": platform.get("ui_url"),
            "trace_id": raw_trace.get("trace_id"),
            "status": raw_trace.get("status"),
            "latency_ms": raw_trace.get("latency_ms"),
            "span_count": raw_trace.get("span_count"),
            "spans": [
                {
                    "span_id": s.get("span_id"),
                    "parent_span_id": s.get("parent_span_id"),
                    "name": s.get("name"),
                    "observation_type": s.get("observation_type"),
                    "status": s.get("status"),
                    "latency_ms": s.get("latency_ms"),
                }
                for s in spans
                if isinstance(s, dict)
            ],
            "screenshots": screenshots,
        }

    evaluation: dict[str, Any] | None = None
    if isinstance(eval_doc, dict):
        evaluation = {
            "engine": eval_doc.get("engine"),
            "cases": eval_doc.get("cases"),
            "contract_passed": eval_doc.get("contract_passed"),
            "contract_failed": eval_doc.get("contract_failed"),
            "guard_cases": eval_doc.get("futureagi_guard_cases"),
            "guard_passed": eval_doc.get("futureagi_guard_passed"),
            "guard_failed": eval_doc.get("futureagi_guard_failed"),
            "faithfulness_evaluated": eval_doc.get("futureagi_faithfulness_evaluated"),
            "faithfulness_skipped": eval_doc.get("futureagi_faithfulness_skipped"),
            "faithfulness_passed": eval_doc.get("futureagi_faithfulness_passed"),
            "faithfulness_average_score": eval_doc.get("futureagi_faithfulness_average_score"),
        }

    live_omega: dict[str, Any] | None = None
    if isinstance(live_doc, dict):
        calls = live_doc.get("tool_calls") if isinstance(live_doc.get("tool_calls"), list) else []
        live_omega = {
            "model": live_doc.get("model"),
            "trace_id": live_doc.get("trace_id"),
            "tool_gate_ok": live_doc.get("tool_gate_ok"),
            "tool_calls": [
                {"name": c.get("name"), "ok": c.get("ok"), "error": c.get("error")}
                for c in calls
                if isinstance(c, dict)
            ],
        }

    return {
        "ok": True,
        "trace": trace,
        "evaluation": evaluation,
        "live_omega": live_omega,
        "reports": {
            "trace": "reports/observe_trace_run.json",
            "evaluation": "reports/eval_futureagi.json",
            "live_omega": "reports/live_omega_run.json",
        },
    }


def build_agent_result(payload: dict[str, Any]) -> dict[str, Any]:
    args = review_cli_args(payload)
    cmd = [npm_executable(), "run", "agent", "--", *args]
    started = time.perf_counter()
    proc = run_process(cmd, OMEGA_DIR)
    elapsed_ms = round((time.perf_counter() - started) * 1000)
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "Omega agent command failed").strip()
        raise ApiError(HTTPStatus.BAD_GATEWAY, detail[-4000:], "AGENT_RUN_FAILED")
    try:
        result = extract_json_payload(proc.stdout)
    except ValueError as exc:
        raise ApiError(HTTPStatus.BAD_GATEWAY, f"Could not parse Omega output: {exc}", "AGENT_PARSE_FAILED") from None

    packet = None
    calls = result.get("tool_calls") if isinstance(result.get("tool_calls"), list) else []
    for call in calls:
        if not isinstance(call, dict):
            continue
        if call.get("name") == "review_claim" and call.get("ok"):
            content = call.get("content")
            if isinstance(content, dict) and isinstance(content.get("packet"), dict):
                packet = content["packet"]
                break
    return {
        "ok": True,
        "mode": "omega_agent",
        "elapsed_ms": elapsed_ms,
        "model": result.get("model"),
        "trace_id": result.get("trace_id"),
        "tool_gate_ok": bool(result.get("tool_gate_ok")),
        "final_answer": result.get("content"),
        "tool_calls": calls,
        "packet": packet,
        "decision_context": human_decision.build_decision_context(packet) if packet is not None else None,
        "raw": result,
    }


def build_deterministic_result(payload: dict[str, Any]) -> dict[str, Any]:
    kind, value, case_type = resolve_sample(payload)
    started = time.perf_counter()
    try:
        if kind == "file":
            claim, file_case_type = load_claim_file(value)
            packet = core.build_review_packet(claim=claim, case_type=case_type or file_case_type)
        elif kind == "id":
            packet = core.build_review_packet(claim_id=value, case_type=case_type)
        else:
            claim, json_case_type = load_claim_json(str(value))
            packet = core.build_review_packet(claim=claim, case_type=case_type or json_case_type)
    except core.CoreError as exc:
        raise ApiError(HTTPStatus.BAD_REQUEST, exc.message, exc.code) from None
    elapsed_ms = round((time.perf_counter() - started) * 1000)
    return {
        "ok": True,
        "mode": "deterministic_preview",
        "elapsed_ms": elapsed_ms,
        "packet": packet,
        "decision_context": human_decision.build_decision_context(packet),
    }


class DurableBridge:
    """JSON-lines client for omega_agent/src/durable_bridge.ts.

    A single long-lived Omega runtime keeps list/status/pause fast enough to
    catch a committed-turn pause boundary while a model call is still running.
    """

    def __init__(self) -> None:
        self._proc: subprocess.Popen[str] | None = None
        self._write_lock = threading.Lock()
        self._state_lock = threading.Lock()
        self._pending: dict[int, tuple[threading.Event, dict[str, Any]]] = {}
        self._next_id = 0

    def _resolve(self, request_id: int, slot: dict[str, Any]) -> None:
        with self._state_lock:
            entry = self._pending.pop(request_id, None)
        if entry:
            entry[0].set()

    def _ensure_started(self) -> None:
        if self._proc is not None and self._proc.poll() is None:
            return
        node = shutil.which("node") or "node"
        tsx_cli = OMEGA_DIR / "node_modules" / "tsx" / "dist" / "cli.mjs"
        if not tsx_cli.is_file():
            raise ApiError(HTTPStatus.SERVICE_UNAVAILABLE, "tsx CLI not found for the durable bridge.", "BRIDGE_MISSING")
        log_dir = ROOT / ".tmp"
        log_dir.mkdir(parents=True, exist_ok=True)
        self._log_file = open(log_dir / "durable_bridge.log", "a", encoding="utf-8")
        self._proc = subprocess.Popen(
            [node, str(tsx_cli), "src/durable_bridge.ts"],
            cwd=str(OMEGA_DIR),
            env=project_environment(),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=self._log_file,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        )
        threading.Thread(target=self._read_loop, args=(self._proc,), name="durable-bridge-reader", daemon=True).start()

    def _read_loop(self, proc: subprocess.Popen[str]) -> None:
        assert proc.stdout is not None
        try:
            for raw in proc.stdout:
                line = raw.strip()
                if not line:
                    continue
                try:
                    message = json.loads(line)
                except json.JSONDecodeError:
                    continue
                request_id = message.get("id")
                if not isinstance(request_id, int):
                    continue
                with self._state_lock:
                    entry = self._pending.get(request_id)
                if not entry:
                    continue
                entry[1].update(message)
                self._resolve(request_id, entry[1])
        finally:
            with self._state_lock:
                pending = list(self._pending.values())
                self._pending.clear()
                if self._proc is proc:
                    self._proc = None
            for _event, slot in pending:
                slot.setdefault("ok", False)
                slot.setdefault("error", "Durable bridge process exited.")
                _event.set()

    def request(self, command: str, args: list[str] | None = None, run_id: str | None = None, timeout: int = SUBPROCESS_TIMEOUT_SECONDS) -> Any:
        event = threading.Event()
        slot: dict[str, Any] = {"ok": False, "error": "Durable bridge request did not complete."}
        with self._state_lock:
            self._ensure_started()
            self._next_id += 1
            request_id = self._next_id
            self._pending[request_id] = (event, slot)
        payload: dict[str, Any] = {"id": request_id, "command": command}
        if args is not None:
            payload["args"] = args
        if run_id is not None:
            payload["run_id"] = run_id
        assert self._proc is not None and self._proc.stdin is not None
        try:
            with self._write_lock:
                self._proc.stdin.write(json.dumps(payload) + "\n")
                self._proc.stdin.flush()
        except (BrokenPipeError, OSError) as exc:
            self._resolve(request_id, slot)
            self._proc = None
            raise ApiError(HTTPStatus.SERVICE_UNAVAILABLE, f"Durable bridge is not running: {exc}", "BRIDGE_UNAVAILABLE") from None
        if not event.wait(timeout):
            self._resolve(request_id, slot)
            raise ApiError(HTTPStatus.GATEWAY_TIMEOUT, f"Durable bridge timed out after {timeout}s", "TIMEOUT")
        if not slot.get("ok"):
            raise ApiError(HTTPStatus.BAD_GATEWAY, str(slot.get("error") or "Durable bridge request failed."), "DURABLE_BRIDGE_FAILED")
        return slot.get("result")

    def stop(self) -> None:
        proc = self._proc
        self._proc = None
        if proc is not None and proc.poll() is None:
            try:
                if proc.stdin:
                    proc.stdin.close()
                proc.terminate()
            except OSError:
                pass


_DURABLE_BRIDGE = DurableBridge()
atexit.register(_DURABLE_BRIDGE.stop)


def start_background_resume(run_id: str) -> None:
    """Resume a parked durable run without blocking the HTTP response."""
    def worker() -> None:
        try:
            _DURABLE_BRIDGE.request("resume", run_id=run_id, timeout=SUBPROCESS_TIMEOUT_SECONDS)
        except Exception as exc:  # pragma: no cover - defensive logging for a detached job
            log_dir = ROOT / ".tmp"
            log_dir.mkdir(parents=True, exist_ok=True)
            (log_dir / f"durable_resume_{run_id}.log").write_text(str(exc), encoding="utf-8")

    threading.Thread(target=worker, name=f"durable-resume-{run_id}", daemon=True).start()


def durable_command(payload: dict[str, Any]) -> dict[str, Any]:
    action = payload.get("action")
    run_id = payload.get("run_id")

    if action == "list":
        runs = _DURABLE_BRIDGE.request("list")
        if not isinstance(runs, list):
            raise ApiError(HTTPStatus.BAD_GATEWAY, "Unexpected durable list payload.", "DURABLE_PARSE_FAILED")
        return {"ok": True, "mode": "omega_durable", "runs": runs}

    if action == "start":
        review_args = review_cli_args(payload)
        pre_paused = bool(payload.get("paused"))
        # Always create the run parked first so the HTTP response is immediate
        # and the caller gets a run id before any model call starts.
        run = _DURABLE_BRIDGE.request("start", args=review_args)
        if not isinstance(run, dict) or not isinstance(run.get("id"), str):
            raise ApiError(HTTPStatus.BAD_GATEWAY, "Unexpected durable start payload.", "DURABLE_PARSE_FAILED")
        background = not pre_paused
        if background:
            start_background_resume(run["id"])
        return {"ok": True, "mode": "omega_durable", "run": run, "background": background}

    if action in {"pause", "resume", "status"}:
        if not isinstance(run_id, str) or not re.fullmatch(r"[A-Za-z0-9._:-]{4,128}", run_id):
            raise ApiError(HTTPStatus.BAD_REQUEST, "A valid run_id is required.", "INVALID_RUN_ID")
        run = _DURABLE_BRIDGE.request(action, run_id=run_id)
        return {"ok": True, "mode": "omega_durable", "run": run}

    raise ApiError(HTTPStatus.BAD_REQUEST, "Unknown durable action.", "INVALID_ACTION")


class ConsoleHandler(BaseHTTPRequestHandler):
    server_version = "EvidenceGateConsole/1.0"

    def log_message(self, fmt: str, *args: Any) -> None:
        # Keep terminal output compact; only log failures and mutating API calls.
        if str(args[1] if len(args) > 1 else "")[:1] in {"4", "5"}:
            super().log_message(fmt, *args)

    def send_json(self, status: int, payload: dict[str, Any]) -> None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def send_bytes(self, status: int, data: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = unquote(parsed.path)
        try:
            if path in {"/", "/index.html", "/console"}:
                if not INDEX_PATH.is_file():
                    raise ApiError(HTTPStatus.NOT_FOUND, "Console page not found.", "NO_INDEX")
                self.send_bytes(HTTPStatus.OK, INDEX_PATH.read_bytes(), "text/html; charset=utf-8")
                return
            if path.startswith("/evidence/"):
                name = Path(path.split("/", 2)[2]).name
                candidate = EVIDENCE_DIR / name
                if name not in {"observe_trace_list.png", "observe_trace_parent.png", "observe_trace_child.png"} or not candidate.is_file():
                    raise ApiError(HTTPStatus.NOT_FOUND, "Evidence image not found.", "NOT_FOUND")
                suffix = candidate.suffix.lower()
                ctype = "image/png" if suffix == ".png" else "image/jpeg" if suffix in {".jpg", ".jpeg"} else "application/octet-stream"
                self.send_bytes(HTTPStatus.OK, candidate.read_bytes(), ctype)
                return
            if path == "/api/status":
                self.send_json(HTTPStatus.OK, runtime_status())
                return
            if path == "/api/cases":
                self.send_json(HTTPStatus.OK, public_case_list())
                return
            if path == "/api/evidence":
                self.send_json(HTTPStatus.OK, evidence_summary())
                return
            if path == "/api/decisions":
                records = human_decision.list_human_decisions()
                self.send_json(
                    HTTPStatus.OK,
                    {
                        "ok": True,
                        "store": "omega_agent/.omega/human_decisions.json",
                        "records": list(reversed(records[-100:])),
                    },
                )
                return
            raise ApiError(HTTPStatus.NOT_FOUND, "Route not found.", "NOT_FOUND")
        except ApiError as exc:
            self.send_json(exc.status, {"ok": False, "error": {"code": exc.code, "message": exc.message}})
        except Exception as exc:  # noqa: BLE001 - local console boundary
            self.send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"ok": False, "error": {"code": "INTERNAL_ERROR", "message": str(exc)}})

    def do_POST(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = unquote(parsed.path)
        try:
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                raise ApiError(HTTPStatus.BAD_REQUEST, "Invalid Content-Length.", "BAD_REQUEST") from None
            if length > MAX_BODY_BYTES:
                raise ApiError(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "Request body too large.", "BODY_TOO_LARGE")
            raw = self.rfile.read(length) if length else b"{}"
            try:
                payload = json.loads(raw.decode("utf-8") or "{}")
            except (UnicodeDecodeError, json.JSONDecodeError):
                raise ApiError(HTTPStatus.BAD_REQUEST, "Request body must be JSON.", "INVALID_JSON") from None
            if not isinstance(payload, dict):
                raise ApiError(HTTPStatus.BAD_REQUEST, "Request body must be a JSON object.", "INVALID_JSON")

            if path == "/api/review":
                self.send_json(HTTPStatus.OK, build_deterministic_result(payload))
                return
            if path == "/api/agent/run":
                self.send_json(HTTPStatus.OK, build_agent_result(payload))
                return
            if path == "/api/durable":
                self.send_json(HTTPStatus.OK, durable_command(payload))
                return
            if path == "/api/decisions/record":
                try:
                    record = human_decision.record_human_decision(
                        packet=payload.get("packet"),
                        decision=payload.get("decision"),
                        reviewer=payload.get("reviewer"),
                        note=payload.get("note", ""),
                        expected_packet_hash=payload.get("packet_hash"),
                    )
                except human_decision.DecisionError as exc:
                    raise ApiError(exc.status, exc.message, exc.code) from None
                self.send_json(HTTPStatus.OK, {"ok": True, "record": record})
                return
            if path == "/api/decisions/context":
                try:
                    context = human_decision.build_decision_context(payload.get("packet"))
                except human_decision.DecisionError as exc:
                    raise ApiError(exc.status, exc.message, exc.code) from None
                self.send_json(HTTPStatus.OK, {"ok": True, "decision_context": context})
                return
            raise ApiError(HTTPStatus.NOT_FOUND, "Route not found.", "NOT_FOUND")
        except ApiError as exc:
            self.send_json(exc.status, {"ok": False, "error": {"code": exc.code, "message": exc.message}})
        except Exception as exc:  # noqa: BLE001 - local console boundary
            self.send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"ok": False, "error": {"code": "INTERNAL_ERROR", "message": str(exc)}})


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the EvidenceGate local live console.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    server = ThreadingHTTPServer((args.host, args.port), ConsoleHandler)
    server.daemon_threads = True
    print(f"EvidenceGate live console: http://{args.host}:{args.port}")
    print("Localhost only. Synthetic DemoCo data only. Press Ctrl+C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping console server.")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())