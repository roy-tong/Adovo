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
        self.assertEqual(62, rec["verified_tier"]["verified_results"])  # 80 - 8 - 10
        self.assertEqual(484, rec["verified_tier"]["verified_unit_cost_minor"])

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


if __name__ == "__main__":
    unittest.main()
