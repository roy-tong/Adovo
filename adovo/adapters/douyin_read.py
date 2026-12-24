"""Ocean Engine / Douyin read-only reporting and deep-result mapping."""
from __future__ import annotations

import json
from typing import Any, Dict, List, Mapping, Optional

from .live_connectors import default_https_transport
from .read_base import HttpTransport, ReadOnlyHttpClient, decimal_to_minor, require_list, require_value

BUYING_PRODUCTS = ("巨量广告", "巨量千川", "巨量本地推", "DOU+")


class DouyinReadConnector:
    def __init__(self, *, advertiser_id: str, access_token: Optional[str] = None, transport: HttpTransport = default_https_transport, base_url: str = "https://ad.oceanengine.com/open_api") -> None:
        self.advertiser_id = advertiser_id.strip()
        token = require_value(access_token, "ADOVO_OCEANENGINE_ACCESS_TOKEN", "Ocean Engine access token")
        self.client = ReadOnlyHttpClient(base_url=base_url, transport=transport, headers={"Access-Token": token})

    def fetch_report(self, *, start_date: str, end_date: str, buying_product: str, report_path: str = "v2/report/integrated/get/", extra_params: Optional[Mapping[str, Any]] = None) -> List[Dict[str, Any]]:
        if buying_product not in BUYING_PRODUCTS:
            raise ValueError("buying_product must be one of %s" % (", ".join(BUYING_PRODUCTS)))
        params = {"advertiser_id": self.advertiser_id, "start_date": start_date, "end_date": end_date}
        params.update(extra_params or {})
        params["metrics"] = json.dumps(params.get("metrics") or ["cost", "show", "click", "convert", "convert_cost", "attribution_convert"])
        params["dimensions"] = json.dumps(params.get("dimensions") or ["campaign_id", "creative_id"])
        payload = self.client.request("GET", report_path, params=params)
        rows = require_list(payload, (("data", "list"), ("data", "rows")), "Douyin report")
        return [self._normalize(r, buying_product) for r in rows]

    def _normalize(self, row: Mapping[str, Any], buying_product: str) -> Dict[str, Any]:
        metrics = row.get("metrics") if isinstance(row.get("metrics"), Mapping) else row
        dims = row.get("dimensions") if isinstance(row.get("dimensions"), Mapping) else row
        cost = metrics.get("cost", metrics.get("stat_cost", 0))
        spend_minor = decimal_to_minor(cost)
        return {
            "channel": "douyin", "buying_product": buying_product,
            "campaign_id": str(dims.get("campaign_id") or row.get("campaign_id") or ""),
            "creative_id": str(dims.get("creative_id") or row.get("creative_id") or ""),
            "campaign_name": str(dims.get("campaign_name") or row.get("campaign_name") or ""),
            "arm_id": str(dims.get("creative_id") or dims.get("campaign_id") or row.get("ad_id") or "unattributed"),
            "spend_minor": spend_minor, "impressions": int(metrics.get("show") or metrics.get("impressions") or 0),
            "clicks": int(metrics.get("click") or metrics.get("clicks") or 0),
            "click_conversions": int(float(metrics.get("attribution_convert") or metrics.get("convert") or 0)),
            "view_conversions": 0, "claimed_revenue_minor": decimal_to_minor(metrics.get("pay_order_amount") or metrics.get("gmv") or 0),
            "live_room_id": str(dims.get("live_room_id") or metrics.get("live_room_id") or ""),
            "currency": "CNY",
        }


def map_douyin_lead_quality(leads: list[Mapping[str, Any]], *, ad_rows: Optional[list[Mapping[str, Any]]] = None) -> Dict[str, Any]:
    seen: set[str] = set()
    valid = sql = won = duplicates = 0
    revenue_minor = 0
    for lead in leads:
        lead_id = str(lead.get("lead_id") or lead.get("clue_id") or "")
        if not lead_id:
            raise ValueError("Douyin lead record is missing lead_id/clue_id")
        if lead_id in seen:
            duplicates += 1
            continue
        seen.add(lead_id)
        if lead.get("is_valid", True):
            valid += 1
        if lead.get("sales_accepted", False):
            sql += 1
        if lead.get("closed_won", False):
            won += 1
            revenue_minor += int(lead.get("revenue_minor") or 0)
    spend = sum(int(r.get("spend_minor") or 0) for r in (ad_rows or []))
    return {
        "channel": "douyin", "submitted": len(seen) + duplicates, "unique_leads": len(seen), "duplicates": duplicates,
        "valid_leads": valid, "sales_accepted": sql, "closed_won": won, "spend_minor": spend,
        "verified_revenue_minor": revenue_minor, "cost_per_valid_lead_minor": int(round(spend / float(valid))) if valid and spend else None,
    }
