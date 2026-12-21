"""Independent storefront order & payment gateway net-settlement normalizer (adovo.storefront-order/1)."""
from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional, Sequence
from urllib.parse import parse_qs, urlparse

from ..schemas import (
    SCHEMA_STOREFRONT_ORDER,
    SUPPORTED_STOREFRONTS,
    require_currency,
    require_minor_int,
)


def normalize_storefront_orders(
    raw_orders: Sequence[Mapping[str, Any]],
    *,
    platform: str = "shopify",
    default_currency: str = "USD",
    gateway_settlements: Optional[Mapping[str, Mapping[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    """Normalize Shopify / Shopline / Shoplazza / WooCommerce orders and join Stripe/PayPal net settlements."""
    sf = platform.strip().lower()
    if sf not in SUPPORTED_STOREFRONTS:
        raise ValueError("unsupported storefront platform %r" % platform)
    fallback_curr = require_currency(default_currency)
    settlements = gateway_settlements or {}

    normalized: List[Dict[str, Any]] = []
    for raw in raw_orders:
        order_id = str(raw.get("order_id") or raw.get("id") or raw.get("name") or "")
        if not order_id:
            raise ValueError("storefront order missing order_id/id")
        curr = require_currency(raw.get("currency") or fallback_curr)

        # Extract UTM & Click-ID from landing_site or custom note_attributes (Shopify / Shopline standard)
        landing_site = str(raw.get("landing_site") or raw.get("landing_url") or "")
        query = parse_qs(urlparse(landing_site).query)
        note_attrs = {
            str(item.get("name") or ""): str(item.get("value") or "")
            for item in (raw.get("note_attributes") or [])
            if isinstance(item, dict)
        }
        utm_content = (
            str(raw.get("utm_content") or "")
            or query.get("utm_content", [""])[0]
            or note_attrs.get("utm_content", "")
        )
        utm_source = (
            str(raw.get("utm_source") or "")
            or query.get("utm_source", [""])[0]
            or note_attrs.get("utm_source", "")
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
            gross_minor = int(round(float(raw.get("total_price") or 0.0) * 100))

        settle = settlements.get(order_id) or {}
        refund_minor = require_minor_int(
            int(settle.get("refunded_minor") if "refunded_minor" in settle else (raw.get("refunded_minor") or 0)),
            "refunded_minor",
        )
        chargeback_minor = require_minor_int(
            int(settle.get("chargeback_minor") if "chargeback_minor" in settle else (raw.get("chargeback_minor") or 0)),
            "chargeback_minor",
        )
        gateway_fee_minor = (
            require_minor_int(int(settle["fee_minor"]), "fee_minor")
            if "fee_minor" in settle
            else (int(raw["gateway_fee_minor"]) if raw.get("gateway_fee_minor") is not None else None)
        )

        cust = raw.get("customer") if isinstance(raw.get("customer"), dict) else {}
        orders_count = int(raw.get("customer_order_number") or cust.get("orders_count") or 1)
        is_first_order = bool(raw["is_first_order"]) if "is_first_order" in raw else (orders_count == 1)

        normalized.append(
            {
                "schema": SCHEMA_STOREFRONT_ORDER,
                "storefront_platform": sf,
                "order_id": order_id,
                "currency": curr,
                "financial_status": str(raw.get("financial_status") or "paid").lower(),
                "is_test": bool(raw.get("test") or raw.get("is_test", False)),
                "is_first_order": is_first_order,
                "customer_order_number": orders_count,
                "channel": channel,
                "utm_content": utm_content,
                "gross_paid_minor": gross_minor,
                "refunded_minor": refund_minor,
                "chargeback_minor": chargeback_minor,
                "gateway_fee_minor": gateway_fee_minor,
                "cogs_minor": int(raw["cogs_minor"]) if raw.get("cogs_minor") is not None else None,
                "shipping_cost_minor": int(raw["shipping_cost_minor"]) if raw.get("shipping_cost_minor") is not None else None,
                "ordered_at": str(raw.get("ordered_at") or raw.get("created_at") or ""),
            }
        )
    return normalized
