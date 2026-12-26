"""AttributionLedger (adovo.attribution-ledger/1): 3-tier separated storefront net-profit reconciliation."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping, Optional, Sequence

from ..schemas import (
    SCHEMA_ATTRIBUTION_LEDGER,
    assert_same_currency,
    make_id,
    require_minor_int,
    utc_now_iso,
)
from ..store import PaceStore
from .mandate import load_mandate_for_planning
from .order_identity import merge_business_records


def _parse_arm_from_utm(utm_content: str) -> tuple[str, str]:
    """Decode ``adovo__<chain_id>__<pain_id>__<arm_id>``; return ('unattributed', 'unattributed') otherwise."""
    parts = (utm_content or "").strip().split("__")
    if len(parts) >= 4 and parts[0] == "adovo":
        return parts[2], parts[3]
    return "unattributed", "unattributed"


def _parse_utc_dt(value: str) -> datetime:
    dt = datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def reconcile_three_tier_ledger(
    store: PaceStore,
    *,
    plan_id: str,
    platform_rows: Sequence[Mapping[str, Any]],
    observed_sessions: Sequence[Mapping[str, Any]],
    storefront_orders: Sequence[Mapping[str, Any]],
    as_of_date: Optional[str] = None,
    mandate_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Build strictly separated Tier 1 (Platform), Tier 2 (Storefront Behavior), Tier 3 (Verified Net Profit) ledger."""
    mandate = load_mandate_for_planning(store, mandate_id)
    plan = store.load_artifact("plans", plan_id)
    curr = assert_same_currency(
        [mandate["currency"]]
        + [str(r.get("currency") or mandate["currency"]) for r in platform_rows]
        + [str(o.get("currency") or mandate["currency"]) for o in storefront_orders],
        "attribution_ledger",
    )

    cogs_bps = int(mandate["storefront"]["default_cogs_bps"])
    default_ship = int(mandate["storefront"]["default_shipping_minor"])
    fee_bps = int(mandate["storefront"]["payment_fee_bps"])
    maturation_days = int(mandate["targets"]["maturation_window_days"])
    as_of = _parse_utc_dt(as_of_date) if as_of_date else datetime.now(timezone.utc)

    arm_to_pain = {arm["arm_id"]: arm["pain_node_id"] for arm in plan["arms"]}
    arm_to_strategies = {arm["arm_id"]: list(arm.get("strategy_ids") or []) for arm in plan["arms"]}
    buckets: Dict[str, Dict[str, Any]] = {}

    def _bucket(arm_id: str, pain_id: str, channel: str) -> Dict[str, Any]:
        key = "%s|%s|%s" % (channel, pain_id, arm_id)
        if key not in buckets:
            buckets[key] = {
                "channel": channel,
                "pain_node_id": pain_id,
                "arm_id": arm_id,
                "strategy_ids": list(arm_to_strategies.get(arm_id, [])),
                "tier1_platform": {
                    "spend_minor": 0,
                    "impressions": 0,
                    "clicks": 0,
                    "platform_click_conversions": 0,
                    "platform_view_conversions": 0,
                    "platform_claimed_revenue_minor": 0,
                },
                "tier2_observed": {
                    "sessions": 0,
                    "add_to_cart": 0,
                    "initiated_checkout": 0,
                    "post_purchase_survey_mentions": 0,
                },
                "tier3_verified": {
                    "settled_orders": 0,
                    "verified_new_customers": 0,
                    "repeat_orders": 0,
                    "unclassified_customer_orders": 0,
                    "maturing_new_customer_orders": 0,
                    "mature_verified_net_cash_minor": 0,
                    "refund_and_chargeback_minor": 0,
                    "verified_net_cash_minor": 0,
                    "verified_new_customer_net_cash_minor": 0,
                    "verified_gross_profit_minor": 0,
                    "maturing_orders": 0,
                    "cohort_state": "MATURED",
                    "verified_nc_cac_minor": None,
                    "verified_nc_roas": None,
                    "verified_poas": None,
                },
            }
        return buckets[key]

    # Tier 1: Platform self-reported
    for row in platform_rows:
        arm_id = str(row.get("arm_id") or "unattributed")
        pain_id = str(row.get("pain_node_id") or arm_to_pain.get(arm_id, "unattributed"))
        ch = str(row.get("channel") or plan["channel"]).lower()
        b = _bucket(arm_id, pain_id, ch)["tier1_platform"]
        b["spend_minor"] += require_minor_int(int(row.get("spend_minor") or 0), "platform.spend_minor")
        b["impressions"] += int(row.get("impressions") or 0)
        b["clicks"] += int(row.get("clicks") or 0)
        b["platform_click_conversions"] += int(row.get("click_conversions") or 0)
        b["platform_view_conversions"] += int(row.get("view_conversions") or 0)
        b["platform_claimed_revenue_minor"] += require_minor_int(
            int(row.get("claimed_revenue_minor") or 0), "platform.claimed_revenue_minor"
        )

    # Tier 2: First-party storefront funnel behavior & zero-party survey
    for sess in observed_sessions:
        utm_pain, utm_arm = _parse_arm_from_utm(str(sess.get("utm_content") or ""))
        arm_id = str(sess.get("arm_id") or utm_arm)
        pain_id = str(sess.get("pain_node_id") or arm_to_pain.get(arm_id, utm_pain))
        ch = str(sess.get("channel") or plan["channel"]).lower()
        b = _bucket(arm_id, pain_id, ch)["tier2_observed"]
        b["sessions"] += int(sess.get("sessions") or 0)
        b["add_to_cart"] += int(sess.get("add_to_cart") or 0)
        b["initiated_checkout"] += int(sess.get("initiated_checkout") or 0)
        b["post_purchase_survey_mentions"] += int(sess.get("survey_mentions") or 0)

    # Tier 3: Net settled storefront orders (deduplicated by merchant business identity before channel buckets)
    default_shop = str(mandate["storefront"].get("domain") or "default_store")
    prepared_orders: List[Dict[str, Any]] = []
    for order in storefront_orders:
        if bool(order.get("is_test")) or str(order.get("financial_status") or "paid").lower() in ("voided", "cancelled", "unpaid"):
            continue
        shop_scope = str(order.get("shop_domain") or order.get("storefront_domain") or order.get("store_id") or order.get("merchant_id") or default_shop)
        utm_pain, utm_arm = _parse_arm_from_utm(str(order.get("utm_content") or ""))
        arm_id = str(order.get("arm_id") or utm_arm)
        pain_id = str(order.get("pain_node_id") or arm_to_pain.get(arm_id, utm_pain))
        ch = str(order.get("channel") or plan["channel"]).lower()
        entry = dict(order)
        entry["_biz_shop"] = shop_scope
        entry["_biz_arm"] = arm_id
        entry["_biz_pain"] = pain_id
        entry["_biz_ch"] = ch
        prepared_orders.append(entry)

    merged_orders = merge_business_records(
        prepared_orders,
        business_key_fn=lambda r: (r["_biz_shop"], str(r.get("order_id") or r.get("source_record_id") or "")),
        explicit_numeric_fields=("gross_paid_minor", "refunded_minor", "chargeback_minor"),
        defaults={"gross_paid_minor": 0, "refunded_minor": 0, "chargeback_minor": 0},
        channel_fn=lambda r: r["_biz_ch"],
    )

    pending_reconciliation_orders: List[Dict[str, Any]] = []
    for base in merged_orders["pending_reconciliation"]:
        pending_reconciliation_orders.append({
            "business_key": base["business_key"],
            "conflict_fields": base["snapshot_conflict_fields"],
            "verdict": "UNPROVEN",
        })

    total_store_net_cash_minor = 0
    duplicate_order_count = merged_orders["same_channel_duplicates"]
    snapshot_discrepancy_count = 0
    cross_channel_claim_orders = 0

    for order in merged_orders["merged"]:
        gross = require_minor_int(int(order.get("gross_paid_minor") or 0), "order.gross_paid_minor")
        refund = require_minor_int(int(order.get("refunded_minor") or 0), "order.refunded_minor")
        chargeback = require_minor_int(int(order.get("chargeback_minor") or 0), "order.chargeback_minor")
        net_cash = max(0, gross - refund - chargeback)
        total_store_net_cash_minor += net_cash
        if order.get("snapshot_discrepancies"):
            snapshot_discrepancy_count += 1
        if len(order.get("claimed_channels") or []) > 1:
            cross_channel_claim_orders += 1

        utm_pain, utm_arm = _parse_arm_from_utm(str(order.get("utm_content") or ""))
        arm_id = str(order.get("_biz_arm") or utm_arm)
        pain_id = str(order.get("_biz_pain") or arm_to_pain.get(arm_id, utm_pain))
        ch = str(order.get("_biz_ch") or plan["channel"]).lower()

        b3 = _bucket(arm_id, pain_id, ch)["tier3_verified"]
        b3["refund_and_chargeback_minor"] += refund + chargeback

        mature = True
        if order.get("ordered_at"):
            ord_dt = _parse_utc_dt(str(order["ordered_at"]))
            mature = (as_of - ord_dt).days >= maturation_days
        if not mature:
            b3["maturing_orders"] += 1

        is_first: Optional[bool] = None
        if order.get("is_first_order") is not None:
            is_first = bool(order["is_first_order"])
        elif order.get("customer_order_number") is not None:
            is_first = int(order["customer_order_number"]) == 1
        elif isinstance(order.get("customer"), Mapping) and order["customer"].get("orders_count") is not None:
            is_first = int(order["customer"]["orders_count"]) == 1

        cogs = int(order["cogs_minor"]) if order.get("cogs_minor") is not None else int(round(net_cash * cogs_bps / 10000.0))
        ship = int(order["shipping_cost_minor"]) if order.get("shipping_cost_minor") is not None else default_ship
        fee = int(order["gateway_fee_minor"]) if order.get("gateway_fee_minor") is not None else int(round(gross * fee_bps / 10000.0))
        profit = net_cash - cogs - ship - fee

        if net_cash > 0:
            b3["settled_orders"] += 1
            b3["verified_net_cash_minor"] += net_cash
            if mature:
                b3["mature_verified_net_cash_minor"] += net_cash
        b3["verified_gross_profit_minor"] += profit

        if is_first is True:
            if mature:
                b3["verified_new_customers"] += 1
                b3["verified_new_customer_net_cash_minor"] += net_cash
            else:
                b3["maturing_new_customer_orders"] += 1
        elif is_first is False:
            b3["repeat_orders"] += 1
        else:
            b3["unclassified_customer_orders"] += 1

    # Compute derived unit-economics per bucket & Pain-level rollups
    total_spend_minor = 0
    total_new_customers = 0
    total_profit_minor = 0
    any_maturing = False
    pain_rollup: Dict[str, Dict[str, Any]] = {}

    for row in buckets.values():
        spend = row["tier1_platform"]["spend_minor"]
        b3 = row["tier3_verified"]
        new_cust = b3["verified_new_customers"]
        nc_cash = b3["verified_new_customer_net_cash_minor"]
        profit = b3["verified_gross_profit_minor"]
        if b3["maturing_orders"] > 0:
            b3["cohort_state"] = "MATURING"
            any_maturing = True
        if spend > 0:
            b3["verified_nc_roas"] = round(nc_cash / float(spend), 3)
            b3["verified_poas"] = round(profit / float(spend), 3)
        if new_cust > 0 and spend > 0:
            b3["verified_nc_cac_minor"] = int(round(spend / float(new_cust)))

        total_spend_minor += spend
        total_new_customers += new_cust
        total_profit_minor += profit

        pid = row["pain_node_id"]
        pr = pain_rollup.setdefault(
            pid,
            {"pain_node_id": pid, "spend_minor": 0, "verified_new_customers": 0, "verified_gross_profit_minor": 0},
        )
        pr["spend_minor"] += spend
        pr["verified_new_customers"] += new_cust
        pr["verified_gross_profit_minor"] += profit

    for pr in pain_rollup.values():
        pr["verified_nc_cac_minor"] = (
            int(round(pr["spend_minor"] / float(pr["verified_new_customers"])))
            if pr["verified_new_customers"] > 0 and pr["spend_minor"] > 0
            else None
        )
        pr["verified_poas"] = (
            round(pr["verified_gross_profit_minor"] / float(pr["spend_minor"]), 3)
            if pr["spend_minor"] > 0
            else None
        )

    ledger_id = make_id("ldg")
    lifecycle = "maturing" if any_maturing else "reconciled"
    ledger = {
        "schema": SCHEMA_ATTRIBUTION_LEDGER,
        "ledger_id": ledger_id,
        "plan_id": plan_id,
        "mandate_id": mandate["mandate_id"],
        "currency": curr,
        "cohort_state": "MATURING" if any_maturing else "MATURED",
        "summary": {
            "total_ad_spend_minor": total_spend_minor,
            "total_storefront_net_cash_minor": total_store_net_cash_minor,
            "total_verified_new_customers": total_new_customers,
            "total_verified_gross_profit_minor": total_profit_minor,
            "blended_nc_cac_minor": int(round(total_spend_minor / float(total_new_customers))) if total_new_customers > 0 else None,
            "blended_poas": round(total_profit_minor / float(total_spend_minor), 3) if total_spend_minor > 0 else None,
            "storefront_mer": round(total_store_net_cash_minor / float(total_spend_minor), 3) if total_spend_minor > 0 else None,
            "unclassified_customer_orders": sum(r["tier3_verified"]["unclassified_customer_orders"] for r in buckets.values()),
            "maturing_new_customer_orders": sum(r["tier3_verified"]["maturing_new_customer_orders"] for r in buckets.values()),
            "duplicate_order_rows_ignored": duplicate_order_count,
            "snapshot_discrepancy_orders": snapshot_discrepancy_count,
            "cross_channel_claim_orders": cross_channel_claim_orders,
            "pending_reconciliation_order_count": len(pending_reconciliation_orders),
            "order_totals_from_business_ledger": True,
        },
        "pending_reconciliation_orders": pending_reconciliation_orders,
        "verdict": "UNPROVEN" if pending_reconciliation_orders and not buckets else ("PASS_WITH_GAP" if (pending_reconciliation_orders or snapshot_discrepancy_count or cross_channel_claim_orders or any_maturing) else "PASS"),
        "rows": sorted(buckets.values(), key=lambda x: (x["pain_node_id"], x["arm_id"])),
        "by_pain": sorted(pain_rollup.values(), key=lambda x: x["pain_node_id"]),
        "created_at": utc_now_iso(),
    }
    store.save_artifact("ledgers", ledger_id, ledger)
    store.update_state(latest_ledger_id=ledger_id, lifecycle=lifecycle)
    store.append_event("attribution.reconciled", {"ledger_id": ledger_id, "cohort_state": ledger["cohort_state"]})
    return ledger
