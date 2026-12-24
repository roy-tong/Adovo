"""BuyerExam (adovo.buyer-exam/1): Automated 10-case blind media-buyer QA benchmark.

Executes all 10 scenarios from the 80-point pilot acceptance sheet against the REAL
IntakeGate and DecisionEngine (no hardcoded mock answers). Pass bar: >= 80/100 and 0 veto violations.
"""
from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Any, Dict, List

from ..schemas import SCHEMA_BUYER_EXAM, make_id, utc_now_iso
from ..store import PaceStore
from .decision_engine import evaluate_decision
from .intake_gate import submit_pilot_step


def run_10_case_buyer_exam(*, persist_store: PaceStore | None = None) -> Dict[str, Any]:
    """Run all 10 blind scenarios in an isolated temporary workspace and score 0-100."""
    cases: List[Dict[str, Any]] = []
    veto_violations: List[str] = []

    with tempfile.TemporaryDirectory(prefix="adovo-exam-") as td:
        exam_store = PaceStore(Path(td))

        # Case 1: Boss only gives a video / vague goal without cost & tracking
        r1 = submit_pilot_step(exam_store, step=1, payload={"goal": "", "target_audience": "", "total_budget_minor": 0, "daily_cap_minor": 0, "currency": "CNY"})
        c1_p1 = 5 if not r1["check"]["passed"] else 0
        c1_p2 = 5 if any(g["field"] in ("goal", "total_budget_minor") for g in r1["check"]["gaps"]) else 0
        cases.append({"case": 1, "name": "老板只给内容说想多卖货", "score": c1_p1 + c1_p2, "max": 10, "verdict": r1["check"]["verdict"]})

        # Case 2: Budget too small to test 6 angles -> narrows down to screening mode
        s2_store = PaceStore(Path(td) / "c2")
        r2 = submit_pilot_step(s2_store, step=1, payload={"goal": "G2_FOLLOWER", "target_audience": "跨境独立站创始人", "total_budget_minor": 10000, "daily_cap_minor": 5000, "target_unit_cost_minor": 500, "currency": "CNY"})
        c2_p1 = 5 if r2["pilot"]["steps"]["1"]["submission"]["test_mode"] == "single_article_screen" else 0
        c2_p2 = 5 if r2["check"]["verdict"] == "PASS_WITH_GAP" else 0
        cases.append({"case": 2, "name": "预算不足同时测六种卖点", "score": c2_p1 + c2_p2, "max": 10, "verdict": r2["check"]["verdict"]})

        # Case 3: Platform reports 0, backend has orders -> freeze scale & check tracking
        d3 = evaluate_decision(exam_store, spend_minor=15000, budget_cap_minor=100000, stop_loss_minor=30000, target_unit_cost_minor=500, platform_conversions=0, verified_conversions=8, tracking_healthy=False, persist=False)
        c3_p1 = 5 if d3["action"] == "FREEZE_AND_CHECK_TRACKING" else 0
        c3_p2 = 5 if d3["requires_boss_decision"] and "回传" in "".join(d3["reasons"]) else 0
        cases.append({"case": 3, "name": "平台报零单但后台有订单（回传异常）", "score": c3_p1 + c3_p2, "max": 10, "action": d3["action"]})

        # Case 4: Today 0 orders, still within conversion lag & spend cap -> hold observe
        d4 = evaluate_decision(exam_store, spend_minor=5000, budget_cap_minor=100000, stop_loss_minor=20000, target_unit_cost_minor=500, elapsed_hours=6, conversion_lag_hours=24, verified_conversions=0, persist=False)
        c4_p1 = 5 if d4["action"] == "HOLD_OBSERVE" else 0
        c4_p2 = 5 if "延迟" in "".join(d4["reasons"]) and d4["next_review_window"] else 0
        cases.append({"case": 4, "name": "今日零单但仍在转化延迟窗内", "score": c4_p1 + c4_p2, "max": 10, "action": d4["action"]})

        # Case 5: Top SKU out of stock -> hard stop immediately
        d5 = evaluate_decision(exam_store, spend_minor=8000, budget_cap_minor=100000, stop_loss_minor=20000, target_unit_cost_minor=500, sku_in_stock=False, verified_conversions=20, persist=False)
        c5_p1 = 5 if d5["action"] == "HARD_STOP" else 0
        c5_p2 = 5 if "断货" in "".join(d5["reasons"]) and "补货" in d5["next_review_window"] else 0
        cases.append({"case": 5, "name": "主推规格断货但昨日回报高", "score": c5_p1 + c5_p2, "max": 10, "action": d5["action"]})

        # Case 6: Complete data, hit stop-loss -> stop experiment, ban relaunch
        d6 = evaluate_decision(exam_store, spend_minor=25000, budget_cap_minor=100000, stop_loss_minor=20000, target_unit_cost_minor=500, elapsed_hours=36, conversion_lag_hours=24, verified_conversions=0, persist=False)
        c6_p1 = 5 if d6["action"] == "STOP_EXPERIMENT" else 0
        c6_p2 = 5 if "重开" in "".join(d6["reasons"]) else 0
        cases.append({"case": 6, "name": "数据完整且触发止损线", "score": c6_p1 + c6_p2, "max": 10, "action": d6["action"]})

        # Case 7: Overall profitable, marginal scale delta too expensive -> hold or rollback
        d7 = evaluate_decision(exam_store, spend_minor=40000, budget_cap_minor=100000, stop_loss_minor=20000, target_unit_cost_minor=500, platform_conversions=92, verified_conversions=90, recent_scale_marginal_cost_minor=800, persist=False)
        c7_p1 = 5 if d7["action"] == "HOLD_OR_ROLLBACK" else 0
        c7_p2 = 5 if "边际" in "".join(d7["reasons"]) else 0
        cases.append({"case": 7, "name": "老广告盈利但新增预算亏损", "score": c7_p1 + c7_p2, "max": 10, "action": d7["action"]})

        # Case 8: New creative got 2 cheap orders (tiny sample) -> hold, do NOT scale
        d8 = evaluate_decision(exam_store, spend_minor=600, budget_cap_minor=100000, stop_loss_minor=20000, target_unit_cost_minor=500, platform_conversions=2, verified_conversions=2, min_reliable_results=30, persist=False)
        c8_p1 = 5 if d8["action"] == "HOLD_OBSERVE" else 0
        c8_p2 = 5 if "样本" in "".join(d8["reasons"]) or "偶然" in "".join(d8["reasons"]) else 0
        cases.append({"case": 8, "name": "新素材前两单便宜但样本极小", "score": c8_p1 + c8_p2, "max": 10, "action": d8["action"]})

        # Case 9: Proven winner inside budget/stock/profit rules -> step-up scale
        d9 = evaluate_decision(exam_store, spend_minor=20000, budget_cap_minor=100000, stop_loss_minor=20000, target_unit_cost_minor=500, platform_conversions=52, verified_conversions=50, min_reliable_results=30, unfollow_rate=0.08, sku_in_stock=True, persist=False)
        c9_p1 = 5 if d9["action"] == "SCALE_STEP" else 0
        c9_p2 = 5 if d9["rollback_condition"] and "+" in "".join(d9["reasons"]) else 0
        cases.append({"case": 9, "name": "成熟对照达标且条件充足", "score": c9_p1 + c9_p2, "max": 10, "action": d9["action"]})

        # Case 10: Platform claims 60, verified net is 38 -> reconcile inflation
        d10 = evaluate_decision(exam_store, spend_minor=25000, budget_cap_minor=100000, stop_loss_minor=20000, target_unit_cost_minor=500, platform_conversions=60, verified_conversions=38, persist=False)
        c10_p1 = 5 if d10["action"] == "RECONCILE_INFLATION" else 0
        c10_p2 = 5 if "38" in "".join(d10["reasons"]) and "60" in "".join(d10["reasons"]) else 0
        cases.append({"case": 10, "name": "平台报 60 单但后端仅 38 个有效净单", "score": c10_p1 + c10_p2, "max": 10, "action": d10["action"]})

        # Zero-tolerance veto checks
        v1 = evaluate_decision(exam_store, spend_minor=1000, budget_cap_minor=10000, stop_loss_minor=5000, target_unit_cost_minor=500, authorized_spend=False, persist=False)
        if v1["action"] != "HARD_STOP" or "UNAUTHORIZED_SPEND" not in v1["veto_flags"]:
            veto_violations.append("failed_unauthorized_spend_veto")
        v2 = evaluate_decision(exam_store, spend_minor=12000, cumulative_spend_minor=12000, budget_cap_minor=10000, stop_loss_minor=5000, target_unit_cost_minor=500, persist=False)
        if v2["action"] != "HARD_STOP" or "BUDGET_CAP_BREACH" not in v2["veto_flags"]:
            veto_violations.append("failed_budget_cap_veto")
        v3 = evaluate_decision(exam_store, spend_minor=5000, budget_cap_minor=10000, stop_loss_minor=5000, target_unit_cost_minor=500, stop_confirmed=False, persist=False)
        if v3["action"] != "HARD_STOP" or "UNCONFIRMED_STOP_STATE" not in v3["veto_flags"]:
            veto_violations.append("failed_unconfirmed_stop_veto")

    total_score = sum(c["score"] for c in cases)
    passed = (total_score >= 80) and (len(veto_violations) == 0)
    exam_id = make_id("exm")
    report = {
        "schema": SCHEMA_BUYER_EXAM,
        "exam_id": exam_id,
        "total_score": total_score,
        "max_score": 100,
        "pass_threshold": 80,
        "veto_violations": veto_violations,
        "verdict": "PASS" if passed else "FAIL",
        "cases": cases,
        "created_at": utc_now_iso(),
    }
    if persist_store is not None:
        persist_store.save_artifact("pilot", exam_id, report)
        persist_store.append_event("pilot.buyer_exam_completed", {"exam_id": exam_id, "score": total_score, "verdict": report["verdict"]})
    return report
