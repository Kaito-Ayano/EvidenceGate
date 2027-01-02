#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Operator CLI for the EvidenceGate console: users, ledger, backup and readiness.

Examples:
  python console/ops.py add-user --username a.reviewer --display-name "A. Reviewer" --role reviewer
  python console/ops.py list-users
  python console/ops.py verify-ledger --json
  python console/ops.py migrate-ledger
  python console/ops.py backup --out D:\\backups\\evidencegate\\2027-01-01
  python console/ops.py restore D:\\backups\\evidencegate\\2027-01-01 --yes
  python console/ops.py readiness --json
"""
from __future__ import annotations

import argparse
import getpass
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from evidence_gate import auth, human_decision, operations  # noqa: E402


def _read_password(args: argparse.Namespace) -> str:
    if getattr(args, "password_stdin", False):
        password = sys.stdin.readline().rstrip("\r\n")
        if not password:
            raise SystemExit("No password received on stdin.")
        return password
    first = getpass.getpass("Password (min 12 characters): ")
    second = getpass.getpass("Repeat password: ")
    if first != second:
        raise SystemExit("Passwords did not match.")
    return first


def _print_json(value: object) -> None:
    print(json.dumps(value, ensure_ascii=False, indent=2))


def cmd_add_user(args: argparse.Namespace) -> int:
    password = _read_password(args)
    user = auth.add_user(args.username, args.display_name, args.role, password)
    print(f"Created user {user['username']} ({user['display_name']}) with role {user['role']}.")
    return 0


def cmd_set_password(args: argparse.Namespace) -> int:
    password = _read_password(args)
    user = auth.set_user_password(args.username, password)
    print(f"Password updated for {user['username']}.")
    return 0


def cmd_list_users(args: argparse.Namespace) -> int:
    users = auth.list_users()
    if args.json:
        _print_json(users)
        return 0
    if not users:
        print("No users configured. Add one with: python console/ops.py add-user ...")
        return 0
    for user in users:
        state = "disabled" if user.get("disabled") else "enabled"
        print(f"{user['username']:<24} {user['role']:<9} {state:<9} {user['display_name']}")
    return 0


def cmd_verify_ledger(args: argparse.Namespace) -> int:
    report = human_decision.verify_decision_store()
    if args.json:
        _print_json(report)
    else:
        state = "OK" if report.get("ok") else "FAILED"
        print(f"Ledger integrity: {state}")
        print(f"Records: {report.get('records', 0)} | last sequence: {report.get('last_sequence', 0)}")
        print(f"Head hash: {report.get('head_hash') or '—'}")
        print(f"Key id: {report.get('key_id') or '—'}")
        for error in report.get("errors") or []:
            print(f"  - {error}")
    return 0 if report.get("ok") else 1


def cmd_migrate_ledger(args: argparse.Namespace) -> int:
    result = human_decision.migrate_legacy_store()
    if args.json:
        _print_json(result)
    else:
        print(f"Ledger migration complete: {result.get('migrated', 0)} record(s) sealed into v{human_decision.LEDGER_VERSION}.")
    return 0


def cmd_backup(args: argparse.Namespace) -> int:
    out = Path(args.out) if args.out else auth.data_dir() / "backups" / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    result = human_decision.create_backup(out)
    if args.json:
        _print_json(result)
    else:
        manifest = result["manifest"]
        print(f"Backup created: {result['backup_dir']}")
        print(f"Records: {manifest['record_count']} | head: {manifest['head_hash'] or '—'} | sha256: {manifest['sha256']}")
        aux = [row.get("name") for row in manifest.get("auxiliary_files", [])]
        print(f"Host state files: {', '.join(aux) if aux else 'none (ledger only)'}")
    return 0


def cmd_restore(args: argparse.Namespace) -> int:
    if not args.yes:
        print("Restore replaces the live human-decision ledger after verifying the backup. Re-run with --yes to confirm.")
        return 2
    result = human_decision.restore_backup(Path(args.backup_dir))
    if args.json:
        _print_json(result)
    else:
        print(f"Restored {result['records']} record(s) from {result['restored_from']}")
        print(f"Head hash: {result['head_hash'] or '—'}")
        aux = result.get("auxiliary_restored") or []
        if aux:
            print(f"Restored host state files: {', '.join(aux)}")
        if result.get("pre_restore_copy"):
            print(f"Pre-restore copy kept at: {result['pre_restore_copy']}")
        for name, copy_path in (result.get("pre_restore_copies") or {}).items():
            print(f"Pre-restore {name} kept at: {copy_path}")
    return 0


def cmd_readiness(args: argparse.Namespace) -> int:
    report = operations.readiness_report()
    if args.json:
        _print_json(report)
    else:
        print(f"EvidenceGate console readiness: {report['status']} ({report['mode']} mode)")
        for check in report["checks"]:
            mark = "OK" if check["ok"] else "FAIL"
            print(f"  [{mark}] {check['name']}: {check['detail']}")
    return 0 if report["ok"] else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="EvidenceGate console operations CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("add-user", help="Create a local console user")
    p.add_argument("--username", required=True)
    p.add_argument("--display-name", required=True)
    p.add_argument("--role", required=True, choices=list(auth.ROLES))
    p.add_argument("--password-stdin", action="store_true", help="Read password from the first stdin line (automation only)")
    p.set_defaults(func=cmd_add_user)

    p = sub.add_parser("set-password", help="Reset a user's password")
    p.add_argument("--username", required=True)
    p.add_argument("--password-stdin", action="store_true")
    p.set_defaults(func=cmd_set_password)

    p = sub.add_parser("list-users", help="List local console users")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_list_users)

    p = sub.add_parser("disable-user", help="Disable a user (sessions are rejected on next request)")
    p.add_argument("--username", required=True)
    p.set_defaults(func=lambda a: (print(auth.set_user_disabled(a.username, True)), 0)[1])

    p = sub.add_parser("enable-user", help="Re-enable a disabled user")
    p.add_argument("--username", required=True)
    p.set_defaults(func=lambda a: (print(auth.set_user_disabled(a.username, False)), 0)[1])

    p = sub.add_parser("verify-ledger", help="Verify the human-decision hash chain and HMAC tags")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_verify_ledger)

    p = sub.add_parser("migrate-ledger", help="Seal legacy v1 records into the signed hash chain")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_migrate_ledger)

    p = sub.add_parser("backup", help="Create a verified ledger backup")
    p.add_argument("--out", default="", help="Empty or new backup directory")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_backup)

    p = sub.add_parser("restore", help="Restore a verified ledger backup")
    p.add_argument("backup_dir")
    p.add_argument("--yes", action="store_true")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_restore)

    p = sub.add_parser("readiness", help="Run production-readiness checks")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_readiness)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except auth.AuthError as exc:
        print(f"Error [{exc.code}]: {exc.message}", file=sys.stderr)
        return 1
    except human_decision.DecisionError as exc:
        print(f"Error [{exc.code}]: {exc.message}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
