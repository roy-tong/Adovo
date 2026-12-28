"""Versioned three-tier storefront attribution and independently replayable order lines."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping, Optional, Sequence

from ..schemas import (
    SCHEMA_ATTRIBUTION_LEDGER,
    assert_same_currency,
    canonical_sha256,
    currency_minor_unit,
    make_id,
    require_minor_int,
    utc_now_iso,
)
from ..store import PaceStore
from .mandate import load_mandate_for_planning
from .order_accounting import build_order_accounting, public_order_line, unique_issues

_BLOCKING_SETTLEMENT_ISSUES = {
    "financial_status_not_settled",
    "unknown_financial_status",
    "missing_settlement_currency",
    "missing_settlement_event_id",
    "settlement_currency_conflict",
    "settlement_event_conflict",
    "unmatched_settlement",
    "unresolved_refund_dispute_overlap",
}


def _parse_arm_from_utm(utm_content: str) -> tuple[str, str]:
    parts = (utm_content or "").strip().split("__")
    if len(parts) >= 4 and parts[0] == "adovo":
        return parts[2], parts[3]
    return "unattributed", "unattributed"


def _parse_utc_dt(value: str) -> datetime:
    from .order_accounting import parse_utc

    return parse_utc(value)


def _has_ledger_event(store: PaceStore, ledger_id: str) -> bool:
    if not store.events_file.is_file():
        return False
    import json

    for raw in store.events_file.read_text(encoding="utf-8").splitlines():
        if not raw.strip():
            continue
        event = json.loads(raw)
        if event.get("event_type") == "attribution.reconciled" and (event.get("payload") or {}).get("ledger_id") == ledger_id:
            return True
    return False


def _finalize_ledger_transition(store: PaceStore, ledger: Dict[str, Any]) -> None:
    parent_id = str(ledger.get("supersedes_ledger_id") or "")
    if not parent_id:
        return
    previous = store.load_artifact("ledgers", parent_id)
    if previous.get("status") != "SUPERSEDED" or previous.get("superseded_by_ledger_id") != ledger["ledger_id"]:
        previous["status"] = "SUPERSEDED"
        previous["superseded_by_ledger_id"] = ledger["ledger_id"]
        previous["superseded_at"] = ledger["created_at"]
        store.save_artifact("ledgers", parent_id, previous)
    state = store.read_state()
    if state.get("latest_ledger_id") in (None, "", parent_id):
        lifecycle = "reconciliation_blocked" if ledger["cohort_state"] == "UNRECONCILED" else ("maturing" if ledger["cohort_state"] == "MATURING" else "reconciled")
        store.update_state(latest_ledger_id=ledger["ledger_id"], lifecycle=lifecycle)
    if not _has_ledger_event(store, ledger["ledger_id"]):
        store.append_event("attribution.reconciled", {"ledger_id": ledger["ledger_id"], "cohort_state": ledger["cohort_state"], "supersedes_ledger_id": parent_id})
    from .family_bridge import supersede_ledger_recommendations

    supersede_ledger_recommendations(store, ledger_id=parent_id, change_id=ledger["ledger_id"], reason="ledger_superseded")


def recover_ledger_transitions(store: PaceStore) -> List[str]:
    recovered: List[str] = []
    artifacts = list(reversed(store.list_artifacts("ledgers")))
    for artifact in artifacts:
        ledger = store.load_artifact("ledgers", artifact["artifact_id"])
        if ledger.get("supersedes_ledger_id"):
            _finalize_ledger_transition(store, ledger)
            recovered.append(ledger["ledger_id"])
    return recovered


def reconcile_three_tier_ledger(
    store: PaceStore,
    *,
    plan_id: str,
    platform_rows: Sequence[Mapping[str, Any]],
    observed_sessions: Sequence[Mapping[str, Any]],
    storefront_orders: Sequence[Mapping[str, Any]],
    as_of_date: Optional[str] = None,
    mandate_id: Optional[str] = None,
    supersedes_ledger_id: Optional[str] = None,
    period_id: Optional[str] = None,
) -> Dict[str, Any]:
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
    order_views = build_order_accounting(
        storefront_orders,
        as_of=as_of,
        maturation_days=maturation_days,
        default_cogs_bps=cogs_bps,
        default_shipping_minor=default_ship,
        payment_fee_bps=fee_bps,
    )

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
                "tier2_observed": {"sessions": 0, "add_to_cart": 0, "initiated_checkout": 0, "post_purchase_survey_mentions": 0},
                "tier3_verified": {
                    "settled_orders": 0,
                    "verified_new_customers": 0,
                    "repeat_orders": 0,
                    "unknown_first_order_orders": 0,
                    "unclassified_customer_orders": 0,
                    "maturing_new_customer_orders": 0,
                    "mature_verified_net_cash_minor": 0,
                    "refund_and_chargeback_minor": 0,
                    "verified_net_cash_minor": 0,
                    "verified_new_customer_net_cash_minor": 0,
                    "verified_gross_profit_minor": 0,
                    "verified_new_customer_profit_minor": 0,
                    "pending_customer_contribution_minor": 0,
                    "maturing_orders": 0,
                    "cohort_state": "MATURED",
                    "verified_nc_cac_minor": None,
                    "verified_nc_roas": None,
                    "verified_poas": None,
                },
            }
        return buckets[key]

    for row in platform_rows:
        arm_id = str(row.get("arm_id") or "unattributed")
        pain_id = str(row.get("pain_node_id") or arm_to_pain.get(arm_id, "unattributed"))
        channel = str(row.get("channel") or plan["channel"]).lower()
        target = _bucket(arm_id, pain_id, channel)["tier1_platform"]
        target["spend_minor"] += require_minor_int(int(row.get("spend_minor") or 0), "platform.spend_minor")
        target["impressions"] += int(row.get("impressions") or 0)
        target["clicks"] += int(row.get("clicks") or 0)
        target["platform_click_conversions"] += int(row.get("click_conversions") or 0)
        target["platform_view_conversions"] += int(row.get("view_conversions") or 0)
        target["platform_claimed_revenue_minor"] += require_minor_int(int(row.get("claimed_revenue_minor") or 0), "platform.claimed_revenue_minor")

    for sess in observed_sessions:
        utm_pain, utm_arm = _parse_arm_from_utm(str(sess.get("utm_content") or ""))
        arm_id = str(sess.get("arm_id") or utm_arm)
        pain_id = str(sess.get("pain_node_id") or arm_to_pain.get(arm_id, utm_pain))
        channel = str(sess.get("channel") or plan["channel"]).lower()
        target = _bucket(arm_id, pain_id, channel)["tier2_observed"]
        target["sessions"] += int(sess.get("sessions") or 0)
        target["add_to_cart"] += int(sess.get("add_to_cart") or 0)
        target["initiated_checkout"] += int(sess.get("initiated_checkout") or 0)
        target["post_purchase_survey_mentions"] += int(sess.get("survey_mentions") or 0)

    total_store_net_cash_minor = 0
    order_lines: List[Dict[str, Any]] = []
    for view in order_views:
        if not view["eligible"]:
            continue
        order = view["order"]
        utm_pain, utm_arm = _parse_arm_from_utm(str(order.get("utm_content") or ""))
        arm_id = str(order.get("arm_id") or utm_arm)
        pain_id = str(order.get("pain_node_id") or arm_to_pain.get(arm_id, utm_pain))
        channel = str(order.get("channel") or plan["channel"]).lower()
        target = _bucket(arm_id, pain_id, channel)["tier3_verified"]
        total_store_net_cash_minor += view["net_cash_minor"]
        target["refund_and_chargeback_minor"] += view["refunded_minor"] + view["chargeback_minor"]
        if view["net_cash_minor"] > 0:
            target["settled_orders"] += 1
            target["verified_net_cash_minor"] += view["net_cash_minor"]
            if view["maturity_state"] == "MATURED":
                target["mature_verified_net_cash_minor"] += view["net_cash_minor"]
        if view["maturity_state"] != "MATURED":
            target["maturing_orders"] += 1
        first = view["is_first_order"]
        if first is True:
            if view["maturity_state"] != "MATURED":
                target["maturing_new_customer_orders"] += 1
            if view["net_cash_minor"] > 0:
                target["verified_new_customers"] += 1
                target["verified_new_customer_net_cash_minor"] += view["net_cash_minor"]
            else:
                target["repeat_orders"] += 1
            target["verified_gross_profit_minor"] += view["contribution_minor"]
            target["verified_new_customer_profit_minor"] += view["contribution_minor"]
        elif first is None:
            target["unknown_first_order_orders"] += 1
            target["unclassified_customer_orders"] += 1
            target["verified_gross_profit_minor"] += view["contribution_minor"]
            target["pending_customer_contribution_minor"] += view["contribution_minor"]
        order_lines.append(public_order_line(view, arm_id=arm_id, pain_id=pain_id, channel=channel))

    total_spend_minor = 0
    total_new_customers = 0
    total_profit_minor = 0
    total_new_customer_profit_minor = 0
    total_pending_contribution_minor = 0
    any_maturing = False
    any_unreconciled = False
    pain_rollup: Dict[str, Dict[str, Any]] = {}
    issues = unique_issues(order_views)
    for row in buckets.values():
        spend = row["tier1_platform"]["spend_minor"]
        target = row["tier3_verified"]
        row_issue_codes = {
            code
            for line in order_lines
            if line["arm_id"] == row["arm_id"] and line["channel"] == row["channel"]
            for code in line["issue_codes"]
        }
        row_issue_codes |= {item["code"] for item in issues if item["code"] == "unmatched_settlement"}
        if row_issue_codes & _BLOCKING_SETTLEMENT_ISSUES:
            target["cohort_state"] = "UNRECONCILED"
            any_unreconciled = True
        elif target["maturing_orders"] > 0 or row_issue_codes & {"pending_refund", "pending_dispute"}:
            target["cohort_state"] = "MATURING"
            any_maturing = True
        new_customers = target["verified_new_customers"]
        new_customer_cash = target["verified_new_customer_net_cash_minor"]
        profit = target["verified_gross_profit_minor"]
        if spend > 0:
            target["verified_nc_roas"] = round(new_customer_cash / float(spend), 3)
            target["verified_poas"] = round(profit / float(spend), 3)
        if new_customers > 0 and spend > 0:
            target["verified_nc_cac_minor"] = int(round(spend / float(new_customers)))
        total_spend_minor += spend
        total_new_customers += new_customers
        total_profit_minor += profit
        total_new_customer_profit_minor += int(target.get("verified_new_customer_profit_minor") or 0)
        total_pending_contribution_minor += int(target.get("pending_customer_contribution_minor") or 0)
        pain_id = row["pain_node_id"]
        rollup = pain_rollup.setdefault(pain_id, {"pain_node_id": pain_id, "spend_minor": 0, "verified_new_customers": 0, "verified_gross_profit_minor": 0})
        rollup["spend_minor"] += spend
        rollup["verified_new_customers"] += new_customers
        rollup["verified_gross_profit_minor"] += profit

    for rollup in pain_rollup.values():
        rollup["verified_nc_cac_minor"] = int(round(rollup["spend_minor"] / float(rollup["verified_new_customers"]))) if rollup["verified_new_customers"] > 0 and rollup["spend_minor"] > 0 else None
        rollup["verified_poas"] = round(rollup["verified_gross_profit_minor"] / float(rollup["spend_minor"]), 3) if rollup["spend_minor"] > 0 else None

    pending_reconciliation_orders = [
        line for line in order_lines if set(line.get("issue_codes") or []) & _BLOCKING_SETTLEMENT_ISSUES
    ]
    snapshot_discrepancy_count = sum(1 for view in order_views if view["order"].get("superseded_input_digests"))
    cross_channel_claim_orders = sum(max(0, len(view["order"].get("claimed_channels") or []) - 1) for view in order_views)
    previous = store.load_artifact("ledgers", supersedes_ledger_id) if supersedes_ledger_id else None
    resolved_period_id = str(period_id or (previous or {}).get("period_id") or mandate.get("period_id") or "%s:%s" % (plan_id, as_of.date().isoformat()))
    if previous:
        expected = {
            "plan_id": plan_id,
            "period_id": resolved_period_id,
            "account_id": str(mandate.get("account_id") or mandate["mandate_id"]),
            "currency": curr,
            "minor_unit": currency_minor_unit(curr),
        }
        actual = {field: previous.get(field) for field in expected}
        if actual != expected:
            mismatches = sorted(field for field in expected if actual[field] != expected[field])
            raise ValueError("ledger period scope mismatch: %s" % ", ".join(mismatches))
    ledger_id = make_id("ldg")
    cohort_state = "UNRECONCILED" if any_unreconciled else ("MATURING" if any_maturing else "MATURED")
    lifecycle = "reconciliation_blocked" if any_unreconciled else ("maturing" if any_maturing else "reconciled")
    ledger = {
        "schema": SCHEMA_ATTRIBUTION_LEDGER,
        "ledger_id": ledger_id,
        "plan_id": plan_id,
        "period_id": resolved_period_id,
        "account_id": str(mandate.get("account_id") or mandate["mandate_id"]),
        "mandate_id": mandate["mandate_id"],
        "currency": curr,
        "minor_unit": currency_minor_unit(curr),
        "revision": int((previous or {}).get("revision") or 0) + 1,
        "status": "ACTIVE",
        "supersedes_ledger_id": supersedes_ledger_id,
        "as_of_date": as_of.isoformat(),
        "cohort_state": cohort_state,
        "summary": {
            "total_ad_spend_minor": total_spend_minor,
            "total_storefront_net_cash_minor": total_store_net_cash_minor,
            "total_verified_new_customers": total_new_customers,
            "total_verified_gross_profit_minor": total_profit_minor,
            "total_new_customer_profit_minor": total_new_customer_profit_minor,
            "total_pending_customer_contribution_minor": total_pending_contribution_minor,
            "blended_nc_cac_minor": int(round(total_spend_minor / float(total_new_customers))) if total_new_customers > 0 else None,
            "blended_poas": round(total_profit_minor / float(total_spend_minor), 3) if total_spend_minor > 0 else None,
            "storefront_mer": round(total_store_net_cash_minor / float(total_spend_minor), 3) if total_spend_minor > 0 else None,
            "duplicate_order_replays": sum(int(view["order"].get("duplicate_input_count") or 0) for view in order_views),
            "reconciliation_issue_count": len(issues),
            "unclassified_customer_orders": sum(row["tier3_verified"]["unclassified_customer_orders"] for row in buckets.values()),
            "maturing_new_customer_orders": sum(row["tier3_verified"]["maturing_new_customer_orders"] for row in buckets.values()),
            "duplicate_order_rows_ignored": sum(int(view["order"].get("duplicate_input_count") or 0) for view in order_views),
            "snapshot_discrepancy_orders": snapshot_discrepancy_count,
            "cross_channel_claim_orders": cross_channel_claim_orders,
            "pending_reconciliation_order_count": len(pending_reconciliation_orders),
            "order_totals_from_business_ledger": True,
        },
        "pending_reconciliation_orders": pending_reconciliation_orders,
        "verdict": "UNPROVEN" if pending_reconciliation_orders and not buckets else ("PASS_WITH_GAP" if pending_reconciliation_orders or snapshot_discrepancy_count or cross_channel_claim_orders or any_maturing else "PASS"),
        "rows": sorted(buckets.values(), key=lambda item: (item["pain_node_id"], item["arm_id"])),
        "by_pain": sorted(pain_rollup.values(), key=lambda item: item["pain_node_id"]),
        "order_lines": sorted(order_lines, key=lambda item: item["order_id"]),
        "reconciliation_issues": issues,
        "created_at": utc_now_iso(),
    }
    ledger["input_fingerprint"] = canonical_sha256({
        "plan_id": plan_id,
        "period_id": resolved_period_id,
        "account_id": ledger["account_id"],
        "currency": curr,
        "minor_unit": ledger["minor_unit"],
        "as_of_date": ledger["as_of_date"],
        "platform_rows": platform_rows,
        "observed_sessions": observed_sessions,
        "order_lines": order_lines,
        "issues": issues,
    })
    if previous:
        children = []
        for artifact in store.list_artifacts("ledgers"):
            candidate = store.load_artifact("ledgers", artifact["artifact_id"])
            if candidate.get("supersedes_ledger_id") == supersedes_ledger_id:
                children.append(candidate)
        matching = [candidate for candidate in children if candidate.get("input_fingerprint") == ledger["input_fingerprint"]]
        if len(matching) == 1:
            _finalize_ledger_transition(store, matching[0])
            return matching[0]
        if children or previous.get("status") == "SUPERSEDED" or previous.get("superseded_by_ledger_id"):
            raise ValueError("superseded ledger cannot be used as a parent: %s" % supersedes_ledger_id)
        if previous.get("input_fingerprint") == ledger["input_fingerprint"]:
            return previous
    if not supersedes_ledger_id:
        state = store.read_state()
        if isinstance(state, dict) and state.get("latest_ledger_id"):
            candidate = store.load_artifact("ledgers", str(state["latest_ledger_id"]))
            if candidate.get("plan_id") == plan_id and candidate.get("input_fingerprint") == ledger["input_fingerprint"]:
                summary = dict(candidate["summary"])
                for field in ("duplicate_order_replays", "duplicate_order_rows_ignored"):
                    summary[field] = ledger["summary"][field]
                return dict(candidate, summary=summary)
    store.save_artifact("ledgers", ledger_id, ledger)
    if previous:
        _finalize_ledger_transition(store, ledger)
    else:
        store.update_state(latest_ledger_id=ledger_id, lifecycle=lifecycle)
        store.append_event("attribution.reconciled", {"ledger_id": ledger_id, "cohort_state": cohort_state, "supersedes_ledger_id": supersedes_ledger_id})
    return ledger
