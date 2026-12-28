"""Unified outcome ingestion, deduplication and verified outcome buckets."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping, Optional, Sequence

from ..schemas import assert_same_currency, make_id, require_currency, require_minor_int, utc_now_iso
from ..store import PaceStore
from ..verdicts import aggregate_checks
from .channel_capability import OUTCOME_EVENTS
from .channel_catalog import normalize_channel
from .order_identity import merge_business_records

VERIFIED_SOURCES = {
    "storefront_order", "payment_gateway", "order_system", "poi_system", "crm_verified", "crm_attendance",
}

STAGE_ORDER = ("awareness", "engagement", "consideration", "leads", "sales")
NEW_CUSTOMER_EVENTS = ("new_customer_order", "live_new_customer_order")


def _parse_dt(value: str) -> datetime:
    dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def _merchant_scope(raw: Mapping[str, Any]) -> str:
    for field in ("merchant_id", "shop_domain", "storefront_domain", "store_id", "shop_id"):
        if raw.get(field):
            return str(raw[field])
    return "default_merchant"


def normalize_outcome_events(
    raw_events: Sequence[Mapping[str, Any]],
    *,
    default_currency: str,
    as_of_date: Optional[str] = None,
) -> Dict[str, Any]:
    currency = require_currency(default_currency)
    prepped: List[Dict[str, Any]] = []
    unproven: List[Dict[str, Any]] = []

    for raw in raw_events:
        channel = normalize_channel(str(raw.get("channel") or ""))
        event_type = str(raw.get("outcome_event") or raw.get("event_type") or "").strip()
        source_record_id = str(raw.get("source_record_id") or raw.get("order_id") or raw.get("lead_id") or raw.get("event_id") or "").strip()
        if not channel or not source_record_id:
            raise ValueError("each outcome requires channel and source_record_id/order_id/lead_id")
        item_currency = assert_same_currency([currency, str(raw.get("currency") or currency)], "outcome_event")
        if event_type not in OUTCOME_EVENTS:
            unproven.append({
                "source_record_id": source_record_id, "channel": channel, "raw_event_type": event_type,
                "reason": "unmapped outcome_event", "verdict": "UNPROVEN",
            })
            continue
        entry = dict(raw)
        entry["_channel_norm"] = channel
        entry["_event_type"] = event_type
        entry["_record_id"] = source_record_id
        entry["_currency"] = item_currency
        for f in ("gross_amount_minor", "refund_minor", "chargeback_minor", "cogs_minor", "shipping_minor", "fee_minor"):
            if f in raw and raw[f] is not None:
                entry[f] = require_minor_int(int(raw[f]), f)
        prepped.append(entry)

    merged_res = merge_business_records(
        prepped,
        business_key_fn=lambda r: (r.get("merchant_id") or _merchant_scope(r), r["_event_type"], r["_record_id"]),
        explicit_numeric_fields=("gross_amount_minor", "refund_minor", "chargeback_minor", "cogs_minor", "shipping_minor", "fee_minor"),
        defaults={"gross_amount_minor": 0, "refund_minor": 0, "chargeback_minor": 0, "cogs_minor": 0, "shipping_minor": 0, "fee_minor": 0},
        channel_fn=lambda r: r["_channel_norm"],
    )

    events: List[Dict[str, Any]] = []
    conflicts: List[Dict[str, Any]] = []

    def _build_record(base: Mapping[str, Any]) -> Dict[str, Any]:
        item_currency = base["_currency"]
        gross = int(base["gross_amount_minor"])
        refund = int(base["refund_minor"])
        chargeback = int(base["chargeback_minor"])
        cogs = int(base["cogs_minor"])
        shipping = int(base["shipping_minor"])
        fee = int(base["fee_minor"])
        net_cash = gross - refund - chargeback
        profit = net_cash - cogs - shipping - fee
        source_kind = str(base.get("source_kind") or "operator_import").strip()
        maturity_days = int(base.get("maturation_days") or 0)
        if maturity_days < 0:
            raise ValueError("maturation_days cannot be negative")
        occurred_at = str(base.get("occurred_at") or "").strip()
        mature = True
        if maturity_days > 0:
            if not occurred_at:
                mature = False
            else:
                mature = (_parse_dt(str(as_of_date or base.get("as_of_date") or utc_now_iso())) - _parse_dt(occurred_at)).days >= maturity_days
        source_trusted = source_kind in VERIFIED_SOURCES
        layer = "verified" if source_trusted and base["_event_type"] != "lead_submitted" else "observed"
        claimed_channels = list(base.get("claimed_channels") or [base["_channel_norm"]])
        is_new_event = base["_event_type"] in NEW_CUSTOMER_EVENTS
        return {
            "source_record_id": base["_record_id"],
            "business_key": base["business_key"],
            "merchant_scope": _merchant_scope(base),
            "channel": base["_channel_norm"],
            "claimed_channels": claimed_channels,
            "outcome_event": base["_event_type"],
            "stage": OUTCOME_EVENTS[base["_event_type"]]["stage"],
            "source_kind": source_kind, "layer": layer,
            "occurred_at": occurred_at, "mature": mature,
            "currency": item_currency, "gross_amount_minor": gross,
            "refund_and_chargeback_minor": refund + chargeback,
            "net_cash_minor": net_cash, "contribution_profit_minor": profit,
            "is_new_customer_event": is_new_event,
            "customer_type_known": is_new_event or base.get("is_first_order") is not None,
            "arm_id": str(base.get("arm_id") or "unattributed"),
            "pain_node_id": str(base.get("pain_node_id") or "unattributed"),
            "strategy_ids": list(base.get("strategy_ids") or []),
            "content_id": str(base.get("content_id") or ""),
            "session_id": str(base.get("session_id") or ""),
            "campaign_id": str(base.get("campaign_id") or ""),
            "live_session_id": str(base.get("live_session_id") or ""),
            "sku_id": str(base.get("sku_id") or ""),
            "customer_key_hash": str(base.get("customer_key_hash") or ""),
            "snapshot_discrepancies": dict(base.get("snapshot_discrepancies") or {}),
        }

    for base in merged_res["merged"]:
        events.append(_build_record(base))
    for base in merged_res["pending_reconciliation"]:
        rec = _build_record(base)
        rec["conflict_fields"] = base["snapshot_conflict_fields"]
        rec["verdict"] = "UNPROVEN"
        conflicts.append(rec)

    warnings = len(unproven)
    unchecked = len(unproven) + len(conflicts)
    verdict = aggregate_checks(warnings=warnings, unchecked=unchecked)
    if (unproven or conflicts) and not events:
        verdict = "UNPROVEN"
    return {
        "currency": currency, "events": events, "unproven_events": unproven,
        "pending_reconciliation_events": conflicts,
        "duplicate_count": merged_res["same_channel_duplicates"],
        "superseded_snapshot_count": merged_res["superseded_snapshots"],
        "cross_channel_claim_merges": merged_res["cross_channel_merges"],
        "verdict": verdict,
    }


def _apportion(total: int, weights: Sequence[float]) -> List[int]:
    if not weights or total == 0:
        return [0 for _ in weights]
    raw_shares = [total * w for w in weights]
    floors = [int(s) for s in raw_shares]
    remainder = total - sum(floors)
    order = sorted(range(len(weights)), key=lambda i: (-(raw_shares[i] - floors[i]), i))
    for i in range(remainder):
        floors[order[i % len(order)]] += 1
    return floors


def build_outcome_ledger(
    *,
    events: Sequence[Mapping[str, Any]],
    spend_rows: Sequence[Mapping[str, Any]] = (),
    default_currency: str,
) -> Dict[str, Any]:
    currencies = [default_currency] + [str(e.get("currency") or default_currency) for e in events] + [str(s.get("currency") or default_currency) for s in spend_rows]
    currency = assert_same_currency(currencies, "outcome_ledger")
    buckets: Dict[tuple[str, str, str], Dict[str, Any]] = {}

    def bucket(channel: str, arm_id: str, strategy_id: str) -> Dict[str, Any]:
        key = (channel, arm_id, strategy_id)
        if key not in buckets:
            buckets[key] = {
                "channel": channel, "arm_id": arm_id, "strategy_id": strategy_id,
                "spend_minor": 0, "outcome_counts": {s: 0 for s in STAGE_ORDER},
                "event_counts": {name: 0 for name in OUTCOME_EVENTS},
                "platform_claimed_amount_minor": 0, "observed_amount_minor": 0, "verified_amount_minor": 0,
                "verified_net_cash_minor": 0, "verified_contribution_profit_minor": 0,
                "refund_and_chargeback_minor": 0, "maturing_event_count": 0,
                "maturing_new_customer_orders": 0, "unverified_new_customer_orders": 0,
                "tag_claimed_net_cash_minor": 0, "overlap_tagged_events": 0,
            }
        return buckets[key]

    for row in spend_rows:
        b = bucket(normalize_channel(str(row.get("channel") or "")), str(row.get("arm_id") or "unattributed"), str(row.get("strategy_id") or "all"))
        b["spend_minor"] += require_minor_int(int(row.get("spend_minor") or 0), "spend_minor")
        b["platform_claimed_amount_minor"] += require_minor_int(int(row.get("platform_claimed_amount_minor") or row.get("claimed_revenue_minor") or 0), "platform_claimed_amount_minor")

    unassigned_outcomes = 0
    overlap_orders = 0
    for event in events:
        tags = list(event.get("strategy_ids") or [])
        if not tags:
            unassigned_outcomes += 1
        if len(tags) > 1:
            overlap_orders += 1
        strategy_ids = tags or ["unassigned"]
        n_ch = max(1, len(event.get("claimed_channels") or [event["channel"]]))
        weights = [1.0 / (len(strategy_ids) * n_ch)] * len(strategy_ids)
        net_allocs = _apportion(int(event.get("net_cash_minor") or 0) if event.get("layer") == "verified" else 0, weights)
        profit_allocs = _apportion(int(event.get("contribution_profit_minor") or 0) if event.get("layer") == "verified" else 0, weights)
        gross_allocs = _apportion(int(event.get("gross_amount_minor") or 0), weights)
        is_mature_nc = bool(event.get("layer") == "verified" and event.get("mature", True) and event.get("is_new_customer_event", event["outcome_event"] in NEW_CUSTOMER_EVENTS))
        nc_allocs = _apportion(1 if is_mature_nc else 0, weights)

        for idx, strategy_id in enumerate(strategy_ids):
            b = bucket(str(event["channel"]), str(event.get("arm_id") or "unattributed"), strategy_id)
            b["event_counts"][event["outcome_event"]] += 1
            b["outcome_counts"][event["stage"]] += 1
            amount = int(event.get("gross_amount_minor") or 0)
            if event["layer"] == "verified":
                b["verified_amount_minor"] += gross_allocs[idx]
            else:
                b["observed_amount_minor"] += amount
            b["refund_and_chargeback_minor"] += int(event.get("refund_and_chargeback_minor") or 0) if len(strategy_ids) == 1 else 0
            b["tag_claimed_net_cash_minor"] += int(event.get("net_cash_minor") or 0) if event["layer"] == "verified" else 0
            if len(strategy_ids) > 1:
                b["overlap_tagged_events"] += 1
            if event.get("mature", True):
                if event["layer"] == "verified":
                    b["verified_net_cash_minor"] += net_allocs[idx]
                    b["verified_contribution_profit_minor"] += profit_allocs[idx]
            else:
                b["maturing_event_count"] += 1
                if event.get("is_new_customer_event", event["outcome_event"] in NEW_CUSTOMER_EVENTS):
                    b["maturing_new_customer_orders"] += 1
            if is_mature_nc:
                b["_mature_nc_alloc"] = b.get("_mature_nc_alloc", 0) + nc_allocs[idx]
            elif event.get("outcome_event") in NEW_CUSTOMER_EVENTS and event["layer"] != "verified":
                b["unverified_new_customer_orders"] += 1

    rows = []
    for b in buckets.values():
        alloc_nc = b.pop("_mature_nc_alloc", 0)
        customers = alloc_nc
        b["verified_new_customers"] = customers
        b["verified_nc_cac_minor"] = int(round(b["spend_minor"] / float(customers))) if customers and b["spend_minor"] else None
        b["verified_poas"] = round(b["verified_contribution_profit_minor"] / float(b["spend_minor"]), 3) if b["spend_minor"] else None
        b["cohort_state"] = "MATURING" if b["maturing_event_count"] else "MATURED"
        b["tag_totals_non_additive"] = bool(b["overlap_tagged_events"])
        reasons: List[str] = []
        if b["verified_nc_cac_minor"] is None:
            if b["spend_minor"] > 0 and customers == 0:
                reasons.append("spend_without_mature_verified_new_customer_on_same_strategy_bucket")
            elif customers > 0 and b["spend_minor"] == 0:
                reasons.append("outcomes_without_matching_strategy_spend")
        b["unattributed_gap_reasons"] = reasons
        rows.append(b)

    rows.sort(key=lambda r: (r["channel"], r["arm_id"], r["strategy_id"]))
    mature_verified = [e for e in events if e.get("layer") == "verified" and e.get("mature", True)]
    any_maturing = any(r["cohort_state"] == "MATURING" for r in rows)
    discrepancy_events = [e for e in events if e.get("snapshot_discrepancies")]
    has_gap = bool(unassigned_outcomes or overlap_orders or discrepancy_events or any(b["spend_minor"] > 0 and b["verified_new_customers"] == 0 for b in rows))
    summary = {
        "spend_minor": sum(int(s.get("spend_minor") or 0) for s in spend_rows),
        "verified_net_cash_minor": sum(int(e.get("net_cash_minor") or 0) for e in mature_verified),
        "verified_contribution_profit_minor": sum(int(e.get("contribution_profit_minor") or 0) for e in mature_verified),
        "verified_new_customers": sum(1 for e in mature_verified if e.get("is_new_customer_event", e["outcome_event"] in NEW_CUSTOMER_EVENTS)),
        "maturing_verified_new_customer_orders": sum(1 for e in events if e.get("layer") == "verified" and not e.get("mature", True) and e.get("is_new_customer_event")),
        "unverified_new_customer_orders": sum(1 for e in events if e.get("layer") != "verified" and e.get("is_new_customer_event")),
        "unassigned_outcome_event_count": unassigned_outcomes,
        "overlap_multi_strategy_order_count": overlap_orders,
        "tag_rows_non_additive": bool(overlap_orders),
        "snapshot_discrepancy_orders": len(discrepancy_events),
        "reconciliation_notes": (
            ["Unassigned outcomes or multi-tag overlaps exist; strategy tag totals are non-additive and unattributed CAC is left null."]
            if (unassigned_outcomes or overlap_orders) else []
        ),
    }
    return {
        "schema": "adovo.outcome-ledger/1", "currency": currency,
        "cohort_state": "MATURING" if any_maturing else "MATURED",
        "rows": rows,
        "summary": summary,
        "verdict": "PASS_WITH_GAP" if (has_gap or any_maturing) else "PASS",
    }


def ingest_outcome_bundle(
    store: PaceStore,
    *,
    raw_events: Sequence[Mapping[str, Any]],
    spend_rows: Sequence[Mapping[str, Any]] = (),
    currency: str = "USD",
    source_label: str = "operator_import",
    as_of_date: Optional[str] = None,
) -> Dict[str, Any]:
    normalized = normalize_outcome_events(raw_events, default_currency=currency, as_of_date=as_of_date)
    ledger = build_outcome_ledger(events=normalized["events"], spend_rows=spend_rows, default_currency=currency)
    ledger_id = make_id("out")
    has_issues = bool(normalized["unproven_events"] or normalized["pending_reconciliation_events"])
    doc = {
        **ledger,
        "ledger_id": ledger_id, "source_label": source_label,
        "unproven_events": normalized["unproven_events"],
        "pending_reconciliation_events": normalized["pending_reconciliation_events"],
        "duplicate_count": normalized["duplicate_count"],
        "superseded_snapshot_count": normalized["superseded_snapshot_count"],
        "cross_channel_claim_merges": normalized["cross_channel_claim_merges"],
        "verdict": ("UNPROVEN" if not ledger["rows"] and has_issues else "PASS_WITH_GAP") if (has_issues or ledger["verdict"] != "PASS") else "PASS",
        "created_at": utc_now_iso(),
    }
    store.save_artifact("ledgers", ledger_id, doc)
    store.update_state(latest_ledger_id=ledger_id)
    store.append_event("outcome_bundle.ingested", {"ledger_id": ledger_id, "events": len(normalized["events"]), "duplicates": normalized["duplicate_count"]})
    return doc
