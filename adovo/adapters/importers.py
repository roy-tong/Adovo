"""Universal EN/ZH CSV/TSV/JSON importers for Meta, Google, TikTok, Shopify, Shopline, Shoplazza, WooCommerce, Stripe & PayPal."""
from __future__ import annotations

import csv
import io
import json
from typing import Any, Dict, List, Mapping, Sequence, Tuple

from .storefront_reconcile import normalize_storefront_orders
from ..schemas import require_currency

AD_COLUMN_ALIASES: Dict[str, Tuple[str, ...]] = {
    "campaign_name": ("campaign_name", "Campaign name", "Campaign", "广告系列名称", "推广系列名称"),
    "arm_id": ("arm_id", "Ad name", "Ad Name", "广告名称", "创意名称", "Ad group"),
    "search_term": ("search_term", "Search term", "搜索字词", "搜索词"),
    "optimization_goal": ("optimization_goal", "Optimization goal", "优化目标"),
    "spend": ("spend", "Amount spent (USD)", "Amount spent", "Cost", "花费", "已花费金额", "费用"),
    "impressions": ("impressions", "Impressions", "Impr.", "展示次数", "曝光量"),
    "clicks": ("clicks", "Clicks", "Link clicks", "点击次数", "链接点击量"),
    "click_conversions": (
        "click_conversions",
        "7d_click_purchases",
        "Website purchases",
        "Purchases",
        "Conversions",
        "转化次数",
        "网站购物次数",
    ),
    "view_conversions": ("view_conversions", "1d_view_purchases", "View-through conv.", "浏览转化"),
    "claimed_revenue": (
        "claimed_revenue",
        "Purchases conversion value",
        "Website purchases conversion value",
        "Conv. value",
        "购物转化价值",
        "转化价值",
    ),
    "currency": ("currency", "Currency", "币种", "货币"),
}

ORDER_COLUMN_ALIASES: Dict[str, Tuple[str, ...]] = {
    "order_id": ("order_id", "Name", "Order ID", "订单号", "订单编号", "id"),
    "total_price": ("total_price", "Total", "Total Price", "订单总金额", "实付金额", "Gross"),
    "refunded": ("refunded", "Refunded Amount", "退款金额"),
    "chargeback": ("chargeback", "Disputed Amount", "拒付金额"),
    "currency": ("currency", "Currency", "币种"),
    "financial_status": ("financial_status", "Financial Status", "付款状态", "支付状态"),
    "landing_site": ("landing_site", "Landing Site", "着陆页", "来源链接"),
    "utm_content": ("utm_content", "UTM Content"),
    "utm_source": ("utm_source", "UTM Source"),
    "customer_order_number": ("customer_order_number", "Customer Orders Count", "客户下单次数"),
    "ordered_at": ("ordered_at", "Created at", "Paid at", "下单时间", "创建时间"),
}


def _pick(row: Mapping[str, Any], aliases: Sequence[str], default: str = "") -> str:
    lower_map = {k.strip().lower(): v for k, v in row.items() if k is not None}
    for key in aliases:
        if key in row and str(row[key]).strip() != "":
            return str(row[key]).strip()
        lk = key.strip().lower()
        if lk in lower_map and str(lower_map[lk]).strip() != "":
            return str(lower_map[lk]).strip()
    return default


def _parse_money_to_minor(raw: str) -> int:
    cleaned = raw.replace(",", "").replace("$", "").replace("€", "").replace("£", "").replace("¥", "").strip()
    if not cleaned:
        return 0
    return int(round(float(cleaned) * 100))


def _read_tabular_text(raw_text: str) -> List[Dict[str, Any]]:
    stripped = raw_text.strip()
    if not stripped:
        return []
    if stripped.startswith("[") or stripped.startswith("{"):
        parsed = json.loads(stripped)
        if isinstance(parsed, list):
            return [r for r in parsed if isinstance(r, dict)]
        if isinstance(parsed, dict):
            for key in ("orders", "rows", "data", "items"):
                if isinstance(parsed.get(key), list):
                    return [r for r in parsed[key] if isinstance(r, dict)]
            return [parsed]
    delimiter = "\t" if "\t" in stripped.splitlines()[0] else ","
    reader = csv.DictReader(io.StringIO(stripped), delimiter=delimiter)
    return [dict(r) for r in reader]


def import_ad_platform_export(
    raw_text: str,
    *,
    channel: str,
    default_currency: str = "USD",
) -> List[Dict[str, Any]]:
    """Auto-parse Meta / Google / TikTok EN or ZH CSV/TSV/JSON exports into canonical PACE ad rows."""
    ch = channel.strip().lower()
    curr = require_currency(default_currency)
    rows = _read_tabular_text(raw_text)
    out: List[Dict[str, Any]] = []
    for raw in rows:
        spend_minor = int(raw["spend_minor"]) if "spend_minor" in raw else _parse_money_to_minor(_pick(raw, AD_COLUMN_ALIASES["spend"], "0"))
        rev_minor = (
            int(raw["claimed_revenue_minor"])
            if "claimed_revenue_minor" in raw
            else _parse_money_to_minor(_pick(raw, AD_COLUMN_ALIASES["claimed_revenue"], "0"))
        )
        out.append(
            {
                "channel": ch,
                "currency": _pick(raw, AD_COLUMN_ALIASES["currency"], curr).upper(),
                "campaign_name": _pick(raw, AD_COLUMN_ALIASES["campaign_name"]),
                "arm_id": _pick(raw, AD_COLUMN_ALIASES["arm_id"], "unattributed"),
                "search_term": _pick(raw, AD_COLUMN_ALIASES["search_term"]),
                "optimization_goal": _pick(raw, AD_COLUMN_ALIASES["optimization_goal"], "PURCHASE").upper(),
                "spend_minor": spend_minor,
                "impressions": int(float(_pick(raw, AD_COLUMN_ALIASES["impressions"], "0").replace(",", "") or 0)),
                "clicks": int(float(_pick(raw, AD_COLUMN_ALIASES["clicks"], "0").replace(",", "") or 0)),
                "click_conversions": int(float(_pick(raw, AD_COLUMN_ALIASES["click_conversions"], "0").replace(",", "") or 0)),
                "view_conversions": int(float(_pick(raw, AD_COLUMN_ALIASES["view_conversions"], "0").replace(",", "") or 0)),
                "claimed_revenue_minor": rev_minor,
            }
        )
    return out


def import_storefront_export(
    raw_text: str,
    *,
    platform: str = "shopify",
    default_currency: str = "USD",
    gateway_settlements: Mapping[str, Mapping[str, Any]] | None = None,
) -> List[Dict[str, Any]]:
    """Auto-parse Shopify / Shopline / Shoplazza / WooCommerce EN or ZH exports into adovo.storefront-order/1."""
    curr = require_currency(default_currency)
    rows = _read_tabular_text(raw_text)
    raw_orders: List[Dict[str, Any]] = []
    for raw in rows:
        oid = _pick(raw, ORDER_COLUMN_ALIASES["order_id"])
        if not oid:
            continue
        gross_minor = int(raw["gross_paid_minor"]) if "gross_paid_minor" in raw else _parse_money_to_minor(_pick(raw, ORDER_COLUMN_ALIASES["total_price"], "0"))
        refund_minor = int(raw["refunded_minor"]) if "refunded_minor" in raw else _parse_money_to_minor(_pick(raw, ORDER_COLUMN_ALIASES["refunded"], "0"))
        cb_minor = int(raw["chargeback_minor"]) if "chargeback_minor" in raw else _parse_money_to_minor(_pick(raw, ORDER_COLUMN_ALIASES["chargeback"], "0"))
        raw_orders.append(
            {
                "order_id": oid,
                "currency": _pick(raw, ORDER_COLUMN_ALIASES["currency"], curr).upper(),
                "financial_status": _pick(raw, ORDER_COLUMN_ALIASES["financial_status"], "paid").lower(),
                "landing_site": _pick(raw, ORDER_COLUMN_ALIASES["landing_site"]),
                "utm_content": _pick(raw, ORDER_COLUMN_ALIASES["utm_content"]),
                "utm_source": _pick(raw, ORDER_COLUMN_ALIASES["utm_source"]),
                "customer_order_number": int(float(_pick(raw, ORDER_COLUMN_ALIASES["customer_order_number"], "1") or 1)),
                "gross_paid_minor": gross_minor,
                "refunded_minor": refund_minor,
                "chargeback_minor": cb_minor,
                "ordered_at": _pick(raw, ORDER_COLUMN_ALIASES["ordered_at"]),
            }
        )
    return normalize_storefront_orders(
        raw_orders, platform=platform, default_currency=curr, gateway_settlements=gateway_settlements
    )


def render_offline_pack_csv(pack: Mapping[str, Any]) -> str:
    """Render adovo.offline-pack/1 into a bulk CSV upload sheet for Meta/Google/TikTok Ads Manager."""
    buf = io.StringIO()
    fields = [
        "channel",
        "campaign_name",
        "adset_name",
        "initial_status",
        "daily_budget",
        "stop_loss",
        "currency",
        "sku_id",
        "headline",
        "first_3s_script",
        "primary_text",
        "destination_url",
        "utm_content",
    ]
    writer = csv.DictWriter(buf, fieldnames=fields)
    writer.writeheader()
    for row in pack.get("rows") or []:
        writer.writerow(
            {
                "channel": row["channel"],
                "campaign_name": row["campaign_name"],
                "adset_name": row["adset_name"],
                "initial_status": row["initial_status"],
                "daily_budget": "%.2f" % (int(row["daily_budget_minor"]) / 100.0),
                "stop_loss": "%.2f" % (int(row["stop_loss_minor"]) / 100.0),
                "currency": row["currency"],
                "sku_id": row["sku_id"],
                "headline": row["headline"],
                "first_3s_script": row["first_3s_script"],
                "primary_text": row["primary_text"],
                "destination_url": row["destination_url"],
                "utm_content": row["utm_content"],
            }
        )
    return buf.getvalue()
