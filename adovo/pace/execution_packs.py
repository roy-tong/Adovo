"""Validated per-platform offline execution packs and operator execution receipts."""
from __future__ import annotations

from copy import deepcopy
from typing import Any, Dict, List, Mapping, Optional, Sequence

from ..schemas import canonical_sha256, make_id, require_minor_int, utc_now_iso
from ..store import PaceStore
from ..verdicts import aggregate_checks
from .channel_capability import get_channel_capability
from .channel_catalog import get_playbook
from .creative_rights import assert_no_embedded_secrets, evaluate_creative_rights

ACCOUNT_REQUIRED_FIELDS = ("account_id",)
RIGHTS_EVIDENCE_MIN_BYTES = 1
DEFAULT_CREATIVE_ENHANCEMENT_LOCK: Dict[str, bool] = {
    "allow_auto_crop": False,
    "allow_text_generation": False,
    "allow_music_overlay": False,
    "allow_visual_touchups": False,
}
DEFAULT_MULTI_ASPECT_RATIOS = ("1:1", "4:5", "9:16")


def _normalize_enhancement_lock(raw: Any) -> Dict[str, bool]:
    lock = dict(DEFAULT_CREATIVE_ENHANCEMENT_LOCK)
    if isinstance(raw, Mapping):
        for k in lock:
            if k in raw:
                lock[k] = bool(raw[k])
    return lock


def _check_aspect_ratio_group(options: Mapping[str, Any]) -> Dict[str, Any]:
    required = [str(r).strip() for r in (options.get("required_aspect_ratios") or ()) if str(r).strip()]
    supplied = [str(r).strip() for r in (options.get("supplied_aspect_ratios") or ()) if str(r).strip()]
    if not required:
        return {"enforced": False, "required": [], "supplied": supplied, "missing": [], "status": "NOT_APPLICABLE"}
    missing = [r for r in required if r not in set(supplied)]
    return {
        "enforced": True,
        "required": required,
        "supplied": supplied,
        "missing": missing,
        "status": "COMPLETE" if not missing else "MISSING_RATIOS",
    }


def _rights_records(store: PaceStore) -> List[Dict[str, Any]]:
    rows = []
    for item in store.list_artifacts("exports"):
        if item["artifact_id"].startswith("crt_"):
            rows.append(store.load_artifact("exports", item["artifact_id"]))
    return rows


def _channel_fields(channel: str, arm: Mapping[str, Any], objective: str, options: Mapping[str, Any]) -> Dict[str, Any]:
    extra = dict(options.get("channel_fields") or {})
    common = {
        "campaign_objective": objective,
        "campaign_subtype": get_playbook(channel)["campaign_by_objective"][objective],
        "landing_url": arm["tagged_url"],
        "creative_format": arm["creative_format"],
        "conversion_event": options.get("conversion_event", "new_customer_order" if objective == "sales" else objective),
        "preserve_post_id": str(options.get("preserve_post_id") or arm.get("preserve_post_id") or ""),
        "creative_enhancement_lock": _normalize_enhancement_lock(options.get("creative_enhancement_lock")),
        "aspect_ratio_group": _check_aspect_ratio_group(options),
    }
    specific: Dict[str, Any] = {
        "wechat_official": {"placement": "微信公众号", "miniprogram_appid": options.get("miniprogram_appid", ""), "follow_attribution_required": True},
        "xiaohongshu": {"placement_lane": options.get("placement_lane", "search" if "搜索" in str(arm.get("campaign_name") or "") else "feed"), "note_id": options.get("note_id", ""), "keyword_group": options.get("keyword_group", "")},
        "douyin": {"buying_product": options.get("buying_product", "巨量千川" if objective == "sales" else "巨量广告"), "live_session_id": options.get("live_session_id", ""), "poi_id": options.get("poi_id", ""), "sku_id": arm.get("sku_id") or ""},
        "wechat_channels": {"placement": "微信视频号原生广告", "video_authorization": options.get("video_authorization", ""), "live_session_id": options.get("live_session_id", ""), "miniprogram_appid": options.get("miniprogram_appid", "")},
        "bilibili": {"creator_uid": options.get("creator_uid", ""), "article_or_video_id": options.get("content_id", ""), "huahuo_order_id": options.get("huahuo_order_id", ""), "placement_lane": options.get("placement_lane", "native_video")},
        "meta": {"placement_mode": options.get("placement_mode", "Advantage+ placements"), "pixel_id": options.get("pixel_id", ""), "catalog_id": options.get("catalog_id", "")},
        "instagram": {"placement_mode": options.get("placement_mode", "Instagram placements"), "ig_actor_id": options.get("ig_actor_id", ""), "pixel_id": options.get("pixel_id", "")},
        "google": {"campaign_type": options.get("campaign_type", "Performance Max"), "final_url_suffix": options.get("final_url_suffix", ""), "brand_exclusion_list": options.get("brand_exclusion_list", "")},
        "youtube": {"campaign_type": options.get("campaign_type", "Demand Gen"), "channel_id": options.get("channel_id", ""), "video_id": options.get("video_id", ""), "channel_controls": options.get("channel_controls", "all_youtube_surfaces")},
        "tiktok": {"campaign_type": options.get("campaign_type", "Sales"), "spark_post_id": options.get("spark_post_id", ""), "spark_authorization_expires_on": options.get("spark_authorization_expires_on", ""), "product_id": options.get("product_id", "")},
        "x": {"campaign_objective": objective, "pixel_event_id": options.get("pixel_event_id", ""), "conversion_window": options.get("conversion_window", "post_engagement_30d_post_view_1d")},
    }[channel]
    common.update(specific)
    common.update(extra)
    return common


def build_native_execution_pack(
    store: PaceStore,
    *,
    plan_id: str,
    account_settings: Mapping[str, Any],
    required_right_types: Sequence[str] = (),
    on_date: Optional[str] = None,
) -> Dict[str, Any]:
    assert_no_embedded_secrets(account_settings)
    plan = store.load_artifact("plans", plan_id)
    if plan.get("status") != "READY":
        raise ValueError("plan %s is not READY" % plan_id)
    channel = plan["channel"]
    capability = get_channel_capability(channel)
    playbook = get_playbook(channel)
    missing_settings = [field for field in ACCOUNT_REQUIRED_FIELDS if not str(account_settings.get(field) or "").strip()]
    rows: List[Dict[str, Any]] = []
    rights_findings: List[Dict[str, Any]] = []
    for arm in plan["arms"]:
        rights = evaluate_creative_rights(
            _rights_records(store), channel=channel, content_id=str(arm.get("content_id") or arm.get("arm_id")),
            on_date=on_date, required_right_types=required_right_types,
            require_ai_label=bool(account_settings.get("require_ai_label", False)),
            require_ad_disclosure=bool(account_settings.get("require_ad_disclosure", True)),
        )
        rights_findings.append({"arm_id": arm["arm_id"], "rights": rights})
        fields = _channel_fields(channel, arm, plan.get("objective", "sales"), account_settings)
        rows.append({
            "arm_id": arm["arm_id"], "channel": channel,
            "campaign_name": plan["campaign_name"], "adset_name": "%s__%s__%s" % (arm["pain_node_id"], arm["proof_mechanism"], arm["creative_format"]),
            "initial_status": "PAUSED", "initial_status_note": "Operator creates as paused; this pack has not created a remote object.",
            "daily_budget_minor": arm["daily_budget_minor"], "stop_loss_minor": arm["stop_loss_minor"], "currency": plan["currency"],
            "strategy_ids": list(arm.get("strategy_ids") or []),
            "strategy_versions": [b["version"] for b in arm.get("strategy_bindings", [])],
            "platform_fields": fields,
        })
    rights_errors = sum(1 for item in rights_findings if item["rights"]["verdict"] != "PASS")
    aspect_errors = sum(
        1 for row in rows if row["platform_fields"].get("aspect_ratio_group", {}).get("status") == "MISSING_RATIOS"
    )
    errors = len(missing_settings) + aspect_errors
    status = "READY_FOR_OPERATOR_EXECUTION" if errors == 0 and rights_errors == 0 else "BLOCKED_MISSING_PREREQUISITES"
    core = {
        "plan_id": plan_id, "plan_sha256": plan["plan_sha256"],
        "channel": channel, "account_id": account_settings.get("account_id", ""),
        "rows": rows, "account_settings": dict(account_settings),
    }
    export_id = make_id("npx")
    pack = {
        "schema": "adovo.native-execution-pack/1",
        "export_id": export_id, "plan_id": plan_id, "pack_fingerprint": canonical_sha256(core),
        "status": status, "verdict": aggregate_checks(blocked=1 if status != "READY_FOR_OPERATOR_EXECUTION" else 0),
        "channel": channel, "buying_platform": playbook["buying_platform"],
        "execution_mode": "api_candidate" if capability["execution"]["live_adapter"] else "offline_only",
        "currency": plan["currency"], "rows": rows,
        "missing_settings": missing_settings, "rights_findings": rights_findings,
        "created_at": utc_now_iso(),
    }
    store.save_artifact("exports", export_id, pack)
    store.append_event("native_execution_pack.built", {"export_id": export_id, "status": status, "plan_id": plan_id})
    return pack


def record_execution_receipt(
    store: PaceStore,
    *,
    export_id: str,
    actual_items: Sequence[Mapping[str, Any]],
    actor: str,
    evidence_sha256: str,
    evidence_ref: str = "",
) -> Dict[str, Any]:
    assert_no_embedded_secrets(actual_items)
    if len(evidence_sha256) != 64 or not actor.strip():
        raise ValueError("actor and 64-character evidence_sha256 are required")
    pack = store.load_artifact("exports", export_id)
    expected_by_arm = {row["arm_id"]: row for row in pack["rows"]}
    actual_by_arm = {str(row.get("arm_id")): row for row in actual_items}
    comparisons: List[Dict[str, Any]] = []
    seen_remote: set[str] = set()
    for arm_id, expected in expected_by_arm.items():
        actual = actual_by_arm.get(arm_id)
        differences: List[str] = []
        if not actual:
            differences.append("missing_remote_item")
        else:
            remote_id = str(actual.get("remote_adset_id") or "")
            if not remote_id or remote_id in seen_remote:
                differences.append("missing_or_duplicate_remote_adset_id")
            seen_remote.add(remote_id)
            actual_status = str(actual.get("status") or "").upper()
            if actual_status != "PAUSED":
                differences.append("remote_status_not_paused:%s" % actual_status)
            if int(actual.get("daily_budget_minor", -1)) != int(expected["daily_budget_minor"]):
                differences.append("daily_budget_mismatch")
            if str(actual.get("landing_url") or "") != str(expected["platform_fields"]["landing_url"]):
                differences.append("landing_url_mismatch")
            actual_strategies = sorted(actual.get("strategy_ids") or [])
            if actual_strategies and actual_strategies != sorted(expected["strategy_ids"]):
                differences.append("strategy_ids_mismatch")
            expected_post_id = str(expected["platform_fields"].get("preserve_post_id") or "")
            if expected_post_id and str(actual.get("post_id") or actual.get("preserve_post_id") or "") != expected_post_id:
                differences.append("preserve_post_id_mismatch")
            expected_lock = expected["platform_fields"].get("creative_enhancement_lock") or {}
            actual_lock = actual.get("creative_enhancement_lock")
            if isinstance(actual_lock, Mapping):
                for lock_key, allowed in expected_lock.items():
                    if not allowed and bool(actual_lock.get(lock_key)):
                        differences.append("creative_enhancement_lock_violated:%s" % lock_key)
        comparisons.append({
            "arm_id": arm_id, "remote_adset_id": (actual or {}).get("remote_adset_id"),
            "status": "MATCHED" if not differences else "MISMATCH", "differences": differences,
        })
    extra_items = sorted(set(actual_by_arm) - set(expected_by_arm))
    mismatch_count = sum(1 for c in comparisons if c["status"] == "MISMATCH") + len(extra_items)
    core = {
        "export_id": export_id, "actor": actor, "evidence_sha256": evidence_sha256,
        "comparisons": comparisons, "extra_arms": extra_items,
    }
    fingerprint = canonical_sha256(core)
    receipt_id = "exr_%s" % fingerprint[:12]
    if (store.root / "exports" / ("%s.json" % receipt_id)).is_file():
        existing = store.load_artifact("exports", receipt_id)
        existing["duplicate_receipt"] = True
        return existing
    doc = {
        "schema": "adovo.execution-receipt/1",
        "receipt_id": receipt_id, "export_id": export_id, "plan_id": pack["plan_id"],
        "channel": pack["channel"], "actor": actor.strip(), "evidence_sha256": evidence_sha256, "evidence_ref": evidence_ref,
        "status": "RECONCILED_PAUSED" if mismatch_count == 0 else "NEEDS_REVIEW",
        "verdict": aggregate_checks(errors=mismatch_count), "comparisons": comparisons,
        "extra_arms": extra_items, "created_at": utc_now_iso(),
    }
    store.save_artifact("exports", receipt_id, doc)
    store.append_event("execution_receipt.recorded", {"receipt_id": receipt_id, "export_id": export_id, "status": doc["status"]}, actor=actor)
    return doc
