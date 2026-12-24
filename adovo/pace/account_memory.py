"""AccountMemory (adovo.account-memory/1) & BossOverride ledger (adovo.boss-override/1).

Provides longitudinal single-account business context, historical campaign lessons,
and boss override tracking so Adovo compounds understanding of one business over time.
"""
from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional, Sequence

from ..schemas import (
    SCHEMA_ACCOUNT_MEMORY,
    SCHEMA_BOSS_OVERRIDE,
    SUPPORTED_CHANNELS,
    make_id,
    require_currency,
    require_minor_int,
    utc_now_iso,
)
from ..store import PaceStore


def _memory_key(account_id: str) -> str:
    cleaned = "".join(ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in (account_id or "default").strip())
    return "acct_%s" % (cleaned or "default")


def _normalize_channel(channel: str) -> str:
    raw = (channel or "wechat_official").strip().lower()
    if raw in ("wechat_mp", "tencent_ads"):
        return "wechat_official"
    if raw not in SUPPORTED_CHANNELS:
        raise ValueError("unsupported channel %r (allowed: %s)" % (channel, ", ".join(SUPPORTED_CHANNELS)))
    return raw


def load_or_init_account_memory(
    store: PaceStore,
    *,
    account_id: str = "default",
    channel: str = "wechat_official",
    account_name: str = "",
    positioning: str = "",
    currency: str = "CNY",
) -> Dict[str, Any]:
    """Load an existing account memory document or initialize a clean one."""
    key = _memory_key(account_id)
    try:
        doc = store.load_artifact("memory", key)
        return doc
    except FileNotFoundError:
        pass

    ch = _normalize_channel(channel)
    curr = require_currency(currency)
    now = utc_now_iso()
    doc: Dict[str, Any] = {
        "schema": SCHEMA_ACCOUNT_MEMORY,
        "account_id": account_id or "default",
        "memory_key": key,
        "channel": ch,
        "account_name": account_name.strip(),
        "positioning": positioning.strip(),
        "currency": curr,
        "target_audience": "",
        "unit_economics": {
            "target_unit_cost_minor": None,
            "gross_margin_bps": None,
            "repeat_purchase_note": "",
            "cash_flow_constraint": "",
        },
        "baselines": {
            "avg_reads": None,
            "median_reads": None,
            "read_to_share_rate": None,
            "read_to_follow_rate": None,
            "historical_unfollow_rate": None,
            "conversion_lag_hours": 24,
            "sample_articles": 0,
        },
        "banned_claims": [],
        "redlines": [],
        "channel_preferences": {},
        "historical_ads": [],
        "creative_dna_summary": {},
        "lessons": [],
        "override_ids": [],
        "created_at": now,
        "updated_at": now,
    }
    store.save_artifact("memory", key, doc)
    store.append_event("memory.initialized", {"account_id": doc["account_id"], "channel": ch, "currency": curr})
    return doc


def update_account_memory(
    store: PaceStore,
    *,
    account_id: str = "default",
    updates: Mapping[str, Any],
) -> Dict[str, Any]:
    """Merge validated updates into longitudinal account memory."""
    ch_hint = str(updates.get("channel") or "wechat_official")
    curr_hint = str(updates.get("currency") or "CNY")
    doc = load_or_init_account_memory(store, account_id=account_id, channel=ch_hint, currency=curr_hint)

    if "channel" in updates and updates["channel"]:
        doc["channel"] = _normalize_channel(str(updates["channel"]))
    if "currency" in updates and updates["currency"]:
        doc["currency"] = require_currency(updates["currency"])
    for str_field in ("account_name", "positioning", "target_audience"):
        if str_field in updates and updates[str_field] is not None:
            doc[str_field] = str(updates[str_field]).strip()
    if "banned_claims" in updates and updates["banned_claims"] is not None:
        merged = set(doc.get("banned_claims") or [])
        merged.update(str(x).strip() for x in updates["banned_claims"] if str(x).strip())
        doc["banned_claims"] = sorted(merged)
    if "redlines" in updates and updates["redlines"] is not None:
        merged_r = list(doc.get("redlines") or [])
        for item in updates["redlines"]:
            text = str(item).strip()
            if text and text not in merged_r:
                merged_r.append(text)
        doc["redlines"] = merged_r
    if isinstance(updates.get("unit_economics"), Mapping):
        ue = dict(doc.get("unit_economics") or {})
        incoming = updates["unit_economics"]
        if "target_unit_cost_minor" in incoming and incoming["target_unit_cost_minor"] is not None:
            ue["target_unit_cost_minor"] = require_minor_int(incoming["target_unit_cost_minor"], "target_unit_cost_minor")
        for k in ("gross_margin_bps", "repeat_purchase_note", "cash_flow_constraint"):
            if k in incoming and incoming[k] is not None:
                ue[k] = incoming[k]
        doc["unit_economics"] = ue
    if isinstance(updates.get("baselines"), Mapping):
        bl = dict(doc.get("baselines") or {})
        for k, v in updates["baselines"].items():
            if v is not None:
                bl[k] = v
        doc["baselines"] = bl
    if isinstance(updates.get("channel_preferences"), Mapping):
        cp = dict(doc.get("channel_preferences") or {})
        cp.update(dict(updates["channel_preferences"]))
        doc["channel_preferences"] = cp
    if isinstance(updates.get("historical_ads"), Sequence) and not isinstance(updates["historical_ads"], (str, bytes)):
        doc["historical_ads"] = list(doc.get("historical_ads") or []) + list(updates["historical_ads"])
    if isinstance(updates.get("creative_dna_summary"), Mapping):
        doc["creative_dna_summary"] = dict(updates["creative_dna_summary"])

    doc["updated_at"] = utc_now_iso()
    store.save_artifact("memory", doc["memory_key"], doc)
    store.append_event("memory.updated", {"account_id": doc["account_id"], "keys": sorted(updates.keys())})
    return doc


def record_campaign_lesson(
    store: PaceStore,
    *,
    account_id: str = "default",
    lesson_type: str,
    summary: str,
    evidence: Optional[Mapping[str, Any]] = None,
    applicable_conditions: str = "",
    failed_conditions: str = "",
) -> Dict[str, Any]:
    """Append a structured campaign lesson with explicit applicability & evidence."""
    if not summary or not summary.strip():
        raise ValueError("lesson summary is required")
    doc = load_or_init_account_memory(store, account_id=account_id)
    lesson = {
        "lesson_id": make_id("lsn"),
        "lesson_type": str(lesson_type or "observation").strip(),
        "summary": summary.strip(),
        "evidence": dict(evidence or {}),
        "applicable_conditions": applicable_conditions.strip(),
        "failed_conditions": failed_conditions.strip(),
        "recorded_at": utc_now_iso(),
    }
    lessons = list(doc.get("lessons") or [])
    lessons.append(lesson)
    doc["lessons"] = lessons
    doc["updated_at"] = utc_now_iso()
    store.save_artifact("memory", doc["memory_key"], doc)
    store.append_event("memory.lesson_recorded", {"account_id": doc["account_id"], "lesson_id": lesson["lesson_id"], "lesson_type": lesson["lesson_type"]})
    return lesson


def record_boss_override(
    store: PaceStore,
    *,
    account_id: str = "default",
    decision_id: str,
    adovo_action: str,
    boss_action: str,
    reason: str,
    actor: str,
    context: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    """Record when the boss overrides Adovo's decision so future decisions learn business context."""
    if not decision_id or not boss_action or not reason or not actor:
        raise ValueError("decision_id, boss_action, reason, and actor are required to record a boss override")
    doc = load_or_init_account_memory(store, account_id=account_id)
    override_id = make_id("ovr")
    rec: Dict[str, Any] = {
        "schema": SCHEMA_BOSS_OVERRIDE,
        "override_id": override_id,
        "account_id": doc["account_id"],
        "decision_id": decision_id.strip(),
        "adovo_action": adovo_action.strip(),
        "boss_action": boss_action.strip(),
        "reason": reason.strip(),
        "actor": actor.strip(),
        "context": dict(context or {}),
        "status": "OPEN_PENDING_OUTCOME",
        "outcome_summary": None,
        "boss_was_right": None,
        "created_at": utc_now_iso(),
        "resolved_at": None,
    }
    store.save_artifact("memory", override_id, rec)
    override_ids = list(doc.get("override_ids") or [])
    override_ids.append(override_id)
    doc["override_ids"] = override_ids
    doc["updated_at"] = utc_now_iso()
    store.save_artifact("memory", doc["memory_key"], doc)
    store.append_event(
        "memory.boss_override_recorded",
        {"override_id": override_id, "account_id": doc["account_id"], "decision_id": rec["decision_id"], "actor": rec["actor"]},
        actor=rec["actor"],
    )
    return rec


def resolve_boss_override(
    store: PaceStore,
    *,
    override_id: str,
    outcome_summary: str,
    boss_was_right: Optional[bool],
) -> Dict[str, Any]:
    """Attach observed post-hoc outcome to a boss override and log a lesson."""
    rec = store.load_artifact("memory", override_id)
    rec["status"] = "RESOLVED"
    rec["outcome_summary"] = outcome_summary.strip()
    rec["boss_was_right"] = boss_was_right
    rec["resolved_at"] = utc_now_iso()
    store.save_artifact("memory", override_id, rec)
    lesson_type = "boss_override_validated" if boss_was_right is True else ("boss_override_refuted" if boss_was_right is False else "boss_override_inconclusive")
    record_campaign_lesson(
        store,
        account_id=str(rec.get("account_id") or "default"),
        lesson_type=lesson_type,
        summary="分歧复核(%s vs %s)：%s。结果：%s" % (rec["adovo_action"], rec["boss_action"], rec["reason"], rec["outcome_summary"]),
        evidence={"override_id": override_id, "decision_id": rec["decision_id"]},
        applicable_conditions="同账号及相近经营条件",
    )
    store.append_event("memory.boss_override_resolved", {"override_id": override_id, "boss_was_right": boss_was_right})
    return rec


def summarize_memory_for_plan(store: PaceStore, *, account_id: str = "default") -> Dict[str, Any]:
    """Return compact inherited business context for plan synthesis and daily decisions."""
    key = _memory_key(account_id)
    try:
        doc = store.load_artifact("memory", key)
    except FileNotFoundError:
        return {"exists": False, "account_id": account_id, "recent_lessons": [], "recent_overrides": []}
    overrides = []
    for oid in (doc.get("override_ids") or [])[-5:]:
        try:
            overrides.append(store.load_artifact("memory", oid))
        except FileNotFoundError:
            continue
    return {
        "exists": True,
        "account_id": doc["account_id"],
        "account_name": doc.get("account_name", ""),
        "positioning": doc.get("positioning", ""),
        "channel": doc.get("channel", "wechat_mp"),
        "currency": doc.get("currency", "CNY"),
        "target_audience": doc.get("target_audience", ""),
        "unit_economics": doc.get("unit_economics", {}),
        "baselines": doc.get("baselines", {}),
        "banned_claims": doc.get("banned_claims", []),
        "redlines": doc.get("redlines", []),
        "creative_dna_summary": doc.get("creative_dna_summary", {}),
        "recent_lessons": (doc.get("lessons") or [])[-5:],
        "recent_overrides": overrides,
    }
