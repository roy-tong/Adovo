"""Provider routing for read-only connectors; credentials come from environment only."""
from __future__ import annotations

from typing import Any, Dict, Optional

from .live_connectors import default_https_transport
from .overseas_read import InstagramReadConnector, XAdsReadConnector, YouTubeReadConnector
from .douyin_read import DouyinReadConnector
from .tencent_read import TencentAdsReadConnector
from .xiaohongshu_read import XiaohongshuReadConnector
from .bilibili_read import BilibiliReadConnector

PROVIDERS = ("instagram", "youtube", "x", "douyin", "tencent", "xiaohongshu", "bilibili")


def run_connector_read(provider: str, *, account_id: str, op: str, params: Optional[Dict[str, Any]] = None, transport: Any = None) -> Any:
    p = (provider or "").strip().lower()
    args = dict(params or {})
    transport = transport or default_https_transport
    account_id = account_id or str(args.pop("account_id") or "")
    if not account_id:
        raise ValueError("account_id/advertiser_id is required for connector read")
    if p == "instagram":
        return InstagramReadConnector(ad_account_id=account_id, transport=transport).fetch_insights(**args)
    if p == "youtube":
        return YouTubeReadConnector(customer_id=account_id, transport=transport).fetch_video_report(**args)
    if p == "x":
        client = XAdsReadConnector(account_id=account_id, transport=transport)
        if op == "stats":
            return client.fetch_campaign_stats(**args)
        if op == "conversion_events":
            return client.fetch_conversion_events()
        return client.fetch_campaigns()
    if p == "douyin":
        return DouyinReadConnector(advertiser_id=account_id, transport=transport).fetch_report(**args)
    if p == "tencent":
        client = TencentAdsReadConnector(account_id=account_id, transport=transport)
        if op == "adgroups":
            return client.fetch_adgroups(**args)
        return client.fetch_daily_report(**args)
    if p == "xiaohongshu":
        return XiaohongshuReadConnector(advertiser_id=account_id, transport=transport).fetch_report(**args)
    if p == "bilibili":
        return BilibiliReadConnector(account_id=account_id, transport=transport).fetch_report(**args)
    raise ValueError("unsupported read provider %r (allowed: %s)" % (provider, ", ".join(PROVIDERS)))
