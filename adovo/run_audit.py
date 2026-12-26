"""Single-call read-only paid-media audit (`adovo run-audit`).

Aggregates channel spend, attributed conversions, platform-reported revenue vs
independently verified orders, and tracking-gap flags without touching live ad
accounts or executing any write action.
"""
from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional, Sequence


def run_audit(
    rows: Sequence[Mapping[str, Any]],
    *,
    currency: str = "USD",
    verified_orders: Optional[Sequence[Mapping[str, Any]]] = None,
) -> Dict[str, Any]:
    total_spend = 0.0
    total_platform_rev = 0.0
    total_platform_conv = 0
    findings: List[Dict[str, str]] = []
    by_channel: Dict[str, Dict[str, Any]] = {}

    for row in rows:
        ch = str(row.get("channel") or "unknown").lower()
        spend = float(row.get("spend") or 0.0)
        plat_rev = float(row.get("platform_revenue") or 0.0)
        plat_conv = int(row.get("platform_conversions") or 0)
        total_spend += spend
        total_platform_rev += plat_rev
        total_platform_conv += plat_conv
        bucket = by_channel.setdefault(ch, {"spend": 0.0, "platform_revenue": 0.0, "platform_conversions": 0})
        bucket["spend"] = round(bucket["spend"] + spend, 2)
        bucket["platform_revenue"] = round(bucket["platform_revenue"] + plat_rev, 2)
        bucket["platform_conversions"] += plat_conv
        if row.get("pixel_ok") is False or row.get("capi_ok") is False:
            findings.append({
                "level": "warning",
                "code": "TRACKING_GAP",
                "channel": ch,
                "message": f"{ch}: tracking signal incomplete (pixel_ok={row.get('pixel_ok')}, capi_ok={row.get('capi_ok')})",
            })
        if row.get("in_stock") is False and spend > 0:
            findings.append({
                "level": "error",
                "code": "OUT_OF_STOCK_SPEND",
                "channel": ch,
                "message": f"{ch}: active spend ({spend:.2f}) directed at out-of-stock SKU",
            })

    verified_rev: Optional[float] = None
    verified_count: Optional[int] = None
    inflation_ratio: Optional[float] = None
    if verified_orders is not None:
        verified_rev = round(sum(float(o.get("net_revenue") or o.get("amount") or 0.0) for o in verified_orders), 2)
        verified_count = len(verified_orders)
        if verified_rev > 0:
            inflation_ratio = round(total_platform_rev / verified_rev, 3)

    return {
        "mode": "read_only_audit",
        "currency": str(currency or "USD").upper(),
        "total_spend": round(total_spend, 2),
        "platform_reported_revenue": round(total_platform_rev, 2),
        "platform_reported_conversions": total_platform_conv,
        "platform_roas": round(total_platform_rev / total_spend, 3) if total_spend > 0 else None,
        "verified_net_revenue": verified_rev,
        "verified_orders_count": verified_count,
        "verified_roas": round(verified_rev / total_spend, 3) if (verified_rev is not None and total_spend > 0) else None,
        "platform_inflation_ratio": inflation_ratio,
        "by_channel": by_channel,
        "findings": findings,
        "write_executed": False,
        "boundary": "Read-only audit over caller-supplied records; does not alter ad budgets or claim incremental lift without a holdout.",
    }
