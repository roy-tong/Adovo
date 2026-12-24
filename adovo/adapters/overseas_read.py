"""Read-only Instagram, YouTube and X platform connectors."""
from __future__ import annotations

import json
from decimal import Decimal
from typing import Any, Dict, List, Mapping, Optional

from .live_connectors import default_https_transport
from .read_base import HttpTransport, ReadOnlyHttpClient, decimal_to_minor, require_list, require_value


class InstagramReadConnector:
    """Meta Ads Insights filtered to Instagram placements."""

    def __init__(self, *, ad_account_id: str, access_token: Optional[str] = None, transport: HttpTransport = default_https_transport, base_url: str = "https://graph.facebook.com/v21.0") -> None:
        self.account = ad_account_id if ad_account_id.startswith("act_") else "act_" + ad_account_id
        token = require_value(access_token, "ADOVO_META_ACCESS_TOKEN", "Meta read token")
        self.client = ReadOnlyHttpClient(base_url=base_url, transport=transport, headers={"Authorization": "Bearer " + token})

    def fetch_insights(self, *, date_preset: str = "last_30d", instagram_only: bool = True) -> List[Dict[str, Any]]:
        payload = self.client.request("GET", self.account + "/insights", params={
            "level": "ad", "date_preset": date_preset,
            "breakdowns": json.dumps(["publisher_platform", "platform_position"]),
            "action_attribution_windows": json.dumps(["1d_view", "7d_click"]),
            "fields": "campaign_name,ad_name,ad_id,spend,impressions,clicks,actions,action_values,account_currency",
        })
        rows = require_list(payload, (("data",),), "Meta insights")
        out = []
        for row in rows:
            platform = str(row.get("publisher_platform") or "")
            if instagram_only and platform and platform.lower() != "instagram":
                continue
            click_conv = 0
            view_conv = 0
            for action in row.get("actions") or []:
                if str(action.get("action_type")) in ("purchase", "omni_purchase", "lead", "offsite_conversion.fb_pixel_purchase"):
                    click_conv += int(float(action.get("7d_click") or action.get("value") or 0))
                    view_conv += int(float(action.get("1d_view") or 0))
            claimed = 0
            for value in row.get("action_values") or []:
                if str(value.get("action_type")) in ("purchase", "omni_purchase"):
                    claimed += int(float(value.get("value") or 0) * 100)
            out.append({
                "channel": "instagram" if platform.lower() == "instagram" else "meta",
                "placement": platform or "unknown", "campaign_name": str(row.get("campaign_name") or ""),
                "arm_id": str(row.get("ad_name") or row.get("ad_id") or "unattributed"),
                "spend_minor": decimal_to_minor(row.get("spend")), "impressions": int(row.get("impressions") or 0),
                "clicks": int(row.get("clicks") or 0), "click_conversions": click_conv, "view_conversions": view_conv,
                "claimed_revenue_minor": claimed, "currency": str(row.get("account_currency") or "USD"),
            })
        return out


class YouTubeReadConnector:
    """Google Ads read-only video, Demand Gen and placement diagnostics via GAQL."""

    def __init__(self, *, customer_id: str, developer_token: Optional[str] = None, access_token: Optional[str] = None, transport: HttpTransport = default_https_transport, base_url: str = "https://googleads.googleapis.com/v18") -> None:
        self.customer_id = customer_id.replace("-", "").strip()
        dev = require_value(developer_token, "ADOVO_GOOGLE_DEV_TOKEN", "Google developer token")
        oauth = require_value(access_token, "ADOVO_GOOGLE_ACCESS_TOKEN", "Google OAuth token")
        self.client = ReadOnlyHttpClient(base_url=base_url, transport=transport, headers={"developer-token": dev, "Authorization": "Bearer " + oauth})

    def query_gaql(self, gaql: str) -> List[Dict[str, Any]]:
        payload = self.client.request("POST", "customers/%s/googleAds:search" % self.customer_id, payload={"query": gaql})
        return require_list(payload, (("results",),), "Google GAQL")

    def fetch_video_report(self, *, days: int = 30, currency: str = "USD") -> List[Dict[str, Any]]:
        if days not in range(1, 366):
            raise ValueError("days out of range")
        gaql = (
            "SELECT campaign.id, campaign.name, campaign.advertising_channel_type, segments.device, "
            "segments.ad_network_type, metrics.cost_micros, metrics.impressions, metrics.clicks, metrics.conversions, "
            "metrics.view_through_conversions, metrics.conversions_value, metrics.video_views "
            "FROM campaign WHERE segments.date DURING LAST_%d_DAYS AND campaign.advertising_channel_type IN ('VIDEO', 'DEMAND_GEN')" % days
        )
        out = []
        for item in self.query_gaql(gaql):
            campaign = item.get("campaign")
            metrics = item.get("metrics")
            if not isinstance(campaign, Mapping) or not isinstance(metrics, Mapping):
                raise ValueError("field drift in Google video report")
            segments = item.get("segments") or {}
            out.append({
                "channel": "youtube", "campaign_id": str(campaign.get("id") or ""), "campaign_name": str(campaign.get("name") or ""),
                "campaign_type": str(campaign.get("advertisingChannelType") or campaign.get("advertising_channel_type") or ""),
                "device": str(segments.get("device") or ""), "network": str(segments.get("adNetworkType") or segments.get("ad_network_type") or ""),
                "spend_minor": int(round(float(metrics.get("costMicros") or metrics.get("cost_micros") or 0) / 10000.0)),
                "impressions": int(metrics.get("impressions") or 0), "clicks": int(metrics.get("clicks") or 0),
                "click_conversions": int(float(metrics.get("conversions") or 0)), "view_conversions": int(metrics.get("viewThroughConversions") or 0),
                "claimed_revenue_minor": int(round(float(metrics.get("conversionsValue") or 0) * 100)), "video_views": int(metrics.get("videoViews") or 0),
                "currency": currency.upper(),
            })
        return out


class XAdsReadConnector:
    """Official X Ads v12 read endpoints for campaigns, analytics and conversion tags."""

    def __init__(self, *, account_id: str, access_token: Optional[str] = None, transport: HttpTransport = default_https_transport, base_url: str = "https://ads-api.x.com/12") -> None:
        self.account_id = account_id.strip()
        token = require_value(access_token, "ADOVO_X_ACCESS_TOKEN", "X Ads OAuth token")
        self.client = ReadOnlyHttpClient(base_url=base_url, transport=transport, headers={"Authorization": "Bearer " + token})

    def fetch_campaigns(self) -> List[Dict[str, Any]]:
        return require_list(self.client.request("GET", "accounts/%s/campaigns" % self.account_id), (("data",),), "X campaigns")

    def fetch_campaign_stats(self, *, entity_ids: list[str], start_time: str, end_time: str, currency: str = "USD") -> List[Dict[str, Any]]:
        if not entity_ids:
            return []
        payload = self.client.request("GET", "stats/accounts/%s" % self.account_id, params={
            "entity": "CAMPAIGN", "entity_ids": ",".join(entity_ids[:20]),
            "start_time": start_time, "end_time": end_time, "granularity": "DAY",
            "metric_groups": "ENGAGEMENT,BILLING,CONVERSION",
        })
        rows = require_list(payload, (("data",),), "X campaign stats")
        by_id = {str(r.get("id")): r for r in rows}
        out = []
        for eid in entity_ids:
            row = by_id.get(str(eid))
            if not row:
                continue
            metrics = row.get("metrics") or {}
            impressions = sum(int(v or 0) for v in metrics.get("impressions") or [])
            clicks = sum(int(v or 0) for v in metrics.get("clicks") or metrics.get("url_clicks") or [])
            conversions = sum(int(v or 0) for key in ("conversions", "website_conversions", "purchases") for v in (metrics.get(key) or []))
            micro_values = metrics.get("billed_charge_local_micro")
            if micro_values is not None:
                spend_minor = int(round(sum(Decimal(str(v or 0)) for v in micro_values) / Decimal(10000)))
            else:
                spend_values = metrics.get("billed_charge") or []
                spend_minor = decimal_to_minor(sum(Decimal(str(v or 0)) for v in spend_values))
            out.append({
                "channel": "x", "campaign_id": str(eid), "campaign_name": str(row.get("name") or eid),
                "arm_id": str(eid), "spend_minor": spend_minor, "impressions": impressions, "clicks": clicks,
                "click_conversions": conversions, "view_conversions": 0, "claimed_revenue_minor": 0, "currency": currency.upper(),
                "attribution_windows": {k: metrics.get(k) for k in ("engagement_window", "view_window") if k in metrics},
            })
        return out

    def fetch_conversion_events(self) -> List[Dict[str, Any]]:
        return require_list(self.client.request("GET", "accounts/%s/conversion_events" % self.account_id), (("data",),), "X conversion events")
