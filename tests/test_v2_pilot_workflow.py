"""Comprehensive tests for Adovo v2.0: 80-point AI Media Buyer & Boss 5-Step Walkthrough."""
from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from adovo.adapters.live_connectors import build_offline_wechat_adapter
from adovo.adapters.wechat_mp import (
    compute_wechat_baseline,
    parse_wechat_metrics_csv,
    reconcile_wechat_metrics,
    scan_wechat_compliance,
    score_wechat_article,
)
from adovo.cli import main as cli_main
from adovo.mcp import ALL_MCP_TOOLS, TASK_TOOL_NAMES, handle_jsonrpc_message
from adovo.pace.account_memory import (
    record_boss_override,
    resolve_boss_override,
    summarize_memory_for_plan,
)
from adovo.pace.buyer_exam import run_10_case_buyer_exam
from adovo.pace.decision_engine import evaluate_decision
from adovo.pace.intake_gate import (
    PILOT_CONFIRM_PHRASE,
    approve_pilot_plan,
    generate_pilot_plan,
    get_pilot_status,
    submit_pilot_step,
)
from adovo.pace.pilot_workflow import ingest_pilot_metrics_and_brief, run_wechat_pilot_demo
from adovo.store import PaceStore
from adovo.web_console import AdovoConsoleApp


class TestV2PilotWorkflow(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.ws = Path(self.tmp.name)
        self.store = PaceStore(self.ws)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_wechat_compliance_baseline_scoring_and_csv(self) -> None:
        hits = scan_wechat_compliance("全网最稳赚不赔，转发到朋友圈领取现金")
        ids = {h["id"] for h in hits}
        self.assertIn("WX-ABS-CLAIM", ids)
        self.assertIn("WX-INDUCE", ids)

        bl = compute_wechat_baseline([
            {"reads": 1000, "shares": 50, "follows": 20},
            {"reads": 1200, "shares": 60, "follows": 24},
            {"reads": 1400, "shares": 70, "follows": 35},
            {"reads": 1100, "shares": 55, "follows": 22},
            {"reads": 1300, "shares": 65, "follows": 26},
        ])
        self.assertEqual("SOLID", bl["baseline_quality"])
        self.assertEqual(1200.0, bl["median_reads"])

        blocked = score_wechat_article(
            {"title": "全网第一保证赚钱", "content": "转发到朋友圈领取"},
            baseline=bl,
        )
        self.assertEqual("BLOCKED", blocked["verdict"])

        csv_text = "日期,花费,曝光量,点击量,阅读数,分享数,关注数,取关数\n2026-12-24,300,20000,700,690,42,80,8\n"
        rows = parse_wechat_metrics_csv(csv_text)
        self.assertEqual(30000, rows[0]["spend_minor"])
        rec = reconcile_wechat_metrics(rows, goal="G2_FOLLOWER", baseline_daily_follows=10, currency="CNY")
        self.assertEqual(80, rec["platform_tier"]["platform_results"])
        self.assertEqual("descriptive", rec["measurement"]["kind"])
        self.assertIsNone(rec["verified_tier"]["verified_results"])
        self.assertIsNone(rec["verified_tier"]["verified_unit_cost_minor"])
        self.assertEqual(62, rec["measurement"]["baseline_difference"])

    def test_five_step_boss_walkthrough_gating_and_memory(self) -> None:
        # Cannot jump directly to Step 2 before Step 1 passes
        with self.assertRaises(PermissionError):
            submit_pilot_step(self.store, step=2, payload={"account_name": "A", "positioning": "B" * 10, "candidates": [{"title": "T" * 10, "content": "C" * 200}]})

        # Step 1 rejects tiny budget (<5 results)
        bad_s1 = submit_pilot_step(self.store, step=1, payload={
            "goal": "G2_FOLLOWER",
            "target_audience": "AI创始人与业务负责人",
            "total_budget_minor": 1000,
            "daily_cap_minor": 500,
            "target_unit_cost_minor": 500,
            "currency": "CNY",
        })
        self.assertFalse(bad_s1["check"]["passed"])
        self.assertTrue(len(bad_s1["check"]["gaps"]) >= 1)

        # Valid Step 1 (portfolio 85/10/5 eligible? 2000/5=400 >= 60)
        ok_s1 = submit_pilot_step(self.store, step=1, payload={
            "goal": "G2_FOLLOWER",
            "target_audience": "AI创始人与业务负责人",
            "total_budget_minor": 200000,
            "daily_cap_minor": 40000,
            "duration_days": 5,
            "target_unit_cost_minor": 500,
            "currency": "CNY",
            "redlines": ["禁止夸张收益"],
        })
        self.assertTrue(ok_s1["check"]["passed"])
        self.assertEqual("portfolio_85_10_5", ok_s1["pilot"]["steps"]["1"]["submission"]["test_mode"])

        ok_s2 = submit_pilot_step(self.store, step=2, payload={
            "account_name": "AI业务手记",
            "positioning": "聚焦AI原生专业服务落地的真实案例",
            "recent_articles": [{"reads": 1000, "shares": 50, "follows": 25}] * 5,
            "candidates": [{
                "title": "为什么很多老板花钱投流，最后却算不清到底赚没赚？",
                "content": "如果你也给公众号投过流，一定遇到过曝光好看但关注留不住的坑。这篇文章用真实步骤帮你先止损。",
                "cover_desc": "深色大字图",
                "natural_reads": 1300,
            }],
        })
        self.assertTrue(ok_s2["check"]["passed"])

        ok_s3 = submit_pilot_step(self.store, step=3, payload={
            "cta_type": "follow_card",
            "welcome_message": "欢迎关注！回复「清单」获取自查表。",
            "isolation_method": "pre_post_baseline",
            "execution_mode": "operator_card",
            "pause_sla_minutes": 30,
        })
        self.assertTrue(ok_s3["check"]["passed"])

        res_plan = generate_pilot_plan(self.store)
        buckets = res_plan["plan"]["buckets"]
        self.assertEqual(200000, buckets["steady_minor"] + buckets["explore_minor"] + buckets["reserve_minor"])

        # MCP cannot self-approve Step 4 plan
        with self.assertRaises(PermissionError):
            approve_pilot_plan(self.store, signed_by="mcp_bot", via_mcp=True)

        # Boss sign-off succeeds
        apr = approve_pilot_plan(self.store, signed_by="roy", confirmation_phrase=PILOT_CONFIRM_PHRASE)
        self.assertEqual("BOSS_APPROVED", apr["plan"]["status"])
        self.assertEqual(5, get_pilot_status(self.store)["current_step"])

        # Ingest daily metrics -> decision + brief
        step5 = ingest_pilot_metrics_and_brief(
            self.store,
            rows=[{"spend_minor": 30000, "impressions": 20000, "clicks": 600, "reads": 580, "follows": 75, "unfollows": 5}],
            cumulative_spend_minor=30000,
            elapsed_hours=24,
            date_label="2026-12-24",
        )
        self.assertIn("Adovo 每日决策单", step5["brief"]["markdown"])
        self.assertTrue(len(step5["brief"]["markdown"].splitlines()) <= 10)

        # Boss override & longitudinal memory
        ovr = record_boss_override(
            self.store,
            decision_id=step5["decision"]["decision_id"],
            adovo_action=step5["decision"]["action"],
            boss_action="SCALE_STEP",
            reason="这篇长尾复购较高，老板批准继续测",
            actor="roy",
        )
        resolve_boss_override(self.store, override_id=ovr["override_id"], outcome_summary="7日净增达标", boss_was_right=True)
        mem = summarize_memory_for_plan(self.store)
        self.assertTrue(mem["exists"])
        self.assertEqual(1, len(mem["recent_overrides"]))
        self.assertEqual(1, len(mem["recent_lessons"]))

    def test_10_case_buyer_exam_and_creative_brief(self) -> None:
        exam = run_10_case_buyer_exam(persist_store=self.store)
        self.assertEqual("PASS", exam["verdict"], msg=json.dumps(exam, ensure_ascii=False))
        self.assertEqual(100, exam["total_score"])
        self.assertEqual([], exam["veto_violations"])

        # Low CTR triggers ROTATE_CREATIVE with structured brief
        dec = evaluate_decision(
            self.store,
            article_title="AI投流实测复盘",
            spend_minor=5000,
            budget_cap_minor=50000,
            stop_loss_minor=15000,
            target_unit_cost_minor=500,
            ctr=0.005,
            platform_conversions=5,
            verified_conversions=5,
        )
        self.assertEqual("ROTATE_CREATIVE", dec["action"])
        self.assertIsNotNone(dec["creative_brief"])
        self.assertEqual(3, len(dec["creative_brief"]["headline_variants"]))

    def test_wechat_offline_adapter_cli_mcp_and_console(self) -> None:
        adapter = build_offline_wechat_adapter("wechat_mp", store=self.store)
        rec = adapter.create_paused_adset(claim_key="ck_1", spec={"campaign_name": "wx", "arm_id": "a1", "daily_budget_minor": 10000, "currency": "CNY"})
        self.assertEqual("PAUSED", rec["status"])
        self.assertEqual("OFFLINE_OPERATOR_CARD", rec["execution_mode"])

        # End-to-end demo CLI
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = cli_main(["pilot", "demo", "--out-dir", str(self.ws / "pdemo")])
        self.assertEqual(0, rc)
        demo = json.loads(buf.getvalue())
        self.assertEqual("PASS", demo["buyer_exam"]["verdict"])
        self.assertTrue(demo["event_chain"]["valid"])

        # MCP budget remains strictly 10 task / 12 full
        self.assertEqual(10, len(TASK_TOOL_NAMES))
        self.assertEqual(12, len(ALL_MCP_TOOLS))
        resp = handle_jsonrpc_message(
            {"jsonrpc": "2.0", "id": 9, "method": "tools/call", "params": {"name": "adovo_next", "arguments": {"workspace": str(self.ws / "pdemo"), "pilot_op": "status"}}},
            profile="task",
        )
        assert resp is not None
        self.assertFalse(resp["result"]["isError"])

        # MCP self-approve is refused
        resp_block = handle_jsonrpc_message(
            {"jsonrpc": "2.0", "id": 10, "method": "tools/call", "params": {"name": "adovo_next", "arguments": {"workspace": str(self.ws / "pdemo"), "pilot_op": "approve"}}},
            profile="task",
        )
        assert resp_block is not None
        self.assertTrue(resp_block["result"]["isError"])

        # Web console API roundtrip
        app = AdovoConsoleApp(workspace=self.ws / "web_pilot", preload_demo=False)
        res_eval = app.handle_api("/api/pilot/eval", {})
        self.assertEqual("PASS", res_eval["verdict"])

    def test_v201_four_real_world_wechat_bean_blind_spots_fixed(self) -> None:
        from adovo.adapters.wechat_mp import (
            analyze_wechat_boost_dynamics,
            get_wechat_goal_spec,
        )

        # 1. Small sample + >=2x stop_loss + 2.47x cost overrun MUST STOP (never HOLD_OBSERVE!)
        d_overrun = evaluate_decision(
            self.store,
            goal="G2_FOLLOWER",
            spend_minor=9885,          # ¥98.85
            budget_cap_minor=20000,
            stop_loss_minor=4500,      # ¥45.00 -> 2x = ¥90.00
            target_unit_cost_minor=500,  # ¥5.00 -> actual ¥12.36 (2.47x!)
            platform_conversions=9,
            verified_conversions=8,
            min_reliable_results=30,
            elapsed_hours=24,
            persist=False,
        )
        self.assertEqual("STOP_EXPERIMENT", d_overrun["action"])
        self.assertEqual("FAIL", d_overrun["verdict"])
        self.assertIn("2.47", "".join(d_overrun["reasons"]))

        # Also catch milder overrun: >=1x stop_loss + >1.5x target + elapsed >= lag
        d_mild = evaluate_decision(
            self.store,
            goal="G2_FOLLOWER",
            spend_minor=5000,
            budget_cap_minor=20000,
            stop_loss_minor=4500,
            target_unit_cost_minor=500,
            platform_conversions=6,
            verified_conversions=6,    # ¥8.33 = 1.67x target
            min_reliable_results=30,
            elapsed_hours=24,
            conversion_lag_hours=24,
            persist=False,
        )
        self.assertEqual("STOP_EXPERIMENT", d_mild["action"])

        # 2. Under-delivery / 卡量 (20.5h only spent 3% of budget; 13.1h only spent 2.8%)
        d_stall_1 = evaluate_decision(
            self.store,
            goal="G1_READ",
            spend_minor=300,           # 3% of ¥100
            planned_budget_minor=10000,
            planned_duration_hours=24.0,
            budget_cap_minor=10000,
            stop_loss_minor=3000,
            target_unit_cost_minor=6,
            elapsed_hours=20.5,
            verified_conversions=0,
            persist=False,
        )
        self.assertEqual("CHECK_UNDER_DELIVERY", d_stall_1["action"])
        self.assertTrue(d_stall_1["requires_boss_decision"])
        self.assertIn("卡量", "".join(d_stall_1["reasons"]))

        d_stall_2 = evaluate_decision(
            self.store,
            goal="G1_READ",
            spend_minor=280,           # 2.8% of ¥100
            planned_budget_minor=10000,
            planned_duration_hours=24.0,
            budget_cap_minor=10000,
            stop_loss_minor=3000,
            target_unit_cost_minor=6,
            elapsed_hours=13.1,
            verified_conversions=0,
            persist=False,
        )
        self.assertEqual("CHECK_UNDER_DELIVERY", d_stall_2["action"])

        # 3. WeChat Bean defaults & 3 boost dynamics metrics
        g1_bean = get_wechat_goal_spec("G1_READ", entry_mode="wechat_bean")
        self.assertEqual(6, g1_bean["default_unit_cost_minor"])  # ¥0.06/read
        self.assertEqual((3, 15), g1_bean["unit_cost_range_minor"])
        g1_adq = get_wechat_goal_spec("G1_READ", entry_mode="tencent_ads")
        self.assertGreater(g1_adq["default_unit_cost_minor"], g1_bean["default_unit_cost_minor"])

        dyn = analyze_wechat_boost_dynamics(
            total_incremental_reads=1800,
            attributed_paid_reads=1000,
            time_slices=[
                {"label": "0-4h", "reads": 500, "shares": 40},
                {"label": "4-12h", "reads": 1000, "shares": 50},  # Δr=500, Δs=10 -> 0.02 vs peak 0.08
            ],
            concurrent_orders=[
                {"article_id": "art_byte", "order_id": "A", "delivery_delta": -0.35},
                {"article_id": "art_byte", "order_id": "B", "delivery_delta": 0.42},
            ],
        )
        self.assertEqual(1.8, dyn["spillover_multiplier"])
        self.assertTrue(dyn["share_rate_decay"])
        self.assertEqual(2, len(dyn["marginal_share_rates"]))
        self.assertTrue(dyn["concurrent_order_cannibalization"]["detected"])
        self.assertEqual(1, len(dyn["concurrent_order_cannibalization"]["pairs"]))

        # Clicks alone are not attributed reads; explicit attributed_reads enables descriptive spillover.
        rec = reconcile_wechat_metrics(
            [{"spend_minor": 6000, "impressions": 15000, "clicks": 1000, "reads": 1000, "shares": 50}],
            goal="G1_READ",
            total_incremental_reads=1500,
            currency="CNY",
        )
        self.assertIsNone(rec["boost_dynamics"]["spillover_multiplier"])
        rec_explicit = reconcile_wechat_metrics(
            [{"spend_minor": 6000, "impressions": 15000, "clicks": 1000, "reads": 1000, "attributed_reads": 1000, "shares": 50}],
            goal="G1_READ",
            total_incremental_reads=1500,
            currency="CNY",
        )
        self.assertEqual(1.5, rec_explicit["boost_dynamics"]["spillover_multiplier"])

        # 4. Explore audience mode in IntakeGate allows personal accounts in exploration
        s1_explore = submit_pilot_step(
            PaceStore(self.ws / "explore_ws"),
            step=1,
            payload={
                "goal": "G1_READ",
                "audience_mode": "explore",
                "target_audience": "",
                "total_budget_minor": 10000,  # ¥100
                "daily_cap_minor": 5000,
                "auto_suggest_unit_cost": True,
                "currency": "CNY",
            },
        )
        self.assertTrue(s1_explore["check"]["passed"])
        self.assertEqual("PASS_WITH_GAP", s1_explore["check"]["verdict"])
        self.assertEqual("explore", s1_explore["pilot"]["steps"]["1"]["submission"]["audience_mode"])
        self.assertEqual(6, s1_explore["pilot"]["steps"]["1"]["submission"]["target_unit_cost_minor"])

        # Targeted mode with vague audience still FAILs cleanly
        s1_vague = submit_pilot_step(
            PaceStore(self.ws / "vague_ws"),
            step=1,
            payload={
                "goal": "G1_READ",
                "target_audience": "大家",
                "total_budget_minor": 10000,
                "daily_cap_minor": 5000,
                "currency": "CNY",
            },
        )
        self.assertFalse(s1_vague["check"]["passed"])

        # 5. Ordinary Chinese ordinals with "第一" must NOT trigger WX-ABS-CLAIM false positive
        for benign in (
            "第一层问题是认知对齐，第一个问题先看目标。",
            "第一版产品先跑通最小闭环，第一步做验证。",
            "第一天上线后第一时间复盘，这是第一次测试。",
            "用第一性原理拆解，招募第一名员工前先算账。",
            "公司最大的第一大痛点是缺少反馈闭环。",
        ):
            hits = scan_wechat_compliance(benign)
            self.assertEqual([], [h for h in hits if h["id"] == "WX-ABS-CLAIM"], msg=f"False positive on: {benign}")

        # Real superlative "第一" claims MUST still be blocked
        for bad in ("行业第一品牌", "全网第一", "销量第一", "排名第一", "全国第一", "拿到第一名", "绝对第一"):
            hits = scan_wechat_compliance(bad)
            self.assertTrue(any(h["id"] == "WX-ABS-CLAIM" for h in hits), msg=f"Missed real claim: {bad}")


if __name__ == "__main__":
    unittest.main()
