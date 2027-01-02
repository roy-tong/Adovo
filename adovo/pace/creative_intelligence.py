"""CreativeIntelligence: 4-layer multimodal creative evaluation, DNA anti-collapse & account calibration.

Layer 1: Deterministic hard preflight (PASS / PASS_WITH_GAP / FAIL / BLOCKED; zero fake regex 0-100 score).
Layer 2: Host LLM/VLM structured multimodal review contract (adovo.creative-review/1) with mandatory
         evidence quotes, contextual throttling risk, and 5-axis Creative DNA tags + conceptual anti-collapse.
Layer 3: Funnel-segmented creative diagnosis (WeChat article, Short-Video Hook/Hold Rate, Xiaohongshu).
Layer 4: Account-calibrated Creative DNA win/loss & throttling memory (adovo.creative-dna-ledger/1).
"""
from __future__ import annotations

import copy
import hashlib
import json
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from ..adapters.wechat_mp import scan_wechat_compliance
from ..schemas import (
    SCHEMA_CREATIVE_DNA_LEDGER,
    SCHEMA_CREATIVE_REVIEW,
    SCHEMA_FUNNEL_CREATIVE_DIAG,
    make_id,
    require_currency,
    utc_now_iso,
)
from ..store import PaceStore
from ..verdicts import aggregate_from_items, is_passing
from .account_memory import load_or_init_account_memory, update_account_memory
from .creative_playbooks import get_creative_playbook, resolve_creative_platform
from .creative_dna_gate import DNA_AXES, CreativeDnaInputError, check_creative_dna_diversity
from .editorial_craft_gate import scan_editorial_craft_preflight


PLATFORM_RUBRICS: Dict[str, Dict[str, Any]] = {
    "wechat_official": {
        "platform": "wechat_official",
        "label": "微信公众号（文章 + 封面图）",
        "media_inputs_expected": ["full_article_text", "title", "cover_image_or_frame"],
        "dimensions": [
            {"id": "cold_traffic_entry", "label": "冷流量入口力（普适反常识标题前18字 + 37/63极简自解释封面与0.5秒直白画面）", "weight": 25},
            {"id": "opening_retention", "label": "前200字留存钩子（顺悬念推进、零陌生内部词、10秒看懂相关性）", "weight": 20},
            {"id": "social_currency", "label": "社交分享货币（口语简洁度 / 极简去PPT图表 / 零学术角标与套话 / 转发价值）", "weight": 20},
            {"id": "cta_naturalness", "label": "承接自然度（自然收束与极简公众号致谢，禁机械「留个问题：」尾巴）", "weight": 15},
            {"id": "contextual_throttle_risk", "label": "语境级隐性限流安全度（5=低风险，1=极易卡量拒审）", "weight": 20},
        ],
        "throttle_check_focus": [
            "标题或正文是否含大厂/机构敏感负面舆情导致过审后隐性卡量",
            "是否存在未命中字面词但语义暗示收益/功效/贩卖焦虑的表达",
            "是否存在隐性诱导转发/加微/站外导流风险",
        ],
    },
    "short_video": {
        "platform": "short_video",
        "label": "短视频（抖音 / 视频号 / TikTok / Meta / IG / YouTube）",
        "media_inputs_expected": ["keyframes_0_3s", "transcript_or_subtitles", "cta_frame"],
        "dimensions": [
            {"id": "hook_3s_visual_audio", "label": "黄金3秒停滑力（画面反差 + 首句痛点）", "weight": 35},
            {"id": "pacing_info_density", "label": "中段节奏与信息密度（Hold Rate 完播支撑）", "weight": 25},
            {"id": "mid_proof_credibility", "label": "真实证明力（实测/对比/演示而非空口背书）", "weight": 25},
            {"id": "cta_and_policy_context", "label": "CTA清晰度与平台语境合规", "weight": 15},
        ],
        "throttle_check_focus": [
            "前3秒是否无视觉变化、低清晰度或字幕遮挡安全区",
            "口播/字幕是否存在夸大对比、医疗功效或平台禁词",
        ],
    },
    "xiaohongshu": {
        "platform": "xiaohongshu",
        "label": "小红书笔记（首图 + 标题 + 正文）",
        "media_inputs_expected": ["cover_image", "title", "note_body"],
        "dimensions": [
            {"id": "cover_nativeness", "label": "首图原生感与去硬广味", "weight": 30},
            {"id": "pain_resonance", "label": "具体场景痛点共鸣", "weight": 25},
            {"id": "save_worthy_utility", "label": "干货密度与收藏价值（收藏/赞比预期）", "weight": 25},
            {"id": "compliant_conversion_hook", "label": "合规评论/私信引导（无违规站外导流）", "weight": 20},
        ],
        "throttle_check_focus": [
            "是否存在生硬站外引流、微信谐音导流或硬广排版导致社区降权",
            "首图文字是否过密或类似传统电商牛皮癣海报",
        ],
    },
    "x_text": {
        "platform": "x_text",
        "label": "X 文字帖 / 串帖 / 回复（首句 + 主张 + 证据 + 回应价值）",
        "media_inputs_expected": ["full_post_text"],
        "dimensions": [
            {"id": "first_line_stop", "label": "首句/前 6-9 词停滑力", "weight": 25},
            {"id": "claim_specificity", "label": "核心主张具体度与辨识度", "weight": 25},
            {"id": "evidence_credibility", "label": "证据与可复验细节", "weight": 20},
            {"id": "reply_value", "label": "回应价值与讨论增量", "weight": 15},
            {"id": "contextual_throttle_risk", "label": "语境级隐性限流安全度（5=低风险，1=极易卡量）", "weight": 15},
        ],
        "throttle_check_focus": [
            "正文是否外链堆砌或连续多条重复贴链接导致分发降权",
            "是否含夸张收益承诺、暴富暗示或未经证实的数字承诺",
            "是否含敏感主语、群体攻击或容易引发语境级隐性限流的措辞",
        ],
    },
}

_VIDEO_FORMATS = ("video", "short_video", "reels", "clip", "short", "tiktok_video")
_TEXT_FORMATS = ("text", "text_post", "thread", "thread_post", "reply", "post", "long_text")


def normalize_rubric_platform(platform: str, content_format: Optional[str] = None) -> str:
    fmt = (content_format or "").strip().lower()
    if fmt:
        if fmt in _VIDEO_FORMATS:
            return "short_video"
        if fmt in _TEXT_FORMATS:
            return "x_text"
        return "unknown"
    raw = (platform or "wechat_official").strip().lower()
    if raw in ("wechat_official", "wechat_mp", "wechat", "tencent_ads", "wx"):
        return "wechat_official"
    if raw in ("xiaohongshu", "xhs", "red", "rednote"):
        return "xiaohongshu"
    if raw in ("x", "twitter"):
        return "x_text"
    return "short_video"


def build_review_rubric(
    platform: str = "wechat_official",
    *,
    content_format: Optional[str] = None,
    account_context: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    """Return the strict structured review rubric + CN/GLOBAL good-image & good-copy playbook for host LLM/VLM."""
    key = normalize_rubric_platform(platform, content_format)
    if key == "unknown":
        return {
            "schema": SCHEMA_CREATIVE_REVIEW, "verdict": "UNPROVEN", "semantic_review_status": "UNVERIFIED_CONTENT_FORMAT",
            "requested_platform": platform, "content_format": content_format, "rubric": None, "platform_playbook": None,
            "error": "unrecognized content_format %r" % content_format,
        }
    rubric = dict(PLATFORM_RUBRICS[key])
    try:
        pb = get_creative_playbook(platform)
    except ValueError:
        fallback = {"wechat_official": "wechat_official", "xiaohongshu": "xiaohongshu", "x_text": "x"}.get(key, "meta")
        pb = get_creative_playbook(fallback)
    return {
        "schema": SCHEMA_CREATIVE_REVIEW,
        "content_format": content_format,
        "resolved_rubric": key,
        "rubric": rubric,
        "platform_playbook": {
            "platform": pb["platform"],
            "region": pb["region"],
            "display_name": pb["display_name"],
            "aesthetic_code": pb["aesthetic_code"],
            "visual_spec": pb["visual_spec"],
            "good_image_patterns": pb["good_image_patterns"],
            "good_copy_patterns": pb["good_copy_patterns"],
            "anti_patterns": pb["anti_patterns"],
            "review_questions": pb["review_questions"],
        },
        "dna_axes_required": list(DNA_AXES),
        "strict_rules": [
            "每个评分维度(1-5分)必须附带原文句子或画面/时间戳的 evidence_quote，禁止空泛评价。",
            "严禁将此评审包装为爆款预测；本评估用于排雷、定位具体短板、保多样性与本账号历史校准。",
            "评审时必须严格对照本市场（%s）和本平台（%s）的好图/好文范式，严禁把中国与海外平台审美混用。" % (pb["region"], pb["platform"]),
            "实查封面与配图时必须严审：900x383 封面须满足约 37/63 黄金比例（禁左空洞/右挤扁）且无多余眉标/副标/署名/孤立数字；插图须 0.5 秒单焦点直白生活化且紧扣段落（禁抽象符号谜语/跑题配图/机械图注尾缀）；内嵌图表须 <=80 字极简暖纸风（禁 PPT 密集表与割裂金句卡）。",
            "实查读者正文时必须严审：零 [1]/[2] 角标、零文末学术参考资料块、零免责括号补丁、零「两本账/算账/便宜得像自来水/留个问题：」套话；借鉴其他公众号观点时只列极简「公众号名：《篇名》」；重点原句用自然行内高亮而非抽框。",
            "若发现语境级隐性限流风险（如敏感大厂主语、暗示收益、擦边引流），必须在 contextual_risks 中给出无损替换句。",
        ],
        "account_calibration_context": dict(account_context or {}),
    }


def run_creative_hard_preflight(
    *,
    title: str,
    body: str,
    platform: str = "wechat_official",
    extra_banned: Optional[Sequence[str]] = None,
    cover_inspected: bool = False,
    cover_width: Optional[int] = None,
    cover_height: Optional[int] = None,
    link_reachable: bool = True,
    rights_verified: bool = True,
    ai_label_ok: bool = True,
    natural_reads: Optional[int] = None,
    baseline_median_reads: Optional[float] = None,
    require_cover: bool = True,
    content_format: Optional[str] = None,
    html_body: Optional[str] = None,
    cover_svg: Optional[str] = None,
) -> Dict[str, Any]:
    """Layer 1: Deterministic engineering & policy preflight (no fake regex 0-100 score)."""
    checks: List[Dict[str, Any]] = []
    t = (title or "").strip()
    b = (body or "").strip()
    if not t:
        checks.append({"id": "HP-TITLE-EMPTY", "severity": "blocker", "verdict": "BLOCKED", "summary": "缺少素材标题", "suggestion": "补充标题后再送审。"})
    elif len(t) < 6:
        checks.append({"id": "HP-TITLE-SHORT", "severity": "error", "verdict": "FAIL", "summary": "标题过短（<6字），冷流量无法理解主题", "suggestion": "写清面向谁 + 解决什么具体问题。"})
    elif len(t) > 42:
        checks.append({"id": "HP-TITLE-LONG", "severity": "warning", "verdict": "PASS_WITH_GAP", "summary": "标题超过 42 字，信息流折叠可能截断关键信息", "suggestion": "把核心主语/冲突提前至前 18 字。"})

    if len(b) < 80:
        checks.append({"id": "HP-BODY-THIN", "severity": "warning", "verdict": "PASS_WITH_GAP", "summary": "素材正文/脚本过短（<80字），难以做完整语境审核", "suggestion": "提供完整全文或完整口播脚本。"})

    if not link_reachable:
        checks.append({"id": "HP-LINK-BROKEN", "severity": "blocker", "verdict": "BLOCKED", "summary": "承接链接或二维码不可访问", "suggestion": "修复链接/更换有效二维码。"})
    if not rights_verified:
        checks.append({"id": "HP-RIGHTS-MISSING", "severity": "blocker", "verdict": "BLOCKED", "summary": "缺少素材/音乐/达人授权证明", "suggestion": "补齐授权记录后再上线。"})
    if not ai_label_ok:
        checks.append({"id": "HP-AI-LABEL", "severity": "blocker", "verdict": "BLOCKED", "summary": "AI 生成内容缺少平台要求的标识披露", "suggestion": "按平台规范开启 AI 内容标识。"})

    norm_plat = normalize_rubric_platform(platform, content_format)
    if require_cover and norm_plat != "x_text":
        if not cover_inspected:
            checks.append({"id": "HP-COVER-UNSEEN", "severity": "warning", "verdict": "PASS_WITH_GAP", "summary": "尚未对封面图/首帧进行视觉实查", "suggestion": "将封面图或前3秒关键帧交由多模态深审检查清晰度与文字密度。"})
        elif cover_width is not None and cover_height is not None and (cover_width < 360 or cover_height < 200):
            checks.append({"id": "HP-COVER-LOWRES", "severity": "error", "verdict": "FAIL", "summary": "封面分辨率过低（%dx%d），信息流展示发糊" % (cover_width, cover_height), "suggestion": "更换高清封面（建议宽 >= 900px）。"})

    if baseline_median_reads and baseline_median_reads > 0 and natural_reads is not None:
        if float(natural_reads) < float(baseline_median_reads) * 0.6:
            checks.append({"id": "HP-BELOW-BASELINE", "severity": "warning", "verdict": "PASS_WITH_GAP", "summary": "该文自然阅读（%d）低于账号中位基线（%.0f）的 60%%" % (natural_reads, baseline_median_reads), "suggestion": "优先换自然跑赢的文章，或先重写标题与封面再小额测。"})

    comp_hits = scan_wechat_compliance("%s\n%s" % (t, b), extra_banned=extra_banned)
    checks.extend(comp_hits)
    craft_hits = scan_editorial_craft_preflight(
        title=t, body=b, platform=norm_plat, html_body=html_body, cover_svg=cover_svg,
    )
    checks.extend(craft_hits)
    verdict = aggregate_from_items(checks)
    return {"platform": norm_plat, "verdict": verdict, "passed": is_passing(verdict), "checks": checks}


def _dna_key(axis: str, value: str) -> str:
    return "%s:%s" % (axis.strip().lower(), value.strip().lower())


def _dna_fingerprint(dna: Mapping[str, Any]) -> Dict[str, str]:
    cleaned: Dict[str, str] = {}
    for axis in DNA_AXES:
        val = str(dna.get(axis) or "").strip().lower()
        if not val:
            raise ValueError("creative_dna missing required axis %r" % axis)
        cleaned[axis] = val
    return cleaned


def _load_dna_ledger(store: PaceStore, account_id: str = "default") -> Dict[str, Any]:
    lid = "dna_ledger_%s" % re.sub(r"[^A-Za-z0-9_.-]", "_", account_id or "default")
    try:
        return store.load_artifact("memory", lid)
    except FileNotFoundError:
        return {
            "schema": SCHEMA_CREATIVE_DNA_LEDGER, "ledger_id": lid, "account_id": account_id or "default",
            "tag_stats": {}, "throttle_signals": [], "outcome_records": {},
            "legacy_base_tag_stats": {}, "legacy_throttle_signals": [], "updated_at": utc_now_iso(),
        }


_DNA_SAMPLE_FIELDS = ("unit_costs_minor", "spillovers", "hook_rates", "hold_rates")


def _empty_dna_slot(axis: str, value: str) -> Dict[str, Any]:
    return {"axis": axis, "value": value, "runs": 0, "wins": 0, "losses": 0, "throttle_count": 0,
            "unit_costs_minor": [], "spillovers": [], "hook_rates": [], "hold_rates": []}


def _finalize_dna_slot(slot: Dict[str, Any]) -> None:
    for f in _DNA_SAMPLE_FIELDS:
        slot[f] = list(slot.get(f) or [])
    runs = int(slot.get("runs") or 0)
    slot["win_rate"] = round(slot["wins"] / float(runs), 3) if runs else 0.0
    slot["avg_unit_cost_minor"] = int(round(sum(slot["unit_costs_minor"]) / float(len(slot["unit_costs_minor"])))) if slot["unit_costs_minor"] else None
    slot["avg_spillover"] = round(sum(slot["spillovers"]) / float(len(slot["spillovers"])), 2) if slot["spillovers"] else None
    slot["avg_hook_rate"] = round(sum(slot["hook_rates"]) / float(len(slot["hook_rates"])), 4) if slot["hook_rates"] else None


def _rebuild_dna_views(ledger: Dict[str, Any]) -> None:
    records = ledger.get("outcome_records") or {}
    stats: Dict[str, Dict[str, Any]] = {}
    for k, base in (ledger.get("legacy_base_tag_stats") or {}).items():
        slot = _empty_dna_slot(str(base.get("axis") or ""), str(base.get("value") or ""))
        for f in ("runs", "wins", "losses", "throttle_count"):
            slot[f] = int(base.get(f) or 0)
        for f in _DNA_SAMPLE_FIELDS:
            slot[f] = list(base.get(f) or [])
        stats[k] = slot
    ordered = [records[k] for k in sorted(records, key=lambda k: (str(records[k].get("recorded_at") or ""), k))]
    for rec in ordered:
        for axis, val in (rec.get("dna") or {}).items():
            skey = _dna_key(axis, val)
            slot = stats.get(skey) or _empty_dna_slot(axis, val)
            slot["runs"] += 1
            if rec["outcome"] == "win":
                slot["wins"] += 1
            elif rec["outcome"] == "loss":
                slot["losses"] += 1
            elif rec["outcome"] == "throttled":
                slot["throttle_count"] += 1
            for f, raw in (("unit_costs_minor", rec.get("verified_unit_cost_minor")), ("spillovers", rec.get("spillover_multiplier")), ("hook_rates", rec.get("hook_rate")), ("hold_rates", rec.get("hold_rate"))):
                if raw is not None:
                    slot[f] = (list(slot[f]) + [int(raw) if f == "unit_costs_minor" else float(raw)])[-20:]
            stats[skey] = slot
    for slot in stats.values():
        _finalize_dna_slot(slot)
    ledger["tag_stats"] = stats
    new_thr = [{"creative_id": r.get("creative_id"), "dna": r.get("dna"), "note": (r.get("throttle_note") or "").strip() or "过审后低消耗卡量", "recorded_at": r.get("recorded_at")} for r in ordered if r.get("outcome") == "throttled"]
    ledger["throttle_signals"] = (list(ledger.get("legacy_throttle_signals") or []) + new_thr)[-50:]


def record_creative_dna_outcome(
    store: PaceStore,
    *,
    account_id: str = "default",
    creative_id: str,
    creative_dna: Mapping[str, Any],
    outcome: str,  # "win" | "loss" | "throttled" | "neutral"
    verified_unit_cost_minor: Optional[int] = None,
    spillover_multiplier: Optional[float] = None,
    hook_rate: Optional[float] = None,
    hold_rate: Optional[float] = None,
    throttle_note: str = "",
    currency: str = "CNY",
    source: str = "manual",
    observation_window: str = "",
    outcome_key: Optional[str] = None,
) -> Dict[str, Any]:
    """Layer 4: Persist idempotent post-launch outcomes per Creative DNA tag into account memory."""
    norm_outcome = (outcome or "neutral").strip().lower()
    if norm_outcome not in ("win", "loss", "throttled", "neutral"):
        raise ValueError("outcome must be win, loss, throttled, or neutral")
    require_currency(currency)
    dna = _dna_fingerprint(creative_dna)
    ledger = _load_dna_ledger(store, account_id)
    if not isinstance(ledger.get("outcome_records"), dict):
        ledger["outcome_records"] = {}
    if "legacy_base_tag_stats" not in ledger:
        ledger["legacy_base_tag_stats"] = copy.deepcopy(ledger.get("tag_stats") or {})
        ledger["legacy_throttle_signals"] = copy.deepcopy(ledger.get("throttle_signals") or [])
    content = {
        "dna": dna, "outcome": norm_outcome,
        "verified_unit_cost_minor": int(verified_unit_cost_minor) if verified_unit_cost_minor is not None else None,
        "spillover_multiplier": float(spillover_multiplier) if spillover_multiplier is not None else None,
        "hook_rate": float(hook_rate) if hook_rate is not None else None,
        "hold_rate": float(hold_rate) if hold_rate is not None else None,
        "throttle_note": str(throttle_note or ""),
    }
    key = outcome_key or hashlib.sha256(json.dumps([account_id or "default", creative_id, source, observation_window], sort_keys=True).encode("utf-8")).hexdigest()[:32]
    records = ledger["outcome_records"]
    prev = records.get(key)
    if prev is not None and all(prev.get(k) == v for k, v in content.items()):
        return dict(ledger, record_status="duplicate_ignored")
    now = utc_now_iso()
    records[key] = {
        "key": key, "creative_id": creative_id, "source": source, "observation_window": observation_window,
        **content, "currency": currency, "recorded_at": (prev or {}).get("recorded_at") or now,
        "revision": (int(prev.get("revision") or 0) + 1) if prev else 1,
    }
    ledger.pop("record_status", None)
    _rebuild_dna_views(ledger)
    ledger["updated_at"] = now
    store.save_artifact("memory", ledger["ledger_id"], ledger)
    load_or_init_account_memory(store, account_id=account_id, currency=currency)
    update_account_memory(store, account_id=account_id, updates={"creative_dna_summary": get_creative_dna_leaderboard(store, account_id=account_id)})
    store.append_event("creative_dna.outcome_recorded", {"account_id": account_id, "creative_id": creative_id, "outcome": norm_outcome})
    return dict(ledger, record_status="replaced_revision" if prev is not None else "created")


def get_creative_dna_leaderboard(store: PaceStore, *, account_id: str = "default") -> Dict[str, Any]:
    """Summarize winning DNA tags vs high-risk/throttled tags for this account."""
    ledger = _load_dna_ledger(store, account_id)
    entries = list((ledger.get("tag_stats") or {}).values())
    winners = sorted(
        [e for e in entries if e.get("wins", 0) > 0],
        key=lambda x: (x.get("win_rate", 0.0), x.get("wins", 0), x.get("avg_spillover") or 0.0),
        reverse=True,
    )[:8]
    throttled = sorted(
        [e for e in entries if e.get("throttle_count", 0) > 0],
        key=lambda x: x.get("throttle_count", 0),
        reverse=True,
    )[:8]
    losers = sorted(
        [e for e in entries if e.get("losses", 0) > 0 and e.get("wins", 0) == 0],
        key=lambda x: x.get("losses", 0),
        reverse=True,
    )[:8]
    return {
        "account_id": account_id or "default",
        "total_tags_tracked": len(entries),
        "top_winning_tags": winners,
        "throttle_risk_tags": throttled,
        "underperforming_tags": losers,
        "recent_throttle_signals": (ledger.get("throttle_signals") or [])[-5:],
    }


def calibrate_creative_review_with_memory(
    store: PaceStore,
    *,
    creative_dna: Mapping[str, Any],
    account_id: str = "default",
) -> Dict[str, Any]:
    """Attach account-specific historical evidence (boosters & throttle warnings) to a pre-launch review."""
    ledger = _load_dna_ledger(store, account_id)
    stats = ledger.get("tag_stats") or {}
    warnings: List[Dict[str, Any]] = []
    boosters: List[Dict[str, Any]] = []
    delta = 0

    for axis in DNA_AXES:
        val = str(creative_dna.get(axis) or "").strip().lower()
        if not val:
            continue
        slot = stats.get(_dna_key(axis, val))
        if not slot:
            continue
        if int(slot.get("throttle_count") or 0) > 0:
            delta -= 8
            warnings.append({
                "id": "CAL-THROTTLE-%s" % axis.upper(),
                "severity": "warning",
                "verdict": "PASS_WITH_GAP",
                "axis": axis,
                "value": val,
                "summary": "本账号历史实测：DNA「%s=%s」曾触发 %d 次卡量（低消耗），建议调整标题主语或受众后再投。" % (axis, val, slot["throttle_count"]),
            })
        elif int(slot.get("runs") or 0) >= 2 and float(slot.get("win_rate") or 0.0) >= 0.6:
            delta += 5
            extra = ("，平均停投回流 %.2fx" % slot["avg_spillover"]) if slot.get("avg_spillover") else ""
            boosters.append({
                "axis": axis,
                "value": val,
                "win_rate": slot["win_rate"],
                "runs": slot["runs"],
                "summary": "本账号历史实测：DNA「%s=%s」胜率 %.0f%%（%d 轮%s），属高胜率基因。" % (axis, val, slot["win_rate"] * 100.0, slot["runs"], extra),
            })
        elif int(slot.get("losses") or 0) >= 2 and int(slot.get("wins") or 0) == 0:
            delta -= 6
            warnings.append({
                "id": "CAL-LOSS-%s" % axis.upper(),
                "severity": "warning",
                "verdict": "PASS_WITH_GAP",
                "axis": axis,
                "value": val,
                "summary": "本账号历史实测：DNA「%s=%s」连续 %d 轮未达标，建议更换角度而非重复加投。" % (axis, val, slot["losses"]),
            })

    return {
        "calibrated": bool(warnings or boosters),
        "calibration_delta": max(-15, min(10, delta)),
        "historical_boosters": boosters,
        "historical_warnings": warnings,
    }


def validate_and_store_creative_review(
    store: PaceStore,
    *,
    account_id: str = "default",
    creative_id: str = "",
    platform: str = "wechat_official",
    title: str,
    body: str,
    dimension_scores: Mapping[str, Mapping[str, Any]],
    creative_dna: Mapping[str, Any],
    contextual_risks: Optional[Sequence[Mapping[str, Any]]] = None,
    rewrite_suggestions: Optional[Sequence[str]] = None,
    cover_inspected: bool = False,
    cover_width: Optional[int] = None,
    cover_height: Optional[int] = None,
    extra_banned: Optional[Sequence[str]] = None,
    reviewer: str = "host_multimodal",
    content_format: Optional[str] = None,
    html_body: Optional[str] = None,
    cover_svg: Optional[str] = None,
) -> Dict[str, Any]:
    """Layer 1 + Layer 2 + Layer 4: Validate a host multimodal review, enforce evidence quotes, calibrate & persist."""
    norm_plat = normalize_rubric_platform(platform, content_format)
    if norm_plat == "unknown":
        raise ValueError("unrecognized content_format %r" % content_format)
    rubric = PLATFORM_RUBRICS[norm_plat]
    dna = _dna_fingerprint(creative_dna)
    pf_title = title
    if norm_plat == "x_text" and not (title or "").strip():
        pf_title = next((ln.strip() for ln in (body or "").splitlines() if ln.strip()), "")

    preflight = run_creative_hard_preflight(
        title=pf_title, body=body, platform=platform, content_format=content_format,
        extra_banned=extra_banned, cover_inspected=cover_inspected, require_cover=(norm_plat != "x_text"),
        cover_width=cover_width, cover_height=cover_height,
        html_body=html_body, cover_svg=cover_svg,
    )

    findings: List[Dict[str, Any]] = list(preflight["checks"])
    weighted_sum = 0.0
    weight_total = 0.0
    validated_dims: Dict[str, Dict[str, Any]] = {}

    for dim in rubric["dimensions"]:
        did = dim["id"]
        w = float(dim["weight"])
        entry = dimension_scores.get(did)
        if not isinstance(entry, Mapping):
            raise ValueError("creative review missing required dimension %r for platform %s" % (did, norm_plat))
        raw_score = int(entry.get("score") or 0)
        if not (1 <= raw_score <= 5):
            raise ValueError("dimension %r score must be an integer 1..5 (got %r)" % (did, raw_score))
        quote = str(entry.get("evidence_quote") or "").strip()
        if len(quote) < 4:
            raise ValueError("dimension %r requires non-empty evidence_quote (text quote or frame timestamp)" % did)
        finding_text = str(entry.get("finding") or "").strip()
        fix_text = str(entry.get("fix") or "").strip()
        validated_dims[did] = {
            "label": dim["label"],
            "weight": int(w),
            "score": raw_score,
            "evidence_quote": quote,
            "finding": finding_text,
            "fix": fix_text,
        }
        weighted_sum += (raw_score / 5.0) * 100.0 * w
        weight_total += w
        if raw_score <= 2:
            sev = "blocker" if (did == "contextual_throttle_risk" and raw_score == 1) else "warning"
            findings.append({
                "id": "SEM-%s" % did.upper(),
                "severity": sev,
                "verdict": "BLOCKED" if sev == "blocker" else "PASS_WITH_GAP",
                "summary": "%s 偏弱（%d/5）：%s" % (dim["label"], raw_score, finding_text or quote),
                "suggestion": fix_text or "按该维度短板定向改写后再放量。",
            })

    for idx, risk in enumerate(contextual_risks or (), start=1):
        sev = str(risk.get("severity") or "warning").strip().lower()
        if sev not in ("blocker", "error", "warning"):
            sev = "warning"
        findings.append({
            "id": "CTX-RISK-%02d" % idx,
            "severity": sev,
            "verdict": "BLOCKED" if sev == "blocker" else ("FAIL" if sev == "error" else "PASS_WITH_GAP"),
            "excerpt": str(risk.get("excerpt") or ""),
            "summary": str(risk.get("summary") or "语境级隐性限流风险"),
            "suggestion": str(risk.get("safe_replacement") or risk.get("suggestion") or "建议做无损语义替换后投放。"),
        })

    calibration = calibrate_creative_review_with_memory(store, creative_dna=dna, account_id=account_id)
    findings.extend(calibration["historical_warnings"])

    base_rubric_score = int(round(weighted_sum / weight_total)) if weight_total > 0 else 0
    calibrated_score = max(0, min(100, base_rubric_score + int(calibration["calibration_delta"])))
    verdict = aggregate_from_items(findings)

    review_id = make_id("crv")
    doc: Dict[str, Any] = {
        "schema": SCHEMA_CREATIVE_REVIEW,
        "review_id": review_id,
        "creative_id": creative_id or review_id,
        "account_id": account_id,
        "platform": norm_plat,
        "content_format": content_format,
        "reviewer": reviewer,
        "title": (pf_title if norm_plat == "x_text" else title).strip(),
        "cover_inspected": bool(cover_inspected),
        "hard_preflight_verdict": preflight["verdict"],
        "semantic_review_status": "REVIEWED",
        "score_basis": "multimodal_rubric_calibrated" if calibration["calibrated"] else "multimodal_rubric",
        "base_rubric_score": base_rubric_score,
        "calibrated_score": calibrated_score,
        "verdict": verdict,
        "creative_dna": dna,
        "dimensions": validated_dims,
        "contextual_risks": list(contextual_risks or ()),
        "calibration": calibration,
        "findings": findings,
        "rewrite_suggestions": list(rewrite_suggestions or ()),
        "disclaimer": "本评估用于排雷、短板定位、反折叠与历史校准，不构成爆款承诺；最终胜负以受控小额实测净结果为准。",
        "created_at": utc_now_iso(),
    }
    store.save_artifact("decisions", review_id, doc)
    store.append_event("creative_review.stored", {"review_id": review_id, "platform": norm_plat, "verdict": verdict, "calibrated_score": calibrated_score})
    return doc


def diagnose_creative_funnel(
    store: PaceStore,
    *,
    platform: str,
    creative_id: str,
    account_id: str = "default",
    creative_dna: Optional[Mapping[str, Any]] = None,
    impressions: int = 0,
    views_3s: Optional[int] = None,
    thruplays: Optional[int] = None,
    clicks: int = 0,
    reads: int = 0,
    shares: int = 0,
    likes: int = 0,
    saves: int = 0,
    conversions: int = 0,
    baseline_hook_rate: Optional[float] = None,
    spillover_multiplier: Optional[float] = None,
    spend_ratio: Optional[float] = None,
    elapsed_hours: float = 24.0,
    verified_unit_cost_minor: Optional[int] = None,
    target_unit_cost_minor: Optional[int] = None,
    record_to_memory: bool = False,
    currency: str = "CNY",
    content_format: Optional[str] = None,
    new_followers: Optional[int] = None,
    replies: Optional[int] = None,
    comments: Optional[int] = None,
    observation_window: str = "",
    source: str = "funnel_diagnosis",
) -> Dict[str, Any]:
    """Layer 3: Pinpoint WHICH funnel segment broke, matched to text-post, article, or short-video format."""
    norm_plat = normalize_rubric_platform(platform, content_format)
    ctr = (clicks / float(impressions)) if impressions > 0 else 0.0
    hook_rate = (views_3s / float(impressions)) if (views_3s is not None and impressions > 0) else None
    hold_rate = (thruplays / float(views_3s)) if (thruplays is not None and views_3s and views_3s > 0) else None
    cvr = (conversions / float(clicks)) if clicks > 0 else 0.0
    share_rate: Optional[float] = (shares / float(reads or clicks)) if (reads or clicks) > 0 else 0.0
    reply_rate: Optional[float] = None
    save_to_like = (saves / float(likes)) if likes > 0 else None

    bottleneck = "HEALTHY_OR_INSUFFICIENT_DATA"
    action = "KEEP_TESTING"
    verdict = "PASS"
    reason = "当前各分段漏斗无明显异常短板。"
    outcome_tag = "neutral"

    if norm_plat == "unknown":
        bottleneck, action, verdict, outcome_tag = "UNVERIFIED_CONTENT_FORMAT", "SUPPLY_KNOWN_CONTENT_FORMAT", "UNPROVEN", "neutral"
        reason = "无法识别 content_format（%r），内容形式未确认，不能套用任何漏斗结论。" % content_format
    elif spend_ratio is not None and elapsed_hours >= 6.0 and spend_ratio < 0.15:
        bottleneck, action, verdict = "LOW_DELIVERY_UNEXPLAINED", "CHECK_UNDER_DELIVERY", "UNPROVEN"
        reason = "运行 %.1fh 消耗 %.1f%%，请核对计划时长、状态、回传与定向，暂不判定原因。" % (elapsed_hours, spend_ratio * 100)
    elif norm_plat == "short_video" and (views_3s is None or thruplays is None):
        bottleneck, action, verdict, outcome_tag = "MISSING_VIDEO_METRICS", "SUPPLY_MISSING_VIDEO_METRICS", "UNPROVEN", "neutral"
        reason = "缺少 3 秒播放或完播指标，短视频漏斗指标未齐，暂不判定瓶颈。"
    elif norm_plat == "short_video":
        if baseline_hook_rate and hook_rate is not None and baseline_hook_rate > 0 and (baseline_hook_rate - hook_rate) / baseline_hook_rate >= 0.20:
            bottleneck = "EARLY_HOOK_FATIGUE"
            action = "ROTATE_FIRST_3S_HOOK"
            verdict = "PASS_WITH_GAP"
            reason = "Hook Rate 从 %.1f%% 跌至 %.1f%%（跌幅 ≥20%%），领先 CPA 3-5 天发出素材衰退预警，立刻备新前 3 秒钩子。" % (baseline_hook_rate * 100, hook_rate * 100)
            outcome_tag = "loss"
        elif hook_rate is not None and hold_rate is not None:
            if hook_rate < 0.20 and hold_rate >= 0.30:
                bottleneck = "WEAK_HOOK_STRONG_BODY"
                action = "REBUILD_FIRST_3S"
                verdict = "PASS_WITH_GAP"
                reason = "低 Hook（%.1f%%）高 Hold（%.1f%%）：正文/中段很好，但被前 3 秒埋没，保留中段只重剪前 3 秒即可救活。" % (hook_rate * 100, hold_rate * 100)
                outcome_tag = "loss"
            elif hook_rate >= 0.25 and hold_rate < 0.20:
                bottleneck = "STRONG_HOOK_WEAK_HOLD"
                action = "REWRITE_MID_PAYOFF"
                verdict = "PASS_WITH_GAP"
                reason = "高 Hook（%.1f%%）低 Hold（%.1f%%）：前 3 秒停滑有效，但中段节奏拖沓或未兑现开头承诺，需重构中段证明。" % (hook_rate * 100, hold_rate * 100)
                outcome_tag = "loss"
            elif hook_rate < 0.20 and hold_rate < 0.20:
                bottleneck = "CONCEPT_REJECTED"
                action = "REPLACE_CONCEPT"
                verdict = "FAIL"
                reason = "Hook（%.1f%%）与 Hold（%.1f%%）双弱，直接淘汰并更换全新的创意 DNA 概念。" % (hook_rate * 100, hold_rate * 100)
                outcome_tag = "loss"
            elif ctr >= 0.015 and cvr < 0.01:
                bottleneck = "POST_CLICK_CONVERSION"
                action = "FIX_POST_CLICK"
                verdict = "PASS_WITH_GAP"
                reason = "视频吸引力和点击率均正常，但点击后转化率偏低（%.2f%%），排查落地页、价格与库存。" % (cvr * 100)
            elif hook_rate >= 0.25 and hold_rate >= 0.30 and ctr < 0.012:
                bottleneck = "WEAK_CTA"
                action = "STRENGTHEN_CTA"
                verdict = "PASS_WITH_GAP"
                reason = "看完了但没点（CTR %.2f%%），需强化结尾行动号召与利益锚点。" % (ctr * 100)
            else:
                bottleneck = "WINNER_CANDIDATE"
                action = "SCALE_AND_CLONE_DNA"
                reason = "Hook（%.1f%%）与 Hold（%.1f%%）均达健康线，可保留该 DNA 基因做增量变体。" % (hook_rate * 100, hold_rate * 100)
                outcome_tag = "win"
    elif norm_plat == "x_text":
        share_rate = (shares / float(impressions)) if impressions > 0 else None
        reply_count = replies if replies is not None else (comments if comments is not None else 0)
        reply_rate = (reply_count / float(impressions)) if impressions > 0 else None
        sr, rr = (share_rate or 0.0), (reply_rate or 0.0)
        if impressions < 200:
            bottleneck, action, verdict, outcome_tag = "INSUFFICIENT_OBSERVATION", "KEEP_OBSERVING", "UNPROVEN", "neutral"
            reason = "曝光 %d 不足 200，文字帖样本尚不充分，继续观察。" % impressions
        elif sr >= 0.01 or (sr + rr) >= 0.02 or (ctr >= 0.03 and (shares + reply_count) >= 10):
            bottleneck, action, verdict, outcome_tag = "WINNER_CANDIDATE", "CONTINUE_CLAIM_WITH_NEW_EVIDENCE", "PASS", "win"
            reason = "分享率 %.2f%%、回应率 %.2f%%、点击率 %.2f%% 表现健康，首句停滑与主张、证据价值带来真实扩散，可延续主张并补充新证据。" % (sr * 100, rr * 100, ctr * 100)
        elif sr < 0.003 and rr < 0.005:
            bottleneck, action, verdict, outcome_tag = "OPENING_OR_CLAIM_WEAK", "REWRITE_FIRST_LINE_AND_CLAIM", "PASS_WITH_GAP", "loss"
            reason = "分享率 %.2f%% 与回应率 %.2f%% 均偏低，首句吸引力或核心主张具体度不足，需重写首句与主张。" % (sr * 100, rr * 100)
        else:
            bottleneck, action, verdict, outcome_tag = "NEEDS_STRONGER_SHARE_OR_REPLY_REASON", "ADD_EVIDENCE_OR_COUNTEREXAMPLE", "PASS_WITH_GAP", "neutral"
            reason = "分享率 %.2f%%、回应率 %.2f%% 处于中段，补充可复验证据或反例以提升转发与回应理由。" % (sr * 100, rr * 100)
    elif norm_plat == "xiaohongshu":
        if impressions >= 500 and ctr < 0.03:
            bottleneck = "COVER_OR_TITLE_WEAK"
            action = "REWRITE_COVER_AND_TITLE"
            verdict = "PASS_WITH_GAP"
            reason = "小红书封面点击率偏低（%.2f%% < 3%%），优先更换更具原生生活感的首图与痛点标题。" % (ctr * 100)
            outcome_tag = "loss"
        elif save_to_like is not None and save_to_like < 0.40:
            bottleneck = "LOW_SAVE_UTILITY"
            action = "ADD_ACTIONABLE_UTILITY"
            verdict = "PASS_WITH_GAP"
            reason = "收藏/赞比偏低（%.2f < 0.40），缺少清单/对比/模板类长尾干货价值，难进二次搜索推荐池。" % save_to_like
        elif clicks >= 100 and cvr >= 0.03:
            bottleneck = "WINNER_CANDIDATE"
            action = "SCALE_AND_CLONE_DNA"
            reason = "点击、收藏与转化均表现健康，可固化该笔记 DNA 基因持续复刻。"
            outcome_tag = "win"
    else:  # wechat_official
        if impressions >= 500 and ctr < 0.02:
            bottleneck = "TITLE_AND_COVER_WEAK"
            action = "REWRITE_TITLE_AND_COVER"
            verdict = "PASS_WITH_GAP"
            reason = "公众号点击率偏低（%.2f%% < 2%%），正文先不动，优先更换标题前 18 字与封面图。" % (ctr * 100)
            outcome_tag = "loss"
        elif (reads or clicks) >= 100 and (share_rate < 0.02 or (spillover_multiplier is not None and spillover_multiplier <= 1.05)):
            bottleneck = "LOW_SOCIAL_CURRENCY"
            action = "UPGRADE_SOCIAL_CURRENCY"
            verdict = "PASS_WITH_GAP"
            reason = "点击正常但分享率（%.2f%%）或回流乘数（%s）偏低，需强化金句、真实数据或可转述清单以提升二次裂变。" % (share_rate * 100, spillover_multiplier if spillover_multiplier is not None else "未知")
        elif share_rate >= 0.03 and clicks >= 100 and cvr < 0.03:
            bottleneck = "CTA_AND_WELCOME_WEAK"
            action = "FIX_CTA_AND_WELCOME"
            verdict = "PASS_WITH_GAP"
            reason = "文章阅读与转发很好，但关注/留资转化率偏低（%.2f%%），只优化文末关注引导与欢迎语即可。" % (cvr * 100)
        elif verified_unit_cost_minor is not None and target_unit_cost_minor is not None and verified_unit_cost_minor <= target_unit_cost_minor:
            bottleneck = "WINNER_CANDIDATE"
            action = "SCALE_AND_CLONE_DNA"
            reason = "各分段指标与净单价均达标，可沉淀为本账号高胜率创意 DNA。"
            outcome_tag = "win"

    diag_id = make_id("fcd")
    doc: Dict[str, Any] = {
        "schema": SCHEMA_FUNNEL_CREATIVE_DIAG,
        "diagnosis_id": diag_id,
        "creative_id": creative_id,
        "account_id": account_id,
        "platform": norm_plat,
        "input_platform": platform,
        "content_format": content_format,
        "bottleneck": bottleneck,
        "recommended_action": action,
        "verdict": verdict,
        "reason": reason,
        "outcome_classification": outcome_tag,
        "metrics": {
            "impressions": impressions, "ctr": round(ctr, 4),
            "hook_rate_3s": round(hook_rate, 4) if hook_rate is not None else None,
            "hold_rate": round(hold_rate, 4) if hold_rate is not None else None,
            "share_rate": round(share_rate, 4) if share_rate is not None else None,
            "reply_rate": round(reply_rate, 4) if reply_rate is not None else None,
            "new_followers": new_followers,
            "save_to_like_ratio": round(save_to_like, 3) if save_to_like is not None else None,
            "cvr": round(cvr, 4), "spillover_multiplier": spillover_multiplier,
            "spend_ratio": round(spend_ratio, 4) if spend_ratio is not None else None,
        },
        "created_at": utc_now_iso(),
    }
    store.save_artifact("decisions", diag_id, doc)
    if record_to_memory and creative_dna and verdict != "UNPROVEN" and bottleneck not in ("LOW_DELIVERY_UNEXPLAINED", "MISSING_VIDEO_METRICS"):
        record_creative_dna_outcome(
            store,
            account_id=account_id, creative_id=creative_id, creative_dna=creative_dna, outcome=outcome_tag,
            verified_unit_cost_minor=verified_unit_cost_minor, spillover_multiplier=spillover_multiplier,
            hook_rate=hook_rate, hold_rate=hold_rate, throttle_note=reason if outcome_tag == "throttled" else "",
            currency=currency, source=source, observation_window=(observation_window or ("elapsed_%gh" % float(elapsed_hours))),
        )
    store.append_event("creative_funnel.diagnosed", {"diagnosis_id": diag_id, "creative_id": creative_id, "bottleneck": bottleneck})
    return doc
