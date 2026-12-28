"""Stripe event identity, status and balance-transaction reconciliation."""
from __future__ import annotations

from typing import Any, Dict, List, Mapping

from ..schemas import canonical_sha256, require_minor_int

_FINAL_REFUNDS = {"succeeded": 3, "failed": 2, "canceled": 2, "cancelled": 2, "pending": 1, "requires_action": 1}
_DISPUTE_OPEN = {"needs_response", "under_review", "warning_needs_response", "warning_under_review"}


def _event_rank(event: Mapping[str, Any], kind: str) -> Any:
    status = str(event.get("status") or "").lower()
    rank = _FINAL_REFUNDS.get(status, 0) if kind == "refund" else (3 if status in ("lost", "won") else 1)
    return (rank, int(event.get("created") or 0))


def _latest_events(rows: List[Mapping[str, Any]], kind: str, conflicts: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    grouped: Dict[str, List[Mapping[str, Any]]] = {}
    for row in rows:
        event_id = str(row.get("id") or "").strip()
        if event_id:
            grouped.setdefault(event_id, []).append(row)
    latest = []
    for event_id, versions in grouped.items():
        unique = {canonical_sha256(row): row for row in versions}
        candidates = list(unique.values())
        selected = candidates[0]
        conflict = False
        for candidate in candidates[1:]:
            if _event_rank(candidate, kind) > _event_rank(selected, kind):
                selected = candidate
            elif _event_rank(candidate, kind) == _event_rank(selected, kind):
                conflicts.append({
                    "code": "settlement_event_conflict",
                    "event_id": event_id,
                    "detail": "Conflicting %s versions share status and timestamp; no amount was selected." % kind,
                })
                conflict = True
                break
        if not conflict:
            latest.append(dict(selected))
    return latest


def _order_key(event: Mapping[str, Any]) -> str:
    metadata = event.get("metadata") if isinstance(event.get("metadata"), dict) else {}
    reference = str(metadata.get("order_id") or event.get("charge") or "").strip()
    merchant = str(metadata.get("merchant_id") or "").strip()
    return "%s\x1f%s" % (merchant, reference) if merchant and reference else reference


def _entry(settlements: Dict[str, Dict[str, Any]], order_id: str) -> Dict[str, Any]:
    return settlements.setdefault(order_id, {
        "refunded_minor": 0,
        "chargeback_minor": 0,
        "pending_refund_minor": 0,
        "pending_dispute_minor": 0,
        "events": [],
        "ignored_events": [],
        "issues": [],
        "currencies": [],
        "status_rank": 0,
        "updated_at": "",
    })


def _record_amount(entry: Dict[str, Any], field: str, event: Mapping[str, Any], seen_funds: Dict[str, str]) -> None:
    event_id = str(event.get("id") or "")
    amount = require_minor_int(int(event.get("amount") or 0), "settlement.amount")
    currency = str(event.get("currency") or "").upper()
    if not currency:
        entry["issues"].append({"code": "missing_settlement_currency", "event_id": event_id, "detail": "Settlement currency is missing; amount was not applied."})
        return
    balance_id = str(event.get("balance_transaction") or "")
    if balance_id and balance_id in seen_funds:
        entry["issues"].append({"code": "duplicate_balance_transaction", "event_id": event_id, "detail": "Balance transaction %s was already counted by %s." % (balance_id, seen_funds[balance_id])})
        return
    entry[field] += amount
    entry["currencies"].append(currency)
    entry["events"].append({
        "event_id": event_id,
        "status": str(event.get("status") or "").lower(),
        "amount_minor": amount,
        "currency": currency,
        "balance_transaction": balance_id,
        "charge": str(event.get("charge") or ""),
    })
    if balance_id:
        seen_funds[balance_id] = event_id


def normalize_stripe_settlements(payload: Mapping[str, Any]) -> Dict[str, Any]:
    """Return order-keyed settled amounts plus explicit unmatched and conflict records."""
    settlements: Dict[str, Dict[str, Any]] = {}
    unmatched: List[Dict[str, Any]] = []
    seen_by_order: Dict[str, Dict[str, str]] = {}

    for kind, payload_key in (("refund", "refunds"), ("dispute", "disputes")):
        raw_events = list(payload.get(payload_key) or [])
        for missing in raw_events:
            if not str(missing.get("id") or "").strip():
                unmatched.append({
                    "code": "missing_settlement_event_id",
                    "detail": "%s with amount %s %s has no stable event id and was not applied." % (kind, missing.get("amount", "unknown"), str(missing.get("currency") or "unknown").upper()),
                })
        for event in _latest_events(raw_events, kind, unmatched):
            order_id = _order_key(event)
            event_id = str(event.get("id") or "")
            if not order_id:
                unmatched.append({"code": "unmatched_settlement", "event_id": event_id, "detail": "%s has no order or charge reference." % kind})
                continue
            entry = _entry(settlements, order_id)
            seen_funds = seen_by_order.setdefault(order_id, {})
            status = str(event.get("status") or "").lower()
            entry["status_rank"] = max(entry["status_rank"], _event_rank(event, kind)[0])
            entry["updated_at"] = max(entry["updated_at"], str(event.get("created") or ""))
            if kind == "refund" and status == "succeeded":
                _record_amount(entry, "refunded_minor", event, seen_funds)
            elif kind == "refund" and status in ("pending", "requires_action"):
                amount = require_minor_int(int(event.get("amount") or 0), "refund.amount")
                entry["pending_refund_minor"] += amount
                entry["currencies"].append(str(event.get("currency") or "").upper())
                entry["issues"].append({"code": "pending_refund", "event_id": event_id, "detail": "Refund is not settled."})
            elif kind == "dispute" and status == "lost":
                has_refund = bool(entry["refunded_minor"])
                same_fund = bool(event.get("balance_transaction"))
                if has_refund and not same_fund:
                    entry["issues"].append({"code": "unresolved_refund_dispute_overlap", "event_id": event_id, "detail": "A refund and lost dispute share an order without balance-transaction evidence; dispute amount was not double-counted."})
                else:
                    _record_amount(entry, "chargeback_minor", event, seen_funds)
            elif kind == "dispute" and status in _DISPUTE_OPEN:
                amount = require_minor_int(int(event.get("amount") or 0), "dispute.amount")
                entry["pending_dispute_minor"] += amount
                entry["currencies"].append(str(event.get("currency") or "").upper())
                entry["issues"].append({"code": "pending_dispute", "event_id": event_id, "detail": "Dispute remains open; no permanent chargeback was inferred."})
            else:
                entry["ignored_events"].append({"event_id": event_id, "kind": kind, "status": status})

    fee_rows = list(payload.get("balance_transactions") or []) + list(payload.get("charges") or [])
    for fee_event in _latest_events(fee_rows, "fee", unmatched):
        order_id = _order_key(fee_event)
        if not order_id or "fee" not in fee_event:
            continue
        entry = _entry(settlements, order_id)
        fee = require_minor_int(int(fee_event.get("fee") or 0), "balance_transaction.fee")
        entry["fee_minor"] = int(entry.get("fee_minor") or 0) + fee
        entry["currencies"].append(str(fee_event.get("currency") or "").upper())

    for entry in settlements.values():
        currencies = sorted({value for value in entry.pop("currencies") if value})
        entry["currency"] = currencies[0] if len(currencies) == 1 else ("MIXED" if currencies else "")
    if unmatched:
        settlements["__unmatched__"] = unmatched
    return settlements
