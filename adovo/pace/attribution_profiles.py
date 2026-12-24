"""Versioned attribution profiles, conversion deduplication and qualified-lead funnels."""
from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional, Sequence

from ..schemas import canonical_sha256, make_id, require_minor_int, utc_now_iso
from ..store import PaceStore
from ..verdicts import aggregate_checks
from .channel_capability import get_channel_capability
from .channel_catalog import normalize_channel

WINDOW_KEYS = ("post_engagement_days", "post_view_days")


def create_attribution_profile(
    store: PaceStore,
    *,
    channel: str,
    event_name: str,
    actor: str,
    effective_from: str,
    overrides: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    defaults = get_channel_capability(channel)["attribution"]
    settings = dict(defaults)
    settings.update(overrides or {})
    for key in WINDOW_KEYS:
        if settings.get(key) is not None and (isinstance(settings[key], bool) or int(settings[key]) not in range(0, 91)):
            raise ValueError("%s must be an integer between 0 and 90 days" % key)
    if settings.get("post_engagement_days") in (None, 0) and settings.get("post_view_days") in (None, 0):
        raise ValueError("at least one attribution window must be positive")
    core = {"channel": normalize_channel(channel), "event_name": event_name, "settings": settings, "effective_from": effective_from}
    doc = {
        "schema": "adovo.attribution-profile-snapshot/1",
        "profile_id": make_id("att"), "profile_sha256": canonical_sha256(core),
        **core, "actor": actor.strip(), "created_at": utc_now_iso(), "version": 1,
    }
    store.save_artifact("exports", doc["profile_id"], doc)
    store.append_event("attribution_profile.created", {"profile_id": doc["profile_id"], "profile_sha256": doc["profile_sha256"]}, actor=actor)
    return doc


def compare_attribution_periods(*, previous_profile: Mapping[str, Any], current_profile: Mapping[str, Any]) -> Dict[str, Any]:
    previous = previous_profile.get("settings") or {}
    current = current_profile.get("settings") or {}
    changed = {key: {"previous": previous.get(key), "current": current.get(key)} for key in set(previous) | set(current) if previous.get(key) != current.get(key)}
    return {
        "schema": "adovo.attribution-period-comparability/1",
        "comparable": not changed,
        "verdict": "PASS" if not changed else "BLOCKED",
        "changed_settings": changed,
        "reason": "Periods with different attribution settings must not be compared as like-for-like." if changed else "Attribution settings match.",
    }


def deduplicate_conversion_events(events: Sequence[Mapping[str, Any]], *, dedup_field: str = "conversion_id") -> Dict[str, Any]:
    seen: Dict[tuple[str, str], Dict[str, Any]] = {}
    duplicates = 0
    for event in events:
        value = str(event.get(dedup_field) or "").strip()
        name = str(event.get("event_name") or event.get("conversion_event") or "").strip()
        if not value or not name:
            raise ValueError("each conversion event requires event_name and %s" % dedup_field)
        key = (name, value)
        if key in seen:
            duplicates += 1
            continue
        seen[key] = dict(event)
    items = list(seen.values())
    click_count = sum(1 for e in items if bool(e.get("is_link_click", True)))
    social_engagement_count = sum(1 for e in items if not bool(e.get("is_link_click", True)) and str(e.get("interaction_type") or "link") != "view")
    view_count = sum(1 for e in items if str(e.get("interaction_type") or "") == "view")
    return {
        "schema": "adovo.deduplicated-conversions/1", "dedup_field": dedup_field,
        "input_count": len(events), "unique_count": len(items), "duplicate_count": duplicates,
        "link_click_conversions": click_count, "social_engagement_conversions": social_engagement_count, "view_conversions": view_count,
        "events": items, "note": "Platform-reported attribution categories are diagnostic and are not summed into verified orders.",
    }


def build_qualified_lead_funnel(
    *,
    leads: Sequence[Mapping[str, Any]],
    spend_rows: Sequence[Mapping[str, Any]] = (),
    currency: str = "USD",
) -> Dict[str, Any]:
    unique: Dict[str, Mapping[str, Any]] = {}
    duplicates = 0
    for lead in leads:
        lead_id = str(lead.get("lead_id") or lead.get("source_record_id") or "").strip()
        if not lead_id:
            raise ValueError("each lead requires lead_id")
        if lead_id in unique:
            duplicates += 1
            continue
        unique[lead_id] = lead
    groups: Dict[tuple[str, str], Dict[str, Any]] = {}
    for lead in unique.values():
        channel = normalize_channel(str(lead.get("channel") or ""))
        strategy = str(lead.get("strategy_id") or "unassigned")
        key = (channel, strategy)
        b = groups.setdefault(key, {
            "channel": channel, "strategy_id": strategy, "currency": currency,
            "submitted": 0, "valid": 0, "sales_accepted": 0, "appointment_held": 0, "closed_won": 0,
            "revenue_minor": 0, "spend_minor": 0, "rights_and_service_fee_minor": 0,
        })
        b["submitted"] += 1
        if bool(lead.get("is_valid", True)):
            b["valid"] += 1
        if bool(lead.get("sales_accepted", False)):
            b["sales_accepted"] += 1
        if bool(lead.get("appointment_held", False)):
            b["appointment_held"] += 1
        if bool(lead.get("closed_won", False)):
            b["closed_won"] += 1
            b["revenue_minor"] += require_minor_int(int(lead.get("revenue_minor") or 0), "revenue_minor")
    for row in spend_rows:
        key = (normalize_channel(str(row.get("channel") or "")), str(row.get("strategy_id") or "unassigned"))
        if key in groups:
            groups[key]["spend_minor"] += require_minor_int(int(row.get("spend_minor") or 0), "spend_minor")
            groups[key]["rights_and_service_fee_minor"] += require_minor_int(int(row.get("rights_and_service_fee_minor") or 0), "rights_and_service_fee_minor")
    rows = []
    for b in groups.values():
        full_cost = b["spend_minor"] + b["rights_and_service_fee_minor"]
        b["full_cost_minor"] = full_cost
        b["qualified_lead_rate"] = round(b["valid"] / float(b["submitted"]), 4) if b["submitted"] else None
        b["close_rate_from_valid"] = round(b["closed_won"] / float(b["valid"]), 4) if b["valid"] else None
        b["cost_per_valid_lead_minor"] = int(round(full_cost / float(b["valid"]))) if b["valid"] else None
        b["cost_per_closed_deal_minor"] = int(round(full_cost / float(b["closed_won"]))) if b["closed_won"] else None
        rows.append(b)
    rows.sort(key=lambda r: (r["channel"], r["strategy_id"]))
    return {
        "schema": "adovo.qualified-lead-funnel/1", "currency": currency,
        "duplicate_leads_ignored": duplicates, "input_leads": len(leads), "unique_leads": len(unique),
        "rows": rows,
    }
