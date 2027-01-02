#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Provider-rate cost estimation for EvidenceGate cost_summary_v1 reports.

This is a reconciliation aid, not a billing ledger and not a provider invoice.
It multiplies reported token counts by an explicit, versioned provider rate
card, labels peak/off-peak from the provider's published window, and keeps the
invoice comparison pending until an actual invoice amount is supplied with
``--invoice-cny``. An invoice is recorded as a reviewed delta, never as a
silent rewrite of the estimate.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_RATE_CARD = ROOT / "console" / "rate_cards" / "qianfan_deepseek_v4_pro_cny.json"


class CostReconcileError(ValueError):
    pass


def parse_iso(value: str) -> datetime:
    text = str(value or "").strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise CostReconcileError(f"Invalid ISO timestamp: {value!r}") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def find_cost_summary(payload: Any) -> dict[str, Any]:
    if isinstance(payload, dict):
        if payload.get("schema_version") == "cost_summary_v1":
            return payload
        nested = payload.get("cost_summary")
        if isinstance(nested, dict) and nested.get("schema_version") == "cost_summary_v1":
            return nested
        for value in payload.values():
            if isinstance(value, (dict, list)):
                found = _find_cost_summary_or_none(value)
                if found is not None:
                    return found
    elif isinstance(payload, list):
        for item in payload:
            if isinstance(item, (dict, list)):
                found = _find_cost_summary_or_none(item)
                if found is not None:
                    return found
    raise CostReconcileError("No cost_summary_v1 object was found in the report.")


def _find_cost_summary_or_none(payload: Any) -> dict[str, Any] | None:
    try:
        return find_cost_summary(payload)
    except CostReconcileError:
        return None


def _minutes(value: str) -> int:
    try:
        hours, minutes = str(value).split(":", 1)
        return int(hours) * 60 + int(minutes)
    except (TypeError, ValueError) as exc:
        raise CostReconcileError(f"Invalid HH:MM value in rate card: {value!r}") from exc


def rate_period(observed_at: datetime, rate_card: dict[str, Any]) -> str:
    window = rate_card.get("peak_window") or {}
    offset_hours = int(window.get("timezone_offset_hours", 8))
    local = observed_at.astimezone(timezone(timedelta(hours=offset_hours)))
    current = local.hour * 60 + local.minute
    start = _minutes(window.get("start", "08:00"))
    end = _minutes(window.get("end", "22:00"))
    if start <= end:
        return "peak" if start <= current < end else "off_peak"
    return "peak" if current >= start or current < end else "off_peak"


def _token(summary: dict[str, Any], key: str) -> int:
    value = summary.get(key)
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise CostReconcileError(f"cost_summary field {key!r} is missing or not a non-negative integer.")
    return value


def estimate_cost(
    cost_summary: dict[str, Any],
    observed_at: datetime,
    rate_card: dict[str, Any],
    *,
    fx_cny_per_usd: float | None = 7.2,
    model_override: str | None = None,
    invoice_cny: float | None = None,
    invoice_reference: str | None = None,
) -> dict[str, Any]:
    if not isinstance(fx_cny_per_usd, (int, float)) or fx_cny_per_usd <= 0:
        raise CostReconcileError("fx_cny_per_usd must be a positive number when supplied.")
    if invoice_cny is not None:
        if isinstance(invoice_cny, bool) or not isinstance(invoice_cny, (int, float)) or invoice_cny < 0:
            raise CostReconcileError("invoice_cny must be a non-negative number when supplied.")
    input_tokens = _token(cost_summary, "input_tokens")
    output_tokens = _token(cost_summary, "output_tokens")
    reasoning_tokens = _token(cost_summary, "reasoning_tokens")
    cache_read = cost_summary.get("cache_read_input_tokens")
    cache_hit = cache_read if isinstance(cache_read, int) and not isinstance(cache_read, bool) and cache_read >= 0 else 0
    if cache_hit > input_tokens:
        raise CostReconcileError("cache_read_input_tokens exceeds input_tokens; check the report's token accounting.")
    uncached_input = input_tokens - cache_hit
    billable_output = output_tokens + reasoning_tokens
    period = rate_period(observed_at, rate_card)
    rates = (rate_card.get("rates") or {}).get(period)
    if not isinstance(rates, dict):
        raise CostReconcileError(f"Rate card has no rates for period {period!r}.")
    input_rate = float(rates["input_uncached"])
    cache_rate = float(rates["input_cache_hit"])
    output_rate = float(rates["output"])
    estimated_cny = (
        uncached_input * input_rate
        + cache_hit * cache_rate
        + billable_output * output_rate
    ) / 1_000_000.0
    period_label = f"{period} ({rate_card.get('peak_window', {}).get('start', '08:00')}-{rate_card.get('peak_window', {}).get('end', '22:00')} {rate_card.get('peak_window', {}).get('timezone_label', 'Asia/Shanghai')})"
    return {
        "schema_version": "cost_reconciliation_v1",
        "provider": rate_card.get("provider"),
        "model": model_override or cost_summary.get("model") or rate_card.get("model"),
        "model_in_summary": cost_summary.get("model"),
        "provider_model_version": rate_card.get("provider_model_version"),
        "observed_at_utc": observed_at.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
        "rate_period": period,
        "rate_period_label": period_label,
        "currency": rate_card.get("currency", "CNY"),
        "rate_card_source_url": rate_card.get("source_url"),
        "rate_card_source_updated": rate_card.get("source_updated"),
        "inputs": {
            "input_tokens": input_tokens,
            "cache_read_input_tokens": cache_hit,
            "uncached_input_tokens": uncached_input,
            "output_tokens": output_tokens,
            "reasoning_tokens": reasoning_tokens,
            "billable_output_tokens": billable_output,
            "tokens_reported": cost_summary.get("usage_reported"),
        },
        "rates_cny_per_million_tokens": {
            "input_uncached": input_rate,
            "input_cache_hit": cache_rate,
            "output": output_rate,
        },
        "estimated_cost_cny": round(estimated_cny, 10),
        "summary_cost_usd": cost_summary.get("cost_usd"),
        "provider_reported_cost_usd": cost_summary.get("provider_reported_cost_usd"),
        "estimated_cost_usd_indicative": round(estimated_cny / fx_cny_per_usd, 10) if fx_cny_per_usd else None,
        "fx_cny_per_usd_assumption": fx_cny_per_usd,
        "invoice_reconciliation": _invoice_reconciliation(estimated_cny, invoice_cny, invoice_reference),
        "accounting_assumptions": list(rate_card.get("accounting_assumptions") or []),
    }


def _invoice_reconciliation(
    estimated_cny: float,
    invoice_cny: float | None,
    invoice_reference: str | None,
) -> dict[str, Any]:
    if invoice_cny is None:
        return {
            "status": "pending_provider_invoice",
            "provider_invoice_amount_cny": None,
            "provider_invoice_delta_cny": None,
            "provider_invoice_reference": None,
            "requires_owner_review": True,
            "note": "Enter the actual provider bill and compare against estimated_cost_cny; do not treat the estimate as an invoice.",
        }
    return {
        "status": "provider_invoice_recorded",
        "provider_invoice_amount_cny": round(float(invoice_cny), 10),
        "provider_invoice_delta_cny": round(float(invoice_cny) - estimated_cny, 10),
        "provider_invoice_reference": (invoice_reference or "").strip() or None,
        "requires_owner_review": True,
        "note": "Invoice amount recorded next to the estimate; the owner must review the delta and the rate assumptions before closing the cost gate.",
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", help="Path to a JSON report containing a cost_summary_v1 object")
    parser.add_argument("--rate-card", default=str(DEFAULT_RATE_CARD), help="Path to a provider_rate_card_v1 JSON file")
    parser.add_argument("--at", default="", help="UTC/offset ISO time of the run; defaults to report.generated_at_utc")
    parser.add_argument("--model", default="", help="Override model label when a historical report only recorded 'gateway'")
    parser.add_argument("--fx-cny-per-usd", type=float, default=7.2, help="Indicative FX assumption for the USD view (default: 7.2)")
    parser.add_argument("--invoice-cny", type=float, default=None, help="Actual provider invoice/bill amount in CNY, when available")
    parser.add_argument("--invoice-ref", default="", help="Short invoice or bill reference to record beside the amount")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        report = json.loads(Path(args.report).read_text(encoding="utf-8"))
        rate_card = json.loads(Path(args.rate_card).read_text(encoding="utf-8"))
        cost_summary = find_cost_summary(report)
        at_text = args.at or (report.get("generated_at_utc") if isinstance(report, dict) else None)
        if not at_text:
            raise CostReconcileError("Provide --at because the report has no generated_at_utc field.")
        result = estimate_cost(
            cost_summary,
            parse_iso(str(at_text)),
            rate_card,
            fx_cny_per_usd=args.fx_cny_per_usd,
            model_override=args.model or None,
            invoice_cny=args.invoice_cny,
            invoice_reference=args.invoice_ref or None,
        )
    except (OSError, json.JSONDecodeError, CostReconcileError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
