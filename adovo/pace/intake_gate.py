"""IntakeGate: Boss 5-Step Walkthrough state machine & deliverable checker.

Keeps boss UX dead simple (Step 1 -> Step 2 -> Step 3 -> Step 4 Sign-off -> Step 5 Running)
while enforcing deterministic PACE arithmetic, compliance, and attribution checks behind the scenes.
"""
from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional

from ..adapters.wechat_mp import (
    WECHAT_GOAL_SPECS,
    compute_wechat_baseline,
    generate_wechat_operator_card,
    normalize_wechat_goal,
    scan_wechat_compliance,
    score_wechat_article,
)
from ..schemas import (
    SCHEMA_PILOT_CHECK,
    SCHEMA_PILOT_PLAN,
    SCHEMA_PILOT_STATE,
    SUPPORTED_OBJECT_TYPES,
    canonical_sha256,
    make_id,
    require_currency,
    require_minor_int,
    utc_now_iso,
)
from ..store import PaceStore
from ..verdicts import aggregate_from_items, is_passing
from .account_memory import load_or_init_account_memory, summarize_memory_for_plan, update_account_memory
from .pilot_registry import (
    BUDGET_REVISION_FIELDS,
    PILOT_STATE_ID,
    load_or_init_project_pilot,
    save_project_pilot,
    supersede_plan_if_active,
)
from .creative_intelligence import DNA_AXES, check_creative_dna_diversity, validate_and_store_creative_review

PILOT_CONFIRM_PHRASE = "APPROVE_ADOVO_PILOT"

STEP_TITLES = {
    1: "定目标与花钱底线",
    2: "交标的与账号家底",
    3: "体检承接、合规与归因",
    4: "审一页方案并放权",
    5: "托管执行与每日决策单",
}

STEP_PROMPTS = {
    1: "请提交 5 项：① 本轮唯一主目标（G1 阅读破圈 / G2 精准涨粉 / G3 私域留资 / G4 直接成交）；② 核心目标读者；③ 总测试预算与单日上限；④ 可接受最高单价（不清楚可写自动推荐）；⑤ 投放红线/忌讳。",
    2: "请提交：① 公众号名称与定位一句话；② 1～3 篇候选文章（标题 + 全文或前 300 字开头 + 封面说明）；③ 近 5～10 篇文章自然阅读/分享/关注基线；④ 历史投流记录（没有写无）。",
    3: "请提交：① 承接物说明（关注欢迎语 / 企微活码 / 落地页链接）；② 付费与自然流量隔离方式（独立活码 / 参数链接 / 投前基线记录）；③ 执行方式（operator_card 傻瓜指令卡 / api_paused / browser_assisted）；④ 异常暂停响应时间。",
    4: "前 3 步已全部通过！请审阅 Adovo 生成的《一页投放方案》，无误后确认放权，即可进入第 5 步执行盯盘。",
    5: "已进入托管盯盘阶段：平时无需处理；无 API 平台请定期把后台数据导入/发给 Adovo，每天只看 1 张极简决策单。",
}


def load_or_init_pilot(store: PaceStore, *, account_id: Optional[str] = None, project_id: Optional[str] = None) -> Dict[str, Any]:
    return load_or_init_project_pilot(store, account_id=account_id, project_id=project_id, step_titles=STEP_TITLES)


def _save_pilot(store: PaceStore, pilot: Dict[str, Any]) -> Dict[str, Any]:
    return save_project_pilot(store, pilot)


def _persist_check(store: PaceStore, step: int, verdict: str, checks: List[Dict[str, Any]], gaps: List[Dict[str, str]], summary: str) -> Dict[str, Any]:
    check_id = make_id("chk")
    report = {
        "schema": SCHEMA_PILOT_CHECK,
        "check_id": check_id,
        "step": step,
        "step_title": STEP_TITLES[step],
        "verdict": verdict,
        "passed": is_passing(verdict),
        "summary": summary,
        "checks": checks,
        "gaps": gaps,
        "created_at": utc_now_iso(),
    }
    store.save_artifact("pilot", check_id, report)
    return report


def _check_step_1(store: PaceStore, pilot: Dict[str, Any], payload: Mapping[str, Any]) -> Dict[str, Any]:
    checks: List[Dict[str, Any]] = []
    gaps: List[Dict[str, str]] = []

    raw_goal = str(payload.get("goal") or "").strip()
    norm_goal = ""
    if not raw_goal:
        checks.append({"id": "S1-GOAL", "severity": "blocker", "verdict": "BLOCKED", "summary": "缺少本轮唯一主目标"})
        gaps.append({"field": "goal", "issue": "未指定唯一主目标", "fix": "请从 G1_READ（阅读破圈）/ G2_FOLLOWER（精准涨粉）/ G3_LEAD（私域留资）/ G4_SALE（直接成交）中选 1 个。"})
    else:
        try:
            norm_goal = normalize_wechat_goal(raw_goal)
            spec = WECHAT_GOAL_SPECS[norm_goal]
            checks.append({"id": "S1-GOAL", "severity": "ok", "verdict": "PASS", "summary": "唯一主目标已锁定：%s（%s）" % (norm_goal, spec["label"])})
        except ValueError as exc:
            checks.append({"id": "S1-GOAL", "severity": "error", "verdict": "FAIL", "summary": str(exc)})
            gaps.append({"field": "goal", "issue": "目标不在支持列表", "fix": "请选 G1_READ / G2_FOLLOWER / G3_LEAD / G4_SALE 中的一个。"})

    if payload.get("secondary_goals") and len(list(payload.get("secondary_goals"))) > 1:
        checks.append({"id": "S1-SINGLE-FOCUS", "severity": "warning", "verdict": "PASS_WITH_GAP", "summary": "次要目标超过 1 个，容易导致优化失焦"})
        gaps.append({"field": "secondary_goals", "issue": "同时追求多个目标会干扰出价与验收", "fix": "建议首轮仅保留 1 个主目标判胜负，其余只作辅助观察。"})

    audience = str(payload.get("target_audience") or "").strip()
    raw_mode = str(payload.get("audience_mode") or "").strip().lower()
    explore_markers = ("探索", "待测试", "泛投", "不确定", "反测", "explore")
    is_explore = (
        raw_mode == "explore"
        or bool(payload.get("explore_audience"))
        or any(m in audience.lower() for m in explore_markers)
    )
    audience_mode = "explore" if is_explore else "targeted"
    if audience_mode == "explore":
        if not audience:
            audience = "探索期（小额泛投反测真实读者画像）"
        checks.append({
            "id": "S1-AUDIENCE",
            "severity": "warning",
            "verdict": "PASS_WITH_GAP",
            "summary": "探索期受众模式：%s（允许小额投流反测真实读者，下轮再收窄受众）" % audience,
        })
    elif len(audience) < 6:
        checks.append({"id": "S1-AUDIENCE", "severity": "error", "verdict": "FAIL", "summary": "目标读者描述过于宽泛或缺失"})
        gaps.append({
            "field": "target_audience",
            "issue": "未写清具体想吸引谁",
            "fix": "用一句话写清人群角色 + 场景；若是个人号探索期想先小额反测读者，请设置 audience_mode='explore'。",
        })
    else:
        checks.append({"id": "S1-AUDIENCE", "severity": "ok", "verdict": "PASS", "summary": "目标读者明确：%s" % audience})

    try:
        currency = require_currency(payload.get("currency") or "CNY")
    except ValueError as exc:
        currency = "CNY"
        checks.append({"id": "S1-CURRENCY", "severity": "error", "verdict": "FAIL", "summary": str(exc)})
        gaps.append({"field": "currency", "issue": "币种不合法", "fix": "公众号/腾讯广告请填写 CNY。"})

    total_budget = payload.get("total_budget_minor")
    daily_cap = payload.get("daily_cap_minor")
    duration_days = max(1, int(payload.get("duration_days") or 3))
    try:
        total_minor = require_minor_int(total_budget, "total_budget_minor")
        daily_minor = require_minor_int(daily_cap, "daily_cap_minor")
        if total_minor <= 0 or daily_minor <= 0:
            raise ValueError("budget must be > 0")
        if daily_minor > total_minor:
            checks.append({"id": "S1-BUDGET-CAP", "severity": "error", "verdict": "FAIL", "summary": "单日上限大于总预算"})
            gaps.append({"field": "daily_cap_minor", "issue": "单日预算上限不能超过总测试预算", "fix": "调低 daily_cap_minor 或提高 total_budget_minor。"})
        else:
            checks.append({"id": "S1-BUDGET-CAP", "severity": "ok", "verdict": "PASS", "summary": "预算边界合法：总 %.2f %s / 日上限 %.2f %s / %d 天" % (total_minor / 100.0, currency, daily_minor / 100.0, currency, duration_days)})
    except ValueError:
        total_minor = 0
        daily_minor = 0
        checks.append({"id": "S1-BUDGET-CAP", "severity": "blocker", "verdict": "BLOCKED", "summary": "总预算或日上限缺失/不是整数最小货币单位"})
        gaps.append({"field": "total_budget_minor", "issue": "未填写合法预算（单位：分，整数）", "fix": "例如总预算 1000 元请填 100000，日上限 200 元请填 20000。"})

    target_unit_minor: Optional[int] = None
    unit_cost_source = "owner_defined"
    if norm_goal:
        spec = WECHAT_GOAL_SPECS[norm_goal]
        raw_unit = payload.get("target_unit_cost_minor")
        if raw_unit is None or payload.get("auto_suggest_unit_cost"):
            target_unit_minor = int(spec["default_unit_cost_minor"])
            unit_cost_source = "adovo_reference_default"
            checks.append({"id": "S1-UNIT-COST", "severity": "warning", "verdict": "PASS_WITH_GAP", "summary": "老板未指定单价上限，已暂用规划参考值 %.2f %s（非效果承诺）" % (target_unit_minor / 100.0, currency)})
        else:
            try:
                target_unit_minor = require_minor_int(raw_unit, "target_unit_cost_minor")
                if target_unit_minor <= 0:
                    raise ValueError("must be > 0")
                checks.append({"id": "S1-UNIT-COST", "severity": "ok", "verdict": "PASS", "summary": "最高可接受单价：%.2f %s" % (target_unit_minor / 100.0, currency)})
            except ValueError:
                checks.append({"id": "S1-UNIT-COST", "severity": "error", "verdict": "FAIL", "summary": "目标单价格式错误"})
                gaps.append({"field": "target_unit_cost_minor", "issue": "目标单价必须为正整数（分）", "fix": "例如净涨粉 5 元填 500，或设 auto_suggest_unit_cost=true。"})

    expected_results = (total_minor // target_unit_minor) if (total_minor > 0 and target_unit_minor and target_unit_minor > 0) else 0
    test_mode = "single_article_screen"
    if norm_goal and target_unit_minor and total_minor > 0:
        min_rel = int(WECHAT_GOAL_SPECS[norm_goal]["min_reliable_results"])
        if expected_results < 5:
            checks.append({"id": "S1-SAMPLE", "severity": "error", "verdict": "FAIL", "summary": "按当前预算和目标单价预计仅约 %d 个结果，样本过小无法判断效果" % expected_results})
            gaps.append({"field": "total_budget_minor", "issue": "预算不足以支持有效初筛（预计 <%d 个结果）" % 5, "fix": "建议总预算至少拉到 %.2f %s（约 10 倍目标单价）再开始测。" % (target_unit_minor * 10 / 100.0, currency)})
        elif expected_results < min_rel:
            test_mode = "single_article_screen"
            checks.append({"id": "S1-SAMPLE", "severity": "warning", "verdict": "PASS_WITH_GAP", "summary": "预计约 %d 个结果（低于统计可靠参考 %d 个），本轮自动收敛为「单篇/双臂初筛模式」" % (expected_results, min_rel)})
        elif min(total_minor, daily_minor * duration_days) // 10 >= min_rel * target_unit_minor:
            test_mode = "portfolio_85_10_5"
            checks.append({"id": "S1-SAMPLE", "severity": "ok", "verdict": "PASS", "summary": "预算充足（预计约 %d 个结果），可启用 85/10/5 稳态+探索+预留分桶" % expected_results})
        elif min(total_minor, daily_minor * duration_days) // 5 >= min_rel * target_unit_minor:
            test_mode = "ab_controlled_test"
            checks.append({"id": "S1-SAMPLE", "severity": "ok", "verdict": "PASS", "summary": "预算可支持对照实验（预计约 %d 个结果），启用 80/20 主推+对照分桶" % expected_results})

        else:
            checks.append({"id": "S1-SAMPLE", "severity": "warning", "verdict": "PASS_WITH_GAP",
                           "summary": "拆分后探索组预计样本不足，保留单篇初筛。"})
    object_type = str(payload.get("object_type") or "content_article").strip().lower()
    if object_type not in SUPPORTED_OBJECT_TYPES:
        object_type = "content_article"

    redlines = [str(x).strip() for x in (payload.get("redlines") or []) if str(x).strip()]
    if not redlines:
        redlines = ["不使用标题党与夸大承诺", "未授权不超预算"]

    verdict = aggregate_from_items(checks)
    summary = "Step 1 验收通过（%s），预计可获取约 %d 个样本，模式：%s" % (verdict, expected_results, test_mode) if is_passing(verdict) else "Step 1 未通过，请先补齐 %d 项缺口。" % len(gaps)
    report = _persist_check(store, 1, verdict, checks, gaps, summary)

    normalized = {
        "goal": norm_goal,
        "goal_label": WECHAT_GOAL_SPECS[norm_goal]["label"] if norm_goal else "",
        "object_type": object_type,
        "audience_mode": audience_mode,
        "target_audience": audience,
        "currency": currency,
        "total_budget_minor": total_minor,
        "daily_cap_minor": daily_minor,
        "duration_days": duration_days,
        "target_unit_cost_minor": target_unit_minor,
        "unit_cost_source": unit_cost_source,
        "expected_results_at_target": expected_results,
        "test_mode": test_mode,
        "redlines": redlines,
        "channel_preference": str(payload.get("channel_preference") or "").strip().lower() or None,
    }
    prev_s1 = pilot["steps"]["1"].get("submission")
    pilot["object_type"] = object_type
    pilot["steps"]["1"]["check_id"] = report["check_id"]
    pilot["steps"]["1"]["verdict"] = verdict
    pilot["steps"]["1"]["submission"] = normalized
    if is_passing(verdict):
        pilot["steps"]["1"]["status"] = "DONE"
        pilot["steps"]["2"]["status"] = "PENDING"
        pilot["current_step"] = max(pilot["current_step"], 2)
        update_account_memory(
            store,
            account_id=pilot["account_id"],
            updates={
                "currency": currency,
                "target_audience": audience,
                "redlines": redlines,
                "unit_economics": {"target_unit_cost_minor": target_unit_minor},
            },
        )
    else:
        pilot["steps"]["1"]["status"] = "NEEDS_FIX"
    if is_passing(verdict) and prev_s1 and (
        pilot["steps"]["4"].get("plan_id") or pilot["steps"]["4"].get("previous_plan_id")
    ):
        if any(prev_s1.get(f) != normalized.get(f) for f in BUDGET_REVISION_FIELDS):
            supersede_plan_if_active(store, pilot, reason="step1_budget_or_goal_revised")
    _save_pilot(store, pilot)
    store.append_event("pilot.step1_checked", {"check_id": report["check_id"], "verdict": verdict})
    return {"pilot": pilot, "check": report}


def _check_step_2(store: PaceStore, pilot: Dict[str, Any], payload: Mapping[str, Any]) -> Dict[str, Any]:
    if not is_passing(pilot["steps"]["1"]["verdict"]):
        raise PermissionError("Step 1 尚未通过 Check，请先完成 Step 1")
    s1 = pilot["steps"]["1"]["submission"]
    checks: List[Dict[str, Any]] = []
    gaps: List[Dict[str, str]] = []

    account_name = str(payload.get("account_name") or "").strip()
    positioning = str(payload.get("positioning") or "").strip()
    if not account_name or len(positioning) < 6:
        checks.append({"id": "S2-ACCOUNT", "severity": "error", "verdict": "FAIL", "summary": "缺少公众号名称或一句话定位"})
        gaps.append({"field": "account_name / positioning", "issue": "账号定位不完整", "fix": "补充公众号名称和「写什么 + 为什么值得关注」的一句话定位。"})
    else:
        checks.append({"id": "S2-ACCOUNT", "severity": "ok", "verdict": "PASS", "summary": "账号已登记：%s｜%s" % (account_name, positioning)})

    recent = payload.get("recent_articles") or []
    baseline = compute_wechat_baseline(recent)
    if baseline["baseline_quality"] == "MISSING":
        checks.append({"id": "S2-BASELINE", "severity": "warning", "verdict": "PASS_WITH_GAP", "summary": "未提供近期自然文章数据，后续将难以精确剔除自然流基线"})
        gaps.append({"field": "recent_articles", "issue": "缺少近 5-10 篇自然数据基线", "fix": "建议补充最近文章的阅读/分享/关注数（至少 3 篇更稳）。"})
    elif baseline["baseline_quality"] == "THIN":
        checks.append({"id": "S2-BASELINE", "severity": "warning", "verdict": "PASS_WITH_GAP", "summary": "基线样本偏少（%d 篇），建议逐步补齐到 5-10 篇" % baseline["sample_articles"]})
    else:
        checks.append({"id": "S2-BASELINE", "severity": "ok", "verdict": "PASS", "summary": "自然基线扎实（%d 篇，中位阅读 %.0f）" % (baseline["sample_articles"], baseline["median_reads"] or 0)})

    candidates = list(payload.get("candidates") or [])
    scored_candidates: List[Dict[str, Any]] = []
    if not candidates:
        checks.append({"id": "S2-CANDIDATES", "severity": "blocker", "verdict": "BLOCKED", "summary": "未提交任何待推文章候选"})
        gaps.append({"field": "candidates", "issue": "没有待推标的物", "fix": "请至少提供 1 篇（建议 1-3 篇）候选文章的标题与正文/开头。"})
    else:
        for art in candidates[:5]:
            attached_review = None
            raw_rev = art.get("creative_review")
            if isinstance(raw_rev, Mapping) and raw_rev.get("dimension_scores") and raw_rev.get("creative_dna"):
                attached_review = validate_and_store_creative_review(
                    store,
                    account_id=pilot["account_id"],
                    creative_id=str(art.get("article_id") or ""),
                    platform="wechat_official",
                    title=str(art.get("title") or ""),
                    body=str(art.get("content") or art.get("excerpt") or ""),
                    dimension_scores=raw_rev["dimension_scores"],
                    creative_dna=raw_rev["creative_dna"],
                    contextual_risks=raw_rev.get("contextual_risks"),
                    rewrite_suggestions=raw_rev.get("rewrite_suggestions"),
                    cover_inspected=bool(raw_rev.get("cover_inspected", False)),
                    cover_width=raw_rev.get("cover_width"),
                    cover_height=raw_rev.get("cover_height"),
                    extra_banned=s1.get("redlines"),
                )
            sc = score_wechat_article(art, baseline=baseline, goal=s1["goal"], extra_banned=s1.get("redlines"), creative_review=attached_review)
            scored_candidates.append(sc)
        dna_ready = [
            c for c in scored_candidates
            if isinstance(c.get("creative_dna"), Mapping)
            and all(str(c["creative_dna"].get(ax) or "").strip() for ax in DNA_AXES)
        ]
        dna_div = check_creative_dna_diversity(dna_ready) if dna_ready else {
            "verdict": "UNCHECKED", "collision_count": 0, "valid_count": 0, "input_count": len(scored_candidates),
        }
        if dna_div["collision_count"] > 0:
            checks.append({"id": "S2-DNA-COLLISION", "severity": "warning", "verdict": "PASS_WITH_GAP", "summary": "检测到 %d 组候选文章创意 DNA 高度同质，建议拉开钩子或叙事结构差异。" % dna_div["collision_count"]})
        best = max(scored_candidates, key=lambda x: x["readiness_score"])
        passable = [c for c in scored_candidates if c["verdict"] in ("PASS", "PASS_WITH_GAP")]
        if not passable:
            checks.append({"id": "S2-CANDIDATES", "severity": "blocker", "verdict": "BLOCKED", "summary": "所有候选文章均存在硬性阻断或标题/合规硬伤"})
            gaps.append({"field": "candidates", "issue": "无可用候选文章", "fix": "请按单篇诊断建议修复违规词或重写标题后重交。"})
        elif best["readiness_score"] < 70:
            checks.append({"id": "S2-CANDIDATES", "severity": "warning", "verdict": "PASS_WITH_GAP", "summary": "最佳候选得分偏低（%d/100，口径：%s），建议先按改写建议优化后再开投" % (best["readiness_score"], best["score_basis"])})
        else:
            checks.append({"id": "S2-CANDIDATES", "severity": "ok", "verdict": "PASS", "summary": "已筛选 %d 篇候选，最佳《%s》（%d/100，口径：%s）" % (len(scored_candidates), best["title"], best["readiness_score"], best["score_basis"])})

    goal_spec = WECHAT_GOAL_SPECS[s1["goal"]]
    pref = s1.get("channel_preference")
    if pref in ("wechat_mp", "tencent_ads"):
        recommended_channel = pref
    elif int(s1["total_budget_minor"]) >= 500000 or s1["goal"] in ("G3_LEAD", "G4_SALE"):
        recommended_channel = "tencent_ads"
    else:
        recommended_channel = str(goal_spec["recommended_entry"])

    verdict = aggregate_from_items(checks)
    summary = "Step 2 验收通过（%s），推荐投放入口：%s" % (verdict, recommended_channel) if is_passing(verdict) else "Step 2 未通过，请按提示补齐 %d 项缺口。" % len(gaps)
    report = _persist_check(store, 2, verdict, checks, gaps, summary)

    pilot["channel"] = recommended_channel
    pilot["steps"]["2"]["check_id"] = report["check_id"]
    pilot["steps"]["2"]["verdict"] = verdict
    pilot["steps"]["2"]["submission"] = {
        "account_name": account_name,
        "positioning": positioning,
        "baseline": baseline,
        "scored_candidates": scored_candidates,
        "historical_ads_summary": str(payload.get("historical_ads_summary") or "无").strip(),
        "recommended_channel": recommended_channel,
    }
    if is_passing(verdict):
        pilot["steps"]["2"]["status"] = "DONE"
        pilot["steps"]["3"]["status"] = "PENDING"
        pilot["current_step"] = max(pilot["current_step"], 3)
        update_account_memory(
            store,
            account_id=pilot["account_id"],
            updates={
                "channel": recommended_channel,
                "account_name": account_name,
                "positioning": positioning,
                "baselines": baseline,
            },
        )
    else:
        pilot["steps"]["2"]["status"] = "NEEDS_FIX"
    _save_pilot(store, pilot)
    store.append_event("pilot.step2_checked", {"check_id": report["check_id"], "verdict": verdict, "recommended_channel": recommended_channel})
    return {"pilot": pilot, "check": report}


def _check_step_3(store: PaceStore, pilot: Dict[str, Any], payload: Mapping[str, Any]) -> Dict[str, Any]:
    if not is_passing(pilot["steps"]["2"]["verdict"]):
        raise PermissionError("Step 2 尚未通过 Check，请先完成 Step 2")
    s1 = pilot["steps"]["1"]["submission"]
    checks: List[Dict[str, Any]] = []
    gaps: List[Dict[str, str]] = []

    cta_type = str(payload.get("cta_type") or "").strip().lower()
    cta_target = str(payload.get("cta_target") or payload.get("landing_url") or "").strip()
    welcome_msg = str(payload.get("welcome_message") or "").strip()

    if not cta_type:
        checks.append({"id": "S3-CTA", "severity": "error", "verdict": "FAIL", "summary": "未说明承接方式"})
        gaps.append({"field": "cta_type", "issue": "缺少承接出口类型", "fix": "请填写 follow_card（关注引导）/ wecom_qr（企微活码）/ landing_page（落地页）/ article_read（仅阅读）。"})
    elif s1["goal"] == "G2_FOLLOWER" and not welcome_msg:
        checks.append({"id": "S3-WELCOME", "severity": "warning", "verdict": "PASS_WITH_GAP", "summary": "涨粉目标建议配置自动欢迎语以降低 48h-7d 取关率"})
        gaps.append({"field": "welcome_message", "issue": "未提供关注后欢迎语", "fix": "建议写明「能持续拿到什么 + 一篇必读精华链接」，可显著稳住留存。"})
    elif s1["goal"] in ("G3_LEAD", "G4_SALE") and not cta_target:
        checks.append({"id": "S3-TARGET", "severity": "blocker", "verdict": "BLOCKED", "summary": "线索/成交目标必须提供有效活码标识或落地页链接"})
        gaps.append({"field": "cta_target", "issue": "缺少承接目标链接或二维码说明", "fix": "补充落地页 URL 或企微活码标签并确认可正常打开。"})
    else:
        checks.append({"id": "S3-CTA", "severity": "ok", "verdict": "PASS", "summary": "承接路径已核验：%s" % cta_type})

    if payload.get("link_reachable") is False:
        checks.append({"id": "S3-LINK", "severity": "blocker", "verdict": "BLOCKED", "summary": "承接链接或二维码已标记为不可访问"})
        gaps.append({"field": "link_reachable", "issue": "承接入口故障", "fix": "修复链接/更换有效二维码后再启动投放。"})

    comp_text = "%s\n%s" % (welcome_msg, cta_target)
    comp = scan_wechat_compliance(comp_text, extra_banned=s1.get("redlines"))
    checks.extend(comp)
    for cf in comp:
        if cf["severity"] == "blocker":
            gaps.append({"field": "welcome_message", "issue": cf["summary"], "fix": cf["suggestion"]})

    isolation = str(payload.get("isolation_method") or "").strip().lower()
    if isolation not in ("unique_code", "utm_link", "pre_post_baseline"):
        checks.append({"id": "S3-ISOLATION", "severity": "error", "verdict": "FAIL", "summary": "未确认自然流量与付费流量的隔离口径"})
        gaps.append({"field": "isolation_method", "issue": "缺少归因隔离方案", "fix": "请选 unique_code（独立活码）/ utm_link（带参链接）/ pre_post_baseline（投前自然基线扣除）。"})
    else:
        checks.append({"id": "S3-ISOLATION", "severity": "ok", "verdict": "PASS", "summary": "归因隔离方式：%s" % isolation})

    exec_mode = str(payload.get("execution_mode") or "operator_card").strip().lower()
    if exec_mode not in ("operator_card", "api_paused", "browser_assisted"):
        checks.append({"id": "S3-EXEC", "severity": "error", "verdict": "FAIL", "summary": "不支持的执行方式：%s" % exec_mode})
        gaps.append({"field": "execution_mode", "issue": "执行模式不合法", "fix": "请选 operator_card（推荐：2 分钟傻瓜指令卡）/ api_paused / browser_assisted。"})
    else:
        checks.append({"id": "S3-EXEC", "severity": "ok", "verdict": "PASS", "summary": "执行方式已锁定：%s" % exec_mode})

    pause_sla = payload.get("pause_sla_minutes")
    if pause_sla is None:
        checks.append({"id": "S3-PAUSE", "severity": "warning", "verdict": "PASS_WITH_GAP", "summary": "未填写异常暂停响应时间，默认按 60 分钟内响应"})
        pause_sla_min = 60
    else:
        pause_sla_min = max(1, int(pause_sla))
        if pause_sla_min > 120:
            checks.append({"id": "S3-PAUSE", "severity": "warning", "verdict": "PASS_WITH_GAP", "summary": "异常暂停响应时间偏长（%d 分钟），建议缩短到 60 分钟内" % pause_sla_min})
        else:
            checks.append({"id": "S3-PAUSE", "severity": "ok", "verdict": "PASS", "summary": "异常停投 SLA：%d 分钟内可确认暂停" % pause_sla_min})

    verdict = aggregate_from_items(checks)
    summary = "Step 3 体检通过（%s），硬风险清零，可生成《一页投放方案》！" % verdict if is_passing(verdict) else "Step 3 未通过，请修复 %d 项风险后重试。" % len(gaps)
    report = _persist_check(store, 3, verdict, checks, gaps, summary)

    pilot["steps"]["3"]["check_id"] = report["check_id"]
    pilot["steps"]["3"]["verdict"] = verdict
    pilot["steps"]["3"]["submission"] = {
        "cta_type": cta_type,
        "cta_target": cta_target,
        "welcome_message": welcome_msg,
        "isolation_method": isolation,
        "execution_mode": exec_mode,
        "pause_sla_minutes": pause_sla_min,
        "link_reachable": payload.get("link_reachable", True),
    }
    if is_passing(verdict):
        pilot["steps"]["3"]["status"] = "DONE"
        pilot["steps"]["4"]["status"] = "PENDING"
        pilot["current_step"] = max(pilot["current_step"], 4)
    else:
        pilot["steps"]["3"]["status"] = "NEEDS_FIX"
    _save_pilot(store, pilot)
    store.append_event("pilot.step3_checked", {"check_id": report["check_id"], "verdict": verdict})
    return {"pilot": pilot, "check": report}


def submit_pilot_step(store: PaceStore, *, step: int, payload: Mapping[str, Any], account_id: Optional[str] = None, project_id: Optional[str] = None) -> Dict[str, Any]:
    pilot = load_or_init_pilot(store, account_id=account_id, project_id=project_id)
    if step == 1:
        return _check_step_1(store, pilot, payload)
    if step == 2:
        return _check_step_2(store, pilot, payload)
    if step == 3:
        return _check_step_3(store, pilot, payload)
    raise ValueError("submit_pilot_step only accepts step 1, 2, or 3 (got %r)" % step)


def generate_pilot_plan(store: PaceStore, *, account_id: Optional[str] = None, project_id: Optional[str] = None) -> Dict[str, Any]:
    """Generate the complete Step 4 One-Page Plan after Steps 1-3 pass."""
    pilot = load_or_init_pilot(store, account_id=account_id, project_id=project_id)
    for req_step in ("1", "2", "3"):
        if not is_passing(pilot["steps"][req_step]["verdict"]):
            raise PermissionError("Step %s 尚未通过 Check，暂不能生成 Step 4 投放方案" % req_step)

    s1 = pilot["steps"]["1"]["submission"]
    s2 = pilot["steps"]["2"]["submission"]
    s3 = pilot["steps"]["3"]["submission"]
    goal = s1["goal"]
    spec = WECHAT_GOAL_SPECS[goal]
    currency = s1["currency"]
    total_minor = int(s1["total_budget_minor"])
    daily_cap_minor = int(s1["daily_cap_minor"])
    duration_days = int(s1["duration_days"])
    target_unit_minor = int(s1["target_unit_cost_minor"])
    mode = s1["test_mode"]

    # Exact integer minor-unit budget bucketing (zero rounding drift!)
    if mode == "portfolio_85_10_5":
        steady_minor = (total_minor * 85) // 100
        explore_minor = (total_minor * 10) // 100
        reserve_minor = total_minor - steady_minor - explore_minor
    elif mode == "ab_controlled_test":
        steady_minor = (total_minor * 80) // 100
        explore_minor = total_minor - steady_minor
        reserve_minor = 0
    else:
        steady_minor = total_minor
        explore_minor = 0
        reserve_minor = 0

    ranked = sorted(
        [c for c in s2["scored_candidates"] if c["verdict"] in ("PASS", "PASS_WITH_GAP")],
        key=lambda x: (-x["readiness_score"], str(x["title"]), str(x.get("url") or "")),
    )
    winner = ranked[0]
    runner_up = ranked[1] if len(ranked) > 1 else None
    tied_top = bool(runner_up and winner["readiness_score"] == runner_up["readiness_score"])
    if tied_top and explore_minor:
        active_pool = steady_minor + explore_minor
        steady_minor = active_pool // 2
        explore_minor = active_pool - steady_minor
        reserve_minor = total_minor - steady_minor - explore_minor
    # Recheck candidate identity and feasibility for plans created before this change.
    if explore_minor and (not runner_up or not winner.get("url") or not runner_up.get("url")
                          or winner["url"] == runner_up["url"]
                          or winner["title"] == runner_up["title"]
                          or min(steady_minor, explore_minor) < int(spec["min_reliable_results"]) * target_unit_minor
                          or steady_minor + explore_minor > daily_cap_minor * duration_days):
        reserve_minor += explore_minor
        explore_minor = 0
    if not explore_minor:
        runner_up = None
    stop_loss_minor = min(daily_cap_minor, max(target_unit_minor * 2, steady_minor // 3))

    arms: List[Dict[str, Any]] = [
        {
            "arm_id": "arm_steady_01",
            "bucket": "steady",
            "article_title": winner["title"],
            "article_url": winner.get("url", ""),
            "readiness_score": winner["readiness_score"],
            "total_budget_minor": steady_minor,
            "daily_budget_minor": min(daily_cap_minor, max(1, steady_minor // duration_days)),
            "stop_loss_minor": min(stop_loss_minor, steady_minor),
            "audience": s1["target_audience"],
            "hypothesis": "主推评分最高的《%s》在当前目标人群下能否以 <= %.2f %s 获取真实净结果。" % (winner["title"], target_unit_minor / 100.0, currency),
            "win_rule": "净单价 <= %.2f %s 且取关/退款率在健康线内" % (target_unit_minor / 100.0, currency),
            "lose_rule": "消耗满 %.2f %s 仍 0 有效净结果或远超上限" % (min(stop_loss_minor, steady_minor) / 100.0, currency),
        }
    ]
    if explore_minor > 0:
        exp_title = runner_up["title"] if runner_up else ("%s（新标题/开头对照）" % winner["title"])
        arms.append(
            {
                "arm_id": "arm_explore_01",
                "bucket": "explore",
                "article_title": exp_title,
                "article_url": runner_up.get("url", "") if runner_up else winner.get("url", ""),
                "readiness_score": runner_up["readiness_score"] if runner_up else winner["readiness_score"],
                "total_budget_minor": explore_minor,
                "daily_budget_minor": min(daily_cap_minor, max(1, explore_minor // duration_days)),
                "stop_loss_minor": min(stop_loss_minor, explore_minor),
                "audience": s1["target_audience"],
                "hypothesis": "用独立探索预算验证备选角度/标题是否能进一步拉低净获取成本。",
                "win_rule": "净单价低于主推组或至少持平且样本达标",
                "lose_rule": "探索额度耗尽仍未跑赢主推组，直接淘汰并沉淀教训",
            }
        )

    active_budget = steady_minor + explore_minor
    expected_base = active_budget // target_unit_minor if target_unit_minor > 0 else 0
    expected_range = {
        "conservative": max(0, int(expected_base * 0.65)),
        "base": expected_base,
        "optimistic": int(expected_base * 1.35),
        "note": "规划参考区间（非效果承诺），实际以回传净结果为准",
    }

    memory_ctx = summarize_memory_for_plan(store, account_id=pilot["account_id"])
    plan_id = make_id("ppl")
    plan_body: Dict[str, Any] = {
        "schema": SCHEMA_PILOT_PLAN,
        "plan_id": plan_id,
        "pilot_id": pilot["pilot_id"],
        "project_id": pilot.get("project_id", "default"),
        "plan_version": int(pilot.get("plan_version") or 1),
        "allocation_basis": "tied_score_equal_comparable_split" if tied_top and explore_minor else ("deterministic_rank_order" if explore_minor else "single_article_screen"),
        "account_id": pilot["account_id"],
        "account_name": s2["account_name"],
        "channel": s2["recommended_channel"],
        "execution_mode": s3["execution_mode"],
        "goal": goal,
        "goal_label": spec["label"],
        "north_star_metric": spec["north_star"],
        "currency": currency,
        "duration_days": duration_days,
        "total_budget_minor": total_minor,
        "daily_cap_minor": daily_cap_minor,
        "stop_loss_minor": stop_loss_minor,
        "target_unit_cost_minor": target_unit_minor,
        "max_scale_step_pct": 25,
        "conversion_lag_hours": int((memory_ctx.get("baselines") or {}).get("conversion_lag_hours") or spec["default_lag_hours"]),
        "max_unfollow_rate": float(spec["max_unfollow_rate"]),
        "buckets": {
            "steady_minor": steady_minor,
            "explore_minor": explore_minor,
            "reserve_minor": reserve_minor,
        },
        "experiment_five_questions": {
            "why": "在真实受众中验证内容能否用可控成本拿到「%s」" % spec["label"],
            "what_to_test": ("两稿同分，无明确主推，等额可比测试《%s》与《%s》" % (winner["title"], runner_up["title"])) if (tied_top and runner_up) else ("主推《%s》%s" % (winner["title"], (" vs 对照《%s》" % runner_up["title"]) if runner_up else "（单篇初筛）")),
            "max_spend_display": "%.2f %s（机动预留 %.2f %s 冻结）" % (active_budget / 100.0, currency, reserve_minor / 100.0, currency),
            "success_failure_criteria": "赢：净单价 ≤ %.2f %s 且留存合格；输：触发 %.2f %s 止损无有效结果；未满观察窗：尚不能判断" % (target_unit_minor / 100.0, currency, stop_loss_minor / 100.0, currency),
            "next_action_rule": "赢则单次 +20%~25% 小步扩量；输则停止并生成新标题/开头 Brief；不确定则继续观察或停测复盘。",
        },
        "expected_range": expected_range,
        "hard_rules": {
            "hard_stop": "审核被拒 / 链接或活码失效 / 消耗跑飞 / 达总预算上限 → 立刻停投",
            "hold_still": "起投 2-4 小时内或未达转化延迟窗且未超限额 → 按兵不动，不打断学习",
            "stop_loss": "消耗达 %.2f %s 仍 0 有效净结果（且追踪正常）→ 停投该组，禁止同名重开" % (stop_loss_minor / 100.0, currency),
            "scale_up": "样本充足、净单价 ≤ %.2f %s 且取关/退款健康 → 单次小步加量 ≤ 25%%" % (target_unit_minor / 100.0, currency),
        },
        "arms": arms,
        "inherited_memory_lessons": len(memory_ctx.get("recent_lessons") or []),
        "isolation_method": s3["isolation_method"],
        "pause_sla_minutes": s3["pause_sla_minutes"],
        "status": "AWAITING_BOSS_APPROVAL",
        "approved_by": None,
        "approved_at": None,
        "created_at": utc_now_iso(),
    }
    if goal in ("G1_READ", "G2_FOLLOWER"):
        plan_body["experiment_five_questions"]["next_action_rule"] = "报表达标只进入独立复验，未核验增量不加量。"
        plan_body["hard_rules"]["scale_up"] = "报表数据不触发加量，重新核验并独立授权。"
    plan_body["plan_sha256"] = canonical_sha256({k: v for k, v in plan_body.items() if k not in ("approved_by", "approved_at", "status")})
    operator_card = generate_wechat_operator_card(plan_body)
    plan_body["operator_card_id"] = operator_card["card_id"]
    store.save_artifact("pilot", operator_card["card_id"], operator_card)
    store.save_artifact("pilot", plan_id, plan_body)

    pilot["steps"]["4"]["plan_id"] = plan_id
    pilot["steps"]["4"]["verdict"] = "UNPROVEN"
    pilot["steps"]["4"]["status"] = "AWAITING_APPROVAL"
    _save_pilot(store, pilot)
    store.append_event("pilot.plan_generated", {"plan_id": plan_id, "plan_sha256": plan_body["plan_sha256"]})
    return {"pilot": pilot, "plan": plan_body, "operator_card": operator_card}


def approve_pilot_plan(
    store: PaceStore,
    *,
    signed_by: str,
    confirmation_phrase: str = PILOT_CONFIRM_PHRASE,
    note: str = "",
    via_mcp: bool = False,
    account_id: Optional[str] = None,
    project_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Boss sign-off for Step 4 One-Page Plan. Refuses automated MCP self-approval."""
    if via_mcp:
        raise PermissionError("MCP agents cannot self-approve the boss Step 4 budget authorization; confirm via CLI or web console")
    if not signed_by or not signed_by.strip():
        raise ValueError("named approver (--by) is required")
    if confirmation_phrase != PILOT_CONFIRM_PHRASE:
        raise PermissionError("invalid confirmation phrase (expected %s)" % PILOT_CONFIRM_PHRASE)

    pilot = load_or_init_pilot(store, account_id=account_id, project_id=project_id)
    plan_id = pilot["steps"]["4"].get("plan_id")
    if not plan_id:
        raise ValueError("no Step 4 plan generated yet; run generate_pilot_plan first")
    plan = store.load_artifact("pilot", plan_id)
    now = utc_now_iso()
    for old_pid in list(pilot.get("superseded_plan_ids") or []) + [pilot["steps"]["4"].get("previous_plan_id")]:
        if old_pid and old_pid != plan_id:
            try:
                old_plan = store.load_artifact("pilot", old_pid)
            except FileNotFoundError:
                continue
            if old_plan.get("status") == "BOSS_APPROVED":
                old_plan["status"] = "SUPERSEDED"
                old_plan["superseded_at"] = now
                old_plan["superseded_reason"] = "new_plan_approved"
                store.save_artifact("pilot", old_pid, old_plan)
    plan["status"] = "BOSS_APPROVED"
    plan["plan_version"] = int(pilot.get("plan_version") or plan.get("plan_version") or 1)
    plan["approved_by"] = signed_by.strip()
    plan["approved_at"] = now
    plan["approval_note"] = note.strip()
    store.save_artifact("pilot", plan_id, plan)

    pilot["steps"]["4"]["status"] = "DONE"
    pilot["steps"]["4"]["verdict"] = "PASS"
    pilot["steps"]["4"]["approved_by"] = signed_by.strip()
    pilot["steps"]["4"]["approved_at"] = now
    pilot["steps"]["5"]["status"] = "ACTIVE"
    pilot["current_step"] = 5
    _save_pilot(store, pilot)
    load_or_init_account_memory(store, account_id=pilot["account_id"], channel=pilot["channel"], currency=plan["currency"])
    store.append_event("pilot.plan_approved", {"plan_id": plan_id, "approved_by": signed_by.strip(), "plan_sha256": plan["plan_sha256"]}, actor=signed_by.strip())
    return {"pilot": pilot, "plan": plan}


def get_pilot_status(store: PaceStore, *, account_id: Optional[str] = None, project_id: Optional[str] = None) -> Dict[str, Any]:
    pilot = load_or_init_pilot(store, account_id=account_id, project_id=project_id)
    cur = int(pilot["current_step"])
    step_obj = pilot["steps"][str(cur)]
    latest_check = None
    if step_obj.get("check_id"):
        try:
            latest_check = store.load_artifact("pilot", step_obj["check_id"])
        except FileNotFoundError:
            pass
    plan = None
    operator_card = None
    pid = pilot["steps"]["4"].get("plan_id")
    if pid:
        try:
            plan = store.load_artifact("pilot", pid)
            if plan.get("operator_card_id"):
                operator_card = store.load_artifact("pilot", plan["operator_card_id"])
        except FileNotFoundError:
            pass
    return {
        "pilot": pilot,
        "current_step": cur,
        "current_step_title": STEP_TITLES[cur],
        "prompt_for_boss": STEP_PROMPTS[cur],
        "latest_check": latest_check,
        "plan": plan,
        "operator_card": operator_card,
    }
