"""Universal EN/ZH ad-report, storefront and payment CSV/TSV/JSON importers."""
from __future__ import annotations

import csv
import io
import json
from typing import Any, Dict, List, Mapping, Sequence, Tuple

from .storefront_reconcile import normalize_storefront_orders
from ..pace.channel_catalog import get_playbook, normalize_channel
from ..money_parse import decimal_to_minor
from ..schemas import require_currency

AD_COLUMN_ALIASES: Dict[str, Tuple[str, ...]] = {
    "campaign_name": ("campaign_name", "Campaign name", "Campaign", "广告系列名称", "推广系列名称", "计划名称", "广告计划名称", "推广计划"),
    "arm_id": ("arm_id", "Ad name", "Ad Name", "广告名称", "创意名称", "Ad group", "单元名称", "广告组名称", "推广单元"),
    "search_term": ("search_term", "Search term", "搜索字词", "搜索词", "关键词", "搜索关键词"),
    "optimization_goal": ("optimization_goal", "Optimization goal", "优化目标"),
    "spend": ("spend", "Amount spent (USD)", "Amount spent", "Cost", "花费", "花费金额", "已花费金额", "已花费金额 (USD)", "已花费金额 (CNY)", "已花费金额(USD)", "费用", "消耗", "消耗金额", "总花费", "消费"),
    "impressions": ("impressions", "Impressions", "Impr.", "展示次数", "曝光量", "曝光次数", "展现量", "展示量"),
    "clicks": ("clicks", "Clicks", "Link clicks", "点击次数", "链接点击量", "点击量", "点击数"),
    "click_conversions": (
        "click_conversions",
        "7d_click_purchases",
        "Website purchases",
        "Purchases",
        "Conversions",
        "转化次数",
        "网站购物次数",
        "购物次数",
        "购物",
        "转化量",
        "转化数",
        "表单提交",
        "支付订单数",
        "成交订单数",
    ),
    "view_conversions": ("view_conversions", "1d_view_purchases", "View-through conv.", "浏览转化"),
    "claimed_revenue": (
        "claimed_revenue",
        "Purchases conversion value",
        "Website purchases conversion value",
        "Conv. value",
        "购物转化价值",
        "网站购物转化价值",
        "转化价值",
        "转化金额",
        "成交金额",
        "支付金额",
        "GMV",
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
    "email": ("email", "Email", "Customer Email", "客户邮箱", "邮箱"),
    "ordered_at": ("ordered_at", "Created at", "Paid at", "下单时间", "创建时间"),
}


GATEWAY_COLUMN_ALIASES: Dict[str, Tuple[str, ...]] = {
    "order_id": ("order_id", "Order ID", "Invoice Number", "Reference", "metadata.order_id", "Description", "订单号", "商户订单号"),
    "type": ("Type", "type", "Reporting Category", "交易类型", "类型"),
    "amount": ("Amount", "Gross", "amount", "金额", "交易金额"),
    "amount_refunded": ("Amount Refunded", "Refunded Amount", "refunded", "退款金额"),
    "fee": ("Fee", "fee", "手续费", "费用"),
    "status": ("Status", "status", "状态"),
}


def _pick(row: Mapping[str, Any], aliases: Sequence[str], default: str = "") -> str:
    lower_map = {k.lstrip("\ufeff").strip().lower(): v for k, v in row.items() if k is not None}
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
    return decimal_to_minor(cleaned)


def _read_tabular_text(raw_text: str) -> List[Dict[str, Any]]:
    stripped = raw_text.lstrip("\ufeff").strip()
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
    return [{(k.lstrip("\ufeff").strip() if k is not None else ""): v for k, v in r.items()} for r in reader]


def import_gateway_settlements(raw_text: str) -> Dict[str, Dict[str, int]]:
    """Parse Stripe Balance/Refund/Dispute CSV or PayPal Activity/Dispute CSV into gateway_settlements."""
    rows = _read_tabular_text(raw_text)
    settlements: Dict[str, Dict[str, int]] = {}
    for raw in rows:
        oid = _pick(raw, GATEWAY_COLUMN_ALIASES["order_id"])
        if not oid:
            continue
        row_type = _pick(raw, GATEWAY_COLUMN_ALIASES["type"]).lower()
        row_status = _pick(raw, GATEWAY_COLUMN_ALIASES["status"]).lower()
        amt_minor = abs(_parse_money_to_minor(_pick(raw, GATEWAY_COLUMN_ALIASES["amount"], "0")))
        explicit_ref_minor = abs(_parse_money_to_minor(_pick(raw, GATEWAY_COLUMN_ALIASES["amount_refunded"], "0")))
        fee_minor = abs(_parse_money_to_minor(_pick(raw, GATEWAY_COLUMN_ALIASES["fee"], "0")))
        entry = settlements.setdefault(oid, {"refunded_minor": 0, "chargeback_minor": 0, "fee_minor": 0})
        entry["fee_minor"] += fee_minor
        if any(tok in row_type or tok in row_status for tok in ("dispute", "chargeback", "拒付", "争议", "reversal")):
            entry["chargeback_minor"] += amt_minor
        elif explicit_ref_minor > 0:
            entry["refunded_minor"] += explicit_ref_minor
        elif any(tok in row_type or tok in row_status for tok in ("refund", "退款")):
            entry["refunded_minor"] += amt_minor
    return settlements


def import_ad_platform_export(
    raw_text: str,
    *,
    channel: str,
    default_currency: str = "USD",
) -> List[Dict[str, Any]]:
    """Parse supported CN/global EN or ZH CSV/TSV/JSON exports into canonical PACE ad rows."""
    ch = normalize_channel(channel)
    get_playbook(ch)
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
    seen_emails: Dict[str, int] = {}
    for raw in rows:
        oid = _pick(raw, ORDER_COLUMN_ALIASES["order_id"])
        if not oid:
            continue
        gross_minor = int(raw["gross_paid_minor"]) if "gross_paid_minor" in raw else _parse_money_to_minor(_pick(raw, ORDER_COLUMN_ALIASES["total_price"], "0"))
        refund_minor = int(raw["refunded_minor"]) if "refunded_minor" in raw else _parse_money_to_minor(_pick(raw, ORDER_COLUMN_ALIASES["refunded"], "0"))
        cb_minor = int(raw["chargeback_minor"]) if "chargeback_minor" in raw else _parse_money_to_minor(_pick(raw, ORDER_COLUMN_ALIASES["chargeback"], "0"))
        explicit_ord_num = _pick(raw, ORDER_COLUMN_ALIASES["customer_order_number"])
        email_key = _pick(raw, ORDER_COLUMN_ALIASES["email"]).lower()
        if explicit_ord_num:
            cust_ord_num = int(float(explicit_ord_num))
        elif email_key:
            seen_emails[email_key] = seen_emails.get(email_key, 0) + 1
            cust_ord_num = seen_emails[email_key]
        else:
            cust_ord_num = 1
        raw_orders.append(
            {
                "order_id": oid,
                "currency": _pick(raw, ORDER_COLUMN_ALIASES["currency"], curr).upper(),
                "financial_status": _pick(raw, ORDER_COLUMN_ALIASES["financial_status"], "paid").lower(),
                "landing_site": _pick(raw, ORDER_COLUMN_ALIASES["landing_site"]),
                "utm_content": _pick(raw, ORDER_COLUMN_ALIASES["utm_content"]),
                "utm_source": _pick(raw, ORDER_COLUMN_ALIASES["utm_source"]),
                "customer_order_number": cust_ord_num,
                "gross_paid_minor": gross_minor,
                "refunded_minor": refund_minor,
                "chargeback_minor": cb_minor,
                "ordered_at": _pick(raw, ORDER_COLUMN_ALIASES["ordered_at"]),
            }
        )
    return normalize_storefront_orders(
        raw_orders, platform=platform, default_currency=curr, gateway_settlements=gateway_settlements
    )


def render_offline_pack_csv(pack: Mapping[str, Any], *, target_platform: str = "generic") -> str:
    """Render adovo.offline-pack/1 into generic or native Meta / Google Ads Editor / TikTok CSV upload sheet."""
    plat = (target_platform or "generic").strip().lower()
    if plat == "auto":
        plat = str(pack.get("channel") or "generic").strip().lower()
    buf = io.StringIO()

    if plat == "google":
        fields = ["Campaign", "Ad Group", "Status", "Budget", "Final URL", "Headline 1", "Description 1", "Keyword", "Criterion Type"]
        writer = csv.DictWriter(buf, fieldnames=fields)
        writer.writeheader()
        campaigns = set()
        for row in pack.get("rows") or []:
            campaigns.add(row["campaign_name"])
            writer.writerow(
                {
                    "Campaign": row["campaign_name"],
                    "Ad Group": row["adset_name"],
                    "Status": "Paused",
                    "Budget": "%.2f" % (int(row["daily_budget_minor"]) / 100.0),
                    "Final URL": row["destination_url"],
                    "Headline 1": row["headline"],
                    "Description 1": row["primary_text"],
                    "Keyword": "",
                    "Criterion Type": "",
                }
            )
        for camp in sorted(campaigns):
            for neg in pack.get("google_brand_negative_keywords") or []:
                term = str(neg).strip("[] ")
                if term:
                    writer.writerow(
                        {
                            "Campaign": camp,
                            "Ad Group": "",
                            "Status": "Enabled",
                            "Budget": "",
                            "Final URL": "",
                            "Headline 1": "",
                            "Description 1": "",
                            "Keyword": term,
                            "Criterion Type": "Campaign Negative Exact",
                        }
                    )
        return buf.getvalue()

    if plat == "meta":
        fields = ["Campaign Name", "Ad Set Name", "Ad Set Status", "Ad Set Daily Budget", "Ad Name", "Title", "Body", "Link", "URL Tags"]
        writer = csv.DictWriter(buf, fieldnames=fields)
        writer.writeheader()
        for row in pack.get("rows") or []:
            writer.writerow(
                {
                    "Campaign Name": row["campaign_name"],
                    "Ad Set Name": row["adset_name"],
                    "Ad Set Status": "PAUSED",
                    "Ad Set Daily Budget": "%.2f" % (int(row["daily_budget_minor"]) / 100.0),
                    "Ad Name": row["adset_name"],
                    "Title": row["headline"],
                    "Body": row["primary_text"],
                    "Link": row["destination_url"],
                    "URL Tags": "utm_content=%s" % row["utm_content"],
                }
            )
        return buf.getvalue()

    if plat == "tiktok":
        fields = ["Campaign Name", "Ad Group Name", "Operation Status", "Budget", "Landing Page URL", "Ad Text", "First 3s Hook"]
        writer = csv.DictWriter(buf, fieldnames=fields)
        writer.writeheader()
        for row in pack.get("rows") or []:
            writer.writerow(
                {
                    "Campaign Name": row["campaign_name"],
                    "Ad Group Name": row["adset_name"],
                    "Operation Status": "DISABLE",
                    "Budget": "%.2f" % (int(row["daily_budget_minor"]) / 100.0),
                    "Landing Page URL": row["destination_url"],
                    "Ad Text": row["primary_text"],
                    "First 3s Hook": row["first_3s_script"],
                }
            )
        return buf.getvalue()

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
        "strategy_ids",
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
                "strategy_ids": ";".join(row.get("strategy_ids") or []),
            }
        )
    return buf.getvalue()
