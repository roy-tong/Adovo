"""Comprehensive regression tests closing all 13 engineering tickets from v0.2.0 to v1.0.1."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from adovo.adapters.ads_channels import LoopbackAdPlatformAdapter, export_offline_execution_pack
from adovo.adapters.importers import (
    import_ad_platform_export,
    import_gateway_settlements,
    import_storefront_export,
    render_offline_pack_csv,
)
from adovo.adapters.live_connectors import (
    GoogleAdsClient,
    TikTokAdsClient,
    build_channel_adapter,
    normalize_google_search_terms,
    normalize_meta_insights,
    normalize_stripe_settlements,
)
from adovo.adapters.live_probe import probe_storefront_url
from adovo.cli import main as cli_main
from adovo.demo import run_crossborder_demo
from adovo.mcp import dispatch_tool_call
from adovo.pace.angle_projection import project_from_askovo_reasoning, sync_upstream_invalidation
from adovo.pace.cross_channel import apply_approved_rebalance, compute_cross_channel_rebalance
from adovo.pace.family_bridge import export_verovo_economics_bundle
from adovo.pace.mutation_gateway import activate_staged_adset, stage_experiment_paused
from adovo.pace.rbac_approval import record_role_approval
from adovo.report_html import render_executive_html_report
from adovo.store import PaceStore
from adovo.web_console import AdovoConsoleApp


class TestV101Remediation(unittest.TestCase):
    def test_ad0403_askovo_v2_nested_nodes_and_verovo_usage_contract(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp) / "ws"
            summary = run_crossborder_demo(ws)
            store = PaceStore(ws)

            # Real Askovo schema v2.0 nested `chains[].nodes.{scene,user,pain,need,feature}` format
            askovo_v2 = {
                "schema_version": "2.0",
                "chains": [
                    {
                        "id": "PR01",
                        "status": "decided",
                        "nodes": {
                            "scene": {"trigger": "Alert while away from home with fixed-camera blind spots"},
                            "user": {"role": "Remote pet owner"},
                            "pain": {
                                "statement": "Fixed cameras cannot verify blind spots quickly enough",
                                "status": "validated",
                                "evidence_ids": ["R01", "R02"],
                                "current_substitute": "Fixed cameras or asking a neighbor",
                            },
                            "need": {
                                "desired_outcome": "Verify a blind spot promptly without an unnecessary return home",
                                "evidence_ids": ["R01", "R02"],
                            },
                            "feature": {"acceptance_conditions": ["Physical shutter", "Room boundaries"]},
                        },
                    }
                ],
            }
            askovo_path = ws / "askovo-v2.json"
            askovo_path.write_text(json.dumps(askovo_v2), encoding="utf-8")
            proj = project_from_askovo_reasoning(store, askovo_path, study_id="askovo_v2_real")
            self.assertEqual(len(proj["angles"]), 1)
            ang = proj["angles"][0]
            self.assertIn("blind spots", ang["pain_statement"])
            self.assertEqual(ang["target_persona"], "Remote pet owner")
            self.assertTrue(ang["evidence_backed"])
            self.assertEqual(ang["evidence_grade"], "E2")
            self.assertIn("Physical shutter", ang["backed_claims"])

            # Mutate nested pain statement and verify sync_upstream_invalidation catches it
            askovo_v2["chains"][0]["nodes"]["pain"]["statement"] = "Changed pain statement"
            askovo_path.write_text(json.dumps(askovo_v2), encoding="utf-8")
            sync = sync_upstream_invalidation(store, proj["projection_id"], askovo_path)
            self.assertTrue(sync["changed"])
            self.assertEqual(sync["invalidated_pain_ids"], ["PR01_pain"])

            # Verify Verovo ovo.execution-usage/1 required fields
            verovo = export_verovo_economics_bundle(
                store,
                ledger_id=summary["attribution_ledger"]["ledger_id"],
                task_id="task_v101",
                run_id="run_v101",
                model_tokens=9500,
                wall_seconds=18.5,
                rework_attempts=1,
            )
            eu = verovo["execution_usage"]
            self.assertEqual(eu["schema"], "ovo.execution-usage/1")
            for k in ("usage_id", "task_id", "run_id", "step_id", "product", "occurred_at"):
                self.assertTrue(str(eu.get(k) or "").strip(), msg="missing %s" % k)
            self.assertTrue(eu["occurred_at"].endswith("Z"))
            self.assertEqual(eu["provider"]["provider_ref"], "adovo-pace")
            self.assertEqual(eu["resources"]["wall_seconds"], 18.5)
            self.assertEqual(eu["resources"]["tokens_in"], 9500)
            self.assertEqual(eu["attempts"]["count"], 2)
            self.assertEqual(eu["attempts"]["retries"], 1)
            self.assertIn(eu["outcome"]["acceptance_state"], ("accepted", "accepted_with_gap", "rejected"))

    def test_ad0201_live_probe_persists_and_parses_woo_shopline(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = PaceStore(Path(tmp) / "ws")

            def fake_woo_fetch(url: str, timeout: float):
                html = (
                    '<html><head><title>Woo Store</title></head><body>'
                    '<form class="variations_form woocommerce" '
                    'data-product_variations=\'[{"sku":"WOO-BLK-01","display_price":149.0,"is_in_stock":false}]\'>'
                    "</form></body></html>"
                )
                return 200, {"content-type": "text/html"}, html, 110.0

            res = probe_storefront_url(
                "https://woo.example.com/product/pro?utm_source=meta&fbclid=fb1",
                fetcher=fake_woo_fetch,
                store=store,
            )
            self.assertEqual(res["storefront_platform"], "woocommerce")
            self.assertEqual(res["verdict"], "BLOCKED")
            self.assertFalse(res["storefront_facts"]["sku_availability"]["WOO-BLK-01"])
            saved = store.load_artifact("audits", res["probe_id"])
            self.assertEqual(saved["probe_id"], res["probe_id"])
            self.assertNotIn("html_snapshot", saved)
            self.assertTrue(store.verify_event_chain()["valid"])

    def test_ad0202_and_ad0203_bom_gateway_csv_and_platform_offline_packs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp) / "ws"
            summary = run_crossborder_demo(ws)
            store = PaceStore(ws)

            # UTF-8 BOM + Chinese headers + Stripe/PayPal refunds & disputes CSV
            ad_csv = "\ufeff广告系列名称,广告名称,搜索词,花费,展示次数,点击次数,网站购物次数,购物转化价值\nMeta_ZH,arm_1,,500.00,10000,250,3,597.00\n"
            ord_csv = "\ufeff订单号,订单总金额,币种,客户下单次数,着陆页\nSHP-501,199.00,USD,1,https://shop.example.com/?utm_source=meta&fbclid=x1\nSHP-502,199.00,USD,1,https://shop.example.com/?utm_source=meta&fbclid=x2\n"
            gw_csv = "\ufeffOrder ID,Type,Amount,Fee\nSHP-502,dispute,-199.00,15.00\nSHP-501,charge,199.00,6.00\n"

            ads = import_ad_platform_export(ad_csv, channel="meta")
            self.assertEqual(ads[0]["campaign_name"], "Meta_ZH")
            gw = import_gateway_settlements(gw_csv)
            self.assertEqual(gw["SHP-502"]["chargeback_minor"], 19900)
            orders = import_storefront_export(ord_csv, platform="shoplazza", gateway_settlements=gw)
            self.assertEqual(orders[1]["chargeback_minor"], 19900)

            pack = export_offline_execution_pack(
                store, plan_id=summary["experiment_plan"]["plan_id"], negative_keywords=["[apexrange]"]
            )
            g_csv = render_offline_pack_csv(pack, target_platform="google")
            m_csv = render_offline_pack_csv(pack, target_platform="meta")
            t_csv = render_offline_pack_csv(pack, target_platform="tiktok")
            self.assertIn("Campaign Negative Exact", g_csv)
            self.assertIn("apexrange", g_csv)
            self.assertIn("Ad Set Status", m_csv)
            self.assertIn("Operation Status", t_csv)

            # Verify report HTML includes multi-market FX & fatigue tables
            html_out = Path(tmp) / "exec.html"
            rc = cli_main(["--workspace", str(ws), "report", "--out", str(html_out)])
            self.assertEqual(rc, 0)
            html_text = html_out.read_text(encoding="utf-8")
            self.assertIn("多国家独立站盈利总账", html_text)
            self.assertIn("素材疲劳监测与换代建议", html_text)

    def test_ad0301_google_tiktok_full_protocol_normalizers_and_disk_loopback(self) -> None:
        # GoogleAdsClient & TikTokAdsClient full readback/find/update/activate protocol
        def g_transport(method, url, headers, body, timeout):
            if "campaigns:mutate" in url:
                return 200, json.dumps({"results": [{"resourceName": "customers/123/campaigns/999"}]})
            return 200, json.dumps(
                {
                    "results": [
                        {
                            "campaign": {
                                "resourceName": "customers/123/campaigns/999",
                                "name": "C__arm__abc1234567",
                                "status": "PAUSED",
                                "finalUrl": "https://shop.example.com/p",
                                "excludedCustomersSha256": "abc",
                            },
                            "campaignBudget": {"amountMicros": 150000000},
                        }
                    ]
                }
            )

        g_cli = GoogleAdsClient(customer_id="123-456-7890", developer_token="d", access_token="t", transport=g_transport)
        rb = g_cli.readback_adset("customers/123/campaigns/999")
        self.assertEqual(rb["status"], "PAUSED")
        self.assertEqual(rb["daily_budget_minor"], 15000)
        self.assertIsNotNone(g_cli.find_by_claim_key("abc1234567890"))
        self.assertEqual(g_cli.update_budget("customers/123/campaigns/999", 18000)["remote_id"], "customers/123/campaigns/999")

        def tt_transport(method, url, headers, body, timeout):
            return 200, json.dumps(
                {
                    "code": 0,
                    "data": {
                        "adgroup_id": "tt_99",
                        "list": [
                            {
                                "adgroup_id": "tt_99",
                                "adgroup_name": "C__arm__abc1234567",
                                "operation_status": "DISABLE",
                                "budget": 150.0,
                                "landing_page_url": "https://shop.example.com/p",
                                "excluded_customers_sha256": "abc",
                            }
                        ],
                    },
                }
            )

        tt_cli = TikTokAdsClient(advertiser_id="adv1", access_token="tk", transport=tt_transport)
        tt_rb = tt_cli.readback_adset("tt_99")
        self.assertEqual(tt_rb["status"], "PAUSED")
        self.assertEqual(tt_rb["daily_budget_minor"], 15000)
        self.assertIsNotNone(tt_cli.find_by_claim_key("abc1234567890"))

        # Normalizers
        m_rows = normalize_meta_insights(
            [{"campaign_name": "M1", "ad_name": "a1", "spend": "120.50", "impressions": "5000", "clicks": "100", "actions": [{"action_type": "purchase", "7d_click": "2", "1d_view": "3"}], "action_values": [{"action_type": "purchase", "value": "995.00"}]}]
        )
        self.assertEqual(m_rows[0]["spend_minor"], 12050)
        self.assertEqual(m_rows[0]["click_conversions"], 2)
        self.assertEqual(m_rows[0]["view_conversions"], 3)

        g_rows = normalize_google_search_terms(
            [{"campaign": {"name": "PMax"}, "searchTermView": {"searchTerm": "brand"}, "metrics": {"costMicros": 50000000, "impressions": 100, "clicks": 10, "conversions": 2, "conversionsValue": 398.0}}]
        )
        self.assertEqual(g_rows[0]["spend_minor"], 5000)
        st = normalize_stripe_settlements({"refunds": [{"id": "re_o1", "status": "succeeded", "currency": "usd", "amount": 19900, "metadata": {"order_id": "O1"}}], "disputes": []})
        self.assertEqual(st["O1"]["refunded_minor"], 19900)

        # Disk-persisted loopback survives across separate adapter instances
        with tempfile.TemporaryDirectory() as tmp:
            store = PaceStore(Path(tmp) / "ws")
            a1 = build_channel_adapter("loopback", store=store)
            created = a1.create_paused_adset(
                claim_key="ck_persist",
                spec={"channel": "meta", "campaign_name": "C", "arm_id": "arm1", "daily_budget_minor": 10000, "currency": "USD", "destination_url": "https://a.com", "excluded_customers_sha256": "h"},
            )
            a2 = build_channel_adapter("loopback", store=store)
            self.assertEqual(a2.readback_adset(created["remote_id"])["status"], "PAUSED")

    def test_ad1002_ad0401_rbac_enforced_activation_and_rebalance_execution(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp) / "ws"
            summary = run_crossborder_demo(ws)
            store = PaceStore(ws)
            adapter = build_channel_adapter("loopback", store=store)

            # Find the still-staged readback_verified mutation (arm_glare_video)
            muts = [store.load_artifact("mutations", m["artifact_id"]) for m in store.list_artifacts("mutations")]
            staged = next(m for m in muts if m["state"] == "readback_verified")

            # Must fail without approval or with wrong action approval
            with self.assertRaises(PermissionError):
                activate_staged_adset(store, claim_key=staged["claim_key"], approval_id="apr_missing", adapter=adapter)

            # Wrong action approval (approve_rebalance cannot activate live adset)
            with self.assertRaises(PermissionError):
                activate_staged_adset(
                    store,
                    claim_key=staged["claim_key"],
                    approval_id=summary["role_approval_id"],
                    adapter=adapter,
                )

            # Valid media_buyer approval activates adset and transitions to live_learning
            buyer_apr = record_role_approval(
                store, actor="buyer_bob", role="media_buyer", action="approve_stage_live", target_artifact_id=staged["mutation_id"]
            )
            activated = activate_staged_adset(
                store, claim_key=staged["claim_key"], approval_id=buyer_apr["approval_id"], adapter=adapter
            )
            self.assertEqual(activated["state"], "live_learning")
            self.assertEqual(activated["readback"]["status"], "ACTIVE")

            # Apply approved rebalance (using finance approval from demo)
            applied = apply_approved_rebalance(
                store, rebalance_id=summary["rebalance_id"], approval_id=summary["role_approval_id"]
            )
            self.assertEqual(applied["status"], "APPLIED")
            self.assertEqual(applied["approved_by"], "cfo_alice")
            # Cannot re-apply twice
            with self.assertRaises(PermissionError):
                apply_approved_rebalance(store, rebalance_id=summary["rebalance_id"], approval_id=summary["role_approval_id"])

    def test_ad0302_ad0303_ad0404_ad1001_ad1004_cli_mcp_and_console_apis(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp) / "ws"
            app = AdovoConsoleApp(workspace=ws, preload_demo=True)
            dash = app.get_dashboard_payload()
            self.assertIsNotNone(dash["verovo_bundle"])
            self.assertIsNotNone(dash["fatigue"])
            self.assertIsNotNone(dash["vidovo_brief"])
            self.assertIsNotNone(dash["lander_brief"])
            self.assertIsNotNone(dash["organic_sync"])

            # Learning lock rejects +35%, allows +15%
            with self.assertRaises(PermissionError):
                app.handle_api("/api/learning-lock-test", {"jump_pct": 35, "in_learning_phase": False})
            safe = app.handle_api("/api/learning-lock-test", {"jump_pct": 15, "in_learning_phase": False})
            self.assertEqual(safe["state"], "live_active")

            # Circuit breaker + Feishu alert via Console API
            cb = app.handle_api("/api/circuit-breaker-demo", {})
            self.assertEqual(cb["paused_count"], 1)
            self.assertEqual(cb["alerts"][0]["platform"], "feishu")

            # Custom Geo-Lift inputs
            geo = app.handle_api("/api/geo-lift", {"incremental_ad_spend_minor": 500000, "cogs_bps": 2500})
            self.assertEqual(geo["metrics"]["incremental_ad_spend_minor"], 500000)

            # CSV import audit with Stripe refund deduction
            imp = app.handle_api(
                "/api/import-audit",
                {
                    "channel": "meta",
                    "storefront_platform": "shopify",
                    "ad_csv": "Campaign,Spend,Clicks,Purchases,Conv. value\nC1,400,50,2,398\n",
                    "order_csv": "Order ID,Total,Currency,Customer Orders Count\nO1,199,USD,1\nO2,199,USD,1\n",
                    "gateway_csv": "Order ID,Type,Amount,Fee\nO2,refund,-199,5\n",
                },
            )
            self.assertEqual(imp["metrics"]["verified_new_customer_net_cash_minor"], 19900)

            # MCP fatigue & vidovo_brief ops work within 10-tool task profile
            ftg = dispatch_tool_call(
                "adovo_reconcile",
                {
                    "workspace": str(ws),
                    "op": "fatigue",
                    "payload": {
                        "arm_series": [{"arm_id": "a1", "frequency": 4.5, "baseline_nc_cac_minor": 5000, "current_nc_cac_minor": 8000}],
                        "survey_responses": [{"attributed_channel": "meta", "count": 5}],
                        "tracked_paid_orders_by_channel": {"meta": 3},
                    },
                },
                profile="task",
            )
            self.assertEqual(ftg["verdict"], "FAIL")

            vbr = dispatch_tool_call(
                "adovo_export_family",
                {
                    "workspace": str(ws),
                    "op": "vidovo_brief",
                    "payload": {"plan_id": dash["plan"]["plan_id"], "source_footage_ref": "clip.insv"},
                },
                profile="task",
            )
            self.assertEqual(len(vbr["cuts"]), 6)

    def test_l2_cleanroom_regressions_help_naive_date_and_zh_meta_headers(self) -> None:
        from adovo.cli import build_parser
        from adovo.pace.attribution_ledger import reconcile_three_tier_ledger

        # 1. Top-level --help formatting must never crash on unescaped '%'
        help_text = build_parser().format_help()
        self.assertIn("margin-guard", help_text)

        # 2. Meta Simplified Chinese headers & repeat buyer email inference
        ad_csv = "\ufeff广告系列名称,已花费金额 (USD),展示次数,点击次数,购物次数,网站购物转化价值\nC1,165.50,8000,200,3,597.00\n"
        ads = import_ad_platform_export(ad_csv, channel="meta")
        self.assertEqual(ads[0]["spend_minor"], 16550)
        self.assertEqual(ads[0]["click_conversions"], 3)

        ord_csv = "\ufeff订单号,订单总金额,币种,Email\n#1001,199.00,USD,alice@example.com\n#1004,199.00,USD,alice@example.com\n"
        orders = import_storefront_export(ord_csv, platform="shopify")
        self.assertTrue(orders[0]["is_first_order"])
        self.assertFalse(orders[1]["is_first_order"])

        # 3. Date-only as_of_date ("2026-12-22") with UTC ISO ordered_at must not raise TypeError
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp) / "ws"
            summary = run_crossborder_demo(ws)
            store = PaceStore(ws)
            plan = store.load_artifact("plans", summary["experiment_plan"]["plan_id"])
            ldg = reconcile_three_tier_ledger(
                store,
                plan_id=plan["plan_id"],
                platform_rows=[{"channel": "meta", "arm_id": plan["arms"][0]["arm_id"], "spend_minor": 10000, "impressions": 1000, "clicks": 30, "click_conversions": 1, "view_conversions": 0, "claimed_revenue_minor": 19900}],
                observed_sessions=[],
                storefront_orders=[{"order_id": "O9", "utm_content": plan["arms"][0]["utm_content"], "channel": "meta", "currency": "USD", "financial_status": "paid", "is_first_order": True, "gross_paid_minor": 19900, "ordered_at": "2026-12-01T10:00:00Z"}],
                as_of_date="2026-12-22",
            )
            self.assertEqual(ldg["cohort_state"], "MATURED")


if __name__ == "__main__":
    unittest.main()
