"""Multi-objective interpretation of one reconciled paid window (delivery vs followers vs spread)."""
from __future__ import annotations

from typing import Any, Dict, Mapping, Optional


def evaluate_window_objectives(
    window: Mapping[str, Any],
    *,
    target_read_cost_minor: Optional[int] = None,
    target_follow_cost_minor: Optional[int] = None,
    article_total_read_change: Optional[int] = None,
    prior_window_ratio: Optional[float] = None,
    orders_running: Optional[bool] = None,
    external_distribution_events: Optional[int] = None,
) -> Dict[str, Any]:
    """Answer three distinct user goals from the same window without conflating their criteria."""
    if not window.get("complete"):
        return {
            "schema": "adovo.decision-record/1",
            "record_kind": "multi_goal_window_review",
            "verdict": "UNPROVEN",
            "new_budget_recommendation_minor": 0,
            "reason": "Order window is incomplete; reconcile missing endpoints before comparing goals.",
            "missing_order_ids": window.get("missing_order_ids") or [],
            "follow_up_questions": window.get("follow_up_questions") or [],
        }

    delta = window.get("delta") or {}
    spend = int(delta.get("spend_minor") or 0)
    reads = int(delta.get("reads") or 0)
    follows = int(delta.get("follows") or 0)
    curr = window.get("currency") or "CNY"

    read_met = bool(reads > 0 and spend > 0 and target_read_cost_minor is not None and spend <= target_read_cost_minor * reads)
    if target_read_cost_minor is not None and read_met and orders_running is not False:
        buy_reads_action = "ALLOW_ORIGINAL_ORDERS_TO_CONTINUE"
        buy_reads_text = "期间阅读单价约 %.4f %s（≤ 目标 %.4f %s）。若仍需买阅读、预算可用且交付质量合格，可让原单继续；不能据此推断必须另开新单。" % (
            spend / (100.0 * reads), curr, target_read_cost_minor / 100.0, curr)
    elif target_read_cost_minor is not None and not read_met:
        buy_reads_action = "HOLD_NEW_READ_BUDGET"
        buy_reads_text = "期间阅读成本未低于目标上限，暂不追加买量预算。"
    else:
        buy_reads_action = "TARGET_NOT_SET"
        buy_reads_text = "未设定目标阅读单价；仅报告实测消耗与阅读差额。"

    follow_cost_display = round(spend / float(follows), 2) if follows > 0 else None
    follow_met = bool(follows > 0 and target_follow_cost_minor is not None and spend <= target_follow_cost_minor * follows)
    if target_follow_cost_minor is None:
        follow_action = "COMPARE_CAP_OR_WAIT_RETENTION"
        follow_text = "期间归因关注 %d 个，单个归因关注约 %.2f 元；后续阅读与留存未测。若只买关注按约定上限比较，若买长期读者先等后续内容反馈。" % (follows, (follow_cost_display or 0.0))
    elif follow_met:
        follow_action = "MEETS_ATTRIBUTED_CAP_RETEST_NOT_AUTO_SCALE"
        follow_text = "归因关注成本达到约定上限，可列入复验候选但不自动追加新预算；留存仍未验证。"
    else:
        follow_action = "HOLD_FOLLOW_BUDGET"
        follow_text = "归因关注成本高于上限或尚无关注，不追加买关注预算。"

    ratio_now = (float(article_total_read_change) / float(reads)) if (article_total_read_change is not None and reads > 0) else None
    gap_reads = (int(article_total_read_change) - reads) if article_total_read_change is not None else None
    if orders_running is not False:
        spread_action = "NO_EXTRA_ORDER_KEEP_CLEAN_POST_STOP_WINDOW"
        spread_text = "两单仍在跑，新增总阅读与订单阅读的比值（本次约 %s）无法剥离并发与时间差；暂不叠新单，等停投后记录基线并在 6h、24h 各看一次。" % (round(ratio_now, 3) if ratio_now is not None else "未知")
    elif gap_reads is not None and gap_reads > 0 and (external_distribution_events or 0) == 0:
        spread_action = "OBSERVED_POST_STOP_CONTINUATION_NOT_CAUSAL_PROOF"
        spread_text = "停投后观察到总阅读继续增长，但无平行对照，只记停投后延续，不归因为广告创造的自然增量。"
    else:
        spread_action = "UNPROVEN_SPREAD"
        spread_text = "缺少文章总阅读增量或外部导流记录，暂不判断付费扩散。"

    headline = "买阅读变便宜了，传播被进一步放大的证据没有变强。" if (read_met and ratio_now is not None and prior_window_ratio is not None and ratio_now <= prior_window_ratio) else "同一窗口在三种目标下给出不同结论，先按本轮主目标决策。"
    primary = "buy_reads"
    return {
        "schema": "adovo.decision-record/1",
        "record_kind": "multi_goal_window_review",
        "verdict": "PASS_WITH_GAP",
        "currency": curr,
        "primary_goal": primary,
        "headline": headline,
        "new_budget_recommendation_minor": 0,
        "new_budget_note": "以上均为只读判断；本卡不暂停任何订单，也不自动新增支出。原订单仍可能继续消耗。",
        "answers": {
            "buy_reads_at_cap": {
                "goal": "按上限购买平台认可阅读",
                "period_unit_cost_display": round(spend / (100.0 * reads), 4) if reads > 0 else None,
                "meets_target": read_met if target_read_cost_minor is not None else None,
                "action": buy_reads_action, "explanation": buy_reads_text,
            },
            "buy_followers_or_long_term_readers": {
                "goal": "买到关注并希望以后还会阅读",
                "attributed_follows": follows, "attributed_cost_display": follow_cost_display,
                "retention_verified": False,
                "meets_target": follow_met if target_follow_cost_minor is not None else None,
                "action": follow_action, "explanation": follow_text,
            },
            "verify_paid_spillover": {
                "goal": "验证小额加热能否带动后续传播",
                "article_total_read_change": article_total_read_change,
                "total_minus_order_reads": gap_reads,
                "total_to_order_read_ratio": round(ratio_now, 3) if ratio_now is not None else None,
                "prior_window_ratio": prior_window_ratio,
                "causal_increment": None,
                "action": spread_action, "explanation": spread_text,
            },
        },
    }
