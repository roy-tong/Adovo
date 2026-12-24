"""R1 tickets AD-1101 through AD-1108 deterministic and HTTP verification."""
from __future__ import annotations

import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from adovo.pace.channel_capability import get_channel_capability, validate_channel_request
from adovo.pace.channel_catalog import OBJECTIVES, get_playbook
from adovo.pace.channel_strategy import build_scenario_comparison
from adovo.pace.creative_rights import evaluate_creative_rights, record_creative_fees, register_creative_rights
from adovo.pace.execution_packs import build_native_execution_pack, record_execution_receipt
from adovo.pace.golden_replay import run_golden_replay
from adovo.pace.mandate import CONFIRMATION_PHRASE, create_draft_mandate, issue_signoff_token, sign_mandate_cli_only
from adovo.pace.experiment_ir import compile_experiment_plan
from adovo.pace.angle_projection import project_from_askovo_reasoning
from adovo.pace.outcomes import ingest_outcome_bundle, normalize_outcome_events
from adovo.pace.strategy_governance import (
    list_governed_strategies, list_strategy_versions, save_strategy_revision,
    source_review_report, supersede_or_retire_strategy,
)
from adovo.store import PaceStore
from adovo.web_console import create_server
from adovo.schemas import SUPPORTED_CHANNELS


class R1FoundationsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.ws = Path(self.tmp.name)
        self.store = PaceStore(self.ws)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _signed_plan(self, channel: str = "xiaohongshu", fmt: str = "note_image_text") -> dict:
        draft = create_draft_mandate(
            self.store, brand_name="R1", storefront_platform="shopify", storefront_domain="r1.example.com",
            currency="CNY", channels=[{"channel": channel, "account_id": "acct_1"}],
            daily_account_cap_minor=100000, arm_stop_loss_minor=20000, target_nc_cac_minor=10000,
        )
        token = issue_signoff_token(self.store, draft["mandate_id"])
        sign_mandate_cli_only(self.store, draft["mandate_id"], signed_by="owner", token_nonce=token["nonce"], confirmation_phrase=CONFIRMATION_PHRASE)
        reasoning = self.ws / "reasoning.json"
        reasoning.write_text(json.dumps({"chains": [{
            "chain_id": "R1C", "status": "validated", "scene": {"trigger": "换季"},
            "user": {"role": "消费者"}, "pain": {"id": "p1", "statement": "泛红", "evidence_ids": ["e1"], "evidence_grade": "E2"},
            "need": {"desired_outcome": "修护", "backed_claims": ["测试"]},
        }]}), encoding="utf-8")
        proj = project_from_askovo_reasoning(self.store, str(reasoning))
        return compile_experiment_plan(
            self.store, projection_id=proj["projection_id"], channel=channel, campaign_name="搜索测试",
            arms=[{"arm_id": "arm_a", "pain_node_id": "p1", "proof_mechanism": "defect_comparison", "creative_format": fmt,
                   "strategy_ids": [get_playbook(channel)["strategies"][0]["strategy_id"]], "landing_url": "https://r1.example.com/p",
                   "offer_price_minor": 19900, "sku_id": "S1", "daily_budget_minor": 20000}],
        )

    def test_1101_capability_model_separates_events_and_validates(self) -> None:
        for channel in SUPPORTED_CHANNELS:
            profile = get_channel_capability(channel)
            self.assertTrue(all(profile["objectives"][obj]["supported"] for obj in OBJECTIVES))
        with self.assertRaises(ValueError):
            validate_channel_request("wechat_official", objective="sales", outcome_event="profile_follow")
        with self.assertRaises(ValueError):
            validate_channel_request("xiaohongshu", objective="sales", outcome_event="mystery_event")
        self.assertEqual("offline_only", get_channel_capability("douyin")["execution"]["level"])
        self.assertEqual("paused_write_api", get_channel_capability("meta")["execution"]["level"])

    def test_1102_strategy_versions_review_and_retirement(self) -> None:
        rev = save_strategy_revision(self.store, channel="xiaohongshu", strategy_id="XHS-04", version="1.0.1", owner="pm", change_reason="收紧搜索匹配", action_changes=["正文首段直接回应查询词"])
        self.assertEqual("1.0.1", rev["version"])
        self.assertEqual("1.0.0", rev["supersedes"])
        original = next(s for s in get_playbook("xiaohongshu")["strategies"] if s["strategy_id"] == "XHS-04")["action"]
        self.assertNotEqual(original, rev["action"])
        self.assertEqual(original, next(s for s in get_playbook("xiaohongshu")["strategies"] if s["strategy_id"] == "XHS-04")["action"])
        with self.assertRaises(ValueError):
            save_strategy_revision(self.store, channel="xiaohongshu", strategy_id="XHS-04", version="1.0.1", owner="pm", change_reason="重复")
        retired = supersede_or_retire_strategy(self.store, channel="xiaohongshu", strategy_id="XHS-04", mode="supersede", reason="新版承接", replacement_strategy_id="XHS-01")
        self.assertEqual("XHS-01", retired["superseded_by"])
        latest = list_strategy_versions(self.store, channel="xiaohongshu", strategy_id="XHS-04")[-1]
        self.assertEqual("superseded", latest["status"])
        self.assertTrue(list_governed_strategies(channel="xiaohongshu", include_retired=True, store=self.store))
        self.assertFalse(any(s["strategy_id"] == "XHS-04" for s in list_governed_strategies(channel="xiaohongshu", store=self.store)))
        report = source_review_report("xiaohongshu", fetcher=lambda url: (500, ""))
        self.assertEqual("UNPROVEN", report["verdict"])

    def test_1103_three_portfolio_scenarios(self) -> None:
        result = build_scenario_comparison(
            objective="sales", currency="CNY", daily_budget_minor=90000, target_nc_cac_minor=10000,
            channels=["douyin", "xiaohongshu", "wechat_channels"], region="CN", destination_type="website",
            average_order_value_minor=20000, contribution_margin_minor=8000, sales_cycle_days=10, conversion_lag_days=3,
            verified_performance_scores={"xiaohongshu": 1.5},
        )
        self.assertEqual(3, len(result["scenarios"]))
        for scenario in result["scenarios"]:
            self.assertEqual(90000, scenario["allocated_total_daily_minor"])
            self.assertEqual(13, scenario["evaluation_window_days"])
            for p in scenario["plans"]:
                self.assertIn("static_objective_score", p)
                self.assertIn("verified_performance_factor", p)

    def test_1104_and_1106_native_pack_rights_and_receipts(self) -> None:
        plan = self._signed_plan()
        blocked = build_native_execution_pack(self.store, plan_id=plan["plan_id"], account_settings={"account_id": "a1"}, required_right_types=["account_authorization"])
        self.assertEqual("BLOCKED_MISSING_PREREQUISITES", blocked["status"])
        register_creative_rights(
            self.store, content_id="arm_a", channel="xiaohongshu", right_type="account_authorization",
            owner="brand", starts_on="2026-01-01", expires_on="2027-01-01", evidence_sha256="a" * 64, fee_minor=100,
        )
        pack = build_native_execution_pack(self.store, plan_id=plan["plan_id"], account_settings={"account_id": "a1"}, required_right_types=["account_authorization"])
        self.assertEqual("READY_FOR_OPERATOR_EXECUTION", pack["status"])
        mismatch = record_execution_receipt(
            self.store, export_id=pack["export_id"], actor="operator", evidence_sha256="b" * 64,
            actual_items=[{"arm_id": "arm_a", "remote_adset_id": "r1", "status": "PAUSED", "daily_budget_minor": 999, "landing_url": "https://wrong"}],
        )
        self.assertEqual("NEEDS_REVIEW", mismatch["status"])
        good_args = dict(
            export_id=pack["export_id"], actor="operator", evidence_sha256="c" * 64,
            actual_items=[{"arm_id": "arm_a", "remote_adset_id": "r1", "status": "PAUSED", "daily_budget_minor": 20000,
                           "landing_url": pack["rows"][0]["platform_fields"]["landing_url"], "strategy_ids": pack["rows"][0]["strategy_ids"]}],
        )
        ok = record_execution_receipt(self.store, **good_args)
        dup = record_execution_receipt(self.store, **good_args)
        self.assertEqual("RECONCILED_PAUSED", ok["status"])
        self.assertTrue(dup["duplicate_receipt"])
        rights = evaluate_creative_rights([
            {"content_id": "c1", "channel": "tiktok", "right_type": "spark_ads", "permitted_channels": ["tiktok"],
             "starts_on": "2026-01-01", "expires_on": "2026-06-01", "currency": "USD", "fee_minor": 0, "ad_disclosure": True},
        ], channel="tiktok", content_id="c1", on_date="2026-06-02", required_right_types=["spark_ads"])
        self.assertEqual("EXPIRED", rights["verdict"])
        fee = record_creative_fees(self.store, content_id="c1", fees=[{"kind": "creator", "fee_minor": 500, "currency": "USD"}])
        self.assertEqual(500, fee["total_fee_minor"])

    def test_1105_outcome_ledger_and_unproven_events(self) -> None:
        raw = [
            {"channel": "douyin", "source_record_id": "O1", "outcome_event": "live_new_customer_order", "source_kind": "order_system",
             "gross_amount_minor": 10000, "refund_minor": 2000, "cogs_minor": 2000, "arm_id": "a", "occurred_at": "2026-12-01T00:00:00Z"},
            {"channel": "douyin", "source_record_id": "O1", "outcome_event": "live_new_customer_order", "source_kind": "order_system", "gross_amount_minor": 10000},
            {"channel": "douyin", "source_record_id": "U1", "outcome_event": "mystery", "gross_amount_minor": 100},
        ]
        result = ingest_outcome_bundle(self.store, raw_events=raw, currency="CNY", as_of_date="2026-12-20T00:00:00Z")
        self.assertEqual(1, result["duplicate_count"])
        self.assertEqual(1, len(result["unproven_events"]))
        self.assertEqual(8000, result["summary"]["verified_net_cash_minor"])
        self.assertEqual(6000, result["summary"]["verified_contribution_profit_minor"])
        self.assertEqual(1, result["summary"]["verified_new_customers"])

    def test_1107_golden_matrix_and_1108_workbench_http(self) -> None:
        golden = run_golden_replay()
        self.assertEqual("PASS", golden["verdict"])
        self.assertEqual(22, golden["scenario_count"])

        def post(url, payload):
            req = urllib.request.Request(url, data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"}, method="POST")
            with urllib.request.urlopen(req, timeout=5) as resp:
                return resp.status, json.loads(resp.read().decode())

        server, _app = create_server(host="127.0.0.1", port=0, workspace=self.ws / "web", preload_demo=True)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            base = "http://127.0.0.1:%d" % server.server_address[1]
            with urllib.request.urlopen(base + "/workbench") as resp:
                self.assertIn("多渠道规划与执行工作台", resp.read().decode())
            code, scenarios = post(base + "/api/portfolio-scenarios", {
                "objective": "sales", "currency": "USD", "daily_budget_minor": 90000, "target_nc_cac_minor": 10000,
                "channels": ["meta", "google"], "region": "GLOBAL",
            })
            self.assertEqual(200, code)
            self.assertEqual(3, len(scenarios["scenarios"]))
            _, outcome = post(base + "/api/outcomes", {
                "currency": "USD", "raw_events": [{"channel": "meta", "source_record_id": "W1", "outcome_event": "new_customer_order", "source_kind": "order_system", "gross_amount_minor": 10000}],
            })
            self.assertEqual(10000, outcome["summary"]["verified_net_cash_minor"])
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main()
