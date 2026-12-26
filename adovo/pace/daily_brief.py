"""DailyBrief (adovo.daily-brief/1): One-page <=10-line plain-Chinese Boss Decision Sheet."""
from __future__ import annotations

from typing import Any, Dict, Mapping, Optional

from ..schemas import SCHEMA_DAILY_BRIEF, make_id, require_currency, utc_now_iso
from ..store import PaceStore

ACTION_LABELS_ZH = {
    "HARD_STOP": "立刻停投（硬事故保护）",
    "STOP_EXPERIMENT": "停止该组实验（触发止损）",
    "FREEZE_AND_CHECK_TRACKING": "冻结扩量，排查数据回传",
    "HOLD_OBSERVE": "按兵不动，继续观察",
    "CHECK_UNDER_DELIVERY": "排查卡量/低消耗（检查准入与人群）",
    "HOLD_OR_ROLLBACK": "停止继续加量并回调增量",
    "PAUSE_SCALE_NARROW_AUDIENCE": "暂停扩量，收窄人群",
    "RECONCILE_INFLATION": "核验水分，按净结果重算",
    "ROTATE_CREATIVE": "切换新标题/封面（已生成改写 Brief）",
    "FIX_LANDING_OR_CONVERSION": "优化开头/欢迎语/承接页",
    "REVIEW_FOR_RETEST": "列为复验候选（不加量）",
    "SCALE_STEP": "小步加量（+20%~25%）",
}


def generate_daily_brief(
    store: PaceStore,
    *,
    decision: Mapping[str, Any],
    reconciled: Mapping[str, Any],
    total_budget_minor: int,
    cumulative_spend_minor: int,
    yesterday_action_note: str = "维持原计划观察",
    pending_note: str = "48h-7d 留存/回传持续复核中",
    date_label: str = "",
) -> Dict[str, Any]:
    """Build a crisp one-page daily boss brief (<=10 lines in Markdown)."""
    curr = require_currency(reconciled.get("currency") or (decision.get("metrics_snapshot") or {}).get("currency") or "CNY")
    pt = reconciled.get("platform_tier") or {}
    vt = reconciled.get("verified_tier") or {}
    ot = reconciled.get("observed_tier") or {}
    today_spend_minor = int(pt.get("spend_minor") or 0)
    remaining_minor = max(0, int(total_budget_minor) - int(cumulative_spend_minor))
    verified_results = int(vt.get("verified_results") or 0)
    verified_unit_minor = vt.get("verified_unit_cost_minor")
    target_cost_minor = int((decision.get("metrics_snapshot") or {}).get("target_unit_cost_minor") or 0)
    action_code = str(decision.get("action") or "HOLD_OBSERVE")
    action_zh = ACTION_LABELS_ZH.get(action_code, action_code)
    requires_boss = bool(decision.get("requires_boss_decision"))

    unit_text = ("%.2f %s" % (verified_unit_minor / 100.0, curr)) if verified_unit_minor is not None else "暂无净结果"
    status_tag = "达标" if (verified_unit_minor is not None and today_spend_minor <= target_cost_minor * verified_results) else ("待观察" if verified_unit_minor is None else "超标")
    boss_action = (
        "请处理：%s" % (decision.get("reasons") or ["查看详情并确认"])[0]
        if requires_boss
        else "无需处理"
    )
    if action_code == "ROTATE_CREATIVE" and not requires_boss:
        boss_action = "无需紧急处理（已附新标题/开头 Brief，有空拍板即可）"

    budget_line = "今日/本期消耗 %.2f %s｜累计 %.2f / %.2f %s｜剩余 %.2f %s" % (
        today_spend_minor / 100.0, curr,
        cumulative_spend_minor / 100.0, total_budget_minor / 100.0, curr,
        remaining_minor / 100.0, curr,
    )
    result_line = "真实净结果 %d（已扣自然基线与取关/无效 %d）｜真实单价 %s（上限 %.2f %s，%s）｜待回传：%s" % (
        verified_results,
        int(ot.get("unfollows") or 0) + int(ot.get("invalid_leads") or 0) + int(ot.get("refunded_orders") or 0),
        unit_text,
        target_cost_minor / 100.0, curr, status_tag,
        pending_note,
    )
    if (reconciled.get("measurement") or {}).get("balance_unknown"):
        budget_line = "已记录消耗 %.2f %s｜累计与余额待核对" % (today_spend_minor / 100.0, curr)
    if (reconciled.get("measurement") or {}).get("kind") == "descriptive":
        shown = pt.get("platform_results") if reconciled["measurement"].get("complete", True) else None
        display = "待回传" if shown is None else str(shown)
        price = "%.4f %s" % (today_spend_minor / (100 * shown), curr) if shown else "暂不可算"
        result_line = "报表结果 %s｜报表单价 %s｜真实增量未知" % (display, price)
    reason_summary = "；".join(str(x) for x in (decision.get("reasons") or []))
    action_line = "昨日：%s｜今日决策：%s（%s）" % (yesterday_action_note, action_zh, reason_summary)
    next_line = "下次复查：%s｜回退条件：%s" % (decision.get("next_review_window", "24 小时后"), decision.get("rollback_condition", "触及止损线自动停投"))

    markdown = "\n".join([
        "### Adovo 每日决策单%s" % ("（%s）" % date_label if date_label else ""),
        "- **花了多少 / 还剩多少**：%s" % budget_line,
        "- **本期结果与口径**：%s" % result_line,
        "- **做了什么 / 为何做**：%s" % action_line,
        "- **下次复查与回退线**：%s" % next_line,
        "- **需要老板决定什么**：**%s**" % boss_action,
    ])

    brief_id = make_id("brf")
    brief: Dict[str, Any] = {
        "schema": SCHEMA_DAILY_BRIEF,
        "brief_id": brief_id,
        "decision_id": decision.get("decision_id"),
        "currency": curr,
        "date_label": date_label,
        "sections": {
            "budget": budget_line,
            "verified_results": result_line,
            "action_and_why": action_line,
            "next_review_and_rollback": next_line,
            "boss_decision_needed": boss_action,
        },
        "requires_boss_decision": requires_boss,
        "recommended_action": action_code,
        "recommended_action_label": action_zh,
        "markdown": markdown,
        "created_at": utc_now_iso(),
    }
    store.save_artifact("briefs", brief_id, brief)
    store.append_event("daily_brief.generated", {"brief_id": brief_id, "action": action_code, "requires_boss": requires_boss})
    return brief
