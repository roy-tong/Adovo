"""Canonical outcome vocabulary and channel capability profiles for all supported channels."""
from __future__ import annotations

from copy import deepcopy
from typing import Any, Dict, Mapping, Optional, Sequence, Tuple

from ..schemas import LIVE_API_CHANNELS
from .channel_catalog import OBJECTIVES, get_playbook, normalize_channel

OUTCOME_EVENTS: Dict[str, Dict[str, Any]] = {
    "qualified_reach": {"stage": "awareness", "revenue_outcome": False, "label": "有效触达"},
    "qualified_view": {"stage": "awareness", "revenue_outcome": False, "label": "有效观看"},
    "content_engagement": {"stage": "engagement", "revenue_outcome": False, "label": "内容互动"},
    "profile_follow": {"stage": "engagement", "revenue_outcome": False, "label": "账号关注"},
    "qualified_visit": {"stage": "consideration", "revenue_outcome": False, "label": "合格访问"},
    "lead_submitted": {"stage": "leads", "revenue_outcome": False, "label": "提交线索"},
    "qualified_lead": {"stage": "leads", "revenue_outcome": True, "label": "合格线索"},
    "sales_accepted_lead": {"stage": "leads", "revenue_outcome": True, "label": "销售认可线索"},
    "appointment_held": {"stage": "leads", "revenue_outcome": True, "label": "实际到会"},
    "store_visit_verified": {"stage": "leads", "revenue_outcome": True, "label": "已核到店"},
    "poi_redemption": {"stage": "sales", "revenue_outcome": True, "label": "团购核销"},
    "new_customer_order": {"stage": "sales", "revenue_outcome": True, "label": "新客订单"},
    "live_new_customer_order": {"stage": "sales", "revenue_outcome": True, "label": "直播新客订单"},
    "verified_net_cash": {"stage": "sales", "revenue_outcome": True, "label": "已核验净回款"},
}

OBJECTIVE_OUTCOMES: Dict[str, Tuple[str, ...]] = {
    "awareness": ("qualified_reach", "qualified_view"),
    "consideration": ("qualified_view", "qualified_visit"),
    "engagement": ("content_engagement", "profile_follow"),
    "leads": ("lead_submitted", "qualified_lead", "sales_accepted_lead", "appointment_held", "store_visit_verified"),
    "sales": ("poi_redemption", "new_customer_order", "live_new_customer_order", "verified_net_cash"),
}

CHANNEL_NATIVE_OUTCOMES: Dict[str, Tuple[str, ...]] = {
    "wechat_official": ("qualified_reach", "profile_follow", "qualified_visit", "lead_submitted", "qualified_lead", "new_customer_order"),
    "xiaohongshu": ("qualified_view", "content_engagement", "lead_submitted", "qualified_lead", "new_customer_order", "verified_net_cash"),
    "douyin": ("qualified_view", "content_engagement", "lead_submitted", "qualified_lead", "new_customer_order", "live_new_customer_order", "poi_redemption"),
    "wechat_channels": ("qualified_view", "content_engagement", "profile_follow", "lead_submitted", "new_customer_order", "live_new_customer_order"),
    "bilibili": ("qualified_view", "content_engagement", "qualified_visit", "lead_submitted", "new_customer_order"),
    "meta": ("qualified_reach", "qualified_view", "content_engagement", "qualified_visit", "lead_submitted", "qualified_lead", "new_customer_order"),
    "instagram": ("qualified_reach", "qualified_view", "content_engagement", "profile_follow", "qualified_visit", "lead_submitted", "new_customer_order"),
    "google": ("qualified_view", "content_engagement", "qualified_visit", "lead_submitted", "qualified_lead", "new_customer_order", "verified_net_cash"),
    "youtube": ("qualified_reach", "qualified_view", "content_engagement", "qualified_visit", "lead_submitted", "qualified_lead", "appointment_held", "new_customer_order"),
    "tiktok": ("qualified_view", "content_engagement", "lead_submitted", "qualified_lead", "new_customer_order", "live_new_customer_order"),
    "x": ("qualified_reach", "content_engagement", "profile_follow", "qualified_visit", "lead_submitted", "qualified_lead", "new_customer_order"),
}

ATTRIBUTION_PROFILES: Dict[str, Dict[str, Any]] = {
    "x": {"post_engagement_days": 30, "post_view_days": 1, "engagement_includes_social_actions": True, "dedup_field": "conversion_id", "reporting_delay_hours": 48},
    "meta": {"post_engagement_days": 7, "post_view_days": 1, "engagement_includes_social_actions": False, "dedup_field": "event_id", "reporting_delay_hours": 48},
    "instagram": {"post_engagement_days": 7, "post_view_days": 1, "engagement_includes_social_actions": False, "dedup_field": "event_id", "reporting_delay_hours": 48},
    "tiktok": {"post_engagement_days": 7, "post_view_days": 1, "engagement_includes_social_actions": False, "dedup_field": "event_id", "reporting_delay_hours": 24},
}


def get_channel_capability(channel: str) -> Dict[str, Any]:
    normalized = normalize_channel(channel)
    playbook = get_playbook(normalized)
    has_live = normalized in LIVE_API_CHANNELS
    attribution = ATTRIBUTION_PROFILES.get(normalized, {
        "post_engagement_days": None, "post_view_days": None,
        "engagement_includes_social_actions": False, "dedup_field": None, "reporting_delay_hours": None,
    })
    objectives = {}
    for obj in OBJECTIVES:
        native = [o for o in OBJECTIVE_OUTCOMES[obj] if o in CHANNEL_NATIVE_OUTCOMES[normalized]]
        objectives[obj] = {
            "supported": bool(native),
            "campaign": playbook["campaign_by_objective"][obj],
            "outcome_events": native,
            "success_outcome": native[-1] if native else None,
        }
    return {
        "schema": "adovo.channel-capability-profile/1",
        "channel": normalized,
        "display_name": playbook["display_name"],
        "market": playbook["market"],
        "buying_platform": playbook["buying_platform"],
        "objectives": objectives,
        "destination_types": list(playbook["destination_types"]),
        "creative_formats": list(playbook["creative_formats"]),
        "tracking_params": list(playbook["tracking_params"]),
        "attribution": attribution,
        "execution": {
            "offline_pack": True,
            "read_api": has_live,
            "paused_write_api": has_live,
            "live_adapter": has_live,
            "level": "paused_write_api" if has_live else "offline_only",
        },
        "outcome_vocabulary_version": 1,
        "reviewed_at": playbook["reviewed_at"],
    }


def validate_channel_request(
    channel: str,
    *,
    objective: str,
    destination_type: Optional[str] = None,
    outcome_event: Optional[str] = None,
) -> Dict[str, Any]:
    profile = get_channel_capability(channel)
    obj = (objective or "").strip().lower()
    if obj not in profile["objectives"]:
        raise ValueError("objective %r is not supported for %s" % (objective, profile["channel"]))
    if destination_type and destination_type not in profile["destination_types"]:
        raise ValueError("destination_type %r is not supported for %s" % (destination_type, profile["channel"]))
    if outcome_event:
        if outcome_event not in OUTCOME_EVENTS:
            raise ValueError("unknown outcome_event %r" % outcome_event)
        allowed = profile["objectives"][obj]["outcome_events"]
        if outcome_event not in allowed:
            raise ValueError("outcome_event %r does not match objective %s on %s" % (outcome_event, obj, profile["channel"]))
    return profile


def outcome_metadata(outcome_event: str) -> Dict[str, Any]:
    if outcome_event not in OUTCOME_EVENTS:
        raise ValueError("unknown outcome_event %r" % outcome_event)
    return deepcopy(OUTCOME_EVENTS[outcome_event])


def all_capability_profiles() -> Dict[str, Dict[str, Any]]:
    from ..schemas import SUPPORTED_CHANNELS
    return {ch: get_channel_capability(ch) for ch in SUPPORTED_CHANNELS}
