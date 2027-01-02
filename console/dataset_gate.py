#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Operator CLI for the EvidenceGate encrypted dataset gate.

Examples (all run from the repository root; data lives outside the checkout in
production):

  python console/dataset_gate.py encrypt-dataset --source datasets/public_synthetic_7/claims.json --dataset-id public_synthetic_approved --replace
  python console/dataset_gate.py issue-key --dataset-id public_synthetic_approved --subject dev.contractor --role developer --ttl-days 7
  python console/dataset_gate.py fetch --dataset-id public_synthetic_approved --claim-id PUB-SYN-001 --access-key-stdin --fields claim_id,title,description,amount_cny
  python console/dataset_gate.py reissue-key --access-key-stdin --ttl-days 7
  python console/dataset_gate.py rotate-key --dataset-id public_synthetic_approved
  python console/dataset_gate.py verify-dataset --dataset-id public_synthetic_approved
  python console/dataset_gate.py list-grants --dataset-id public_synthetic_approved
  python console/dataset_gate.py revoke-key --grant-id grt_...

``--access-key-stdin`` reads the key from the first stdin line and is preferred
for automation: keys should not appear in shell history or logs. Issued keys
are printed once and only their hashes enter the grant registry or audit log.
The custodian must keep the raw token in a protected secret store outside the
repository; never commit it or paste it into logs.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from evidence_gate import dataset_gate  # noqa: E402
from evidence_gate.env import load_project_env  # noqa: E402


def _print_json(value: object) -> None:
    print(json.dumps(value, ensure_ascii=False, indent=2))


def _read_access_key(args: argparse.Namespace) -> str:
    if getattr(args, "access_key_stdin", False):
        key = sys.stdin.readline().strip()
        if not key:
            raise dataset_gate.DatasetGateError("KEY_REQUIRED", "No access key received on stdin.")
        return key
    key = getattr(args, "access_key", None)
    if not key:
        raise dataset_gate.DatasetGateError("KEY_REQUIRED", "Supply --access-key or --access-key-stdin.")
    return key.strip()


def _add_access_key_args(parser: argparse.ArgumentParser) -> None:
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--access-key", help="Short-lived access key (visible in shell history; prefer --access-key-stdin)")
    group.add_argument("--access-key-stdin", action="store_true", help="Read the access key from the first stdin line")


def _build_gate(args: argparse.Namespace) -> dataset_gate.DatasetGate:
    return dataset_gate.DatasetGate(data_dir=args.data_dir)


def cmd_encrypt_dataset(args: argparse.Namespace) -> int:
    result = _build_gate(args).encrypt_dataset(
        Path(args.source),
        args.dataset_id,
        replace=args.replace,
    )
    _print_json(result)
    return 0


def cmd_verify_dataset(args: argparse.Namespace) -> int:
    _print_json(_build_gate(args).verify_dataset(args.dataset_id))
    return 0


def cmd_rotate_key(args: argparse.Namespace) -> int:
    _print_json(_build_gate(args).rotate_dataset_key(args.dataset_id))
    return 0


def cmd_issue_key(args: argparse.Namespace) -> int:
    result = _build_gate(args).issue_key(
        args.dataset_id,
        args.subject,
        args.role,
        ttl_days=args.ttl_days,
    )
    _print_json(result)
    return 0


def cmd_reissue_key(args: argparse.Namespace) -> int:
    old_key = _read_access_key(args)
    result = _build_gate(args).reissue_key(old_key, ttl_days=args.ttl_days)
    _print_json(result)
    return 0


def cmd_revoke_key(args: argparse.Namespace) -> int:
    _print_json(_build_gate(args).revoke_key(args.grant_id))
    return 0


def cmd_list_grants(args: argparse.Namespace) -> int:
    _print_json(_build_gate(args).list_grants(args.dataset_id))
    return 0


def cmd_fetch(args: argparse.Namespace) -> int:
    key = _read_access_key(args)
    fields = None
    if args.fields:
        fields = [part.strip() for part in args.fields.split(",") if part.strip()]
    result = _build_gate(args).fetch_claim(
        key,
        args.dataset_id,
        args.claim_id,
        fields=fields,
    )
    _print_json(result)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="EvidenceGate encrypted dataset gate CLI")
    parser.add_argument(
        "--data-dir",
        default=None,
        help="Gate data directory (default: EVIDENCEGATE_DATA_DIR/dataset_gate or <repo>/.tmp/console_data/dataset_gate)",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("encrypt-dataset", help="Encrypt a claims JSON file into an envelope vault")
    p.add_argument("--source", required=True)
    p.add_argument("--dataset-id", required=True)
    p.add_argument("--replace", action="store_true")
    p.set_defaults(func=cmd_encrypt_dataset)

    p = sub.add_parser("verify-dataset", help="Decrypt and verify a vault")
    p.add_argument("--dataset-id", required=True)
    p.set_defaults(func=cmd_verify_dataset)

    p = sub.add_parser("rotate-key", help="Re-encrypt the dataset under a fresh DEK")
    p.add_argument("--dataset-id", required=True)
    p.set_defaults(func=cmd_rotate_key)

    p = sub.add_parser("issue-key", help="Issue a short-lived access key for one dataset")
    p.add_argument("--dataset-id", required=True)
    p.add_argument("--subject", required=True)
    p.add_argument("--role", required=True, choices=list(dataset_gate.ALLOWED_ROLES))
    p.add_argument("--ttl-days", type=int, default=dataset_gate.DEFAULT_TTL_DAYS)
    p.set_defaults(func=cmd_issue_key)

    p = sub.add_parser("reissue-key", help="Replace an expired or current key; the old key stops working")
    _add_access_key_args(p)
    p.add_argument("--ttl-days", type=int, default=dataset_gate.DEFAULT_TTL_DAYS)
    p.set_defaults(func=cmd_reissue_key)

    p = sub.add_parser("revoke-key", help="Revoke a grant immediately")
    p.add_argument("--grant-id", required=True)
    p.set_defaults(func=cmd_revoke_key)

    p = sub.add_parser("list-grants", help="List grants without token hashes")
    p.add_argument("--dataset-id")
    p.set_defaults(func=cmd_list_grants)

    p = sub.add_parser("fetch", help="Fetch one field-whitelisted claim slice")
    p.add_argument("--dataset-id", required=True)
    p.add_argument("--claim-id", required=True)
    p.add_argument("--fields", help="Comma-separated allowlisted fields (default: all allowed claim fields)")
    _add_access_key_args(p)
    p.set_defaults(func=cmd_fetch)
    return parser


def main(argv: list[str] | None = None) -> int:
    load_project_env()
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except dataset_gate.DatasetGateError as exc:
        print(json.dumps(exc.to_dict(), ensure_ascii=False, indent=2), file=sys.stderr)
        return 2


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())

