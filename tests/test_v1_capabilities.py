"""Comprehensive unit tests covering all Adovo v0.2 -> v1.0 capabilities and local web console."""
from __future__ import annotations

import json
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path

from adovo.adapters.importers import import_ad_platform_export, import_storefront_export, render_offline_pack_csv
from adovo.adapters.live_connectors import (
    GoogleAdsClient,
    MetaMarketingClient,
    ShopifyAdminClient,
    StripeClient,
    TikTokAdsClient,
    hash_customer_emails_sha256,
)
from adovo.adapters.live_probe import probe_storefront_url
from adovo.adapters.notifier import dispatch_guard_alert
from adovo.demo import run_crossborder_demo
from adovo.pace.cross_channel import compute_cross_channel_rebalance
from adovo.pace.fatigue_and_survey import evaluate_creative_fatigue_and_survey, export_vidovo_multi_aspect_brief
from adovo.pace.geo_lift import evaluate_geo_holdout_incrementality
from adovo.pace.mandate import CONFIRMATION_PHRASE, create_draft_mandate, issue_signoff_token, sign_mandate_cli_only
from adovo.pace.matrix_sync import (
    evaluate_ovo_internal_margin_guard,
    export_folovo_lander_briefs,
    sync_growovo_organic_loop,
)
from adovo.pace.multi_market import consolidate_multi_market_storefronts
from adovo.pace.proof_exporter import export_family_proof_bundle
from adovo.pace.rbac_approval import record_role_approval
from adovo.store import PaceStore
from adovo.web_console import create_server


class AdovoV1CapabilitiesTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.ws = Path(self.tmp.name)
        self.store = PaceStore(self.ws)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_live_probe_catches_redirect_param_strip_and_shopify_variant_stockout(self) -> None:
        def fake_fetcher(url: str, timeout: float):
            if url.startswith("http://"):
                # Redirect drops fbclid & utm_content!
                return 301, {"location": "https://brand.example.com/products/pro?utm_source=meta"}, "", 45.0
            if url.endswith(".json"):
                body = json.dumps(
                    {
                        "product": {
                            "variants": [
                                {"sku": "PRO-L", "title": "Large", "price": "199.00", "available": False, "inventory_quantity": 0},
                                {"sku": "PRO-M", "title": "Medium", "price": "199.00", "available": True, "inventory_quantity": 12},
                            ]
                        }
                    }
                )
                return 200, {"content-type": "application/json"}, body, 35.0
            html = (
                '<html><head><title>Pro Rangefinder</title><script src="https://cdn.shopify.com/s.js"></script></head>'
                '<body><h1>Pro Rangefinder</h1></body></html>'
            )
            return 200, {"x-shopid": "123"}, html, 80.0

        res = probe_storefront_url(
            "http://brand.example.com/products/pro?utm_source=meta&utm_content=adovo__PR01__p1__a1&fbclid=fb99",
            fetcher=fake_fetcher,
        )
        self.assertEqual("shopify", res["storefront_platform"])
        self.assertEqual("BLOCKED", res["verdict"])
        self.assertIn("fbclid", res["dropped_tracking_params"])
        self.assertIn("utm_content", res["dropped_tracking_params"])
        self.assertFalse(res["storefront_facts"]["sku_availability"]["PRO-L"])
        self.assertTrue(res["storefront_facts"]["sku_availability"]["PRO-M"])

    def test_universal_en_zh_csv_importers_and_bulk_csv_export(self) -> None:
        zh_ads_csv = "广告系列名称,广告名称,搜索字词,已花费金额,展示次数,点击次数,网站购物次数,购物转化价值\n" \
                     "PMax_US,arm_1,apexrange official,$120.50,5000,140,3,$597.00\n"
        ad_rows = import_ad_platform_export(zh_ads_csv, channel="google", default_currency="USD")
        self.assertEqual(1, len(ad_rows))
        self.assertEqual(12050, ad_rows[0]["spend_minor"])
        self.assertEqual(59700, ad_rows[0]["claimed_revenue_minor"])

        zh_orders_csv = "订单号,实付金额,退款金额,付款状态,着陆页,客户下单次数\n" \
                        "ORD-88,199.00,0,paid,https://s.example.com/?utm_source=meta&utm_content=adovo__PR01__p1__a1,1\n"
        orders = import_storefront_export(zh_orders_csv, platform="shoplazza", default_currency="USD")
        self.assertEqual(1, len(orders))
        self.assertEqual("meta", orders[0]["channel"])
        self.assertEqual(19900, orders[0]["gross_paid_minor"])

        csv_out = render_offline_pack_csv(
            {
                "rows": [
                    {
                        "channel": "meta", "campaign_name": "C1", "adset_name": "AS1", "initial_status": "PAUSED",
                        "daily_budget_minor": 15000, "stop_loss_minor": 18000, "currency": "USD", "sku_id": "SKU1",
                        "headline": "H1", "first_3s_script": "S1", "primary_text": "P1", "destination_url": "https://a.com", "utm_content": "u1",
                    }
                ]
            }
        )
        self.assertIn("PAUSED", csv_out)
        self.assertIn("150.00", csv_out)

    def test_live_api_clients_fail_closed_without_creds_and_work_with_injected_https(self) -> None:
        with self.assertRaises(PermissionError):
            MetaMarketingClient(ad_account_id="123", access_token="")
        with self.assertRaises(PermissionError):
            GoogleAdsClient(customer_id="123", developer_token="", access_token="")
        with self.assertRaises(PermissionError):
            TikTokAdsClient(advertiser_id="123", access_token="")
        with self.assertRaises(PermissionError):
            ShopifyAdminClient(shop_domain="x.myshopify.com", access_token="")
        with self.assertRaises(PermissionError):
            StripeClient(api_key="")

        calls = []

        def fake_https(method, url, headers, body, timeout):
            calls.append((method, url))
            if "adsets" in url and method == "POST":
                return 200, json.dumps({"id": "meta_adset_77"})
            if "meta_adset_77" in url and method == "GET":
                return 200, json.dumps({"id": "meta_adset_77", "status": "PAUSED", "daily_budget": 15000, "destination_url": "https://x.com", "excluded_customers_sha256": "abc"})
            if "googleads.googleapis.com" in url:
                return 200, json.dumps({"results": [{"resourceName": "customers/1/campaigns/9"}]})
            if "business-api.tiktok.com" in url:
                return 200, json.dumps({"code": 0, "data": {"adgroup_id": "tt_99"}})
            if "myshopify.com" in url:
                return 200, json.dumps({"orders": [{"id": "SHP-1"}]})
            if "api.stripe.com" in url:
                return 200, json.dumps({"data": []})
            return 200, json.dumps({"ok": True})

        meta = MetaMarketingClient(ad_account_id="999", access_token="tok", transport=fake_https)
        created = meta.create_paused_adset(
            claim_key="ck1234567890",
            spec={"campaign_name": "C", "arm_id": "a1", "daily_budget_minor": 15000, "destination_url": "https://x.com", "excluded_customers_sha256": "abc"},
        )
        self.assertEqual("meta_adset_77", created["remote_id"])
        self.assertEqual("PAUSED", meta.readback_adset("meta_adset_77")["status"])
        self.assertEqual(2, len(hash_customer_emails_sha256(["A@b.com", "a@b.com ", "c@d.com"])))

        gads = GoogleAdsClient(customer_id="123-456", developer_token="d", access_token="t", transport=fake_https)
        self.assertIn("campaigns/9", gads.create_paused_adset(claim_key="ck1234567890", spec={"campaign_name": "C", "arm_id": "a1", "daily_budget_minor": 10000, "destination_url": "https://x.com"})["remote_id"])
        tt = TikTokAdsClient(advertiser_id="55", access_token="t", transport=fake_https)
        self.assertEqual("tt_99", tt.create_paused_adset(claim_key="ck1234567890", spec={"campaign_name": "C", "arm_id": "a1", "daily_budget_minor": 10000, "destination_url": "https://x.com"})["remote_id"])
        self.assertEqual(1, len(ShopifyAdminClient(shop_domain="x.myshopify.com", access_token="t", transport=fake_https).fetch_orders()))
        self.assertIn("disputes", StripeClient(api_key="sk_test", transport=fake_https).fetch_disputes_and_refunds())

    def test_cross_channel_rebalance_multi_market_fx_and_geo_lift(self) -> None:
        draft = create_draft_mandate(
            self.store,
            brand_name="GlobalDTC",
            storefront_platform="shopify",
            storefront_domain="g.example.com",
            currency="USD",
            channels=[{"channel": "meta", "account_id": "m1"}, {"channel": "google", "account_id": "g1"}, {"channel": "tiktok", "account_id": "t1"}],
            daily_account_cap_minor=60000,
            arm_stop_loss_minor=15000,
            target_nc_cac_minor=6000,
            min_poas_x100=130,
            max_scale_step_pct=20,
        )
        tok = issue_signoff_token(self.store, draft["mandate_id"])
        sign_mandate_cli_only(self.store, draft["mandate_id"], signed_by="roy", token_nonce=tok["nonce"], confirmation_phrase=CONFIRMATION_PHRASE)

        rebal = compute_cross_channel_rebalance(
            self.store,
            channel_performance=[
                {"channel": "meta", "current_daily_minor": 20000, "period_spend_minor": 100000, "period_gross_profit_minor": 200000, "period_new_customers": 20, "in_learning_phase": False},
                {"channel": "google", "current_daily_minor": 20000, "period_spend_minor": 100000, "period_gross_profit_minor": 80000, "period_new_customers": 10, "in_learning_phase": False},
                {"channel": "tiktok", "current_daily_minor": 10000, "period_spend_minor": 50000, "period_gross_profit_minor": 90000, "period_new_customers": 10, "in_learning_phase": True},
            ],
        )
        by_ch = {p["channel"]: p for p in rebal["proposals"]}
        self.assertEqual("TRIM_BLEEDING_CHANNEL", by_ch["google"]["action"])
        self.assertEqual("SCALE_PROFITABLE_CHANNEL", by_ch["meta"]["action"])
        self.assertLessEqual(by_ch["meta"]["proposed_daily_minor"], 24000)  # <= +20%
        self.assertEqual("HOLD_LEARNING_PHASE", by_ch["tiktok"]["action"])

        # Multi-market refuses missing FX rate
        with self.assertRaises(ValueError):
            consolidate_multi_market_storefronts(
                self.store, reporting_currency="USD", fx_effective_date="2026-12-21", fx_rates_to_reporting={},
                markets=[{"market": "UK", "currency": "GBP", "ad_spend_minor": 10000, "net_revenue_minor": 30000, "gross_profit_minor": 15000, "verified_new_customers": 5}],
            )
        fx = consolidate_multi_market_storefronts(
            self.store, reporting_currency="USD", fx_effective_date="2026-12-21", fx_rates_to_reporting={"GBP": 1.25},
            markets=[
                {"market": "US", "currency": "USD", "ad_spend_minor": 10000, "net_revenue_minor": 30000, "gross_profit_minor": 15000, "verified_new_customers": 5},
                {"market": "UK", "currency": "GBP", "ad_spend_minor": 10000, "net_revenue_minor": 30000, "gross_profit_minor": 15000, "verified_new_customers": 5},
            ],
        )
        self.assertEqual(22500, fx["consolidated"]["total_ad_spend_minor"])

        # Geo-Lift significant positive lift -> PASS
        geo = evaluate_geo_holdout_incrementality(
            self.store,
            experiment_name="US_Holdout",
            channel="meta",
            currency="USD",
            incremental_ad_spend_minor=500000,
            cogs_bps=3000,
            treatment_regions=[
                {"region": "CA", "pre_net_revenue_minor": 1000000, "post_net_revenue_minor": 1600000},
                {"region": "TX", "pre_net_revenue_minor": 800000, "post_net_revenue_minor": 1380000},
                {"region": "FL", "pre_net_revenue_minor": 700000, "post_net_revenue_minor": 1270000},
            ],
            holdout_regions=[
                {"region": "OH", "pre_net_revenue_minor": 600000, "post_net_revenue_minor": 610000},
                {"region": "MI", "pre_net_revenue_minor": 550000, "post_net_revenue_minor": 565000},
                {"region": "IL", "pre_net_revenue_minor": 750000, "post_net_revenue_minor": 760000},
            ],
        )
        self.assertEqual("PASS", geo["verdict"])
        self.assertGreater(geo["metrics"]["incremental_roas"], 2.5)

    def test_rbac_margin_guard_notifier_and_interactive_web_console(self) -> None:
        # RBAC blocks auditor from approving rebalance, allows finance
        with self.assertRaises(PermissionError):
            record_role_approval(self.store, actor="ext_auditor", role="auditor", action="approve_rebalance", target_artifact_id="r1")
        ok = record_role_approval(self.store, actor="cfo", role="finance", action="approve_rebalance", target_artifact_id="r1")
        self.assertEqual("finance", ok["role"])

        # OVO 70% Margin Guard flags agency drift
        bad_margin = evaluate_ovo_internal_margin_guard(
            self.store, client_name="HeavyClient", currency="USD",
            monthly_subscription_minor=250000, model_and_render_cost_minor=30000, weekly_human_hours=8.0, repeated_manual_tasks=4,
        )
        self.assertEqual("FAIL", bad_margin["verdict"])
        self.assertLess(bad_margin["gross_margin_pct"], 70.0)

        # Notifier delivers via injected HTTPS sender & blocks http://
        with self.assertRaises(PermissionError):
            dispatch_guard_alert(self.store, resolution={"arm_id": "a1"}, platform="feishu", webhook_url="http://insecure.local")
        alt = dispatch_guard_alert(
            self.store, resolution={"arm_id": "a1", "remote_id": "r1", "reasons": ["sku_out_of_stock"], "action_taken": "PAUSED"},
            platform="slack", webhook_url="https://hooks.slack.example/abc", sender=lambda u, b: 200,
        )
        self.assertEqual("DELIVERED", alt["delivery_status"])

        # End-to-end Web Console HTTP smoke test on ephemeral port
        server, _app = create_server(host="127.0.0.1", port=0, workspace=self.ws / "web_ws", preload_demo=True)
        port = server.server_address[1]
        th = threading.Thread(target=server.serve_forever, daemon=True)
        th.start()
        try:
            with urllib.request.urlopen("http://127.0.0.1:%d/api/dashboard" % port, timeout=5) as resp:
                dash = json.loads(resp.read().decode("utf-8"))
                from adovo import __version__

                self.assertEqual(__version__, dash["version"])
                self.assertTrue(dash["event_chain"]["valid"])
                self.assertEqual("PASS", dash["geo_lift"]["verdict"])
            with urllib.request.urlopen("http://127.0.0.1:%d/checkup" % port, timeout=5) as resp:
                self.assertEqual(200, resp.status)
            with urllib.request.urlopen("http://127.0.0.1:%d/report.html" % port, timeout=5) as resp:
                html_text = resp.read().decode("utf-8")
                self.assertIn("ApexRange Global", html_text)
            req = urllib.request.Request(
                "http://127.0.0.1:%d/api/simulate-stockout-block" % port,
                data=b"{}",
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=5) as resp:
                mm = json.loads(resp.read().decode("utf-8"))
                self.assertEqual("BLOCKED", mm["verdict"])
        finally:
            server.shutdown()
            server.server_close()

    def test_full_v1_demo_and_proof_bundle_structure(self) -> None:
        summary = run_crossborder_demo(self.ws / "full_demo")
        self.assertEqual("PASS", summary["geo_lift"]["verdict"])
        self.assertEqual("PASS", summary["margin_guard"]["verdict"])
        self.assertTrue(Path(summary["executive_report_html"]).is_file())
        proof_dir = Path(summary["proof_bundle_dir"])
        self.assertTrue((proof_dir / "proof.json").is_file())
        self.assertTrue((proof_dir / "checks.json").is_file())
        self.assertTrue((proof_dir / "replay-manifest.json").is_file())


if __name__ == "__main__":
    unittest.main()
