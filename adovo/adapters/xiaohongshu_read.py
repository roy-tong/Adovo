"""Xiaohongshu Spotlight read-only report and note/keyword quality mapping."""
from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional

from .live_connectors import default_https_transport
from .read_base import HttpTransport, ReadOnlyHttpClient, decimal_to_minor, require_list, require_value


class XiaohongshuReadConnector:
    def __init__(self, *, advertiser_id: str, access_token: Optional[str] = None, transport: HttpTransport = default_https_transport, base_url: str = "https://adapi.xiaohongshu.com/api/open") -> None:
        self.advertiser_id = advertiser_id.strip()
        token = require_value(access_token, "ADOVO_XHS_ACCESS_TOKEN", "Xiaohongshu access token")
        self.client = ReadOnlyHttpClient(base_url=base_url, transport=transport, headers={"Access-Token": token})

    def fetch_report(self, *, report_path: str, start_date: str, end_date: str, lane: str) -> List[Dict[str, Any]]:
        if lane not in ("feed", "search", "all"):
            raise ValueError("lane must be feed, search or all")
        if "/report" not in report_path:
            raise ValueError("report_path must reference a report endpoint")
        payload = self.client.request("POST", report_path, payload={
            "advertiser_id": self.advertiser_id, "start_date": start_date, "end_date": end_date,
            "placement": lane if lane != "all" else "",
        })
        rows = require_list(payload, (("data", "list"), ("data",)), "Xiaohongshu report")
        return [self._normalize(r, lane) for r in rows]

    @staticmethod
    def _normalize(row: Mapping[str, Any], lane: str) -> Dict[str, Any]:
        actual_lane = str(row.get("placement_type") or row.get("lane") or lane)
        cost = row.get("cost", row.get("fee", 0))
        return {
            "channel": "xiaohongshu", "placement_lane": "search" if "search" in actual_lane else "feed",
            "campaign_id": str(row.get("campaign_id") or row.get("campaignId") or ""),
            "campaign_name": str(row.get("campaign_name") or row.get("campaignName") or ""),
            "arm_id": str(row.get("note_id") or row.get("noteId") or row.get("creative_id") or "unattributed"),
            "note_id": str(row.get("note_id") or row.get("noteId") or ""), "keyword": str(row.get("keyword") or ""),
            "spend_minor": decimal_to_minor(cost), "impressions": int(row.get("impression") or row.get("impressions") or 0),
            "clicks": int(row.get("click") or row.get("clicks") or 0),
            "click_conversions": int(float(row.get("conversion") or row.get("convert_cnt") or row.get("msg_leads_cnt") or 0)),
            "view_conversions": 0, "claimed_revenue_minor": decimal_to_minor(row.get("pay_amount") or row.get("transaction_amount") or 0),
            "currency": "CNY",
        }


def build_note_keyword_ledger(rows: list[Mapping[str, Any]], leads: list[Mapping[str, Any]] = ()) -> Dict[str, Any]:
    buckets: Dict[tuple[str, str], Dict[str, Any]] = {}
    for row in rows:
        lane = str(row.get("placement_lane") or "feed")
        note = str(row.get("note_id") or row.get("arm_id") or "unattributed")
        key = (lane, note)
        b = buckets.setdefault(key, {"placement_lane": lane, "note_id": note, "spend_minor": 0, "impressions": 0, "clicks": 0, "platform_conversions": 0, "valid_leads": 0, "orders": 0})
        b["spend_minor"] += int(row.get("spend_minor") or 0)
        b["impressions"] += int(row.get("impressions") or 0)
        b["clicks"] += int(row.get("clicks") or 0)
        b["platform_conversions"] += int(row.get("click_conversions") or 0)
    for lead in leads:
        note = str(lead.get("note_id") or "unattributed")
        lane = str(lead.get("placement_lane") or "feed")
        b = buckets.get((lane, note))
        if b and lead.get("is_valid", True):
            b["valid_leads"] += 1
            if lead.get("closed_won", False):
                b["orders"] += 1
    return {"channel": "xiaohongshu", "rows": sorted(buckets.values(), key=lambda r: (r["placement_lane"], r["note_id"])), "interaction_is_revenue": False}
