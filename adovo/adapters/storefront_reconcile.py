"""Independent storefront order and payment settlement normalization."""
from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional, Sequence
from urllib.parse import parse_qs, urlparse

from ..money_parse import decimal_to_minor
from ..pace.order_accounting import deduplicate_orders
from ..schemas import SCHEMA_STOREFRONT_ORDER, SUPPORTED_STOREFRONTS, require_currency, require_minor_int


def _issue(code: str, detail: str, event_id: str = "") -> Dict[str, str]:
    row = {"code": code, "detail": detail}
    if event_id:
        row["event_id"] = event_id
    return row


def normalize_storefront_orders(
    raw_orders: Sequence[Mapping[str, Any]],
    *,
    platform: str = "shopify",
    default_currency: str = "USD",
    gateway_settlements: Optional[Mapping[str, Any]] = None,
) -> List[Dict[str, Any]]:
    """Normalize orders, deduplicate stable identities and quarantine unmatched settlement events."""
    sf = platform.strip().lower()
    if sf not in SUPPORTED_STOREFRONTS:
        raise ValueError("unsupported storefront platform %r" % platform)
    fallback_curr = require_currency(default_currency)
    settlements = gateway_settlements or {}
    batch_issues = [dict(item) for item in settlements.get("__unmatched__", [])]
    used_settlements = set()
    normalized: List[Dict[str, Any]] = []

    for raw in raw_orders:
        order_id = str(raw.get("order_id") or raw.get("id") or raw.get("name") or "")
        if not order_id:
            raise ValueError("storefront order missing order_id/id")
        curr = require_currency(raw.get("currency") or fallback_curr)
        landing_site = str(raw.get("landing_site") or raw.get("landing_url") or "")
        query = parse_qs(urlparse(landing_site).query)
        note_attrs = {
            str(item.get("name") or ""): str(item.get("value") or "")
            for item in (raw.get("note_attributes") or [])
            if isinstance(item, dict)
        }
        utm_content = str(raw.get("utm_content") or "") or query.get("utm_content", [""])[0] or note_attrs.get("utm_content", "")
        utm_source = (
            str(raw.get("utm_source") or "") or query.get("utm_source", [""])[0] or note_attrs.get("utm_source", "")
        ).lower()
        channel = str(raw.get("channel") or "")
        if not channel:
            if utm_source in ("facebook", "ig", "instagram", "meta") or "fbclid" in query or "fbclid" in note_attrs:
                channel = "meta"
            elif utm_source in ("google", "adwords", "pmax") or "gclid" in query or "gclid" in note_attrs:
                channel = "google"
            elif utm_source in ("tiktok", "tt") or "ttclid" in query or "ttclid" in note_attrs:
                channel = "tiktok"
            else:
                channel = "direct_or_organic"

        if "gross_paid_minor" in raw:
            gross_minor = require_minor_int(int(raw["gross_paid_minor"]), "gross_paid_minor")
        else:
            gross_minor = require_minor_int(decimal_to_minor(raw.get("total_price")), "gross_paid_minor")

        merchant_id = str(raw.get("merchant_id") or "")
        settlement_key = "%s\x1f%s" % (merchant_id, order_id) if merchant_id else order_id
        settle = settlements.get(settlement_key) or {}
        issues: List[Dict[str, str]] = []
        settlement_currency = str(settle.get("currency") or curr).upper()
        currency_matches = not settle or settlement_currency == curr
        if settle:
            used_settlements.add(settlement_key)
        if not currency_matches:
            issues.append(_issue(
                "settlement_currency_conflict",
                "Settlement currency %s does not match order currency %s; amounts remain unapplied." % (settlement_currency, curr),
            ))
        source = settle if currency_matches else {}
        refund_minor = require_minor_int(
            int(source["refunded_minor"]) if "refunded_minor" in source else int(raw.get("refunded_minor") or 0),
            "refunded_minor",
        )
        chargeback_minor = require_minor_int(
            int(source["chargeback_minor"]) if "chargeback_minor" in source else int(raw.get("chargeback_minor") or 0),
            "chargeback_minor",
        )
        gateway_fee_minor = (
            require_minor_int(int(source["fee_minor"]), "fee_minor")
            if "fee_minor" in source
            else (int(raw["gateway_fee_minor"]) if raw.get("gateway_fee_minor") is not None else None)
        )
        issues.extend(dict(item) for item in settle.get("issues") or [])

        cust = raw.get("customer") if isinstance(raw.get("customer"), dict) else {}
        raw_order_number = raw.get("customer_order_number", cust.get("orders_count"))
        orders_count = int(raw_order_number) if raw_order_number is not None and str(raw_order_number).strip() else None
        if "is_first_order" in raw:
            first_order = raw.get("is_first_order")
        elif orders_count is None:
            first_order = None
        else:
            first_order = orders_count == 1
        normalized.append({
            "schema": SCHEMA_STOREFRONT_ORDER,
            "merchant_id": merchant_id or "default",
            "storefront_platform": sf,
            "order_id": order_id,
            "currency": curr,
            "financial_status": str(raw.get("financial_status") or "unknown").lower(),
            "is_test": bool(raw.get("test") or raw.get("is_test", False)),
            "is_first_order": first_order,
            "customer_order_number": orders_count,
            "channel": channel,
            "utm_content": utm_content,
            "gross_paid_minor": gross_minor,
            "refunded_minor": refund_minor,
            "chargeback_minor": chargeback_minor,
            "pending_refund_minor": int(source.get("pending_refund_minor") or 0),
            "pending_dispute_minor": int(source.get("pending_dispute_minor") or 0),
            "gateway_fee_minor": gateway_fee_minor,
            "cogs_minor": int(raw["cogs_minor"]) if raw.get("cogs_minor") is not None else None,
            "shipping_cost_minor": int(raw["shipping_cost_minor"]) if raw.get("shipping_cost_minor") is not None else None,
            "ordered_at": str(raw.get("ordered_at") or raw.get("created_at") or ""),
            "updated_at": str(raw.get("updated_at") or ""),
            "settlement_issues": issues,
            "settlement_batch_issues": batch_issues,
            "_settlement_updated_at": str(settle.get("updated_at") or ""),
            "_settlement_status_rank": int(settle.get("status_rank") or 0),
        })

    for order_id, settle in settlements.items():
        if order_id == "__unmatched__" or order_id in used_settlements:
            continue
        amount = int(settle.get("refunded_minor") or 0) + int(settle.get("chargeback_minor") or 0) + int(settle.get("pending_refund_minor") or 0) + int(settle.get("pending_dispute_minor") or 0)
        batch_issues.append(_issue(
            "unmatched_settlement",
            "Gateway reference %s has no matching storefront order; %d minor units remain unallocated." % (order_id, amount),
        ))
    for order in normalized:
        order["settlement_batch_issues"] = batch_issues
    return deduplicate_orders(normalized)
