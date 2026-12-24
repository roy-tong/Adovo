"""SignalAudit (adovo.signal-audit/1): 4-dimension cross-border tracking & storefront bleed audit."""
from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional, Sequence
from urllib.parse import parse_qs, urlparse

from ..schemas import (
    SCHEMA_SIGNAL_AUDIT,
    assert_same_currency,
    make_id,
    require_minor_int,
    utc_now_iso,
)
from ..store import PaceStore
from ..verdicts import aggregate_from_items

REQUIRED_TRACKING_PARAMS = ("utm_source", "utm_medium", "utm_campaign", "utm_content")
CLICK_ID_PARAMS = ("fbclid", "gclid", "ttclid", "twclid", "gdt_vid", "qz_gdt", "clickid")


def _extract_params(url: str) -> Dict[str, List[str]]:
    if not url:
        return {}
    parsed = urlparse(url)
    return parse_qs(parsed.query, keep_blank_values=False)


def run_signal_audit(
    store: PaceStore,
    *,
    currency: str,
    brand_terms: Sequence[str],
    url_traces: Sequence[Mapping[str, Any]],
    capi_events: Sequence[Mapping[str, Any]],
    ad_rows: Sequence[Mapping[str, Any]],
    storefront_orders: Sequence[Mapping[str, Any]],
    cogs_bps: int = 3200,
    default_shipping_minor: int = 600,
    payment_fee_bps: int = 290,
) -> Dict[str, Any]:
    """Deterministically audit cross-border ad spend vs storefront net cash & signal health."""
    currencies = [currency]
    currencies.extend(str(r.get("currency") or currency) for r in ad_rows)
    currencies.extend(str(o.get("currency") or currency) for o in storefront_orders)
    curr = assert_same_currency(currencies, "signal_audit")
    normalized_brands = tuple(t.strip().lower() for t in brand_terms if t and t.strip())

    findings: List[Dict[str, Any]] = []
    stop_loss_actions: List[Dict[str, Any]] = []

    # 1. Checkout & Redirect Parameter Survival (Shop Pay / PayPal / cross-subdomain drops)
    broken_pipe_spend_minor = 0
    trace_summaries: List[Dict[str, Any]] = []
    for trace in url_traces:
        ad_id = str(trace.get("ad_id") or "unknown")
        spend_minor = require_minor_int(int(trace.get("spend_minor") or 0), "trace.spend_minor")
        entry_url = str(trace.get("entry_url") or "")
        final_url = str(trace.get("final_checkout_url") or trace.get("final_url") or entry_url)
        entry_q = _extract_params(entry_url)
        final_q = _extract_params(final_url)

        missing_utms = [p for p in REQUIRED_TRACKING_PARAMS if p not in final_q]
        dropped_click_ids = [cid for cid in CLICK_ID_PARAMS if cid in entry_q and cid not in final_q]
        is_broken = bool(missing_utms or dropped_click_ids)
        if is_broken:
            broken_pipe_spend_minor += spend_minor
        trace_summaries.append(
            {
                "ad_id": ad_id,
                "spend_minor": spend_minor,
                "missing_utms": missing_utms,
                "dropped_click_ids": dropped_click_ids,
                "verdict": "FAIL" if is_broken else "PASS",
            }
        )

    if broken_pipe_spend_minor > 0:
        findings.append(
            {
                "id": "SIG-01-REDIRECT-PARAM-DROP",
                "severity": "error",
                "verdict": "FAIL",
                "amount_minor": broken_pipe_spend_minor,
                "summary": "Storefront or external payment redirect stripped UTM/Click-ID parameters on active spend.",
            }
        )
        stop_loss_actions.append(
            {
                "priority": 1,
                "action": "fix_checkout_param_persistence",
                "recoverable_spend_minor": broken_pipe_spend_minor,
                "detail": "Persist utm_content and every applicable channel click ID in first-party server storage and cart attributes before external checkout redirects.",
            }
        )

    # 2. Browser Pixel + Server CAPI Deduplication & Shallow-Event Trap
    browser_purchase_txns = set()
    server_purchase_txns = set()
    missing_event_id_count = 0
    stale_capi_count = 0
    for ev in capi_events:
        if str(ev.get("event_name") or "").lower() != "purchase":
            continue
        source = str(ev.get("source") or "browser").lower()
        txn_id = str(ev.get("order_id") or ev.get("transaction_id") or "")
        event_id = str(ev.get("event_id") or "").strip()
        delay_sec = int(ev.get("delay_seconds") or 0)
        if not event_id:
            missing_event_id_count += 1
        if delay_sec > 3600:
            stale_capi_count += 1
        if txn_id:
            if source == "server":
                server_purchase_txns.add(txn_id)
            else:
                browser_purchase_txns.add(txn_id)

    overlap_txns = browser_purchase_txns & server_purchase_txns
    duplicate_counting_risk = bool(overlap_txns and missing_event_id_count > 0)
    if duplicate_counting_risk:
        findings.append(
            {
                "id": "SIG-02-CAPI-DOUBLE-COUNT",
                "severity": "error",
                "verdict": "FAIL",
                "duplicate_orders": len(overlap_txns),
                "missing_event_id_events": missing_event_id_count,
                "summary": "Browser Pixel and Server CAPI both fire Purchase without shared event_id deduplication.",
            }
        )
        stop_loss_actions.append(
            {
                "priority": 1,
                "action": "bind_shared_capi_event_id",
                "detail": "Set deterministic order_id-derived event_id across browser Pixel and server CAPI webhook to stop 1.3x-2.0x conversion over-reporting.",
            }
        )
    elif stale_capi_count > 0:
        findings.append(
            {
                "id": "SIG-02B-CAPI-LATENCY",
                "severity": "warning",
                "verdict": "PASS_WITH_GAP",
                "stale_events": stale_capi_count,
                "summary": "Server conversion events arrived >1h late, degrading ad auction bidding signals.",
            }
        )

    # 3. Platform Inflation Breakdown (View-Through, Brand Search Cannibalization, Shallow Goals)
    total_spend_minor = 0
    platform_claimed_rev_minor = 0
    platform_claimed_conversions = 0
    view_through_conversions = 0
    brand_cannibal_spend_minor = 0
    shallow_trap_spend_minor = 0

    for row in ad_rows:
        spend = require_minor_int(int(row.get("spend_minor") or 0), "ad_row.spend_minor")
        claimed_rev = require_minor_int(int(row.get("claimed_revenue_minor") or 0), "ad_row.claimed_revenue_minor")
        click_conv = int(row.get("click_conversions") or 0)
        view_conv = int(row.get("view_conversions") or 0)
        opt_goal = str(row.get("optimization_goal") or "PURCHASE").upper()
        search_term = str(row.get("search_term") or row.get("campaign_name") or "").lower()
        is_brand_term = bool(row.get("is_brand_traffic")) or any(bt in search_term for bt in normalized_brands)

        total_spend_minor += spend
        platform_claimed_rev_minor += claimed_rev
        platform_claimed_conversions += click_conv + view_conv
        view_through_conversions += view_conv
        if is_brand_term:
            brand_cannibal_spend_minor += spend
        if opt_goal in ("LINK_CLICKS", "LANDING_PAGE_VIEWS", "ADD_TO_CART", "PAGE_VIEW") and click_conv == 0 and spend > 0:
            shallow_trap_spend_minor += spend

    if brand_cannibal_spend_minor > 0 and total_spend_minor > 0:
        brand_share = brand_cannibal_spend_minor / float(total_spend_minor)
        if brand_share >= 0.12:
            findings.append(
                {
                    "id": "SIG-03-BRAND-CANNIBALIZATION",
                    "severity": "warning",
                    "verdict": "PASS_WITH_GAP",
                    "amount_minor": brand_cannibal_spend_minor,
                    "share_ratio": round(brand_share, 4),
                    "summary": "PMax/Search or retargeting campaigns spent %.1f%% capturing brand-keyword or repeat traffic." % (brand_share * 100.0),
                }
            )
            stop_loss_actions.append(
                {
                    "priority": 2,
                    "action": "exclude_brand_terms_and_existing_buyers",
                    "recoverable_spend_minor": brand_cannibal_spend_minor,
                    "detail": "Add exact brand negative list to PMax/Shopping and sync hashed customer exclusion list to prospecting ad sets.",
                }
            )

    if shallow_trap_spend_minor > 0:
        findings.append(
            {
                "id": "SIG-04-SHALLOW-OPTIMIZATION-TRAP",
                "severity": "error",
                "verdict": "FAIL",
                "amount_minor": shallow_trap_spend_minor,
                "summary": "Campaigns optimizing for shallow clicks/ATC burned budget with zero click-through purchases.",
            }
        )
        stop_loss_actions.append(
            {
                "priority": 1,
                "action": "pause_shallow_goal_adsets",
                "recoverable_spend_minor": shallow_trap_spend_minor,
                "detail": "Pause ad sets optimizing for Link Clicks / AddToCart that produced zero verified orders.",
            }
        )

    # 4. Independent Storefront Net-Cash & New-Customer Calibration
    gross_storefront_rev_minor = 0
    verified_net_cash_minor = 0
    verified_new_cust_net_cash_minor = 0
    verified_new_cust_profit_minor = 0
    verified_new_customers = 0
    repeat_customer_orders = 0
    refund_and_chargeback_minor = 0

    for order in storefront_orders:
        if bool(order.get("is_test")) or str(order.get("financial_status") or "paid").lower() in ("voided", "cancelled", "unpaid"):
            continue
        gross = require_minor_int(int(order.get("gross_paid_minor") or 0), "order.gross_paid_minor")
        refund = require_minor_int(int(order.get("refunded_minor") or 0), "order.refunded_minor")
        chargeback = require_minor_int(int(order.get("chargeback_minor") or 0), "order.chargeback_minor")
        net_cash = max(0, gross - refund - chargeback)
        gross_storefront_rev_minor += gross
        refund_and_chargeback_minor += refund + chargeback
        verified_net_cash_minor += net_cash
        if net_cash == 0:
            continue

        is_first = bool(order.get("is_first_order", int(order.get("customer_order_number") or 1) == 1))
        if is_first:
            verified_new_customers += 1
            verified_new_cust_net_cash_minor += net_cash
            item_cogs = int(order.get("cogs_minor")) if order.get("cogs_minor") is not None else int(round(net_cash * cogs_bps / 10000.0))
            shipping = int(order.get("shipping_cost_minor")) if order.get("shipping_cost_minor") is not None else default_shipping_minor
            gateway_fee = int(order.get("gateway_fee_minor")) if order.get("gateway_fee_minor") is not None else int(round(gross * payment_fee_bps / 10000.0))
            verified_new_cust_profit_minor += net_cash - item_cogs - shipping - gateway_fee
        else:
            repeat_customer_orders += 1

    inflation_ratio = (
        round(platform_claimed_rev_minor / float(verified_new_cust_net_cash_minor), 3)
        if verified_new_cust_net_cash_minor > 0
        else None
    )
    if inflation_ratio is not None and inflation_ratio > 1.35:
        findings.append(
            {
                "id": "SIG-05-ROAS-INFLATION",
                "severity": "warning",
                "verdict": "PASS_WITH_GAP",
                "inflation_multiplier": inflation_ratio,
                "summary": "Platform-claimed revenue is %.2fx actual verified new-customer net cash." % inflation_ratio,
            }
        )

    audit_id = make_id("aud")
    verdict = aggregate_from_items(findings) if (ad_rows or url_traces) else "UNPROVEN"
    report: Dict[str, Any] = {
        "schema": SCHEMA_SIGNAL_AUDIT,
        "audit_id": audit_id,
        "verdict": verdict,
        "currency": curr,
        "created_at": utc_now_iso(),
        "metrics": {
            "total_ad_spend_minor": total_spend_minor,
            "broken_pipe_spend_minor": broken_pipe_spend_minor,
            "brand_cannibal_spend_minor": brand_cannibal_spend_minor,
            "shallow_trap_spend_minor": shallow_trap_spend_minor,
            "platform_claimed_revenue_minor": platform_claimed_rev_minor,
            "platform_claimed_conversions": platform_claimed_conversions,
            "view_through_conversions": view_through_conversions,
            "storefront_gross_revenue_minor": gross_storefront_rev_minor,
            "refund_and_chargeback_minor": refund_and_chargeback_minor,
            "verified_total_net_cash_minor": verified_net_cash_minor,
            "verified_new_customer_net_cash_minor": verified_new_cust_net_cash_minor,
            "verified_new_customer_profit_minor": verified_new_cust_profit_minor,
            "verified_new_customers": verified_new_customers,
            "repeat_customer_orders": repeat_customer_orders,
            "platform_claimed_roas": round(platform_claimed_rev_minor / float(total_spend_minor), 3) if total_spend_minor > 0 else None,
            "verified_nc_roas": round(verified_new_cust_net_cash_minor / float(total_spend_minor), 3) if total_spend_minor > 0 else None,
            "verified_poas": round(verified_new_cust_profit_minor / float(total_spend_minor), 3) if total_spend_minor > 0 else None,
            "verified_nc_cac_minor": int(round(total_spend_minor / float(verified_new_customers))) if verified_new_customers > 0 else None,
            "storefront_mer": round(verified_net_cash_minor / float(total_spend_minor), 3) if total_spend_minor > 0 else None,
            "inflation_multiplier": inflation_ratio,
        },
        "url_traces": trace_summaries,
        "findings": findings,
        "stop_loss_actions": stop_loss_actions,
    }
    store.save_artifact("audits", audit_id, report)
    store.update_state(latest_audit_id=audit_id)
    store.append_event("signal_audit.completed", {"audit_id": audit_id, "verdict": verdict})
    return report
