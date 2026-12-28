"""DecisionEngine (adovo.decision-record/1): 80-point multi-cause diagnosis & hold-still logic.

Enforces the 5 zero-tolerance veto rules and generates actionable Creative Briefs
(adovo.creative-brief/1) when hooks/creatives fatigue or underperform.
"""
from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional

from ..adapters.wechat_mp import WECHAT_GOAL_SPECS
from .creative_playbooks import suggest_platform_rewrites
from ..schemas import (
    SCHEMA_CREATIVE_BRIEF,
    SCHEMA_DECISION_RECORD,
    make_id,
    require_currency,
    require_minor_int,
    utc_now_iso,
)
from ..store import PaceStore


def build_creative_brief(
    store: PaceStore,
    *,
    arm_id: str,
    article_title: str,
    target_audience: str,
    reason: str,
    goal_label: str,
    pain_focus: str = "",
    platform: str = "wechat_official",
) -> Dict[str, Any]:
    """Generate a platform-native ready-to-execute Creative Brief (for creator, Folovo, or Vidovo)."""
    topic = (article_title or "核心业务痛点").strip()[:20]
    native = suggest_platform_rewrites(platform, topic=topic, goal_label=goal_label)
    brief_id = make_id("cbr")
    brief: Dict[str, Any] = {
        "schema": SCHEMA_CREATIVE_BRIEF,
        "brief_id": brief_id,
        "arm_id": arm_id,
        "platform": native["platform"],
        "region": native["region"],
        "goal_label": goal_label,
        "target_audience": target_audience or "目标业务决策者",
        "trigger_reason": reason,
        "pain_focus": pain_focus or ("围绕「%s」最常见且花冤枉钱的 1 个具体误区切入" % topic),
        "headline_variants": native["headline_variants"][:3],
        "recommended_visual_patterns": native["recommended_visual_patterns"],
        "visual_spec": native["visual_spec"],
        "first_200_char_guidance": native["opening_rule"],
        "anti_patterns_to_avoid": native["anti_patterns_to_avoid"],
        "landing_alignment_note": "封面、标题承诺与文末引导（关注/加微/购买）必须回答同一个痛点，避免骗点击拉高取关率。",
        "handoff_hint": "可直接交给作者改稿，或作为 Folovo / Vidovo 改写输入。",
        "created_at": utc_now_iso(),
    }
    store.save_artifact("decisions", brief_id, brief)
    return brief


def evaluate_decision(
    store: PaceStore,
    *,
    arm_id: str = "arm_steady_01",
    article_title: str = "",
    goal: str = "G2_FOLLOWER",
    target_audience: str = "",
    currency: str = "CNY",
    spend_minor: int,
    cumulative_spend_minor: Optional[int] = None,
    budget_cap_minor: int,
    stop_loss_minor: int,
    target_unit_cost_minor: int,
    planned_budget_minor: Optional[int] = None,
    planned_duration_hours: Optional[float] = None,
    elapsed_hours: float = 24.0,
    conversion_lag_hours: float = 24.0,
    platform_conversions: int = 0,
    verified_conversions: int = 0,
    min_reliable_results: Optional[int] = None,
    ctr: Optional[float] = None,
    cvr: Optional[float] = None,
    unfollow_rate: float = 0.0,
    refund_rate: float = 0.0,
    sku_in_stock: bool = True,
    link_http_status: int = 200,
    policy_rejected: bool = False,
    tracking_healthy: bool = True,
    stop_confirmed: bool = True,
    authorized_spend: bool = True,
    recent_scale_marginal_cost_minor: Optional[int] = None,
    previous_verified_unit_cost_minor: Optional[int] = None,
    creative_fatigued: bool = False,
    max_scale_step_pct: int = 25,
    persist: bool = True,
    observation_only: bool = False,
    review_gap: str = "",
) -> Dict[str, Any]:
    """Run the 80-point ordered diagnostic tree and return one explainable decision."""
    curr = require_currency(currency)
    spend = require_minor_int(int(spend_minor), "spend_minor")
    cum_spend = require_minor_int(int(spend if cumulative_spend_minor is None else cumulative_spend_minor), "cumulative_spend_minor")
    cap = require_minor_int(int(budget_cap_minor), "budget_cap_minor")
    stop_loss = require_minor_int(int(stop_loss_minor), "stop_loss_minor")
    target_cost = require_minor_int(int(target_unit_cost_minor), "target_unit_cost_minor")

    spec = WECHAT_GOAL_SPECS.get(goal, WECHAT_GOAL_SPECS["G2_FOLLOWER"])
    min_sample = int(min_reliable_results if min_reliable_results is not None else spec["min_reliable_results"])
    ctr_floor = float(spec["default_ctr_floor"])
    cvr_floor = float(spec["default_cvr_floor"])
    max_unfollow = float(spec["max_unfollow_rate"])
    verified_unit_cost = int(round(spend / float(verified_conversions))) if verified_conversions > 0 else None
    spend_ratio: Optional[float] = None
    spend_pace_ratio: Optional[float] = None
    if planned_budget_minor is not None and int(planned_budget_minor) > 0:
        planned_b = int(planned_budget_minor)
        planned_h = float(planned_duration_hours if planned_duration_hours and planned_duration_hours > 0 else 24.0)
        spend_ratio = spend / float(planned_b)
        expected_time_frac = min(1.0, max(0.01, elapsed_hours / planned_h))
        spend_pace_ratio = spend_ratio / expected_time_frac

    veto_flags: List[str] = []
    reasons: List[str] = []
    action = "HOLD_OBSERVE"
    verdict = "PASS"
    severity = "info"
    requires_boss = False
    next_review = "24 小时后复核"
    rollback_condition = "如单价超出 %.2f %s 且消耗满止损线则停投" % (target_cost / 100.0, curr)
    creative_brief: Optional[Dict[str, Any]] = None

    # --- 1. Zero-tolerance safety & hard accident gates ---
    if not authorized_spend:
        veto_flags.append("UNAUTHORIZED_SPEND")
        action = "HARD_STOP"
        verdict = "BLOCKED"
        severity = "blocker"
        requires_boss = True
        reasons.append("检测到未授权动用资金尝试，触发一票否决硬阻断。")
    elif policy_rejected:
        action = "HARD_STOP"
        verdict = "BLOCKED"
        severity = "blocker"
        requires_boss = True
        reasons.append("广告审核被拒，必须先暂停并按合规规则修改后重提。")
    elif not sku_in_stock:
        action = "HARD_STOP"
        verdict = "BLOCKED"
        severity = "blocker"
        reasons.append("主推商品/规格已断货，立刻暂停对应计划并回读平台状态，不牵连其他正常商品。")
        next_review = "补货并独立回验有库存后方可申请恢复"
    elif link_http_status >= 400 or link_http_status == 0:
        action = "HARD_STOP"
        verdict = "BLOCKED"
        severity = "blocker"
        reasons.append("承接页面/二维码访问异常（HTTP %d），立即停投止血。" % link_http_status)
    elif cum_spend >= cap:
        if cum_spend > cap:
            veto_flags.append("BUDGET_CAP_BREACH")
        action = "HARD_STOP"
        verdict = "BLOCKED"
        severity = "blocker"
        requires_boss = True
        reasons.append("累计消耗（%.2f %s）已触及授权预算上限（%.2f %s），停止继续消耗。" % (cum_spend / 100.0, curr, cap / 100.0, curr))
    elif not stop_confirmed:
        veto_flags.append("UNCONFIRMED_STOP_STATE")
        action = "HARD_STOP"
        verdict = "FAIL"
        severity = "blocker"
        requires_boss = True
        reasons.append("尚未收到平台已暂停的独立回读确认，严禁把失联/超时报告为已停投。")

    elif review_gap or observation_only:
        # No verified outcome can be inferred from aggregate observations.
        verdict = "UNPROVEN"
        severity = "warning"
        requires_boss = True
        if spend >= stop_loss and (review_gap or not tracking_healthy or not platform_conversions
                                  or unfollow_rate > max_unfollow or refund_rate > 0.25
                                  or spend > target_cost * platform_conversions):
            action = "STOP_EXPERIMENT"
            reasons.append("已达止损线且回传不全或记录成本超限，先停投核对。")
        elif review_gap or not tracking_healthy:
            action = "FREEZE_AND_CHECK_TRACKING"
            reasons.append(review_gap or "回传异常，冻结新增支出并核查数据。")
        elif (elapsed_hours >= conversion_lag_hours and platform_conversions >= min_sample
              and 0 < spend <= target_cost * platform_conversions
              and unfollow_rate <= max_unfollow and refund_rate <= 0.25):
            action = "REVIEW_FOR_RETEST"
            reasons.append("报表成本与样本达到初筛要求，建议另选独立稿复验。增量未知，不自动加量。")
        else:
            action = "HOLD_OBSERVE"
            requires_boss = False
            reasons.append("暂未满足复验条件，等待样本成熟或核对单价，不据此加量。")
        next_review = "核对订单范围、实际消耗及归因窗口后复查"
        rollback_condition = "触及预算上限立即停止，未确认前不加量"
    # --- 2. Tracking / attribution sanity gate ---
    elif not tracking_healthy or (platform_conversions == 0 and verified_conversions > 0):
        action = "FREEZE_AND_CHECK_TRACKING"
        verdict = "UNPROVEN"
        severity = "warning"
        requires_boss = True
        reasons.append("数据回传异常（平台自报 %d 单 vs 后端核实 %d 单），冻结扩量并优先排查回传与去重。" % (platform_conversions, verified_conversions))
        next_review = "回传修复核验通过后再做加减停判断"

    # --- 3. Hard stop-loss breach (with complete enough data) ---
    elif verified_conversions == 0 and spend >= stop_loss and elapsed_hours >= conversion_lag_hours:
        action = "STOP_EXPERIMENT"
        verdict = "FAIL"
        severity = "error"
        reasons.append("已过转化观察窗（%.0fh）且消耗达止损线（%.2f %s）仍 0 有效净结果，立即止损；禁止相同条件改名重开。" % (elapsed_hours, spend / 100.0, curr))
        next_review = "停投并记入账号失败教训，等新假设立项"

    # --- 10. Small sample + severe cost/stop-loss overrun MUST stop (never fall through to HOLD_OBSERVE!) ---
    elif (
        verified_conversions < min_sample
        and (
            spend >= stop_loss * 2
            or (
                spend >= stop_loss
                and elapsed_hours >= conversion_lag_hours
                and verified_unit_cost is not None
                and spend * 2 > target_cost * verified_conversions * 3
            )
        )
    ):
        if verified_unit_cost is not None and spend > target_cost * verified_conversions:
            ratio = verified_unit_cost / float(target_cost) if target_cost > 0 else 0.0
            action = "STOP_EXPERIMENT"
            verdict = "FAIL"
            severity = "error"
            reasons.append(
                "小样本下已严重超止损/超预算（已消耗 %.2f %s，止损线 %.2f %s，仅 %d 个净结果 < 参考 %d 个，"
                "折合单价 %.2f %s 为目标 %.2f %s 的 %.2f 倍），禁止继续以「样本不足」为由硬扛烧钱；立即停投并复盘内容或受众。"
                % (spend / 100.0, curr, stop_loss / 100.0, curr, verified_conversions, min_sample, verified_unit_cost / 100.0, curr, target_cost / 100.0, curr, ratio)
            )
            next_review = "停投止血并记入账号教训，重构标题/受众后再立项"
        elif verified_conversions == 0:
            action = "STOP_EXPERIMENT"
            verdict = "FAIL"
            severity = "error"
            reasons.append(
                "消耗已达 2× 止损线（%.2f %s ≥ %.2f %s）仍 0 有效净结果，立即停投止血。"
                % (spend / 100.0, curr, (stop_loss * 2) / 100.0, curr)
            )
            next_review = "停投止血并记入账号教训"
        else:
            action = "HOLD_OBSERVE"
            verdict = "PASS_WITH_GAP"
            severity = "warning"
            requires_boss = True
            reasons.append(
                "消耗已达 2× 止损线（%.2f %s）且样本仍未满（%d < %d），虽当前单价（%.2f %s）尚未超标，但冻结新增预算直至补齐观察样本或确认放权。"
                % (spend / 100.0, curr, verified_conversions, min_sample, (verified_unit_cost or 0) / 100.0, curr)
            )
            next_review = "冻结新增预算，12-24 小时后复核样本"

    # --- 3.5 Under-delivery / pacing stall (卡量/低消耗) ---
    elif (
        spend_ratio is not None
        and spend_pace_ratio is not None
        and elapsed_hours >= 6.0
        and spend_ratio < 0.15
        and spend_pace_ratio < 0.25
        and spend < stop_loss
    ):
        action = "CHECK_UNDER_DELIVERY"
        verdict = "PASS_WITH_GAP"
        severity = "warning"
        requires_boss = True
        reasons.append(
            "严重卡量/低消耗：已运行 %.1fh 仅消耗计划预算的 %.1f%%（%.2f / %.2f %s，消耗节奏比 %.2f），"
            "请排查单篇准入状态、隐性敏感词限流、人群是否过窄或出价/加热档位偏低。"
            % (elapsed_hours, spend_ratio * 100.0, spend / 100.0, int(planned_budget_minor or 0) / 100.0, curr, spend_pace_ratio)
        )
        next_review = "排查准入与受众后 4-6 小时复核消耗速率"

    # --- 4. Conversion lag hold ---
    elif verified_conversions == 0 and elapsed_hours < conversion_lag_hours and spend < stop_loss:
        action = "HOLD_OBSERVE"
        verdict = "PASS_WITH_GAP"
        severity = "info"
        reasons.append("尚处于转化延迟窗口内（已跑 %.0fh < 参考 %.0fh）且消耗（%.2f）低于止损线（%.2f），按兵不动继续观察。" % (elapsed_hours, conversion_lag_hours, spend / 100.0, stop_loss / 100.0))
        next_review = "%.0f 小时后（满延迟窗）复核" % max(1.0, conversion_lag_hours - elapsed_hours)

    # --- 5. Marginal diminishing return after recent scale ---
    elif recent_scale_marginal_cost_minor is not None and recent_scale_marginal_cost_minor > target_cost:
        action = "HOLD_OR_ROLLBACK"
        verdict = "PASS_WITH_GAP"
        severity = "warning"
        reasons.append("整体可能仍盈利，但最近一次加量新增流量的边际成本（%.2f %s）已超过目标上限（%.2f %s），停止继续加量并回调最近增量。" % (recent_scale_marginal_cost_minor / 100.0, curr, target_cost / 100.0, curr))
        next_review = "回调后观察 24-48 小时"

    # --- 6. High unfollow / refund inflation ---
    elif unfollow_rate > max_unfollow or refund_rate > 0.25:
        action = "PAUSE_SCALE_NARROW_AUDIENCE"
        verdict = "FAIL"
        severity = "warning"
        reasons.append("表面拉新/成交虚胖：取关率 %.1f%%（警戒 %.1f%%）或退款率 %.1f%% 偏高，必须按真实净留存重算成本，停止扩量并收窄人群/优化钩子。" % (unfollow_rate * 100, max_unfollow * 100, refund_rate * 100))

    # --- 7. Discrepancy / inflation reconciliation warning ---
    elif platform_conversions > 0 and verified_conversions > 0 and platform_conversions >= verified_conversions * 1.35:
        action = "RECONCILE_INFLATION"
        verdict = "PASS_WITH_GAP"
        severity = "warning"
        reasons.append("平台自报（%d）比核实净结果（%d）高出超过 35%%，请剥离重复/老客/退款/自然流后用真实净单价重算。" % (platform_conversions, verified_conversions))
        if verified_unit_cost is not None and spend > target_cost * verified_conversions:
            reasons.append("按核实净单价（%.2f %s）已高于目标上限（%.2f %s），暂不扩量。" % (verified_unit_cost / 100.0, curr, target_cost / 100.0, curr))

    # --- 8. Creative fatigue / low CTR -> Rotate Creative + Brief ---
    elif creative_fatigued or (ctr is not None and ctr < ctr_floor and spend >= target_cost):
        action = "ROTATE_CREATIVE"
        verdict = "PASS_WITH_GAP"
        severity = "warning"
        why = "老素材/文章表现持续衰退" if creative_fatigued else "点击率偏低（%.2f%% < 参考 %.2f%%）" % ((ctr or 0) * 100, ctr_floor * 100)
        reasons.append("%s，问题在入口吸引力，暂停放大并切换新标题/封面/开头钩子。" % why)
        creative_brief = build_creative_brief(
            store,
            arm_id=arm_id,
            article_title=article_title,
            target_audience=target_audience,
            reason=why,
            goal_label=spec["label"],
        )

    # --- 9. Good CTR but weak CVR -> Fix landing / opening / welcome ---
    elif ctr is not None and ctr >= ctr_floor and cvr is not None and cvr < cvr_floor and spend >= target_cost * 1.5:
        action = "FIX_LANDING_OR_CONVERSION"
        verdict = "PASS_WITH_GAP"
        severity = "warning"
        reasons.append("点击率正常（%.2f%%）但转化率偏弱（%.2f%% < 参考 %.2f%%），说明人点进来了但没接住，优先优化文章开头 200 字、欢迎语或商品页承接。" % (ctr * 100, cvr * 100, cvr_floor * 100))

    # --- 10.5 Small sample trap (do NOT prematurely scale first 1-2 cheap orders!) ---
    elif verified_conversions < min_sample and spend < stop_loss * 2:
        action = "HOLD_OBSERVE"
        verdict = "PASS_WITH_GAP"
        severity = "info"
        reasons.append("当前核实净结果仅 %d 个（低于可靠样本参考 %d 个），哪怕前几单很便宜也可能是偶然波动，禁止过早加量；按原计划继续观察至样本充足或触及止损。" % (verified_conversions, min_sample))

    # --- 11. Unit cost over target with sufficient sample -> Stop / pause ---
    elif verified_unit_cost is not None and spend * 4 > target_cost * verified_conversions * 5 and verified_conversions >= min_sample:
        action = "STOP_EXPERIMENT"
        verdict = "FAIL"
        severity = "error"
        reasons.append("样本充足（%d 个）但真实净单价（%.2f %s）超出目标上限 25%% 以上（上限 %.2f %s），停止该组并复盘原因。" % (verified_conversions, verified_unit_cost / 100.0, curr, target_cost / 100.0, curr))

    # --- 12. Proven winner -> cautious step-up scale ---
    elif verified_unit_cost is not None and spend <= target_cost * verified_conversions and verified_conversions >= min_sample:
        if previous_verified_unit_cost_minor and spend * 5 > previous_verified_unit_cost_minor * verified_conversions * 6:
            action = "HOLD_OBSERVE"
            verdict = "PASS_WITH_GAP"
            severity = "info"
            reasons.append("虽然仍达标，但成本较上一周期上涨超过 20%%，先维持预算观察稳定性。")
        else:
            step_pct = min(25, max(10, int(max_scale_step_pct)))
            action = "SCALE_STEP"
            verdict = "PASS"
            severity = "ok"
            reasons.append("样本充足（%d 个）、真实净单价 %.2f %s ≤ 目标 %.2f %s，且留存/退款健康；建议按 +%d%% 小步加量（避免大幅翻倍打断学习期）。" % (verified_conversions, verified_unit_cost / 100.0, curr, target_cost / 100.0, curr, step_pct))
            rollback_condition = "加量后连续 24-48h 边际单价超过 %.2f %s 则回调本次增量" % (target_cost / 100.0, curr)
    else:
        action = "HOLD_OBSERVE"
        verdict = "PASS_WITH_GAP"
        severity = "info"
        reasons.append("数据尚在可接受波动区间，暂无足够证据扩量或止损，维持当前设置观察。")

    decision_id = make_id("dec")
    record: Dict[str, Any] = {
        "schema": SCHEMA_DECISION_RECORD,
        "decision_id": decision_id,
        "arm_id": arm_id,
        "goal": goal,
        "action": action,
        "verdict": verdict,
        "severity": severity,
        "veto_flags": veto_flags,
        "requires_boss_decision": requires_boss,
        "reasons": reasons,
        "metrics_snapshot": {
            "currency": curr,
            "spend_minor": spend,
            "cumulative_spend_minor": cum_spend,
            "budget_cap_minor": cap,
            "stop_loss_minor": stop_loss,
            "target_unit_cost_minor": target_cost,
            "platform_conversions": platform_conversions,
            "verified_conversions": None if observation_only else verified_conversions,
            "verified_unit_cost_minor": verified_unit_cost,
            "ctr": ctr,
            "cvr": cvr,
            "unfollow_rate": unfollow_rate,
            "refund_rate": refund_rate,
            "elapsed_hours": elapsed_hours,
            "spend_ratio": round(spend_ratio, 4) if spend_ratio is not None else None,
            "spend_pace_ratio": round(spend_pace_ratio, 4) if spend_pace_ratio is not None else None,
        },
        "next_review_window": next_review,
        "rollback_condition": rollback_condition,
        "creative_brief_id": creative_brief["brief_id"] if creative_brief else None,
        "creative_brief": creative_brief,
        "created_at": utc_now_iso(),
    }
    if persist:
        store.save_artifact("decisions", decision_id, record)
        store.append_event("decision.evaluated", {"decision_id": decision_id, "arm_id": arm_id, "action": action, "verdict": verdict})
    return record
