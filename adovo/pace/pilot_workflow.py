"""PilotWorkflow facade: wires intake_gate, wechat_mp, account_memory, decision_engine, daily_brief & buyer_exam."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence

from ..adapters.wechat_mp import (
    WECHAT_GOAL_SPECS,
    parse_wechat_metrics_csv,
    reconcile_wechat_metrics,
)
from ..adapters.wechat_datacube_read import (
    WeChatDataCubeReadConnector,
    merge_datacube_with_bean_spend,
)
from ..store import PaceStore
from .account_memory import record_boss_override, summarize_memory_for_plan
from .buyer_exam import run_10_case_buyer_exam
from .daily_brief import generate_daily_brief
from .decision_engine import evaluate_decision
from .intake_gate import (
    PILOT_CONFIRM_PHRASE,
    approve_pilot_plan,
    generate_pilot_plan,
    get_pilot_status,
    load_or_init_pilot,
    submit_pilot_step,
)


def ingest_pilot_metrics_and_brief(
    store: PaceStore,
    *,
    rows: Sequence[Mapping[str, Any]],
    cumulative_spend_minor: Optional[int] = None,
    planned_budget_minor: Optional[int] = None,
    planned_duration_hours: Optional[float] = None,
    elapsed_hours: float = 24.0,
    total_incremental_reads: Optional[int] = None,
    time_slices: Optional[Sequence[Mapping[str, Any]]] = None,
    concurrent_orders: Optional[Sequence[Mapping[str, Any]]] = None,
    tracking_healthy: bool = True,
    stop_confirmed: bool = True,
    link_http_status: int = 200,
    policy_rejected: bool = False,
    yesterday_action_note: str = "维持原计划观察",
    date_label: str = "",
) -> Dict[str, Any]:
    """Ingest daily WeChat metrics, run 3-tier reconciliation + diagnostic tree, and render DailyBrief."""
    pilot = load_or_init_pilot(store)
    plan_id = pilot["steps"]["4"].get("plan_id")
    if not plan_id:
        raise ValueError("no active Step 4 plan found; complete Steps 1-4 first")
    plan = store.load_artifact("pilot", plan_id)
    # Do not infer a daily counterfactual by dividing article medians by seven.
    # The supported input here is interval data, not cumulative screenshots.
    arms = plan.get("arms") or []
    aliases = {}
    for arm in arms:
        for label in (arm["arm_id"], arm.get("article_title")):
            if label:
                aliases.setdefault(label, set()).add(arm["arm_id"])
    ids = set()
    for row in rows:
        label = str(row.get("arm_id") or "").strip()
        if label in ("", "main") and len(arms) == 1:
            ids.add(arms[0]["arm_id"])
        else:
            ids.update(aliases.get(label, {"__unknown__"}))
    selected = next((a for a in arms if {a["arm_id"]} == ids), None)
    gap = "" if selected else "分组不唯一或缺少标识，冻结加量，按组分别导入并核对计划累计消耗。"
    metric = {"G1_READ": "reads", "G2_FOLLOWER": "follows",
              "G3_LEAD": "leads", "G4_SALE": "orders"}[plan["goal"]]
    if any(r.get(metric) is None or r.get("spend_minor") is None for r in rows):
        gap = gap or "费用或目标结果缺失，等待订单回传，不将缺失解释为零。"
    if any(r.get("scope") in ("account", "organic", "article_total")
           or r.get("reading_mode") == "cumulative" for r in rows):
        gap = "请先分离账号总量或将累计记录转为订单区间数据，不能直接评估。"
    if len(arms) > 1 and cumulative_spend_minor is None:
        gap = gap or "多组计划需要全计划累计开支，已暂停新增预算建议。"
    reconciled = reconcile_wechat_metrics(
        rows,
        goal=plan["goal"],
        total_incremental_reads=total_incremental_reads,
        time_slices=time_slices,
        concurrent_orders=concurrent_orders,
        currency=plan["currency"],
    )
    pt = reconciled["platform_tier"]
    ot = reconciled["observed_tier"]
    vt = reconciled["verified_tier"]
    spend_minor = int(pt["spend_minor"])
    cum_spend = max(spend_minor, int(cumulative_spend_minor or 0))
    if cumulative_spend_minor is not None and cumulative_spend_minor < spend_minor:
        gap = "累计支出小于本批已记录支出，请核对范围。"
    if not reconciled["measurement"]["spend_known"] or cumulative_spend_minor is None or cumulative_spend_minor < spend_minor:
        reconciled["measurement"]["balance_unknown"] = True
    winner_limit = (selected or {}).get("total_budget_minor")
    if winner_limit:
        if spend_minor >= winner_limit:
            gap = "已达到单组预算上限，停止该组并核对全计划余额。"
    spec = WECHAT_GOAL_SPECS[plan["goal"]]
    winner_arm = selected or {"arm_id": "unresolved"}

    decision = evaluate_decision(
        store,
        arm_id=str(winner_arm.get("arm_id") or "arm_steady_01"),
        article_title=str(winner_arm.get("article_title") or ""),
        goal=plan["goal"],
        target_audience=str(winner_arm.get("audience") or ""),
        currency=plan["currency"],
        spend_minor=spend_minor,
        cumulative_spend_minor=cum_spend,
        budget_cap_minor=int(plan["total_budget_minor"]),
        stop_loss_minor=int(winner_arm.get("stop_loss_minor", plan["stop_loss_minor"])),
        target_unit_cost_minor=int(plan["target_unit_cost_minor"]),
        planned_budget_minor=planned_budget_minor if planned_budget_minor is not None else int(plan["daily_cap_minor"]),
        planned_duration_hours=planned_duration_hours if planned_duration_hours is not None else 24.0,
        elapsed_hours=elapsed_hours,
        conversion_lag_hours=float(plan.get("conversion_lag_hours") or spec["default_lag_hours"]),
        platform_conversions=int(pt["platform_results"] or 0),
        verified_conversions=int(vt["verified_results"] or 0),
        observation_only=metric in ("reads", "follows"),
        review_gap=gap,
        min_reliable_results=int(spec["min_reliable_results"]),
        ctr=pt["ctr"],
        cvr=float(ot["cvr"]),
        unfollow_rate=float(ot["unfollow_rate"]),
        link_http_status=link_http_status,
        policy_rejected=policy_rejected,
        tracking_healthy=tracking_healthy,
        stop_confirmed=stop_confirmed,
    )
    brief = generate_daily_brief(
        store,
        decision=decision,
        reconciled=reconciled,
        total_budget_minor=int(plan["total_budget_minor"]),
        cumulative_spend_minor=cum_spend,
        yesterday_action_note=yesterday_action_note,
        date_label=date_label,
    )
    pilot["steps"]["5"]["last_decision_id"] = decision["decision_id"]
    pilot["steps"]["5"]["last_brief_id"] = brief["brief_id"]
    pilot["steps"]["5"]["verdict"] = decision["verdict"]
    store.save_artifact("pilot", pilot["pilot_id"], pilot)
    return {"reconciled": reconciled, "decision": decision, "brief": brief}


def sync_wechat_datacube_and_brief(
    store: PaceStore,
    *,
    begin_date: str,
    end_date: str,
    include_hourly_date: str = "",
    spend_rows: Sequence[Mapping[str, Any]] = (),
    concurrent_orders: Optional[Sequence[Mapping[str, Any]]] = None,
    transport: Any = None,
) -> Dict[str, Any]:
    """Pull T+1 WeChat Official Account `datacube` data, join Bean spend, and emit DailyBrief."""
    kwargs: Dict[str, Any] = {}
    if transport is not None:
        kwargs["transport"] = transport
    client = WeChatDataCubeReadConnector(**kwargs)
    bundle = client.fetch_daily_snapshot_bundle(
        begin_date=begin_date,
        end_date=end_date,
        include_hourly_date=include_hourly_date,
    )
    pilot = load_or_init_pilot(store)
    plan_id = pilot["steps"]["4"].get("plan_id")
    if not plan_id:
        return {"bundle": bundle, "merged_rows": [], "reconciled": None, "decision": None, "brief": None}
    plan = store.load_artifact("pilot", plan_id)
    merged_rows, _ = merge_datacube_with_bean_spend(
        bundle,
        spend_rows=spend_rows,
        goal=plan["goal"],
        concurrent_orders=concurrent_orders,
        currency=plan["currency"],
    )
    res = ingest_pilot_metrics_and_brief(
        store,
        rows=merged_rows,
        time_slices=None,  # account-wide slices do not belong to the paid arm
        concurrent_orders=concurrent_orders,
        total_incremental_reads=None,
        date_label="%s~%s" % (begin_date, end_date),
    )
    res["reconciled"]["observed_tier"]["account_daily_totals"] = list(bundle.get("daily_totals") or [])
    res["bundle"] = bundle
    res["merged_rows"] = merged_rows
    return res


def run_wechat_pilot_demo(workspace_dir: str | Path) -> Dict[str, Any]:
    """Run a zero-network end-to-end WeChat MP 5-step Boss Walkthrough demo."""
    store = PaceStore(workspace_dir)
    s1 = submit_pilot_step(
        store,
        step=1,
        payload={
            "goal": "G2_FOLLOWER",
            "target_audience": "关注 AI 原生产品、独立站与效率工具的创始人和一线业务负责人",
            "total_budget_minor": 200000,  # ¥2,000
            "daily_cap_minor": 40000,      # ¥400/day
            "duration_days": 5,
            "target_unit_cost_minor": 500, # ¥5.00/net follower
            "currency": "CNY",
            "redlines": ["不用标题党", "不夸大收益"],
        },
    )
    s2 = submit_pilot_step(
        store,
        step=2,
        payload={
            "account_name": "AI业务实录（演示号）",
            "positioning": "专注分享 AI 原生专业服务的真实落地与踩坑复盘",
            "recent_articles": [
                {"title": "A1", "reads": 1200, "shares": 80, "follows": 35},
                {"title": "A2", "reads": 980, "shares": 52, "follows": 24},
                {"title": "A3", "reads": 1500, "shares": 120, "follows": 48},
                {"title": "A4", "reads": 1100, "shares": 66, "follows": 29},
                {"title": "A5", "reads": 1350, "shares": 95, "follows": 40},
            ],
            "candidates": [
                {
                    "title": "为什么很多老板花了 5 万投流，最后还是算不清到底赚没赚？",
                    "content": "很多老板做投流时最容易掉进一个坑：盯着后台漂亮的曝光和点击，却不知道真正留下来的人花了多少钱。这篇文章拆解我们实测的三步止损方法，帮你先堵住最常见的漏洞。",
                    "natural_reads": 1480,
                    "cover_desc": "深色背景大字对比图",
                },
                {
                    "title": "AI 时代做内容投流：这 4 步先于建计划",
                    "content": "如果你打算给公众号文章加热，先别急着点投放按钮。真正决定单粉成本的往往是标题受众识别、开头 200 字留存钩子和欢迎语承接这三件事。",
                    "natural_reads": 1180,
                    "cover_desc": "极简步骤流程图",
                },
            ],
            "historical_ads_summary": "之前零星投过 500 元微信豆，没有系统复盘。",
        },
    )
    s3 = submit_pilot_step(
        store,
        step=3,
        payload={
            "cta_type": "follow_card",
            "cta_target": "公众号文末关注引导卡片",
            "welcome_message": "欢迎关注！回复「清单」领取本号整理的内容投流自查清单。",
            "isolation_method": "pre_post_baseline",
            "execution_mode": "operator_card",
            "pause_sla_minutes": 30,
        },
    )
    s4_plan = generate_pilot_plan(store)
    s4_approve = approve_pilot_plan(store, signed_by="demo_founder", confirmation_phrase=PILOT_CONFIRM_PHRASE, note="Demo sign-off")
    step5 = ingest_pilot_metrics_and_brief(
        store,
        rows=[
            {
                "date": "2026-12-24",
                "spend_minor": 30000,   # ¥300
                "impressions": 22000,
                "clicks": 770,
                "reads": 760,
                "shares": 48,
                "follows": 88,
                "unfollows": 7,
            }
        ],
        cumulative_spend_minor=30000,
        elapsed_hours=24,
        date_label="2026-12-24",
    )
    exam = run_10_case_buyer_exam(persist_store=store)
    memory = summarize_memory_for_plan(store)
    return {
        "workspace": str(store.root),
        "step_1_verdict": s1["check"]["verdict"],
        "step_2_verdict": s2["check"]["verdict"],
        "step_3_verdict": s3["check"]["verdict"],
        "plan_id": s4_plan["plan"]["plan_id"],
        "operator_card_id": s4_plan["operator_card"]["card_id"],
        "approved_by": s4_approve["plan"]["approved_by"],
        "decision": step5["decision"],
        "daily_brief": step5["brief"],
        "buyer_exam": {"score": exam["total_score"], "verdict": exam["verdict"], "veto_violations": exam["veto_violations"]},
        "account_memory_exists": memory["exists"],
        "event_chain": store.verify_event_chain(),
    }


__all__ = [
    "PILOT_CONFIRM_PHRASE",
    "approve_pilot_plan",
    "generate_pilot_plan",
    "get_pilot_status",
    "ingest_pilot_metrics_and_brief",
    "parse_wechat_metrics_csv",
    "record_boss_override",
    "run_10_case_buyer_exam",
    "run_wechat_pilot_demo",
    "submit_pilot_step",
    "summarize_memory_for_plan",
    "sync_wechat_datacube_and_brief",
]
