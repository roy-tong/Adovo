"""WeChat MP (`wechat_mp`) & Tencent Ads (`tencent_ads`) adapter, scorer, reconciler & operator card.

Supports the 4 canonical WeChat paid-growth goals:
- G1_READ: 文章阅读破圈
- G2_FOLLOWER: 精准涨粉 (7日净留存关注成本)
- G3_LEAD: 私域/线索留资 (有效加微/开口成本)
- G4_SALE: 直接成交 (净首单获客成本 / 广告后贡献毛利)
"""
from __future__ import annotations

import csv
from decimal import Decimal
import io
import json
import re
from statistics import median
from typing import Any, Dict, List, Mapping, Optional, Sequence

from ..file_lock import atomic_write_json
from ..schemas import (
    SCHEMA_WECHAT_OPERATOR_CARD,
    make_id,
    require_currency,
    require_minor_int,
    utc_now_iso,
)
from ..store import PaceStore
from ..verdicts import aggregate_from_items
from ..pace.editorial_craft_gate import scan_editorial_craft_preflight

WECHAT_GOAL_SPECS: Dict[str, Dict[str, Any]] = {
    "G1_READ": {
        "label": "阅读破圈",
        "north_star": "单次有效阅读成本 + 分享率 + 停投回流乘数",
        "trap_metric": "单纯曝光量/点击量",
        "default_unit_cost_minor": 6,  # ¥0.06/read calibrated reference for WeChat Bean content boost (not a guarantee)
        "unit_cost_range_minor": (3, 15),
        "min_reliable_results": 300,
        "recommended_entry": "wechat_mp",
        "default_lag_hours": 12,
        "default_ctr_floor": 0.02,
        "default_cvr_floor": 0.03,
        "max_unfollow_rate": 0.30,
    },
    "G2_FOLLOWER": {
        "label": "精准涨粉",
        "north_star": "7日净留存关注成本（扣自然基线与取关）",
        "trap_metric": "当日毛关注成本（未扣取关）",
        "default_unit_cost_minor": 500,  # ¥5.00 reference planning assumption only
        "unit_cost_range_minor": (250, 1200),
        "min_reliable_results": 30,
        "recommended_entry": "wechat_mp",
        "default_lag_hours": 24,
        "default_ctr_floor": 0.02,
        "default_cvr_floor": 0.05,
        "max_unfollow_rate": 0.25,
    },
    "G3_LEAD": {
        "label": "私域/线索留资",
        "north_star": "有效加微/开口成本（扣自然基线）",
        "trap_metric": "单纯扫码数/页面点击数",
        "default_unit_cost_minor": 3500,  # ¥35.00 reference planning assumption only
        "unit_cost_range_minor": (1500, 12000),
        "min_reliable_results": 15,
        "recommended_entry": "tencent_ads",
        "default_lag_hours": 48,
        "default_ctr_floor": 0.015,
        "default_cvr_floor": 0.04,
        "max_unfollow_rate": 0.30,
    },
    "G4_SALE": {
        "label": "直接成交",
        "north_star": "净首单获客成本 / 广告后贡献毛利",
        "trap_metric": "平台自报转化（未扣退款与老客）",
        "default_unit_cost_minor": 8000,  # ¥80.00 reference planning assumption only
        "unit_cost_range_minor": (3000, 30000),
        "min_reliable_results": 10,
        "recommended_entry": "tencent_ads",
        "default_lag_hours": 48,
        "default_ctr_floor": 0.015,
        "default_cvr_floor": 0.015,
        "max_unfollow_rate": 0.30,
    },
}

# Entry-mode overrides (e.g., Tencent Ads ADQ CPC/oCPM tends to cost higher per read than native WeChat Bean boost)
WECHAT_ENTRY_MODE_OVERRIDES: Dict[str, Dict[str, Dict[str, Any]]] = {
    "wechat_bean": {
        "G1_READ": {"default_unit_cost_minor": 6, "unit_cost_range_minor": (3, 15), "min_reliable_results": 300},
        "G2_FOLLOWER": {"default_unit_cost_minor": 500, "unit_cost_range_minor": (250, 1200), "min_reliable_results": 30},
    },
    "tencent_ads": {
        "G1_READ": {"default_unit_cost_minor": 50, "unit_cost_range_minor": (20, 150), "min_reliable_results": 200},
    },
}


def get_wechat_goal_spec(goal: str, *, entry_mode: str = "wechat_bean") -> Dict[str, Any]:
    """Return goal spec calibrated for the selected entry mode (wechat_bean vs tencent_ads)."""
    norm = normalize_wechat_goal(goal)
    spec = dict(WECHAT_GOAL_SPECS[norm])
    mode_map = WECHAT_ENTRY_MODE_OVERRIDES.get((entry_mode or "wechat_bean").strip().lower()) or {}
    if norm in mode_map:
        spec.update(mode_map[norm])
    return spec


def analyze_wechat_boost_dynamics(
    *,
    total_incremental_reads: Optional[int] = None,
    attributed_paid_reads: Optional[int] = None,
    time_slices: Optional[Sequence[Mapping[str, Any]]] = None,
    concurrent_orders: Optional[Sequence[Mapping[str, Any]]] = None,
) -> Dict[str, Any]:
    """WeChat Bean (微信豆内容加热) dedicated diagnostics:

    1. Spillover multiplier (`总增量 ÷ 归因阅读`) to capture organic halo & post-stop tail lift.
    2. Slice-by-slice marginal share rate (`Δ分享 ÷ Δ阅读`) with decay detection.
    3. Concurrent multi-order cannibalization (`同文多单并发对冲`: Order A drops while Order B rises).
    """
    spillover_multiplier: Optional[float] = None
    if total_incremental_reads is not None and attributed_paid_reads is not None and int(attributed_paid_reads) > 0:
        spillover_multiplier = round(int(total_incremental_reads) / float(int(attributed_paid_reads)), 2)

    marginal_slices: List[Dict[str, Any]] = []
    share_rate_decay = False
    if time_slices:
        prev_r = 0
        prev_sh = 0
        peak_rate = 0.0
        for idx, sl in enumerate(time_slices):
            cur_r = int(sl.get("reads") or 0)
            cur_sh = int(sl.get("shares") or 0)
            if sl.get("is_delta"):
                dr, dsh = max(0, cur_r), max(0, cur_sh)
            else:
                dr = max(0, cur_r - prev_r)
                dsh = max(0, cur_sh - prev_sh)
                prev_r, prev_sh = cur_r, cur_sh
            m_rate = round(dsh / float(dr), 4) if dr > 0 else 0.0
            if m_rate > peak_rate and dr >= 50:
                peak_rate = m_rate
            marginal_slices.append({
                "label": str(sl.get("label") or ("T%d" % (idx + 1))),
                "delta_reads": dr,
                "delta_shares": dsh,
                "marginal_share_rate": m_rate,
            })
        if len(marginal_slices) >= 2 and peak_rate > 0:
            last = marginal_slices[-1]
            if last["delta_reads"] >= 50 and last["marginal_share_rate"] < peak_rate * 0.60:
                share_rate_decay = True

    cannibal_pairs: List[Dict[str, Any]] = []
    if concurrent_orders:
        by_article: Dict[str, List[Mapping[str, Any]]] = {}
        for o in concurrent_orders:
            art_key = str(o.get("article_id") or o.get("article_title") or "").strip()
            if art_key:
                by_article.setdefault(art_key, []).append(o)
        for art_key, group in by_article.items():
            if len(group) < 2:
                continue
            for i in range(len(group)):
                for j in range(i + 1, len(group)):
                    a, b = group[i], group[j]
                    da = float(a.get("delivery_delta") or 0.0)
                    db = float(b.get("delivery_delta") or 0.0)
                    if (da < -0.15 and db > 0.15) or (db < -0.15 and da > 0.15):
                        cannibal_pairs.append({
                            "article": art_key,
                            "order_a": str(a.get("order_id") or "A"),
                            "order_a_delta": round(da, 3),
                            "order_b": str(b.get("order_id") or "B"),
                            "order_b_delta": round(db, 3),
                            "diagnosis": "同文多单并发对冲（一单放量时另一单同步掉量），建议合并为单计划控制对比。",
                        })

    return {
        "spillover_multiplier": spillover_multiplier,
        "marginal_share_rates": marginal_slices,
        "share_rate_decay": share_rate_decay,
        "concurrent_order_cannibalization": {
            "detected": len(cannibal_pairs) > 0,
            "pairs": cannibal_pairs,
        },
    }


WECHAT_COMPLIANCE_RULES = (
    (
        "WX-ABS-CLAIM",
        "blocker",
        re.compile(
            r"(?:(?:行业|全网|全国|全球|世界|中国|亚洲|市场|销量|销售额|排名|份额|口碑|效果|品质|品牌|平台|同类|业内|史上|绝对|稳居|公认|号称)第一"
            r"|第一(?:品牌|选择|梯队|大(?:品牌|平台|厂商|公司|机构)|名(?!员工|用户|客户|读者|工程师|成员|同学|选手|作者|博主|创始人))"
            r"|唯一|国家级|顶级|全网最|稳赚不赔|绝对有效|100%有效|保证赚钱|零风险|包过|根治|包治)"
        ),
        "腾讯广告严控绝对化与效果承诺用语，建议改为带边界条件的事实描述或案例区间。",
    ),
    ("WX-INDUCE", "blocker", re.compile(r"(?:转发到朋友圈领取|点赞就送|不转不是|强制关注|集赞解锁|关注即可领现金)"), "公众号与腾讯广告禁止诱导分享/诱导关注，易被拒审或封号，改为正常内容价值说明。"),
    ("WX-FAKE-SCARCITY", "warning", re.compile(r"(?:仅剩最后\d+[个名]|马上涨价|错过再等一年|今天不买后悔)"), "夸大稀缺感易引发拒审或低信任投诉，建议写明真实活动截止时间与库存规则。"),
    ("WX-INCOME-PROMISE", "blocker", re.compile(r"(?:月入过万|日赚\d+|躺赚|轻松变现\d+|三天翻倍)"), "直接收益承诺属于高危拒审触发词，建议替换为真实流程与方法拆解。"),
    ("WX-FIN-MED", "warning", re.compile(r"(?:荐股|稳健理财高息|治好|处方药|特效药)"), "涉及金融/医疗敏感词，需确认对应行业资质并避免功效断言。"),
)

_CLICKBAIT_RE = re.compile(r"(?:震惊|速看|全网疯传|刚刚！|紧急通知|再不看就晚了)")


def normalize_wechat_goal(goal: str) -> str:
    raw = (goal or "").strip().upper()
    aliases = {
        "G1": "G1_READ",
        "READ": "G1_READ",
        "阅读": "G1_READ",
        "阅读破圈": "G1_READ",
        "G2": "G2_FOLLOWER",
        "FOLLOWER": "G2_FOLLOWER",
        "FOLLOW": "G2_FOLLOWER",
        "涨粉": "G2_FOLLOWER",
        "精准涨粉": "G2_FOLLOWER",
        "G3": "G3_LEAD",
        "LEAD": "G3_LEAD",
        "私域": "G3_LEAD",
        "留资": "G3_LEAD",
        "加微": "G3_LEAD",
        "G4": "G4_SALE",
        "SALE": "G4_SALE",
        "成交": "G4_SALE",
        "卖货": "G4_SALE",
    }
    normalized = aliases.get(raw, raw)
    if normalized not in WECHAT_GOAL_SPECS:
        raise ValueError("unsupported WeChat goal %r (expected one of: %s)" % (goal, ", ".join(WECHAT_GOAL_SPECS)))
    return normalized


def scan_wechat_compliance(text: str, *, extra_banned: Optional[Sequence[str]] = None) -> List[Dict[str, Any]]:
    """Scan article / welcome message / CTA copy for Tencent Ads & WeChat MP rejection triggers."""
    content = text or ""
    findings: List[Dict[str, Any]] = []
    for rule_id, severity, pattern, suggestion in WECHAT_COMPLIANCE_RULES:
        match = pattern.search(content)
        if match:
            findings.append(
                {
                    "id": rule_id,
                    "severity": severity,
                    "verdict": "BLOCKED" if severity == "blocker" else "PASS_WITH_GAP",
                    "excerpt": match.group(0),
                    "summary": "命中合规风险词「%s」" % match.group(0),
                    "suggestion": suggestion,
                }
            )
    lowered = content.lower()
    for phrase in extra_banned or ():
        clean = str(phrase).strip()
        if clean and clean.lower() in lowered:
            findings.append(
                {
                    "id": "WX-CUSTOM-BAN",
                    "severity": "blocker",
                    "verdict": "BLOCKED",
                    "excerpt": clean,
                    "summary": "命中老板自定红线词「%s」" % clean,
                    "suggestion": "请删除或替换为符合品牌红线的表达。",
                }
            )
    return findings


def compute_wechat_baseline(recent_articles: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    """Compute natural performance baseline from 5-10 recent published articles."""
    reads: List[int] = []
    share_rates: List[float] = []
    follow_rates: List[float] = []
    for art in recent_articles or ():
        r = max(0, int(art.get("reads") or 0))
        sh = max(0, int(art.get("shares") or 0))
        fl = max(0, int(art.get("follows") or 0))
        if r > 0:
            reads.append(r)
            share_rates.append(sh / float(r))
            if "follows" in art and art.get("follows") is not None:
                follow_rates.append(fl / float(r))
    if not reads:
        return {
            "sample_articles": 0,
            "avg_reads": None,
            "median_reads": None,
            "read_to_share_rate": None,
            "read_to_follow_rate": None,
            "baseline_quality": "MISSING",
        }
    return {
        "sample_articles": len(reads),
        "avg_reads": round(sum(reads) / float(len(reads)), 1),
        "median_reads": float(median(reads)),
        "read_to_share_rate": round(sum(share_rates) / float(len(share_rates)), 4) if share_rates else None,
        "read_to_follow_rate": round(sum(follow_rates) / float(len(follow_rates)), 4) if follow_rates else None,
        "baseline_quality": "SOLID" if len(reads) >= 5 else "THIN",
    }


def score_wechat_article(
    article: Mapping[str, Any],
    *,
    baseline: Optional[Mapping[str, Any]] = None,
    goal: str = "G2_FOLLOWER",
    extra_banned: Optional[Sequence[str]] = None,
    creative_review: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    """Separate deterministic hard preflight from evidence-backed multimodal review.

    No longer uses naive keyword-regex presence ('你/为什么/坑') to fake a 0-100 quality score.
    When a validated `adovo.creative-review/1` payload is attached, readiness_score reflects the
    evidence-backed calibrated rubric; otherwise it marks semantic review as pending.
    """
    title = str(article.get("title") or "").strip()
    body = str(article.get("content") or article.get("excerpt") or "").strip()
    findings: List[Dict[str, Any]] = []

    if len(title) < 6:
        findings.append({"id": "WX-TITLE-SHORT", "severity": "error", "verdict": "FAIL", "summary": "标题过短（<6字），冷流量读者无法判断价值。", "suggestion": "写清「给谁看 + 解决什么具体问题/结果」。"})
    elif len(title) > 42:
        findings.append({"id": "WX-TITLE-LONG", "severity": "warning", "verdict": "PASS_WITH_GAP", "summary": "标题偏长（>42字），信息流折叠可能截断关键钩子。", "suggestion": "把核心痛点或结论提前到前 18 个字。"})

    if _CLICKBAIT_RE.search(title):
        findings.append({"id": "WX-CLICKBAIT", "severity": "warning", "verdict": "PASS_WITH_GAP", "summary": "标题含夸张标题党词，容易拉低精准率并提高取关率。", "suggestion": "改为具体人群 + 真实场景 + 可验证收获。"})

    if len(body) < 120:
        findings.append({"id": "WX-BODY-THIN", "severity": "warning", "verdict": "PASS_WITH_GAP", "summary": "提供的正文/摘要偏短（<120字），无法充分完成语义与留存钩子评估。", "suggestion": "补充文章全文或至少前 300 字开头段落。"})

    if not article.get("cover_desc") and not article.get("cover_url") and not (creative_review and creative_review.get("cover_inspected")):
        findings.append({"id": "WX-COVER-MISSING", "severity": "warning", "verdict": "PASS_WITH_GAP", "summary": "未实查封面图（且未提供封面描述），信息流点击率风险未核验。", "suggestion": "提交封面图由宿主多模态模型检查清晰度与主体可读性。"})

    # Historical natural reads vs baseline check
    art_reads = article.get("natural_reads")
    if baseline and baseline.get("median_reads") and art_reads is not None:
        med = float(baseline["median_reads"])
        if med > 0 and float(art_reads) < med * 0.6:
            findings.append({"id": "WX-BELOW-BASELINE", "severity": "warning", "verdict": "PASS_WITH_GAP", "summary": "该文自然阅读（%s）明显低于账号中位基线（%.0f），直接买量风险偏高。" % (art_reads, med), "suggestion": "建议优先换自然表现更好的文章，或先改标题与封面再小额测。"})

    # Deterministic compliance & editorial craft scans
    comp_findings = scan_wechat_compliance("%s\n%s" % (title, body), extra_banned=extra_banned)
    findings.extend(comp_findings)
    craft_findings = scan_editorial_craft_preflight(
        title=title,
        body=body,
        platform="wechat_official",
        html_body=article.get("html_body") or article.get("html"),
        cover_svg=article.get("cover_svg"),
    )
    findings.extend(craft_findings)

    hard_preflight_verdict = aggregate_from_items(findings)

    if creative_review and creative_review.get("semantic_review_status") == "REVIEWED":
        semantic_status = "REVIEWED"
        score_basis = str(creative_review.get("score_basis") or "multimodal_rubric")
        score = int(creative_review.get("calibrated_score") or creative_review.get("base_rubric_score") or 0)
        # Merge any contextual risks or calibration warnings from multimodal review
        for rf in creative_review.get("findings") or ():
            if rf.get("id") and not any(f.get("id") == rf.get("id") for f in findings):
                findings.append(dict(rf))
        rewrite_suggestions = list(creative_review.get("rewrite_suggestions") or ())
    else:
        semantic_status = "PENDING_HOST_MULTIMODAL_REVIEW"
        score_basis = "hard_preflight_only_unscored"
        # Honest fallback ranking key only for hard-preflight ordering (never claims semantic quality!)
        penalty = sum(30 if f["severity"] == "blocker" else (20 if f["severity"] == "error" else 6) for f in findings)
        score = max(0, min(80, 80 - penalty))
        goal_label = WECHAT_GOAL_SPECS.get(goal, WECHAT_GOAL_SPECS["G2_FOLLOWER"])["label"]
        base_topic = title[:16] if title else "这个业务难题"
        rewrite_suggestions = (
            [
                "痛点型：做「%s」总是踩坑？这 3 步先帮你止损" % base_topic,
                "清单型：%s 实测清单：普通团队直接照着抄（目标：%s）" % (base_topic, goal_label),
                "反常识型：别再盲目折腾「%s」了，真正拉开差距的是这一步" % base_topic,
            ]
            if findings
            else []
        )

    verdict = aggregate_from_items(findings)
    return {
        "article_id": str(article.get("article_id") or make_id("art")),
        "title": title,
        "url": str(article.get("url") or "").strip(),
        "hard_preflight_verdict": hard_preflight_verdict,
        "semantic_review_status": semantic_status,
        "score_basis": score_basis,
        "readiness_score": score,
        "verdict": verdict,
        "creative_dna": creative_review.get("creative_dna") if creative_review else None,
        "review_id": creative_review.get("review_id") if creative_review else None,
        "findings": findings,
        "headline_suggestions": rewrite_suggestions,
    }


def reconcile_wechat_metrics(
    rows: Sequence[Mapping[str, Any]],
    *,
    goal: str,
    baseline_daily_reads: int = 0,
    baseline_daily_follows: int = 0,
    baseline_daily_leads: int = 0,
    baseline_daily_orders: int = 0,
    total_incremental_reads: Optional[int] = None,
    time_slices: Optional[Sequence[Mapping[str, Any]]] = None,
    concurrent_orders: Optional[Sequence[Mapping[str, Any]]] = None,
    currency: str = "CNY",
) -> Dict[str, Any]:
    """Three-tier separated attribution for WeChat MP / Tencent Ads."""
    norm_goal = normalize_wechat_goal(goal)
    curr = require_currency(currency)

    spend_minor = 0
    impressions = 0
    clicks = 0
    gross_reads = 0
    gross_shares = 0
    gross_follows = 0
    unfollows = 0
    gross_leads = 0
    invalid_leads = 0
    gross_orders = 0
    refunded_orders = 0
    gross_revenue_minor = 0
    refunded_revenue_minor = 0
    rows = list(rows or ())
    dates = {str(r.get("date") or "").strip() for r in rows}
    if "" in dates and len(rows) > 1 and any((baseline_daily_reads, baseline_daily_follows,
                                             baseline_daily_leads, baseline_daily_orders)):
        raise ValueError("multiple undated rows cannot support a daily baseline")
    days_count = len(dates)

    for r in rows or ():
        if require_currency(r.get("currency") or curr) != curr:
            raise ValueError("currency mismatch")
        amount = require_minor_int(0 if r.get("spend_minor") is None else r["spend_minor"], "spend_minor")
        if amount < 0:
            raise ValueError("spend cannot be negative")
        spend_minor += amount
        impressions += int(r.get("impressions") or 0)
        clicks += int(r.get("clicks") or 0)
        gross_reads += int(r.get("reads") or 0)
        gross_shares += int(r.get("shares") or 0)
        gross_follows += int(r.get("follows", r.get("platform_follows")) or 0)
        unfollows += int(r.get("unfollows") or 0)
        gross_leads += int(r.get("leads") or 0)
        invalid_leads += int(r.get("invalid_leads") or 0)
        gross_orders += int(r.get("orders") or 0)
        refunded_orders += int(r.get("refunded_orders") or 0)
        gross_revenue_minor += int(r.get("gross_revenue_minor") or 0)
        refunded_revenue_minor += int(r.get("refunded_revenue_minor") or 0)

    net_inc_reads = max(0, gross_reads - baseline_daily_reads * days_count)
    net_inc_follows = max(0, gross_follows - unfollows - baseline_daily_follows * days_count)
    net_inc_leads = max(0, gross_leads - invalid_leads - baseline_daily_leads * days_count)
    net_inc_orders = max(0, gross_orders - refunded_orders - baseline_daily_orders * days_count)
    net_revenue_minor = max(0, gross_revenue_minor - refunded_revenue_minor)

    unfollow_rate = (unfollows / float(gross_follows)) if gross_follows > 0 else 0.0
    ctr = (clicks / float(impressions)) if impressions > 0 and all(
        r.get("impressions") is not None and r.get("clicks") is not None for r in rows
    ) else None

    if norm_goal == "G1_READ":
        verified_results = net_inc_reads
        platform_results = gross_reads
        cvr = (gross_shares / float(gross_reads)) if gross_reads > 0 else 0.0
    elif norm_goal == "G2_FOLLOWER":
        verified_results = net_inc_follows
        platform_results = gross_follows
        cvr = (gross_follows / float(clicks)) if clicks > 0 else 0.0
    elif norm_goal == "G3_LEAD":
        verified_results = net_inc_leads
        platform_results = gross_leads
        cvr = (gross_leads / float(clicks)) if clicks > 0 else 0.0
    else:
        verified_results = net_inc_orders
        platform_results = gross_orders
        cvr = (gross_orders / float(clicks)) if clicks > 0 else 0.0

    verified_unit_cost_minor = int(round(spend_minor / float(verified_results))) if verified_results > 0 else None
    platform_unit_cost_minor = int(round(spend_minor / float(platform_results))) if platform_results > 0 else None
    boost_dynamics = analyze_wechat_boost_dynamics(
        total_incremental_reads=total_incremental_reads if total_incremental_reads is not None else (net_inc_reads if baseline_daily_reads > 0 else None),
        attributed_paid_reads=(sum(int(r["attributed_reads"]) for r in rows)
                               if rows and all(r.get("attributed_reads") is not None for r in rows) else None),
        time_slices=time_slices,
        concurrent_orders=concurrent_orders,
    )

    result_key = {"G1_READ": "reads", "G2_FOLLOWER": "follows",
                  "G3_LEAD": "leads", "G4_SALE": "orders"}[norm_goal]
    result_known = bool(rows) and all(r.get(result_key) is not None for r in rows)
    spend_known = bool(rows) and all(r.get("spend_minor") is not None for r in rows)
    if not result_known or not spend_known:
        platform_unit_cost_minor = None
    return {
        "goal": norm_goal,
        "goal_label": WECHAT_GOAL_SPECS[norm_goal]["label"],
        "currency": curr,
        "days_count": days_count,
        "measurement": {
            "complete": result_known and spend_known,
            "spend_known": spend_known,
            "kind": "descriptive" if norm_goal in ("G1_READ", "G2_FOLLOWER") else "legacy",
            "incremental_results": None,
            "baseline_difference": (None if not result_known else gross_reads - baseline_daily_reads * days_count if norm_goal == "G1_READ"
                                    else gross_follows - unfollows - baseline_daily_follows * days_count
                                    if norm_goal == "G2_FOLLOWER" else None),
        },
        "boost_dynamics": boost_dynamics,
        "platform_tier": {
            "spend_minor": spend_minor,
            "impressions": impressions,
            "clicks": clicks,
            "ctr": round(ctr, 4) if ctr is not None else None,
            "platform_results": platform_results if result_known else None,
            "platform_unit_cost_minor": platform_unit_cost_minor,
        },
        "observed_tier": {
            "gross_reads": gross_reads,
            "gross_shares": gross_shares,
            "gross_follows": gross_follows,
            "unfollows": unfollows,
            "unfollow_rate": round(unfollow_rate, 4),
            "gross_leads": gross_leads,
            "invalid_leads": invalid_leads,
            "gross_orders": gross_orders,
            "refunded_orders": refunded_orders,
            "cvr": round(cvr, 4),
        },
        "verified_tier": {
            "verified_results": None if norm_goal in ("G1_READ", "G2_FOLLOWER") else verified_results,
            "verified_unit_cost_minor": None if norm_goal in ("G1_READ", "G2_FOLLOWER") else verified_unit_cost_minor,
            "net_revenue_minor": net_revenue_minor,
            "baseline_deducted": {
                "reads": baseline_daily_reads * days_count,
                "follows": baseline_daily_follows * days_count,
                "leads": baseline_daily_leads * days_count,
                "orders": baseline_daily_orders * days_count,
            },
            "unfollows_deducted": unfollows,
            "invalid_leads_deducted": invalid_leads,
            "refunded_orders_deducted": refunded_orders,
        },
    }


def parse_wechat_metrics_csv(csv_text: str, *, default_currency: str = "CNY") -> List[Dict[str, Any]]:
    """Parse Chinese or English CSV rows exported from WeChat MP boost or Tencent Ads."""
    curr = require_currency(default_currency)
    reader = csv.DictReader(io.StringIO(csv_text.lstrip("\ufeff").strip()))
    rows: List[Dict[str, Any]] = []
    for raw in reader:
        def _val(*keys: str, default: str = "0") -> str:
            for k in keys:
                if k in raw and str(raw[k]).strip() != "":
                    return str(raw[k]).strip().replace(",", "").replace("¥", "")
            return default

        def _money(*keys: str) -> Optional[int]:
            raw_amount = _val(*keys, default="")
            if not raw_amount:
                return None
            cents = Decimal(raw_amount) * 100
            if not cents.is_finite() or cents < 0 or cents != cents.to_integral_value():
                raise ValueError("expected a non-negative amount in whole minor units")
            return int(cents)
        spend_minor = _money("spend", "花费", "消耗", "花费金额", "消耗金额")
        revenue_minor = _money("gross_revenue", "成交金额", "销售额")
        rows.append(
            {
                "date": _val("date", "日期", default=""),
                "arm_id": _val("arm_id", "计划名称", "广告名称", "文章标题", default="main"),
                "currency": require_currency(_val("currency", "币种", default=curr)),
                "spend_minor": spend_minor,
                "impressions": int(float(_val("impressions", "曝光量", "展示次数"))) if _val("impressions", "曝光量", "展示次数", default="") else None,
                "clicks": int(float(_val("clicks", "点击量", "点击次数"))) if _val("clicks", "点击量", "点击次数", default="") else None,
                "reads": int(float(_val("reads", "阅读数", "阅读量"))) if _val("reads", "阅读数", "阅读量", default="") else None,
                "shares": int(float(_val("shares", "分享数", "转发数"))),
                "follows": int(float(_val("follows", "关注数", "新增关注"))) if _val("follows", "关注数", "新增关注", default="") else None,
                "unfollows": int(float(_val("unfollows", "取关数", "取消关注"))),
                "leads": int(float(_val("leads", "线索数", "加微数", "有效开口"))),
                "invalid_leads": int(float(_val("invalid_leads", "无效线索"))),
                "orders": int(float(_val("orders", "订单数", "成交单数"))),
                "refunded_orders": int(float(_val("refunded_orders", "退款单数"))),
                "gross_revenue_minor": revenue_minor or 0,
            }
        )
    return rows


def generate_wechat_operator_card(pilot_plan: Mapping[str, Any]) -> Dict[str, Any]:
    """Generate a 2-minute step-by-step operator card for WeChat MP / Tencent Ads."""
    goal = str(pilot_plan.get("goal") or "G2_FOLLOWER")
    spec = WECHAT_GOAL_SPECS.get(goal, WECHAT_GOAL_SPECS["G2_FOLLOWER"])
    entry = str(pilot_plan.get("channel") or spec["recommended_entry"])
    entry_name = "微信公众号后台「推广/内容加热」" if entry == "wechat_mp" else "腾讯广告（ADQ）推广平台"
    arms = pilot_plan.get("arms") or []
    daily_yuan = int(pilot_plan.get("daily_cap_minor") or 0) / 100.0
    total_yuan = int(pilot_plan.get("total_budget_minor") or 0) / 100.0
    stop_loss_yuan = int(pilot_plan.get("stop_loss_minor") or 0) / 100.0
    currency = str(pilot_plan.get("currency") or "CNY")

    steps: List[Dict[str, Any]] = [
        {"step": 1, "action": "打开后台", "detail": "登录 %s，新建推广计划（先保存为暂停/待确认，核对无误再开启）。" % entry_name},
        {"step": 2, "action": "选择营销目标", "detail": "选择「%s」（北极星口径：%s；勿被「%s」误导）。" % (spec["label"], spec["north_star"], spec["trap_metric"])},
        {"step": 3, "action": "设置预算硬上限", "detail": "总预算封顶 %.2f %s，日预算上限 %.2f %s，单组止损线 %.2f %s。" % (total_yuan, currency, daily_yuan, currency, stop_loss_yuan, currency)},
        {"step": 4, "action": "配置投放内容与分组", "detail": "按下方 %d 组实验臂逐条创建，固定相同受众和出价条件以保证可比性。" % len(arms)},
        {"step": 5, "action": "核对追踪与停投方式", "detail": "确认承接二维码/链接可打开，并记录今日开投前自然基线；异常超线时在后台点击「暂停」并截图回读。"},
        {"step": 6, "action": "日常回捞节奏", "detail": "起投 2–4 小时只查是否过审/跑飞，不因 0 转化手贱关停；次日固定时间把数据截图或 CSV 发给 Adovo 出每日一页决策单。"},
    ]
    return {
        "schema": SCHEMA_WECHAT_OPERATOR_CARD,
        "card_id": make_id("wxc"),
        "plan_id": str(pilot_plan.get("plan_id") or ""),
        "channel": entry,
        "entry_name": entry_name,
        "goal": goal,
        "goal_label": spec["label"],
        "currency": currency,
        "estimated_setup_minutes": 2,
        "steps": steps,
        "arm_configs": [
            {
                "arm_id": a.get("arm_id"),
                "bucket": a.get("bucket"),
                "article_title": a.get("article_title"),
                "daily_budget_display": "%.2f %s" % (int(a.get("daily_budget_minor") or 0) / 100.0, currency),
                "total_budget_display": "%.2f %s" % (int(a.get("total_budget_minor") or 0) / 100.0, currency),
                "stop_loss_display": "%.2f %s" % (int(a.get("stop_loss_minor") or 0) / 100.0, currency),
                "audience": a.get("audience"),
                "hypothesis": a.get("hypothesis"),
            }
            for a in arms
        ],
        "emergency_pause_checklist": [
            "遇到审核拒审、二维码失效、链接 404 或消耗跑飞 → 立即暂停对应计划。",
            "暂停后刷新页面确认状态显示为「已暂停/已关闭」，勿把超时未响应当成已停投。",
        ],
        "created_at": utc_now_iso(),
    }


class WeChatOfflineGuidedAdapter:
    """Safe offline-guided adapter for wechat_mp / tencent_ads (never fakes live API writes)."""

    def __init__(self, *, channel: str = "wechat_mp", state_file: Optional[Any] = None) -> None:
        self.channel = channel
        self.state_file = state_file
        self._records: Dict[str, Dict[str, Any]] = {}
        self._claims: Dict[str, str] = {}
        if self.state_file and self.state_file.is_file():
            data = json.loads(self.state_file.read_text(encoding="utf-8"))
            self._records = dict(data.get("records") or {})
            self._claims = dict(data.get("claims") or {})

    def _save(self) -> None:
        if self.state_file:
            atomic_write_json(self.state_file, {"records": self._records, "claims": self._claims})

    def create_paused_adset(self, *, claim_key: str, spec: Mapping[str, Any]) -> Dict[str, Any]:
        remote_id = "offline_%s_%d" % (self.channel, len(self._records) + 1)
        rec = {
            "remote_id": remote_id,
            "claim_key": claim_key,
            "channel": self.channel,
            "campaign_name": spec.get("campaign_name", ""),
            "arm_id": spec.get("arm_id", ""),
            "status": "PAUSED",
            "execution_mode": "OFFLINE_OPERATOR_CARD",
            "daily_budget_minor": int(spec.get("daily_budget_minor") or 0),
            "currency": str(spec.get("currency") or "CNY"),
            "destination_url": spec.get("destination_url", ""),
            "excluded_customers_sha256": spec.get("excluded_customers_sha256", ""),
        }
        self._records[remote_id] = rec
        self._claims[claim_key] = remote_id
        self._save()
        return dict(rec)

    def readback_adset(self, remote_id: str) -> Dict[str, Any]:
        if remote_id not in self._records:
            raise KeyError("offline guided record %s not found" % remote_id)
        return dict(self._records[remote_id])

    def find_by_claim_key(self, claim_key: str) -> Optional[Dict[str, Any]]:
        rid = self._claims.get(claim_key)
        return dict(self._records[rid]) if rid and rid in self._records else None

    def update_budget(self, remote_id: str, new_daily_budget_minor: int) -> Dict[str, Any]:
        self._records[remote_id]["daily_budget_minor"] = int(new_daily_budget_minor)
        self._save()
        return dict(self._records[remote_id])

    def activate_adset(self, remote_id: str) -> Dict[str, Any]:
        self._records[remote_id]["status"] = "ACTIVE"
        self._save()
        return dict(self._records[remote_id])

    def pause_adset(self, remote_id: str, *, reason: str = "") -> Dict[str, Any]:
        self._records[remote_id]["status"] = "PAUSED"
        self._records[remote_id]["pause_reason"] = reason
        self._save()
        return dict(self._records[remote_id])
