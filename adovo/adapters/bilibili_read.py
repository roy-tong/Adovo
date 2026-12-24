"""Bilibili reporting adapter and creator/media full-cost aggregation."""
from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional

from .live_connectors import default_https_transport
from .read_base import HttpTransport, ReadOnlyHttpClient, decimal_to_minor, require_list, require_value


class BilibiliReadConnector:
    def __init__(self, *, account_id: str, access_token: Optional[str] = None, transport: HttpTransport = default_https_transport, base_url: str = "https://ad.bilibili.com") -> None:
        self.account_id = account_id.strip()
        token = require_value(access_token, "ADOVO_BILI_ACCESS_TOKEN", "Bilibili reporting token")
        self.client = ReadOnlyHttpClient(base_url=base_url, transport=transport, headers={"Authorization": "Bearer " + token})

    def fetch_report(self, *, report_path: str, start_date: str, end_date: str, extra_params: Optional[Mapping[str, Any]] = None) -> List[Dict[str, Any]]:
        if not report_path.startswith("/"):
            raise ValueError("report_path must be an absolute API path")
        params: Dict[str, Any] = dict(self._base_params) if hasattr(self, "_base_params") else {"account_id": self.account_id}
        params.update({"start_date": start_date, "end_date": end_date})
        params.update(extra_params or {})
        method = "POST" if report_path.endswith("query") else "GET"
        payload = self.client.request(method, report_path, params=params, payload=params if method == "POST" else None)
        rows = require_list(payload, (("data", "list"), ("data",)), "Bilibili report")
        return [self._normalize(r) for r in rows]

    @staticmethod
    def _normalize(row: Mapping[str, Any]) -> Dict[str, Any]:
        return {
            "channel": "bilibili", "content_id": str(row.get("avid") or row.get("bvid") or row.get("content_id") or ""),
            "creator_uid": str(row.get("up_mid") or row.get("creator_uid") or ""),
            "campaign_name": str(row.get("campaign_name") or ""), "arm_id": str(row.get("unit_id") or row.get("creative_id") or row.get("avid") or "unattributed"),
            "spend_minor": decimal_to_minor(row.get("cost") or row.get("spend") or 0),
            "impressions": int(row.get("show_count") or row.get("impressions") or 0),
            "clicks": int(row.get("click_count") or row.get("clicks") or 0),
            "click_conversions": int(row.get("convert_cnt") or row.get("conversions") or 0),
            "view_conversions": 0, "claimed_revenue_minor": decimal_to_minor(row.get("gmv") or 0), "currency": "CNY",
        }


def build_bilibili_full_cost(*, media_rows: list[Mapping[str, Any]], huahuo_rows: list[Mapping[str, Any]], production_rows: list[Mapping[str, Any]] = ()) -> Dict[str, Any]:
    media = sum(int(r.get("spend_minor") or 0) for r in media_rows)
    huahuo = sum(decimal_to_minor(r.get("order_price") or r.get("fee") or 0) for r in huahuo_rows)
    production = sum(int(r.get("fee_minor") or 0) for r in production_rows)
    total = media + huahuo + production
    revenue = sum(int(r.get("verified_revenue_minor") or 0) for r in media_rows) + sum(int(r.get("verified_revenue_minor") or 0) for r in huahuo_rows)
    return {
        "channel": "bilibili", "currency": "CNY", "media_spend_minor": media, "huahuo_cost_minor": huahuo,
        "production_cost_minor": production, "full_cost_minor": total, "verified_revenue_minor": revenue,
        "media_roas_excluding_creator_cost": round(revenue / float(media), 3) if media and revenue > 0 else None,
        "verified_poas": round(revenue / float(total), 3) if total and revenue > 0 else None,
        "full_cost_poas_denominator_minor": total,
        "note": "Play counts are never converted to revenue; missing order evidence stays unproven.",
    }
