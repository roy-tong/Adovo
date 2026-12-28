"""Tests for REA-distilled Adovo upgrades: pacing, readiness audit, Agent Inbox, AdManage guardrails, and POAS profit signals."""
from __future__ import annotations

import json
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path

from adovo.demo import run_crossborder_demo
from adovo.mcp import handle_jsonrpc_message
from adovo.ops import ALL_OPS, execute_operation
from adovo.pace.agent_inbox import build_agent_inbox, render_prelaunch_preview_html
from adovo.pace.execution_packs import build_native_execution_pack, record_execution_receipt
from adovo.pace.pacing import build_pacing_plan, compute_curve_weights, hamilton_allocate_int
from adovo.pace.profit_signals import export_profit_bidding_signals
from adovo.pace.readiness_audit import list_readiness_presets, run_readiness_audit
from adovo.store import PaceStore
from adovo.web_console import create_server

PERIOD_CASE = json.loads((Path(__file__).parent / "fixtures" / "period-reconciliation.json").read_text(encoding="utf-8"))["cases"]["base"]


class TestReaGrowthUpgrades(unittest.TestCase):
    def test_hamilton_exact_conservation_and_rollover(self) -> None:
        for shape in ("flat", "ramp", "bell"):
            w = compute_curve_weights(14, shape)
            daily = hamilton_allocate_int(150003, w)
            self.assertEqual(sum(daily), 150003)
            self.assertEqual(len(daily), 14)

        # Secondary channel share below min threshold rolls cleanly back into primary channel.
        plan = build_pacing_plan(
            total_budget_minor=40000,
            currency="USD",
            days=10,
            shape="bell",
            primary_channel="meta",
            secondary_channels=[{"channel": "google", "share_pct": 25}],
            target_nc_cac_minor=5000,  # min_outcomes=3 -> 15000 minor floor; 25% of 40000 = 10000 < 15000
            readiness_score=62,
        )
        self.assertEqual(plan["schema"], "adovo.pacing-plan/1")
        self.assertTrue(plan["exact_sum_verified"])
        self.assertEqual(plan["channel_allocations_minor"], {"meta": 40000})
        self.assertEqual(len(plan["rollovers"]), 1)
        self.assertEqual(plan["rollovers"][0]["from_channel"], "google")
        self.assertEqual(plan["rollovers"][0]["to_channel"], "meta")
        self.assertEqual(plan["readiness_gate"]["status"], "NEEDS_FIX_BEFORE_SPEND")
        self.assertTrue(plan["estimated_outcomes"]["not_a_platform_guarantee"])
        self.assertEqual(plan["verdict"], "PASS_WITH_GAP")

        # Total below primary minimum blocks launch.
        blocked = build_pacing_plan(
            total_budget_minor=5000,
            currency="USD",
            days=7,
            shape="flat",
            primary_channel="meta",
            target_nc_cac_minor=5000,
        )
        self.assertEqual(blocked["status"], "BLOCKED_INSUFFICIENT_BUDGET")
        self.assertEqual(blocked["verdict"], "BLOCKED")

    def test_readiness_audit_presets_and_outreach_brief(self) -> None:
        from adovo.pace.outreach_composer import compose_audit_outreach
        from adovo.pace.readiness_audit import run_async_deep_review

        presets = list_readiness_presets()
        self.assertEqual(len(presets), 5)

        bad_doc = run_readiness_audit(preset_id="shopify-dtc-bleed")
        self.assertEqual(bad_doc["schema"], "adovo.readiness-audit/1")
        self.assertLess(bad_doc["score"], 75)
        self.assertTrue(bad_doc["pre_launch_warning"])
        self.assertGreaterEqual(len(bad_doc["top_bad_findings"]), 3)

        deep = run_async_deep_review(bad_doc)
        self.assertEqual(deep["verdict"], "UNCHECKED")

        outreach = compose_audit_outreach(bad_doc, template_id="cold_email_zh")
        self.assertEqual(outreach["schema"], "adovo.outreach-draft/1")
        self.assertFalse(outreach["auto_send"])
        self.assertIn(bad_doc["brand_name"], outreach["rendered_subject"])

        good_doc = run_readiness_audit(preset_id="apexrange-clean")
        self.assertGreaterEqual(good_doc["score"], 75)
        self.assertFalse(good_doc["pre_launch_warning"])
        self.assertEqual(good_doc["verdict"], "PASS")

    def test_execution_pack_admanage_guardrails_and_receipt_check(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            run_crossborder_demo(tmp)
            store = PaceStore(tmp)
            plan_id = store.read_state()["latest_plan_id"]

            # Missing required aspect ratio blocks operator execution.
            blocked_pack = build_native_execution_pack(
                store,
                plan_id=plan_id,
                account_settings={
                    "account_id": "act_12345",
                    "preserve_post_id": "post_998877",
                    "required_aspect_ratios": ["1:1", "4:5", "9:16"],
                    "supplied_aspect_ratios": ["1:1"],
                },
            )
            self.assertEqual(blocked_pack["status"], "BLOCKED_MISSING_PREREQUISITES")

            # Complete pack locks platform enhancements off by default & carries Post ID.
            ready_pack = build_native_execution_pack(
                store,
                plan_id=plan_id,
                account_settings={
                    "account_id": "act_12345",
                    "preserve_post_id": "post_998877",
                    "required_aspect_ratios": ["1:1", "4:5", "9:16"],
                    "supplied_aspect_ratios": ["1:1", "4:5", "9:16"],
                },
            )
            self.assertEqual(ready_pack["status"], "READY_FOR_OPERATOR_EXECUTION")
            pf = ready_pack["rows"][0]["platform_fields"]
            self.assertEqual(pf["preserve_post_id"], "post_998877")
            self.assertFalse(pf["creative_enhancement_lock"]["allow_auto_crop"])

            # Receipt catches both dropped Post ID and silent platform auto-crop enablement.
            actual_items = []
            for idx, row in enumerate(ready_pack["rows"]):
                actual_items.append({
                    "arm_id": row["arm_id"],
                    "remote_adset_id": "rem_%d" % idx,
                    "status": "PAUSED",
                    "daily_budget_minor": row["daily_budget_minor"],
                    "landing_url": row["platform_fields"]["landing_url"],
                    "post_id": "wrong_post_id" if idx == 0 else "post_998877",
                    "creative_enhancement_lock": {"allow_auto_crop": True} if idx == 0 else {},
                })
            receipt = record_execution_receipt(
                store,
                export_id=ready_pack["export_id"],
                actual_items=actual_items,
                actor="operator_test",
                evidence_sha256="a" * 64,
            )
            self.assertEqual(receipt["status"], "NEEDS_REVIEW")
            diffs0 = receipt["comparisons"][0]["differences"]
            self.assertIn("preserve_post_id_mismatch", diffs0)
            self.assertIn("creative_enhancement_lock_violated:allow_auto_crop", diffs0)

    def test_agent_inbox_and_profit_bidding_signals(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            run_crossborder_demo(tmp)
            store = PaceStore(tmp)

            inbox = build_agent_inbox(store)
            self.assertEqual(inbox["schema"], "adovo.agent-inbox/1")
            self.assertGreater(inbox["total_cards"], 0)
            preview = render_prelaunch_preview_html(inbox)
            self.assertIn("Adovo Pre-Launch Review Preview", preview)
            self.assertIn("independent Ed25519 approval authority", preview)

            orders = list(PERIOD_CASE["storefront_orders"]) + [
                {
                    "order_id": "ORD-MATURING-2",
                    "ordered_at": "2026-12-27T10:00:00Z",
                    "currency": "USD",
                    "financial_status": "paid",
                    "gross_paid_minor": 22900,
                    "is_first_order": True,
                },
                {
                    "order_id": "ORD-REPEAT-3",
                    "ordered_at": "2026-12-02T10:00:00Z",
                    "currency": "USD",
                    "financial_status": "paid",
                    "gross_paid_minor": 22900,
                    "is_first_order": False,
                },
            ]
            sig = export_profit_bidding_signals(
                store,
                storefront_orders=orders,
                as_of_date="2026-12-28T00:00:00Z",
            )
            self.assertEqual(sig["schema"], "adovo.profit-signal-export/1")
            self.assertEqual(sig["exported_orders"], PERIOD_CASE["expected"]["exported_orders"])
            self.assertEqual(sig["excluded_maturing_orders"], ["ORD-MATURING-2"])
            self.assertLess(sig["total_exported_profit_minor"], sig["total_net_cash_minor"])
            self.assertIn("Adovo_Verified_Gross_Profit", sig["google_offline_csv"])
            self.assertEqual(len(sig["meta_capi_events"][0]["user_data"]["em"][0]), 64)
            op_sig = execute_operation(store, "profit_signals", {"storefront_orders": PERIOD_CASE["storefront_orders"], "as_of_date": PERIOD_CASE["as_of_date"]})
            self.assertEqual(PERIOD_CASE["expected"]["exported_orders"], op_sig["exported_orders"])

    def test_ops_mcp_tool_ceiling_and_web_console_routes(self) -> None:
        for op in ("pacing_plan", "readiness_audit", "agent_inbox", "profit_signals"):
            self.assertIn(op, ALL_OPS)

        # Task MCP profile stays strictly at 10 tools.
        resp = handle_jsonrpc_message({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        self.assertEqual(len(resp["result"]["tools"]), 10)

        with tempfile.TemporaryDirectory() as tmp:
            run_crossborder_demo(tmp)
            store = PaceStore(tmp)
            pac = execute_operation(store, "pacing_plan", {
                "total_budget_minor": 100000, "currency": "USD", "days": 7, "shape": "flat", "primary_channel": "meta"
            })
            self.assertTrue(pac["exact_sum_verified"])

            server, _app = create_server(host="127.0.0.1", port=0, workspace=tmp, preload_demo=False)
            port = server.server_address[1]
            t = threading.Thread(target=server.serve_forever, daemon=True)
            t.start()
            try:
                for route in ("/checkup", "/workbench", "/inbox", "/inbox/preview", "/api/agent-inbox", "/api/readiness-presets"):
                    with urllib.request.urlopen("http://127.0.0.1:%d%s" % (port, route), timeout=5) as r:
                        self.assertEqual(r.status, 200)
                        body = r.read().decode("utf-8")
                        self.assertTrue(len(body) > 50)

                req = urllib.request.Request(
                    "http://127.0.0.1:%d/api/campaign-pacing" % port,
                    data=json.dumps({"total_budget_minor": 150000, "currency": "USD", "days": 14, "shape": "bell"}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                )
                with urllib.request.urlopen(req, timeout=5) as r:
                    data = json.loads(r.read().decode("utf-8"))
                    self.assertTrue(data["exact_sum_verified"])

                req2 = urllib.request.Request(
                    "http://127.0.0.1:%d/api/export-profit-signals" % port,
                    data=json.dumps({"storefront_orders": PERIOD_CASE["storefront_orders"]}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                )
                with urllib.request.urlopen(req2, timeout=5) as r:
                    data2 = json.loads(r.read().decode("utf-8"))
                    self.assertEqual(data2["schema"], "adovo.profit-signal-export/1")
                    self.assertEqual(data2["exported_orders"], 2)
            finally:
                server.shutdown()
                server.server_close()


if __name__ == "__main__":
    unittest.main()
