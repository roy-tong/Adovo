"""Channel catalog, portfolio strategy, and domestic-channel PACE integration tests."""
from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from adovo.adapters.ads_channels import export_offline_execution_pack
from adovo.adapters.importers import import_ad_platform_export, render_offline_pack_csv
from adovo.adapters.live_connectors import build_channel_adapter
from adovo.cli import main as cli_main
from adovo.mcp import handle_jsonrpc_message
from adovo.pace.angle_projection import project_from_askovo_reasoning
from adovo.pace.attribution_ledger import reconcile_three_tier_ledger
from adovo.pace.channel_catalog import CHANNEL_PLAYBOOKS, OBJECTIVES, get_playbook as get_catalog_playbook, list_playbooks
from adovo.pace.channel_strategy import build_portfolio_strategy, get_channel_playbook
from adovo.pace.experiment_ir import compile_experiment_plan
from adovo.pace.mandate import CONFIRMATION_PHRASE, create_draft_mandate, issue_signoff_token, sign_mandate_cli_only
from adovo.schemas import LIVE_API_CHANNELS, SUPPORTED_CHANNELS
from adovo.store import PaceStore


class ChannelStrategyTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.ws = Path(self.tmp.name)
        self.store = PaceStore(self.ws)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_catalog_covers_requested_channels_with_traceable_complete_playbooks(self) -> None:
        self.assertEqual(set(SUPPORTED_CHANNELS), set(CHANNEL_PLAYBOOKS))
        self.assertEqual(11, len(SUPPORTED_CHANNELS))
        self.assertEqual(110, sum(p["strategy_count"] for p in CHANNEL_PLAYBOOKS.values()))
        seen_strategy_ids = set()
        for channel, playbook in CHANNEL_PLAYBOOKS.items():
            self.assertGreaterEqual(playbook["strategy_count"], 10)
            self.assertLessEqual(playbook["strategy_count"], 20)
            self.assertGreaterEqual(playbook["latest_strategy_source_at"], "2026-06-23")
            for source in playbook["sources"]:
                self.assertIn("kind", source)
                self.assertEqual("2026-12-23", source["reviewed_at"])
            for strategy in playbook["strategies"]:
                self.assertNotIn(strategy["strategy_id"], seen_strategy_ids)
                seen_strategy_ids.add(strategy["strategy_id"])
                self.assertTrue(strategy["action"])
                self.assertTrue(strategy["source_refs"])
                self.assertEqual("2026-12-23", strategy["reviewed_at"])
                self.assertIn(strategy["product_integration"]["automation"], {"deterministic_check", "verified_metric_input", "operator_workflow"})
        self.assertEqual(5, len(list_playbooks("CN")))
        self.assertEqual(6, len(list_playbooks("GLOBAL")))
        for channel in SUPPORTED_CHANNELS:
            for objective in OBJECTIVES:
                playbook = get_channel_playbook(channel, objective=objective)
                self.assertTrue(playbook["recommended_campaign"])
                self.assertTrue(playbook["decision_metrics"])
                self.assertTrue(playbook["account_structure"])
                self.assertTrue(playbook["creative_method"])
                self.assertTrue(playbook["measurement_method"])
                self.assertTrue(playbook["optimization_method"])
                self.assertTrue(playbook["sources"])
                self.assertTrue(all(s["url"].startswith("https://") for s in playbook["sources"]))
                expected_mode = "live_api_or_offline" if channel in LIVE_API_CHANNELS else "offline_only"
                self.assertEqual(expected_mode, playbook["execution_mode"])
        self.assertEqual("xiaohongshu", get_catalog_playbook("xhs")["channel"])
        self.assertEqual("instagram", get_catalog_playbook("ins")["channel"])
        self.assertEqual("x", get_catalog_playbook("twitter")["channel"])
        console = (Path(__file__).resolve().parents[1] / "adovo" / "assets" / "console.html").read_text(encoding="utf-8")
        for channel in SUPPORTED_CHANNELS:
            self.assertIn('value="%s"' % channel, console)
        index_text = (Path(__file__).resolve().parents[1] / "docs" / "strategy-index.md").read_text(encoding="utf-8")
        for strategy_id in seen_strategy_ids:
            self.assertIn(strategy_id, index_text)

    def test_portfolio_strategy_caps_fragmentation_and_allocates_exact_minor_units(self) -> None:
        result = build_portfolio_strategy(
            objective="sales",
            currency="CNY",
            daily_budget_minor=10000,
            target_nc_cac_minor=10000,
            channels=["bilibili", "xiaohongshu", "douyin"],
            region="CN",
            destination_type="website",
            available_formats=["note_image_text"],
            test_days=7,
            min_verified_outcomes=3,
        )
        self.assertEqual("PASS_WITH_GAP", result["verdict"])
        self.assertEqual(["douyin", "xiaohongshu"], [p["channel"] for p in result["plans"]])
        self.assertEqual(10000, result["allocated_total_daily_minor"])
        self.assertEqual(10000, sum(p["daily_budget_minor"] for p in result["plans"]))
        self.assertEqual(["bilibili"], [p["channel"] for p in result["deferred_channels"]])
        self.assertTrue(result["plans"][0]["asset_gap"])
        self.assertFalse(result["plans"][1]["asset_gap"])
        self.assertIn("XHS-10", result["plans"][1]["matched_strategy_ids"])
        self.assertTrue(result["plans"][1]["strategies"][0]["source_refs"])
        self.assertIn("planning defaults", result["budget_basis"])

        blocked = build_portfolio_strategy(
            objective="sales", currency="CNY", daily_budget_minor=1000,
            target_nc_cac_minor=10000, channels=["douyin"], region="CN", test_days=3,
        )
        self.assertEqual("BLOCKED", blocked["verdict"])
        self.assertEqual([], blocked["plans"])
        with self.assertRaises(ValueError):
            build_portfolio_strategy(
                objective="sales", currency="CNY", daily_budget_minor=10000,
                target_nc_cac_minor=10000, channels=["youtube"], region="CN",
            )

    def test_cli_and_mcp_share_catalog_playbook_and_strategy_behavior(self) -> None:
        buf = io.StringIO()
        with redirect_stdout(buf):
            self.assertEqual(0, cli_main(["channels", "--region", "CN"]))
        self.assertEqual(5, len(json.loads(buf.getvalue())["channels"]))

        buf = io.StringIO()
        with redirect_stdout(buf):
            self.assertEqual(0, cli_main(["playbook", "--channel", "ins", "--objective", "sales"]))
        playbook = json.loads(buf.getvalue())
        self.assertEqual("instagram", playbook["channel"])
        self.assertEqual(10, playbook["strategy_count"])
        self.assertEqual("experiment.arm.strategy_ids", playbook["strategies"][0]["product_integration"]["binding"])

        spec = self.ws / "strategy.json"
        spec.write_text(json.dumps({
            "objective": "leads", "currency": "CNY", "daily_budget_minor": 30000,
            "target_nc_cac_minor": 5000, "channels": ["xiaohongshu"], "region": "CN",
            "destination_type": "lead_form", "available_formats": ["note_image_text"],
        }), encoding="utf-8")
        buf = io.StringIO()
        with redirect_stdout(buf):
            self.assertEqual(0, cli_main(["strategy", "--input", str(spec)]))
        self.assertEqual("READY_FOR_HUMAN_MANDATE", json.loads(buf.getvalue())["planning_status"])

        response = handle_jsonrpc_message({
            "jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": "adovo_plan_experiment", "arguments": {
                "workspace": str(self.ws), "op": "channel_playbook",
                "request": {"channel": "youtube", "objective": "awareness"},
            }},
        }, profile="task")
        assert response is not None
        payload = json.loads(response["result"]["content"][0]["text"])
        self.assertFalse(response["result"]["isError"])
        self.assertEqual("Video Reach Campaign", payload["recommended_campaign"])

    def test_chinese_import_aliases_and_offline_only_guard(self) -> None:
        rows = import_ad_platform_export(
            "计划名称,单元名称,消耗金额,曝光次数,点击量,成交订单数,成交金额\n抖音计划,素材A,88.60,12000,320,4,799.00\n",
            channel="抖音", default_currency="CNY",
        )
        self.assertEqual("douyin", rows[0]["channel"])
        self.assertEqual(8860, rows[0]["spend_minor"])
        self.assertEqual(4, rows[0]["click_conversions"])
        self.assertEqual(79900, rows[0]["claimed_revenue_minor"])
        with self.assertRaises(ValueError) as ctx:
            build_channel_adapter("xiaohongshu")
        self.assertIn("export-offline", str(ctx.exception))

    def test_xiaohongshu_plan_offline_pack_and_net_cash_reconciliation(self) -> None:
        draft = create_draft_mandate(
            self.store, brand_name="CN Brand", storefront_platform="shopify",
            storefront_domain="cn.example.com", currency="CNY",
            channels=[{"channel": "xhs", "account_id": "xhs_1"}],
            daily_account_cap_minor=50000, arm_stop_loss_minor=20000,
            target_nc_cac_minor=5000, exclude_existing_customers_sha256="hash",
        )
        self.assertEqual("xiaohongshu", draft["authorized_channels"][0]["channel"])
        token = issue_signoff_token(self.store, draft["mandate_id"])
        sign_mandate_cli_only(
            self.store, draft["mandate_id"], signed_by="operator",
            token_nonce=token["nonce"], confirmation_phrase=CONFIRMATION_PHRASE,
        )
        reasoning = self.ws / "reasoning.json"
        reasoning.write_text(json.dumps({"chains": [{
            "chain_id": "CN01", "status": "validated",
            "scene": {"trigger": "敏感肌换季泛红"},
            "user": {"role": "成分党"},
            "pain": {"id": "pain_irritation", "statement": "高刺激成分导致泛红", "evidence_ids": ["E1"], "evidence_grade": "E2"},
            "need": {"desired_outcome": "温和修护", "backed_claims": ["第三方斑贴测试"]},
        }]}, ensure_ascii=False), encoding="utf-8")
        projection = project_from_askovo_reasoning(self.store, str(reasoning))
        plan = compile_experiment_plan(
            self.store, projection_id=projection["projection_id"], channel="xiaohongshu",
            campaign_name="换季修护搜索测试", arms=[{
                "arm_id": "arm_note", "pain_node_id": "pain_irritation",
                "proof_mechanism": "defect_comparison", "creative_format": "note_image_text",
                "strategy_ids": ["XHS-04", "XHS-10"], "hook_headline": "换季泛红先看这份成分对照", "primary_copy": "斑贴测试记录与使用步骤",
                "offer_price_minor": 19900, "sku_id": "SKU-CN-1",
                "landing_url": "https://cn.example.com/products/repair", "daily_budget_minor": 10000,
            }],
        )
        self.assertEqual("READY", plan["status"])
        self.assertEqual("聚光（信息流 / 搜索）；蒲公英负责达人合作", plan["buying_platform"])
        self.assertEqual(["XHS-04", "XHS-10"], plan["arms"][0]["strategy_ids"])
        self.assertEqual("笔记必须回答搜索词", plan["arms"][0]["strategy_bindings"][0]["title"])
        self.assertEqual("recent", plan["arms"][0]["strategy_bindings"][0]["sources"][0]["id"])
        with self.assertRaises(ValueError):
            compile_experiment_plan(
                self.store, projection_id=projection["projection_id"], channel="xiaohongshu",
                campaign_name="错误素材", arms=[{
                    "arm_id": "arm_wrong", "pain_node_id": "pain_irritation",
                    "proof_mechanism": "defect_comparison", "creative_format": "search_rsa",
                    "landing_url": "https://cn.example.com/products/repair", "daily_budget_minor": 10000,
                }],
            )
        with self.assertRaises(ValueError):
            compile_experiment_plan(
                self.store, projection_id=projection["projection_id"], channel="xiaohongshu",
                campaign_name="错误目标", objective="awareness", arms=[{
                    "arm_id": "arm_bad_strategy", "pain_node_id": "pain_irritation",
                    "proof_mechanism": "defect_comparison", "creative_format": "note_image_text",
                    "strategy_ids": ["XHS-04"], "landing_url": "https://cn.example.com/products/repair",
                    "daily_budget_minor": 10000,
                }],
            )

        pack = export_offline_execution_pack(self.store, plan_id=plan["plan_id"])
        self.assertEqual("offline_only", pack["execution_mode"])
        self.assertTrue(pack["platform_playbook"]["measurement_checklist"])
        self.assertEqual(["XHS-04", "XHS-10"], pack["rows"][0]["strategy_ids"])
        self.assertIn("note_image_text", ",".join(get_channel_playbook("xiaohongshu")["creative_formats"]))
        csv_text = render_offline_pack_csv(pack, target_platform="auto")
        self.assertIn("换季修护搜索测试", csv_text)
        self.assertIn("100.00", csv_text)
        self.assertIn("XHS-04;XHS-10", csv_text)

        ledger = reconcile_three_tier_ledger(
            self.store, plan_id=plan["plan_id"],
            platform_rows=[{
                "channel": "xiaohongshu", "arm_id": "arm_note", "spend_minor": 10000,
                "impressions": 5000, "clicks": 100, "click_conversions": 2,
                "claimed_revenue_minor": 39800, "currency": "CNY",
            }],
            observed_sessions=[{"channel": "xiaohongshu", "arm_id": "arm_note", "sessions": 95}],
            storefront_orders=[{
                "order_id": "CN-1", "channel": "xiaohongshu", "arm_id": "arm_note",
                "currency": "CNY", "financial_status": "paid", "is_first_order": True,
                "gross_paid_minor": 19900, "refunded_minor": 0, "chargeback_minor": 0,
                "ordered_at": "2026-12-01T10:00:00Z",
            }], as_of_date="2026-12-23T00:00:00Z",
        )
        self.assertEqual(10000, ledger["rows"][0]["tier3_verified"]["verified_nc_cac_minor"])
        self.assertEqual("xiaohongshu", ledger["rows"][0]["channel"])
        self.assertEqual(["XHS-04", "XHS-10"], ledger["rows"][0]["strategy_ids"])


if __name__ == "__main__":
    unittest.main()
