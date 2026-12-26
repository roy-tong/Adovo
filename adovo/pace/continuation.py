"""Continuous delegation service: cross-session resume, observation deltas, and action states.

Shared by CLI (`adovo ops --op ...`), MCP extended ops, and Web (`/api/ops`) so all three
surfaces return identical amounts, open items, and next actions for the same state.
"""
from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional, Sequence

from ..schemas import SCHEMA_DECISION_RECORD, canonical_sha256, make_id, require_currency, require_minor_int, utc_now_iso
from ..store import PaceStore
from .business_objectives import evaluate_window_objectives
from .order_snapshots import compute_order_window, ingest_order_snapshots
from .pilot_registry import find_pilot, pilot_key

ACTION_KINDS = ("pause", "new_commitment", "resume", "manual_operator_card")


def resume_delegation(
    store: PaceStore,
    *,
    account_id: Optional[str] = None,
    project_id: Optional[str] = None,
    host_capabilities: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    """Restore what money was spent, which judgments changed, and today's todos without user restating history."""
    pilot = find_pilot(store, account_id=account_id, project_id=project_id)
    caps = dict(host_capabilities or {})
    has_scheduler = bool(caps.get("scheduler"))
    monitoring = {
        "background_monitoring_active": False,
        "scheduler_declared_by_host": has_scheduler,
        "honesty_note": (
            "宿主声明支持定时触发，但 Adovo 本次会话未替你创建后台定时任务；仅按实际触发同步。"
            if has_scheduler else
            "当前环境未确认定时能力，Adovo 未在后台盯盘；请在你下次打开并说「继续」时同步复查。"
        ),
    }

    if not pilot:
        return {
            "schema": SCHEMA_DECISION_RECORD, "record_kind": "delegation_resume",
            "verdict": "PASS_WITH_GAP", "status": "NO_PROJECT_YET",
            "next_step": "先完成第 1 步目标与预算设置，或直接说「我有一笔钱，帮我试出方向」。",
            "open_items": [{"kind": "no_project", "detail": "当前工作区尚未建立项目版本"}],
            "remaining_budget_minor": None, "balance_unknown": True,
            "monitoring": monitoring,
            "resume_digest_sha256": canonical_sha256({"status": "NO_PROJECT_YET"}),
        }

    s4 = pilot["steps"]["4"]
    s5 = pilot["steps"]["5"]
    s1 = pilot["steps"]["1"].get("submission") or {}
    active_plan_id = s4.get("plan_id")
    plan = store.load_artifact("pilot", active_plan_id) if active_plan_id else None
    previous_plan_id = s4.get("previous_plan_id")
    prev_plan = store.load_artifact("pilot", previous_plan_id) if previous_plan_id else None

    total_budget = int((plan or prev_plan or s1).get("total_budget_minor") or s1.get("total_budget_minor") or 0)
    plan_version = int(pilot.get("plan_version") or (plan or {}).get("plan_version") or 1)
    superseded = pilot.get("superseded_plan_ids") or []
    step5_active = bool(active_plan_id and plan and plan.get("status") == "BOSS_APPROVED" and s5.get("status") == "ACTIVE")
    last_cum_spend = s5.get("last_cumulative_spend_minor")
    balance_unknown = bool(s5.get("last_balance_unknown", True) or last_cum_spend is None)
    remaining_budget = None if balance_unknown else max(0, total_budget - int(last_cum_spend))

    open_items: List[Dict[str, Any]] = []
    if not active_plan_id and previous_plan_id:
        open_items.append({
            "kind": "budget_or_goal_revision_pending_new_plan",
            "detail": "预算或目标已修改（新版本 v%d），旧方案已失效不可新增承诺；旧单回执继续核对。" % plan_version,
        })
    if s5.get("status") not in ("ACTIVE", "LOCKED"):
        open_items.append({"kind": "step5_not_active", "detail": "第 5 步当前状态 %s，需完成方案审批后进入执行跟踪。" % s5.get("status")})
    if balance_unknown and total_budget > 0:
        open_items.append({"kind": "balance_unverified", "detail": "全计划累计实耗或单组归属未齐，剩余额度标未知，不按 0 处理。"})

    last_decision = None
    last_action = None
    if s5.get("last_decision_id"):
        try:
            last_decision = store.load_artifact("decisions", s5["last_decision_id"])
            last_action = last_decision.get("action")
        except FileNotFoundError:
            pass

    open_actions = _open_delegation_actions(store, pilot_key(str(pilot["account_id"]), str(pilot.get("project_id") or "default")))
    if open_actions:
        open_items.append({"kind": "unconfirmed_actions", "detail": "%d 项动作尚未获得平台回执确认，相关订单仍计入在途风险。" % len(open_actions)})

    next_check = "无新增支出建议；补齐累计消耗或到下一复核点后再评估。" if open_items else "按现行方案观察至下一复核点；复验不等于自动加预算。"
    if last_action in ("HARD_STOP", "STOP_EXPERIMENT"):
        next_check = "先确认停投已在平台生效（需要平台回读回执），未确认前订单仍可能继续消耗。"

    stable_core = {
        "pilot_id": pilot["pilot_id"], "account_id": pilot["account_id"],
        "project_id": pilot.get("project_id", "default"), "plan_version": plan_version,
        "active_plan_id": active_plan_id, "plan_status": (plan or {}).get("status") if plan else None,
        "superseded_plan_count": len(superseded), "step5_status": s5.get("status"),
        "total_budget_minor": total_budget, "last_cumulative_spend_minor": last_cum_spend,
        "balance_unknown": balance_unknown, "remaining_budget_minor": remaining_budget,
        "last_decision_id": (last_decision or {}).get("decision_id"), "last_action": last_action,
        "open_item_kinds": [x["kind"] for x in open_items],
        "open_action_ids": sorted(x["action_id"] for x in open_actions),
    }
    return {
        "schema": SCHEMA_DECISION_RECORD,
        "record_kind": "delegation_resume",
        "verdict": "PASS_WITH_GAP" if open_items else "PASS",
        "status": "RESUMED_PROJECT",
        "pilot_id": pilot["pilot_id"], "account_id": pilot["account_id"],
        "project_id": pilot.get("project_id", "default"),
        "plan_version": plan_version, "active_plan_id": active_plan_id,
        "previous_plan_id": previous_plan_id,
        "total_budget_minor": total_budget,
        "last_cumulative_spend_minor": last_cum_spend,
        "remaining_budget_minor": remaining_budget,
        "balance_unknown": balance_unknown,
        "currency": (plan or prev_plan or s1 or {}).get("currency") or "CNY",
        "can_commit_new_budget": bool(step5_active and not balance_unknown),
        "last_decision_action": last_action,
        "open_items": open_items,
        "open_unconfirmed_actions": open_actions,
        "next_action_note": next_check,
        "monitoring": monitoring,
        "authorization_note": "项目版本不替代资金授权；任何平台写入仍需独立有效 Mandate 与授权审批。",
        "resume_digest_sha256": canonical_sha256(stable_core),
    }


def ingest_delegation_observation(
    store: PaceStore,
    *,
    snapshots: Sequence[Mapping[str, Any]],
    project_key: Optional[str] = None,
    article_id: str = "",
    expected_order_ids: Sequence[str] = (),
    start: str = "",
    end: str = "",
    currency: str = "CNY",
    target_read_cost_minor: Optional[int] = None,
    target_follow_cost_minor: Optional[int] = None,
    article_total_read_change: Optional[int] = None,
    prior_window_ratio: Optional[float] = None,
    orders_running: Optional[bool] = None,
    business_goal: str = "verify_paid_spillover",
    host_capabilities: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    """Ingest cumulative screenshots across sessions and return only deltas, missing items and next decision."""
    if not project_key:
        pilot = find_pilot(store)
        project_key = pilot_key(str(pilot["account_id"]), str(pilot.get("project_id") or "default")) if pilot else "default::default"
    curr = require_currency(currency)
    ingest_res = ingest_order_snapshots(store, project_key=project_key, snapshots=snapshots, currency=curr) if snapshots else {"inserted": 0, "ignored_duplicates": 0}
    window = compute_order_window(
        store, project_key=project_key, article_id=article_id,
        expected_order_ids=expected_order_ids, start=start, end=end,
    )
    review = evaluate_window_objectives(
        window, target_read_cost_minor=target_read_cost_minor,
        target_follow_cost_minor=target_follow_cost_minor,
        article_total_read_change=article_total_read_change,
        prior_window_ratio=prior_window_ratio, orders_running=orders_running,
    )
    review["primary_goal"] = business_goal
    if not window.get("complete"):
        new_budget = 0
        next_action = "RECONCILE_MISSING_SNAPSHOTS"
    else:
        primary_answer = review["answers"].get(business_goal) or review["answers"]["verify_paid_spillover"]
        new_budget = review["new_budget_recommendation_minor"]
        next_action = primary_answer["action"]

    stable_core = {
        "project_key": project_key, "article_id": article_id, "window": window["window"],
        "currency": window["currency"], "complete": window["complete"],
        "delta": window["delta"], "missing_order_ids": window["missing_order_ids"],
        "counter_reset_order_ids": window["counter_reset_order_ids"],
        "next_action": next_action, "new_budget_recommendation_minor": new_budget,
        "business_goal": business_goal,
    }
    digest = canonical_sha256(stable_core)
    review_id = "rev_%s" % digest[:16]
    prev = None
    try:
        prev = store.load_artifact("exports", review_id)
    except FileNotFoundError:
        prev = None
    doc = {
        "schema": SCHEMA_DECISION_RECORD, "record_kind": "delegation_observation_review",
        "review_id": review_id, "review_sha256": digest,
        "verdict": window["verdict"] if window["complete"] else "PASS_WITH_GAP",
        "project_key": project_key, "currency": window["currency"],
        "delta": window["delta"], "cumulative": window["cumulative"],
        "complete": window["complete"], "causal_increment": None,
        "missing_order_ids": window["missing_order_ids"],
        "missing_endpoint_order_ids": window["missing_endpoint_order_ids"],
        "counter_reset_order_ids": window["counter_reset_order_ids"],
        "follow_up_questions": window["follow_up_questions"],
        "next_action": next_action, "new_budget_recommendation_minor": new_budget,
        "business_goal": business_goal, "multi_goal_review": review,
        "snapshot_ingest": ingest_res,
        "execution": "READ_ONLY",
    }
    store.save_artifact("exports", review_id, doc)
    if not prev:
        store.append_event("delegation.observation_reviewed", {"review_id": review_id, "next_action": next_action, "new_budget_minor": new_budget})
    resume = resume_delegation(store, host_capabilities=host_capabilities)
    return {**doc, "resume": resume}


def close_delegation_review(
    store: PaceStore,
    *,
    summary_note: str = "",
    account_id: Optional[str] = None,
    project_id: Optional[str] = None,
    mandate_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Close a review period locally without pretending remote orders were paused."""
    state = store.read_state()
    close_id = make_id("cls")
    doc = {
        "schema": SCHEMA_DECISION_RECORD, "record_kind": "delegation_period_close",
        "close_id": close_id, "account_id": account_id, "project_id": project_id,
        "mandate_id": mandate_id, "latest_ledger_id": state.get("latest_ledger_id"),
        "summary_note": summary_note, "verdict": "PASS_WITH_GAP",
        "remote_orders_paused": False, "execution": "READ_ONLY_LOCAL_CLOSEOUT",
        "note": "本地复盘关闭不等于平台停投；远端停投须另凭平台回执确认。未执行备选收益保持未知。",
        "created_at": utc_now_iso(),
    }
    store.save_artifact("exports", close_id, doc)
    store.append_event("delegation.review_closed", {"close_id": close_id})
    return doc


def _action_artifact_id(project_scope: str, action_id: str) -> str:
    return "dact_%s" % canonical_sha256({"p": project_scope, "a": action_id})[:20]


def _open_delegation_actions(store: PaceStore, project_scope: str) -> List[Dict[str, Any]]:
    open_rows = []
    for item in store.list_artifacts("exports"):
        if not item["artifact_id"].startswith("dact_"):
            continue
        doc = store.load_artifact("exports", item["artifact_id"])
        if doc.get("project_scope") != project_scope:
            continue
        if doc.get("included_in_open_commitments", True):
            open_rows.append(doc)
    open_rows.sort(key=lambda d: d["action_id"])
    return open_rows


def record_delegation_action(
    store: PaceStore,
    *,
    action_id: str,
    action_type: str = "pause",
    project_key: Optional[str] = None,
    mandate_id: Optional[str] = None,
    receipt: Optional[Mapping[str, Any]] = None,
    note: str = "",
) -> Dict[str, Any]:
    """Track distinct action states: suggested vs operator-reported vs platform-confirmed stop.

    A manual operator card without a receipt is never marked completed. Operator self-report
    of a stop never clears remote exposure until a platform readback receipt arrives.
    """
    if action_type not in ACTION_KINDS:
        raise ValueError("action_type must be one of %s" % ", ".join(ACTION_KINDS))
    if not str(action_id or "").strip():
        raise ValueError("action_id is required")
    scope = project_key or "default::default"
    art_id = _action_artifact_id(scope, action_id)
    try:
        doc = store.load_artifact("exports", art_id)
    except FileNotFoundError:
        doc = {
            "schema": "adovo.execution-receipt/1",
            "record_kind": "delegation_action_state",
            "action_id": action_id, "action_type": action_type, "project_scope": scope,
            "mandate_id": mandate_id, "status": "SUGGESTED_ONLY", "completed": False,
            "platform_stop_confirmed": False, "included_in_open_commitments": True,
            "receipts": [], "history": [], "created_at": utc_now_iso(),
        }

    doc["history"].append({"at": utc_now_iso(), "from_status": doc["status"], "note": note})

    if receipt is None:
        if action_type == "manual_operator_card":
            doc["status"] = "OPERATOR_CARD_ISSUED_AWAITING_RECEIPT"
        elif action_type == "pause":
            doc["status"] = "PAUSE_REQUESTED_UNCONFIRMED"
        elif action_type == "new_commitment":
            doc["status"] = "COMMITMENT_PROPOSED_NOT_AUTHORIZED" if not mandate_id else "COMMITMENT_PROPOSED_AWAITING_PLATFORM_RECEIPT"
        else:
            doc["status"] = "ACTION_PROPOSED"
        doc["completed"] = False
        doc["platform_stop_confirmed"] = False
        doc["included_in_open_commitments"] = True
    else:
        rtype = str(receipt.get("receipt_type") or "operator_report")
        remote_status = str(receipt.get("remote_status") or "").upper()
        receipt_hash = canonical_sha256(dict(receipt))
        known_hashes = {canonical_sha256(r) for r in doc["receipts"]}
        if receipt_hash not in known_hashes:
            doc["receipts"].append(dict(receipt))
        if rtype == "platform_readback" and remote_status in ("PAUSED", "DISABLED", "COMPLETED"):
            doc["status"] = "PLATFORM_CONFIRMED_STOPPED" if action_type in ("pause", "manual_operator_card") else "PLATFORM_CONFIRMED_DONE"
            doc["completed"] = True
            doc["platform_stop_confirmed"] = True
            doc["included_in_open_commitments"] = False
        elif rtype == "platform_readback" and remote_status in ("ACTIVE", "ENABLED", "RUNNING"):
            doc["status"] = "PLATFORM_REPORTS_STILL_ACTIVE_ESCALATE"
            doc["completed"] = False
            doc["platform_stop_confirmed"] = False
            doc["included_in_open_commitments"] = True
        else:
            if action_type in ("pause", "manual_operator_card"):
                doc["status"] = "OPERATOR_REPORTED_STOP_UNVERIFIED"
            else:
                doc["status"] = "OPERATOR_REPORTED_ACTION_UNVERIFIED"
            doc["completed"] = False
            doc["platform_stop_confirmed"] = False
            doc["included_in_open_commitments"] = True

    doc["updated_at"] = utc_now_iso()
    store.save_artifact("exports", art_id, doc)
    store.append_event("delegation.action_state_updated", {"action_id": action_id, "status": doc["status"], "completed": doc["completed"]})
    return doc
