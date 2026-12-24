"""Tencent Ads read-only reporting and WeChat identity-to-order association."""
from __future__ import annotations

import hashlib
import json
from typing import Any, Dict, List, Mapping, Optional

from .live_connectors import default_https_transport
from .read_base import HttpTransport, ReadOnlyHttpClient, decimal_to_minor, require_list, require_value


class TencentAdsReadConnector:
    def __init__(self, *, account_id: str, access_token: Optional[str] = None, transport: HttpTransport = default_https_transport, base_url: str = "https://api.e.qq.com/v3.0") -> None:
        self.account_id = account_id.strip()
        token = require_value(access_token, "ADOVO_TENCENT_ACCESS_TOKEN", "Tencent Ads access token")
        self.client = ReadOnlyHttpClient(base_url=base_url, transport=transport, headers={},)
        self._base_params = {"access_token": token, "account_id": self.account_id}

    def fetch_daily_report(self, *, start_date: str, end_date: str, level: str = "REPORT_LEVEL_ADGROUP", placement: str = "") -> List[Dict[str, Any]]:
        fields = ["date", "campaign_id", "campaign_name", "adgroup_id", "adgroup_name", "spend", "view_count", "click", "conversions_count", "conversions_value"]
        params: Dict[str, Any] = dict(self._base_params)
        params.update({"start_date": start_date, "end_date": end_date, "level": level, "fields": json.dumps(fields), "page_size": 100})
        if placement:
            params["group_by"] = json.dumps(["placement"])
        payload = self.client.request("GET", "daily_reports/get", params=params)
        rows = require_list(payload, (("data", "list"),), "Tencent daily report")
        return [self._normalize(r, placement) for r in rows]

    def fetch_adgroups(self, *, page_size: int = 100) -> List[Dict[str, Any]]:
        params = dict(self._base_params)
        params.update({"fields": json.dumps(["adgroup_id", "campaign_id", "adgroup_name", "configured_status", "optimization_goal", "bid_mode"]), "page_size": page_size})
        payload = self.client.request("GET", "adgroups/get", params=params)
        return require_list(payload, (("data", "list"),), "Tencent adgroups")

    @staticmethod
    def _normalize(row: Mapping[str, Any], placement: str) -> Dict[str, Any]:
        return {
            "channel": "wechat_official" if placement == "公众号" else ("wechat_channels" if placement == "视频号" else "wechat_official"),
            "placement": placement or "tencent_report", "campaign_id": str(row.get("campaign_id") or ""),
            "campaign_name": str(row.get("campaign_name") or ""), "arm_id": str(row.get("adgroup_id") or "unattributed"),
            "spend_minor": decimal_to_minor(row.get("spend")), "impressions": int(row.get("view_count") or row.get("impressions") or 0),
            "clicks": int(row.get("click") or 0), "click_conversions": int(row.get("conversions_count") or 0),
            "view_conversions": 0, "claimed_revenue_minor": decimal_to_minor(row.get("conversions_value")), "currency": "CNY",
        }


def link_wechat_attribution(*, follow_events: list[Mapping[str, Any]], orders: list[Mapping[str, Any]]) -> Dict[str, Any]:
    """Link follows to orders using authorized openid hashes without storing raw openid."""
    follows: Dict[str, Mapping[str, Any]] = {}
    for follow in follow_events:
        openid = str(follow.get("openid") or follow.get("wechat_openid") or "")
        if not openid or not follow.get("aid"):
            raise ValueError("each follow link record needs openid and AID")
        digest = hashlib.sha256(openid.encode("utf-8")).hexdigest()
        follows[digest] = {"aid": str(follow["aid"]), "campaign_id": str(follow.get("campaign_id") or ""), "openid_hash": digest, "trace_id": str(follow.get("trace_id") or "")}
    linked = []
    unlinked = 0
    for order in orders:
        openid = str(order.get("wechat_openid") or order.get("openid") or "")
        digest = hashlib.sha256(openid.encode("utf-8")).hexdigest() if openid else ""
        match = follows.get(digest)
        if not match:
            unlinked += 1
            continue
        linked.append({
            "order_id": str(order.get("order_id") or ""), "aid": match["aid"], "campaign_id": match["campaign_id"],
            "openid_hash": digest, "gross_amount_minor": int(order.get("gross_amount_minor") or 0), "currency": str(order.get("currency") or "CNY"),
        })
    return {"linked_orders": linked, "unlinked_order_count": unlinked, "follow_identity_count": len(follows), "raw_openid_stored": False}
