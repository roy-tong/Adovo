"""Unified outcome ingestion, deduplication and verified outcome buckets."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping, Optional, Sequence

from ..schemas import assert_same_currency, make_id, require_currency, require_minor_int, utc_now_iso
from ..store import PaceStore
from ..verdicts import aggregate_checks
from .channel_capability import OUTCOME_EVENTS, outcome_metadata
from .channel_catalog import normalize_channel

VERIFIED_SOURCES = {
    "storefront_order", "payment_gateway", "order_system", "poi_system", "crm_verified", "crm_attendance",
}

STAGE_ORDER = ("awareness", "engagement", "consideration", "leads", "sales")


def _parse_dt(value: str) -> datetime:
    dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def normalize_outcome_events(
    raw_events: Sequence[Mapping[str, Any]],
    *,
    default_currency: str,
    as_of_date: Optional[str] = None,
) -> Dict[str, Any]:
    currency = require_currency(default_currency)
    normalized: List[Dict[str, Any]] = []
    unproven: List[Dict[str, Any]] = []
    seen: Dict[tuple[str, str, str], Dict[str, Any]] = {}
    duplicate_count = 0

    for index, raw in enumerate(raw_events):
        channel = normalize_channel(str(raw.get("channel") or ""))
        event_type = str(raw.get("outcome_event") or raw.get("event_type") or "").strip()
        source_record_id = str(raw.get("source_record_id") or raw.get("order_id") or raw.get("lead_id") or raw.get("event_id") or "").strip()
        if not channel or not source_record_id:
            raise ValueError("each outcome requires channel and source_record_id/order_id/lead_id")
        currencies = [currency, str(raw.get("currency") or currency)]
        item_currency = assert_same_currency(currencies, "outcome_event")
        if event_type not in OUTCOME_EVENTS:
            unproven.append({
                "source_record_id": source_record_id, "channel": channel, "raw_event_type": event_type,
                "reason": "unmapped outcome_event", "verdict": "UNPROVEN",
            })
            continue
        key = (channel, event_type, source_record_id)
        if key in seen:
            duplicate_count += 1
            continue
        gross = require_minor_int(int(raw.get("gross_amount_minor") or 0), "gross_amount_minor")
        refund = require_minor_int(int(raw.get("refund_minor") or 0), "refund_minor")
        chargeback = require_minor_int(int(raw.get("chargeback_minor") or 0), "chargeback_minor")
        cogs = require_minor_int(int(raw.get("cogs_minor") or 0), "cogs_minor")
        shipping = require_minor_int(int(raw.get("shipping_minor") or 0), "shipping_minor")
        fee = require_minor_int(int(raw.get("fee_minor") or 0), "fee_minor")
        net_cash = max(0, gross - refund - chargeback)
        profit = max(0, net_cash - cogs - shipping - fee) if net_cash else -max(0, cogs + shipping + fee - net_cash)
        source_kind = str(raw.get("source_kind") or "operator_import").strip()
        maturity_days = int(raw.get("maturation_days") or 0)
        if maturity_days < 0:
            raise ValueError("maturation_days cannot be negative")
        occurred_at = str(raw.get("occurred_at") or "").strip()
        mature = True
        if maturity_days > 0:
            if not occurred_at:
                mature = False
            else:
                mature = (_parse_dt(str(as_of_date or raw.get("as_of_date") or utc_now_iso())) - _parse_dt(occurred_at)).days >= maturity_days
        source_trusted = source_kind in VERIFIED_SOURCES
        layer = "verified" if source_trusted and event_type != "lead_submitted" else "observed"
        record = {
            "source_record_id": source_record_id,
            "channel": channel, "outcome_event": event_type,
            "stage": OUTCOME_EVENTS[event_type]["stage"],
            "source_kind": source_kind, "layer": layer,
            "occurred_at": occurred_at, "mature": mature,
            "currency": item_currency, "gross_amount_minor": gross,
            "refund_and_chargeback_minor": refund + chargeback,
            "net_cash_minor": net_cash, "contribution_profit_minor": profit,
            "arm_id": str(raw.get("arm_id") or "unattributed"),
            "pain_node_id": str(raw.get("pain_node_id") or "unattributed"),
            "strategy_ids": list(raw.get("strategy_ids") or ([] if not raw.get("strategy_id") else [str(raw["strategy_id"])])),
            "content_id": str(raw.get("content_id") or ""),
            "session_id": str(raw.get("session_id") or ""),
            "campaign_id": str(raw.get("campaign_id") or ""),
            "live_session_id": str(raw.get("live_session_id") or ""),
            "sku_id": str(raw.get("sku_id") or ""),
            "customer_key_hash": str(raw.get("customer_key_hash") or ""),
        }
        seen[key] = record
        normalized.append(record)
    verdict = aggregate_checks(warnings=len(unproven), unchecked=len(unproven))
    return {
        "currency": currency, "events": normalized, "unproven_events": unproven,
        "duplicate_count": duplicate_count, "verdict": "UNPROVEN" if unproven and not normalized else verdict,
    }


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
            }
        return buckets[key]

    for row in spend_rows:
        b = bucket(normalize_channel(str(row.get("channel") or "")), str(row.get("arm_id") or "unattributed"), str(row.get("strategy_id") or "all"))
        b["spend_minor"] += require_minor_int(int(row.get("spend_minor") or 0), "spend_minor")
        b["platform_claimed_amount_minor"] += require_minor_int(int(row.get("platform_claimed_amount_minor") or row.get("claimed_revenue_minor") or 0), "platform_claimed_amount_minor")

    for event in events:
        strategy_ids = list(event.get("strategy_ids") or []) or [""]
        for strategy_id in strategy_ids:
            b = bucket(str(event["channel"]), str(event.get("arm_id") or "unattributed"), strategy_id or "unassigned")
            b["event_counts"][event["outcome_event"]] += 1
            b["outcome_counts"][event["stage"]] += 1
            amount = int(event.get("gross_amount_minor") or 0)
            if event["layer"] == "verified":
                b["verified_amount_minor"] += amount
            else:
                b["observed_amount_minor"] += amount
            b["refund_and_chargeback_minor"] += int(event.get("refund_and_chargeback_minor") or 0)
            if event.get("mature", True):
                b["verified_net_cash_minor"] += int(event.get("net_cash_minor") or 0) if event["layer"] == "verified" else 0
                b["verified_contribution_profit_minor"] += int(event.get("contribution_profit_minor") or 0) if event["layer"] == "verified" else 0
            else:
                b["maturing_event_count"] += 1

    rows = []
    for b in buckets.values():
        customers = b["event_counts"]["new_customer_order"] + b["event_counts"]["live_new_customer_order"]
        b["verified_new_customers"] = customers
        b["verified_nc_cac_minor"] = int(round(b["spend_minor"] / float(customers))) if customers and b["spend_minor"] else None
        b["verified_poas"] = round(b["verified_contribution_profit_minor"] / float(b["spend_minor"]), 3) if b["spend_minor"] else None
        b["cohort_state"] = "MATURING" if b["maturing_event_count"] else "MATURED"
        rows.append(b)
    rows.sort(key=lambda r: (r["channel"], r["arm_id"], r["strategy_id"]))
    return {
        "schema": "adovo.outcome-ledger/1", "currency": currency,
        "cohort_state": "MATURING" if any(r["cohort_state"] == "MATURING" for r in rows) else "MATURED",
        "rows": rows,
        "summary": {
            "spend_minor": sum(r["spend_minor"] for r in spend_rows),
            "verified_net_cash_minor": sum(int(e.get("net_cash_minor") or 0) for e in events if e.get("layer") == "verified" and e.get("mature", True)),
            "verified_contribution_profit_minor": sum(int(e.get("contribution_profit_minor") or 0) for e in events if e.get("layer") == "verified" and e.get("mature", True)),
            "verified_new_customers": len({(e["channel"], e["source_record_id"]) for e in events if e.get("layer") == "verified" and e.get("outcome_event") in ("new_customer_order", "live_new_customer_order")}),
        },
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
    doc = {
        **ledger,
        "ledger_id": ledger_id, "source_label": source_label,
        "unproven_events": normalized["unproven_events"],
        "duplicate_count": normalized["duplicate_count"],
        "verdict": normalized["verdict"] if not ledger["rows"] else ("PASS_WITH_GAP" if normalized["unproven_events"] else "PASS"),
        "created_at": utc_now_iso(),
    }
    store.save_artifact("ledgers", ledger_id, doc)
    store.update_state(latest_ledger_id=ledger_id)
    store.append_event("outcome_bundle.ingested", {"ledger_id": ledger_id, "events": len(normalized["events"]), "duplicates": normalized["duplicate_count"]})
    return doc
