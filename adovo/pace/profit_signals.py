"""Closed-loop POAS profit signals using the canonical order-accounting kernel."""
from __future__ import annotations

import csv
import hashlib
import io
from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping, Optional, Sequence

from ..schemas import SCHEMA_PROFIT_SIGNAL_EXPORT, assert_same_currency, canonical_sha256, format_major, make_id, minor_to_major, utc_now_iso
from ..store import PaceStore
from ..verdicts import aggregate_checks
from .mandate import load_mandate_for_planning
from .order_accounting import build_order_accounting, parse_utc

LOSS_POLICIES = ("clamp_zero", "exclude")


def _sha256_norm(value: str) -> str:
    cleaned = (value or "").strip().lower()
    if not cleaned:
        return ""
    if len(cleaned) == 64 and all(c in "0123456789abcdef" for c in cleaned):
        return cleaned
    return hashlib.sha256(cleaned.encode("utf-8")).hexdigest()


def export_profit_bidding_signals(
    store: PaceStore,
    *,
    storefront_orders: Sequence[Mapping[str, Any]],
    as_of_date: Optional[str] = None,
    mandate_id: Optional[str] = None,
    new_customers_only: bool = True,
    loss_order_policy: str = "clamp_zero",
    conversion_name: str = "Adovo_Verified_Gross_Profit",
) -> Dict[str, Any]:
    policy = (loss_order_policy or "clamp_zero").strip().lower()
    if policy not in LOSS_POLICIES:
        raise ValueError("loss_order_policy must be one of %s" % ", ".join(LOSS_POLICIES))
    mandate = load_mandate_for_planning(store, mandate_id)
    curr = assert_same_currency(
        [mandate["currency"]] + [str(o.get("currency") or mandate["currency"]) for o in storefront_orders],
        "profit_signal_export",
    )
    maturation_days = int(mandate["targets"]["maturation_window_days"])
    as_of = parse_utc(as_of_date) if as_of_date else datetime.now(timezone.utc)
    views = build_order_accounting(
        storefront_orders,
        as_of=as_of,
        maturation_days=maturation_days,
        default_cogs_bps=int(mandate["storefront"]["default_cogs_bps"]),
        default_shipping_minor=int(mandate["storefront"]["default_shipping_minor"]),
        payment_fee_bps=int(mandate["storefront"]["payment_fee_bps"]),
    )
    meta_capi_events: List[Dict[str, Any]] = []
    google_offline_rows: List[Dict[str, Any]] = []
    excluded_maturing: List[str] = []
    excluded_non_qualifying: List[Dict[str, Any]] = []
    total_net_cash_minor = 0
    total_exported_profit_minor = 0

    for view in views:
        order = view["order"]
        oid = view["order_id"]
        if not view["eligible"]:
            excluded_non_qualifying.append({"order_id": oid, "reason": view["exclusion_reason"]})
            continue
        if view["maturity_state"] != "MATURED":
            excluded_maturing.append(oid)
            continue
        blocking = [item["code"] for item in view["issues"] if item["code"] not in ("duplicate_balance_transaction",)]
        if blocking:
            excluded_non_qualifying.append({"order_id": oid, "reason": "reconciliation_required", "issue_codes": sorted(set(blocking))})
            continue
        first = view["is_first_order"]
        if new_customers_only and first is None:
            excluded_non_qualifying.append({"order_id": oid, "reason": "unknown_first_order"})
            continue
        if new_customers_only and first is False:
            excluded_non_qualifying.append({"order_id": oid, "reason": "repeat_order_excluded"})
            continue
        if view["net_cash_minor"] <= 0:
            excluded_non_qualifying.append({"order_id": oid, "reason": "fully_refunded_or_chargeback"})
            continue
        raw_profit_minor = view["contribution_minor"]
        if raw_profit_minor <= 0 and policy == "exclude":
            excluded_non_qualifying.append({"order_id": oid, "reason": "non_positive_profit_excluded"})
            continue
        exported_profit_minor = max(0, raw_profit_minor)
        total_net_cash_minor += view["net_cash_minor"]
        total_exported_profit_minor += exported_profit_minor
        ordered_at = view["ordered_at"]
        ord_dt = parse_utc(ordered_at)
        event_id = "adovo_poas_%s" % canonical_sha256({
            "merchant_id": order.get("merchant_id", "default"),
            "storefront_platform": order.get("storefront_platform", "unknown"),
            "order_id": oid,
            "ordered_at": ordered_at,
        })[:16]
        email_hash = _sha256_norm(str(order.get("customer_email_sha256") or order.get("customer_email") or ""))
        phone_hash = _sha256_norm(str(order.get("customer_phone_sha256") or order.get("customer_phone") or ""))
        value_major = minor_to_major(exported_profit_minor, curr)
        platform_order_id = "%s/%s/%s" % (order.get("merchant_id") or "default", order.get("storefront_platform") or "unknown", oid)
        if len(platform_order_id) > 255 or any(ord(char) < 32 for char in platform_order_id):
            raise ValueError("platform order identity is outside the supported export range")
        meta_capi_events.append({
            "event_name": "Purchase",
            "event_time": int(ord_dt.timestamp()),
            "event_id": event_id,
            "action_source": "website",
            "user_data": {"em": [email_hash] if email_hash else [], "ph": [phone_hash] if phone_hash else [], "fbc": str(order.get("fbclid") or "") or None},
            "custom_data": {
                "currency": curr,
                "value": value_major,
                "adovo_verified_profit_minor": exported_profit_minor,
                "adovo_raw_profit_minor": raw_profit_minor,
                "adovo_net_cash_minor": view["net_cash_minor"],
                "order_id": oid,
                "merchant_id": str(order.get("merchant_id") or "default"),
                "storefront_platform": str(order.get("storefront_platform") or "unknown"),
                "order_key": platform_order_id,
                "is_new_customer": first,
            },
        })
        google_offline_rows.append({
            "Conversion Name": conversion_name,
            "Conversion Time": ord_dt.strftime("%Y-%m-%d %H:%M:%S+00:00"),
            "Conversion Value": format_major(exported_profit_minor, curr),
            "Conversion Currency": curr,
            "Order ID": platform_order_id,
            "Google Click ID": str(order.get("gclid") or ""),
            "Hashed Email": email_hash,
            "Adovo Profit Minor": str(exported_profit_minor),
        })

    buf = io.StringIO()
    cols = ["Conversion Name", "Conversion Time", "Conversion Value", "Conversion Currency", "Order ID", "Google Click ID", "Hashed Email", "Adovo Profit Minor"]
    writer = csv.DictWriter(buf, fieldnames=cols)
    writer.writeheader()
    writer.writerows(google_offline_rows)
    export_id = make_id("psg")
    verdict = aggregate_checks(warnings=1 if excluded_maturing or excluded_non_qualifying else 0, unchecked=1 if not meta_capi_events else 0)
    doc = {
        "schema": SCHEMA_PROFIT_SIGNAL_EXPORT,
        "export_id": export_id,
        "currency": curr,
        "maturation_window_days": maturation_days,
        "new_customers_only": new_customers_only,
        "loss_order_policy": policy,
        "exported_orders": len(meta_capi_events),
        "excluded_maturing_orders": sorted(set(excluded_maturing)),
        "excluded_non_qualifying": excluded_non_qualifying,
        "total_net_cash_minor": total_net_cash_minor,
        "total_exported_profit_minor": total_exported_profit_minor,
        "meta_capi_events": meta_capi_events,
        "google_offline_rows": google_offline_rows,
        "google_offline_csv": buf.getvalue(),
        "bidding_note": "Only mature, reconciled orders enter exports; platform non-negative values stay separate from raw contribution losses.",
        "verdict": verdict,
        "created_at": utc_now_iso(),
    }
    doc["export_fingerprint"] = canonical_sha256({
        "currency": curr,
        "event_ids": [event["event_id"] for event in meta_capi_events],
        "exported_count": len(meta_capi_events),
        "total_exported_profit_minor": total_exported_profit_minor,
        "excluded_maturing": doc["excluded_maturing_orders"],
        "excluded_non_qualifying": excluded_non_qualifying,
    })
    store.save_artifact("exports", export_id, doc)
    store.append_event("profit_signals.exported", {"export_id": export_id, "exported_orders": len(meta_capi_events)})
    return doc
