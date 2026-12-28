"""Canonical order identity, settlement eligibility and integer-minor contribution accounting."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from ..schemas import canonical_sha256, require_minor_int

_REVISION_FIELDS = {
    "duplicate_input_count",
    "input_digest",
    "input_revision_count",
    "superseded_input_digests",
}


def parse_utc(value: str) -> datetime:
    dt = datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def order_identity(order: Mapping[str, Any], index: int = 0) -> Tuple[str, str, str]:
    return (
        str(order.get("merchant_id") or order.get("shop_domain") or order.get("storefront_domain") or order.get("store_id") or "default"),
        str(order.get("storefront_platform") or "unknown").lower(),
        str(order.get("order_id") or ("ord_%d" % (index + 1))),
    )


def _identity_payload(order: Mapping[str, Any]) -> Dict[str, Any]:
    return {k: v for k, v in order.items() if k not in _REVISION_FIELDS and not k.startswith("_")}


def _revision_key(order: Mapping[str, Any]) -> Tuple[int, str, int]:
    return (
        int(order.get("_settlement_status_rank") or 0),
        str(order.get("updated_at") or order.get("_settlement_updated_at") or ""),
        int(order.get("_settlement_status_rank") or 0),
    )


def deduplicate_orders(orders: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """Count exact replays once and retain a digest trail for explicitly newer revisions."""
    grouped: Dict[Tuple[str, str, str], List[Dict[str, Any]]] = {}
    positions: Dict[Tuple[str, str, str], int] = {}
    for index, raw in enumerate(orders):
        key = order_identity(raw, index)
        if key not in grouped:
            positions[key] = len(grouped)
            grouped[key] = []
        grouped[key].append(dict(raw))

    result: List[Dict[str, Any]] = []
    for key, versions in grouped.items():
        unique: List[Dict[str, Any]] = []
        digests: List[str] = []
        for version in versions:
            digest = canonical_sha256(_identity_payload(version))
            if digest not in digests:
                digests.append(digest)
                unique.append(version)
        selected = unique[0]
        superseded: List[str] = []
        if len(unique) > 1:
            selected = unique[0]
            selected_digest = digests[0]
            for candidate, digest in zip(unique[1:], digests[1:]):
                if _revision_key(candidate) > _revision_key(selected):
                    superseded.append(selected_digest)
                    selected = candidate
                    selected_digest = digest
                elif _revision_key(candidate) == _revision_key(selected):
                    raise ValueError("order identity conflict for %s/%s/%s" % key)
                else:
                    superseded.append(digest)
        selected = dict(selected)
        selected["order_id"] = key[2]
        selected["merchant_id"] = key[0]
        selected["storefront_platform"] = key[1]
        selected["duplicate_input_count"] = int(selected.get("duplicate_input_count") or 0) + len(versions) - len(unique)
        selected["input_revision_count"] = max(int(selected.get("input_revision_count") or 0), len(unique))
        selected["superseded_input_digests"] = sorted(set(superseded) | set(selected.get("superseded_input_digests") or []))
        selected["input_digest"] = canonical_sha256(_identity_payload(selected))
        result.append(selected)
    return result


def first_order_state(order: Mapping[str, Any]) -> Optional[bool]:
    if "is_first_order" in order:
        value = order.get("is_first_order")
        if value is None or str(value).strip().lower() in ("", "unknown"):
            return None
        if isinstance(value, bool):
            return value
        if isinstance(value, int) and value in (0, 1):
            return bool(value)
        raise ValueError("is_first_order must be true, false, null, or unknown")
    number = order.get("customer_order_number")
    if number is None or str(number).strip() == "":
        return None
    return int(number) == 1


def _issue(code: str, detail: str, event_id: str = "") -> Dict[str, str]:
    row = {"code": code, "detail": detail}
    if event_id:
        row["event_id"] = event_id
    return row


def build_order_accounting(
    storefront_orders: Sequence[Mapping[str, Any]],
    *,
    as_of: datetime,
    maturation_days: int,
    default_cogs_bps: int,
    default_shipping_minor: int,
    payment_fee_bps: int,
) -> List[Dict[str, Any]]:
    views: List[Dict[str, Any]] = []
    for index, order in enumerate(deduplicate_orders(storefront_orders)):
        oid = str(order.get("order_id") or ("ord_%d" % (index + 1)))
        status = str(order.get("financial_status") or "unknown").lower()
        eligible = not bool(order.get("is_test")) and status not in ("voided", "cancelled", "unpaid")
        gross = require_minor_int(int(order.get("gross_paid_minor") or 0), "order.gross_paid_minor")
        refund = require_minor_int(int(order.get("refunded_minor") or 0), "order.refunded_minor")
        chargeback = require_minor_int(int(order.get("chargeback_minor") or 0), "order.chargeback_minor")
        net_cash = gross - refund - chargeback
        cogs = int(order["cogs_minor"]) if order.get("cogs_minor") is not None else int(round(net_cash * default_cogs_bps / 10000.0))
        shipping = int(order["shipping_cost_minor"]) if order.get("shipping_cost_minor") is not None else default_shipping_minor
        fee = int(order["gateway_fee_minor"]) if order.get("gateway_fee_minor") is not None else int(round(gross * payment_fee_bps / 10000.0))
        contribution = net_cash - cogs - shipping - fee
        first = first_order_state(order)

        issues: List[Dict[str, str]] = []
        for raw in list(order.get("settlement_issues") or []) + list(order.get("settlement_batch_issues") or []):
            issues.append(_issue(str(raw.get("code") or "settlement_review"), str(raw.get("detail") or ""), str(raw.get("event_id") or "")))
        if status not in ("paid", "partially_refunded", "refunded"):
            issues.append(_issue("unknown_financial_status" if status == "unknown" else "financial_status_not_settled", "Financial status %s cannot prove settled cash; contribution remains provisional." % status))
        ordered_at = str(order.get("ordered_at") or "").strip()
        maturity = "UNKNOWN"
        if not ordered_at:
            issues.append(_issue("missing_order_time", "Order time is required before cohort maturation can be proven."))
        else:
            elapsed = (as_of - parse_utc(ordered_at)).total_seconds()
            if elapsed < 0:
                issues.append(_issue("future_order_time", "Order time is after the reconciliation timestamp."))
            elif elapsed >= maturation_days * 86400:
                maturity = "MATURED"
            else:
                maturity = "MATURING"
        if int(order.get("pending_refund_minor") or 0) > 0:
            issues.append(_issue("pending_refund", "A pending refund keeps this order inside the settlement review window."))
        if int(order.get("pending_dispute_minor") or 0) > 0:
            issues.append(_issue("pending_dispute", "An open dispute keeps this order inside the settlement review window."))
        if first is None:
            issues.append(_issue("unknown_first_order", "New-customer metrics exclude this order until first-purchase evidence is supplied."))
        unique_issues: List[Dict[str, str]] = []
        seen_issues = set()
        for item in issues:
            marker = (item["code"], item.get("event_id", ""), item["detail"])
            if marker not in seen_issues:
                seen_issues.add(marker)
                unique_issues.append(item)
        views.append({
            "order": order,
            "order_id": oid,
            "eligible": eligible,
            "exclusion_reason": "" if eligible else "test_or_unpaid",
            "gross_minor": gross,
            "refunded_minor": refund,
            "chargeback_minor": chargeback,
            "net_cash_minor": net_cash,
            "cogs_minor": cogs,
            "cogs_basis": "actual" if order.get("cogs_minor") is not None else "estimated",
            "shipping_minor": shipping,
            "shipping_basis": "actual" if order.get("shipping_cost_minor") is not None else "estimated",
            "gateway_fee_minor": fee,
            "gateway_fee_basis": "actual" if order.get("gateway_fee_minor") is not None else "estimated",
            "contribution_minor": contribution,
            "is_first_order": first,
            "maturity_state": maturity,
            "issues": unique_issues,
            "ordered_at": ordered_at,
        })
    return views


def public_order_line(view: Mapping[str, Any], *, arm_id: str, pain_id: str, channel: str) -> Dict[str, Any]:
    first = view["is_first_order"]
    include_profit = first is True
    order = view["order"]
    merchant_id = str(order.get("merchant_id") or order.get("shop_domain") or order.get("storefront_domain") or order.get("store_id") or "default")
    platform = str(order.get("storefront_platform") or "unknown")
    return {
        "order_id": view["order_id"],
        "merchant_id": merchant_id,
        "storefront_platform": platform,
        "order_key": "%s\x1f%s\x1f%s" % (merchant_id, platform, view["order_id"]),
        "arm_id": arm_id,
        "pain_node_id": pain_id,
        "channel": channel,
        "ordered_at": view["ordered_at"],
        "gross_paid_minor": view["gross_minor"],
        "refunded_minor": view["refunded_minor"],
        "chargeback_minor": view["chargeback_minor"],
        "net_cash_minor": view["net_cash_minor"],
        "cogs_minor": view["cogs_minor"],
        "cogs_basis": view["cogs_basis"],
        "shipping_cost_minor": view["shipping_minor"],
        "shipping_basis": view["shipping_basis"],
        "gateway_fee_minor": view["gateway_fee_minor"],
        "gateway_fee_basis": view["gateway_fee_basis"],
        "contribution_minor": view["contribution_minor"],
        "is_first_order": first,
        "verified_new_customer": first is True and view["net_cash_minor"] > 0,
        "included_in_new_customer_profit": include_profit,
        "included_in_verified_profit": first is not False,
        "maturity_state": view["maturity_state"],
        "issue_codes": sorted({item["code"] for item in view["issues"]}),
        "input_digest": view["order"].get("input_digest", ""),
    }


def unique_issues(views: Sequence[Mapping[str, Any]]) -> List[Dict[str, str]]:
    found: List[Dict[str, str]] = []
    seen = set()
    for view in views:
        for item in view.get("issues") or []:
            scope = "" if item.get("code") in ("unmatched_settlement", "missing_settlement_event_id") else str(view.get("order_id") or "")
            marker = (scope, item.get("code"), item.get("event_id", ""), item.get("detail"))
            if marker in seen:
                continue
            seen.add(marker)
            found.append(dict(item, order_id=scope))
    return found
