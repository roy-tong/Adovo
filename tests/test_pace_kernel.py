"""Unit and adversarial tests for Adovo PACE deterministic kernel."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from adovo.adapters.ads_channels import (
    LoopbackAdPlatformAdapter,
    export_offline_execution_pack,
    parse_ad_channel_csv,
)
from adovo.adapters.storefront_reconcile import normalize_storefront_orders
from adovo.pace.angle_projection import (
    project_from_askovo_reasoning,
    sync_upstream_invalidation,
)
from adovo.pace.attribution_ledger import reconcile_three_tier_ledger
from adovo.pace.experiment_ir import compile_experiment_plan
from adovo.pace.family_bridge import (
    export_diagnostic_feedback,
    export_verovo_economics_bundle,
    project_family_task_surfaces,
)
from adovo.pace.mandate import (
    CONFIRMATION_PHRASE,
    create_draft_mandate,
    issue_signoff_token,
    require_active_signed_mandate,
    sign_mandate_cli_only,
    submit_mandate_approval_request,
)
from adovo.pace.message_match import check_experiment_message_match
from adovo.pace.mutation_gateway import (
    adjust_budget_with_learning_lock,
    recover_indeterminate_mutation,
    run_circuit_breaker_tick,
    stage_experiment_paused,
)
from adovo.pace.signal_audit import run_signal_audit
from adovo.schemas import assert_same_currency, require_minor_int
from adovo.store import PaceStore
from tests.approval_testkit import approve_mandate


class PaceKernelTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.ws = Path(self.tmp.name)
        self.store = PaceStore(self.ws)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _create_signed_mandate(self, *, exclusion_hash: str = "abc123hash") -> dict:
        draft = create_draft_mandate(
            self.store,
            brand_name="TestBrand",
            storefront_platform="shopify",
            storefront_domain="shop.example.com",
            currency="USD",
            channels=[{"channel": "meta", "account_id": "act_1"}, {"channel": "google", "account_id": "g_1"}],
            daily_account_cap_minor=50000,
            arm_stop_loss_minor=15000,
            target_nc_cac_minor=5000,
            min_poas_x100=120,
            exclude_existing_customers_sha256=exclusion_hash,
            banned_claims=["magic cure"],
        )
        return approve_mandate(self.store, draft)

    def _write_reasoning(self, status_2: str = "validated") -> Path:
        p = self.ws / "product-reasoning.json"
        doc = {
            "chains": [
                {
                    "chain_id": "PR01",
                    "status": "validated",
                    "scene": {"trigger": "Cross-border travel packing"},
                    "user": {"role": "Frequent flyer"},
                    "pain": {
                        "id": "pain_zipper_burst",
                        "statement": "Cheap luggage zippers burst under compression",
                        "evidence_ids": ["EV-1"],
                        "evidence_grade": "E2",
                    },
                    "need": {"desired_outcome": "YKK double coil burst-proof zipper", "backed_claims": ["200lb"]},
                },
                {
                    "chain_id": "PR02",
                    "status": status_2,
                    "scene": {"trigger": "Airport overhead bin check"},
                    "user": {"role": "Business traveler"},
                    "pain": {
                        "id": "pain_oversize_fee",
                        "statement": "Soft bags bulge and trigger $75 gate-check oversize fees",
                        "evidence_ids": ["EV-2"],
                        "evidence_grade": "E2",
                    },
                    "need": {"desired_outcome": "Rigid frame guaranteed carry-on sizer fit", "backed_claims": ["22x14x9"]},
                },
            ]
        }
        p.write_text(json.dumps(doc), encoding="utf-8")
        return p

    def test_money_integer_and_currency_guards(self) -> None:
        with self.assertRaises(ValueError):
            require_minor_int(19.99, "amount_minor")
        with self.assertRaises(ValueError):
            require_minor_int(True, "amount_minor")
        with self.assertRaises(ValueError):
            require_minor_int(-10, "amount_minor")
        with self.assertRaises(ValueError):
            assert_same_currency(["USD", "EUR"], "mixed_test")
        self.assertEqual("USD", assert_same_currency(["usd", "USD"]))

    def test_mandate_forbids_mcp_self_signing_and_detects_tampering(self) -> None:
        draft = create_draft_mandate(
            self.store,
            brand_name="TestBrand",
            storefront_platform="shopify",
            storefront_domain="shop.example.com",
            currency="USD",
            channels=[{"channel": "meta", "account_id": "act_1"}],
            daily_account_cap_minor=20000,
            arm_stop_loss_minor=10000,
            target_nc_cac_minor=4000,
        )
        req = submit_mandate_approval_request(self.store, draft["mandate_id"])
        with self.assertRaises(PermissionError):
            sign_mandate_cli_only(
                self.store, draft["mandate_id"], signed_by="agent",
                token_nonce="any", confirmation_phrase=CONFIRMATION_PHRASE, via_mcp=True,
            )
        # Even non-MCP self-sign without an authority receipt is refused.
        with self.assertRaises(PermissionError):
            sign_mandate_cli_only(
                self.store, draft["mandate_id"], signed_by="agent",
                token_nonce="any", confirmation_phrase=CONFIRMATION_PHRASE,
            )
        signed = approve_mandate(self.store, draft)
        self.assertEqual("HUMAN_SIGNED", signed["status"])
        self.assertEqual("independent_approval_authority", signed["signature"]["method"])

        # Tamper with daily_account_cap_minor on disk
        path = self.store.root / "mandates" / ("%s.json" % signed["mandate_id"])
        tampered = json.loads(path.read_text(encoding="utf-8"))
        tampered["budget_guards"]["daily_account_cap_minor"] = 9999999
        path.write_text(json.dumps(tampered), encoding="utf-8")
        with self.assertRaises(PermissionError):
            require_active_signed_mandate(self.store, signed["mandate_id"])

    def test_event_ledger_detects_hash_chain_tampering(self) -> None:
        self._create_signed_mandate()
        self.assertTrue(self.store.verify_event_chain()["valid"])
        lines = self.store.events_file.read_text(encoding="utf-8").splitlines()
        rec = json.loads(lines[0])
        rec["actor"] = "attacker"
        lines[0] = json.dumps(rec)
        self.store.events_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
        check = self.store.verify_event_chain()
        self.assertFalse(check["valid"])
        self.assertTrue(any("tamper" in e for e in check["errors"]))

    def test_signal_audit_catches_paypal_drop_capi_double_count_and_refund_inflation(self) -> None:
        orders = normalize_storefront_orders(
            [
                {
                    "id": "101",
                    "landing_site": "https://shop.example.com/p?utm_source=meta&utm_content=a1&fbclid=f1",
                    "customer": {"orders_count": 1},
                    "total_price": "150.00",
                },
                {
                    "id": "102",
                    "landing_site": "https://shop.example.com/p?utm_source=google&gclid=g1",
                    "customer": {"orders_count": 4},  # Repeat customer!
                    "total_price": "150.00",
                },
                {
                    "id": "103",
                    "landing_site": "https://shop.example.com/p?utm_source=meta&fbclid=f2",
                    "customer": {"orders_count": 1},
                    "total_price": "150.00",
                },
            ],
            platform="shopline",
            default_currency="USD",
            gateway_settlements={"103": {"refunded_minor": 15000}},  # Full refund via PayPal/Stripe
        )
        csv_rows = parse_ad_channel_csv(
            "campaign_name,search_term,spend,impressions,clicks,click_conversions,view_conversions,claimed_revenue\n"
            "Meta_Prospecting,,100.00,10000,200,2,3,750.00\n"
            "Google_PMax,testbrand official,50.00,2000,120,1,0,150.00\n",
            channel="meta",
            currency="USD",
        )
        report = run_signal_audit(
            self.store,
            currency="USD",
            brand_terms=["testbrand"],
            url_traces=[
                {
                    "ad_id": "ad_1",
                    "spend_minor": 4000,
                    "entry_url": "https://shop.example.com/p?utm_source=meta&utm_medium=paid&utm_campaign=c&utm_content=u&fbclid=1",
                    "final_checkout_url": "https://shop.example.com/checkout/thank_you",
                }
            ],
            capi_events=[
                {"event_name": "Purchase", "source": "browser", "order_id": "101", "event_id": ""},
                {"event_name": "Purchase", "source": "server", "order_id": "101", "event_id": ""},
            ],
            ad_rows=csv_rows,
            storefront_orders=orders,
        )
        self.assertEqual("FAIL", report["verdict"])
        finding_ids = {f["id"] for f in report["findings"]}
        self.assertIn("SIG-01-REDIRECT-PARAM-DROP", finding_ids)
        self.assertIn("SIG-02-CAPI-DOUBLE-COUNT", finding_ids)
        self.assertIn("SIG-03-BRAND-CANNIBALIZATION", finding_ids)
        # Only order 101 is a net non-refunded first-order new customer ($150.00 = 15000 minor)
        self.assertEqual(1, report["metrics"]["verified_new_customers"])
        self.assertEqual(15000, report["metrics"]["verified_new_customer_net_cash_minor"])
        self.assertEqual(15000, report["metrics"]["refund_and_chargeback_minor"])

    def test_upstream_invalidation_propagates_stale_to_unlaunched_plans(self) -> None:
        self._create_signed_mandate()
        r_path = self._write_reasoning(status_2="validated")
        proj = project_from_askovo_reasoning(self.store, r_path)
        plan = compile_experiment_plan(
            self.store,
            projection_id=proj["projection_id"],
            channel="meta",
            campaign_name="Luggage_Test",
            arms=[
                {
                    "arm_id": "a1",
                    "pain_node_id": "pain_oversize_fee",
                    "proof_mechanism": "defect_comparison",
                    "creative_format": "video_9x16",
                    "hook_headline": "Never pay a gate check bag fee again",
                    "first_3s_script": "Airport sizer metal cage drop test",
                    "primary_copy": "Rigid frame fits 22x14x9 overhead bins.",
                    "landing_url": "https://shop.example.com/carryon",
                    "daily_budget_minor": 10000,
                }
            ],
        )
        self.assertEqual("READY", plan["status"])

        # Now invalidate PR02 in Askovo product-reasoning.json
        self._write_reasoning(status_2="hypothesis_invalidated")
        sync_res = sync_upstream_invalidation(self.store, proj["projection_id"], r_path)
        self.assertTrue(sync_res["changed"])
        self.assertIn("pain_oversize_fee", sync_res["invalidated_pain_ids"])
        self.assertIn(plan["plan_id"], sync_res["impacted_plans"])
        reloaded = self.store.load_artifact("plans", plan["plan_id"])
        self.assertEqual("STALE_UPSTREAM", reloaded["status"])

    def test_experiment_ir_rejects_andromeda_duplicate_collapse(self) -> None:
        self._create_signed_mandate()
        proj = project_from_askovo_reasoning(self.store, self._write_reasoning())
        plan = compile_experiment_plan(
            self.store,
            projection_id=proj["projection_id"],
            channel="meta",
            campaign_name="Collapse_Test",
            arms=[
                {
                    "arm_id": "a1",
                    "pain_node_id": "pain_zipper_burst",
                    "proof_mechanism": "defect_comparison",
                    "creative_format": "video_9x16",
                    "hook_headline": "Cheap luggage zippers burst under heavy packing compression",
                    "first_3s_script": "200lb pull test on YKK double coil zipper",
                    "primary_copy": "Built for cross-border flyers.",
                    "landing_url": "https://shop.example.com/bag",
                    "daily_budget_minor": 10000,
                },
                {
                    "arm_id": "a2",
                    "pain_node_id": "pain_zipper_burst",
                    "proof_mechanism": "unboxing_ugc_demo",
                    "creative_format": "static_1x1",
                    "hook_headline": "Cheap luggage zippers burst under heavy packing compression!",
                    "first_3s_script": "200lb pull test on YKK double coil zipper.",
                    "primary_copy": "Built for cross-border flyers.",
                    "landing_url": "https://shop.example.com/bag",
                    "daily_budget_minor": 10000,
                },
            ],
        )
        self.assertEqual("REJECTED", plan["status"])
        self.assertEqual("FAIL", plan["verdict"])

    def test_message_match_blocks_out_of_stock_sku_and_unproven_numbers(self) -> None:
        self._create_signed_mandate()
        proj = project_from_askovo_reasoning(self.store, self._write_reasoning())
        plan = compile_experiment_plan(
            self.store,
            projection_id=proj["projection_id"],
            channel="meta",
            campaign_name="Stockout_Test",
            arms=[
                {
                    "arm_id": "a1",
                    "pain_node_id": "pain_zipper_burst",
                    "proof_mechanism": "defect_comparison",
                    "creative_format": "video_9x16",
                    "hook_headline": "300% stronger YKK double coil burst-proof zipper",
                    "first_3s_script": "Compression pull demo",
                    "primary_copy": "Are you suffering from broken bags?",
                    "offer_price_minor": 24900,
                    "sku_id": "BAG-BLK",
                    "landing_url": "https://shop.example.com/bag",
                    "daily_budget_minor": 10000,
                }
            ],
        )
        oos_html = """
        <html><body>
          <h1>YKK Double Coil Burst-Proof Zipper Carry-On</h1>
          <script type="application/ld+json">
          {"@type":"Product","sku":"BAG-BLK","offers":{"price":"279.00","priceCurrency":"USD","availability":"https://schema.org/OutOfStock"}}
          </script>
        </body></html>
        """
        mm = check_experiment_message_match(
            self.store,
            plan_id=plan["plan_id"],
            page_snapshots={"a1": {"http_status": 200, "html": oos_html, "final_url": plan["arms"][0]["tagged_url"]}},
        )
        self.assertEqual("BLOCKED", mm["verdict"])
        codes = {f["id"] for f in mm["arms"][0]["findings"]}
        self.assertTrue(any("MM-STOCKOUT" in c for c in codes))
        self.assertTrue(any("MM-PRICE-MISMATCH" in c for c in codes))
        self.assertTrue(any("MM-POLICY" in c for c in codes))
        self.assertTrue(any("MM-UNPROVEN-NUMBER" in c for c in codes))

    def test_mutation_gateway_idempotency_timeout_recovery_learning_lock_and_circuit_breaker(self) -> None:
        self._create_signed_mandate()
        proj = project_from_askovo_reasoning(self.store, self._write_reasoning())
        plan = compile_experiment_plan(
            self.store,
            projection_id=proj["projection_id"],
            channel="meta",
            campaign_name="Gateway_Test",
            arms=[
                {
                    "arm_id": "a1",
                    "pain_node_id": "pain_zipper_burst",
                    "proof_mechanism": "defect_comparison",
                    "creative_format": "video_9x16",
                    "hook_headline": "200lb burst-proof YKK double coil zipper",
                    "first_3s_script": "Luggage zipper stress rig",
                    "primary_copy": "No more burst zippers on international trips.",
                    "offer_price_minor": 24900,
                    "sku_id": "BAG-BLK",
                    "landing_url": "https://shop.example.com/bag",
                    "daily_budget_minor": 10000,
                }
            ],
        )
        ok_html = """
        <html><body>
          <h1>YKK Double Coil Burst-Proof Zipper Luggage</h1>
          <script type="application/ld+json">
          {"@type":"Product","sku":"BAG-BLK","offers":{"price":"249.00","priceCurrency":"USD","availability":"https://schema.org/InStock"}}
          </script>
        </body></html>
        """
        mm = check_experiment_message_match(
            self.store,
            plan_id=plan["plan_id"],
            page_snapshots={"a1": {"http_status": 200, "html": ok_html, "final_url": plan["arms"][0]["tagged_url"]}},
        )
        self.assertEqual("PASS", mm["verdict"])

        # Simulate network timeout after remote creation -> indeterminate -> recover without duplicate!
        adapter = LoopbackAdPlatformAdapter(simulate_timeout_once=True)
        res1 = stage_experiment_paused(self.store, plan_id=plan["plan_id"], match_id=mm["match_id"], adapter=adapter)
        claim_key = res1["receipts"][0]["claim_key"]
        self.assertEqual("indeterminate", res1["receipts"][0]["state"])

        # Blind retry while indeterminate must raise
        with self.assertRaises(RuntimeError):
            stage_experiment_paused(self.store, plan_id=plan["plan_id"], match_id=mm["match_id"], adapter=adapter)

        recovered = recover_indeterminate_mutation(self.store, claim_key, adapter)
        self.assertEqual("readback_verified", recovered["state"])
        self.assertEqual(1, len(adapter._by_remote_id))

        # Idempotent re-run returns exact same receipt without creating a second ad set
        res2 = stage_experiment_paused(self.store, plan_id=plan["plan_id"], match_id=mm["match_id"], adapter=adapter)
        self.assertEqual(recovered["remote_id"], res2["receipts"][0]["remote_id"])
        self.assertEqual(1, len(adapter._by_remote_id))

        # Learning-phase lock blocks >20% jump or any jump during active learning
        with self.assertRaises(PermissionError):
            adjust_budget_with_learning_lock(
                self.store, claim_key=claim_key, new_daily_budget_minor=11500, in_learning_phase=True, adapter=adapter
            )
        with self.assertRaises(PermissionError):
            adjust_budget_with_learning_lock(
                self.store, claim_key=claim_key, new_daily_budget_minor=15000, in_learning_phase=False, adapter=adapter
            )
        scaled = adjust_budget_with_learning_lock(
            self.store, claim_key=claim_key, new_daily_budget_minor=12000, in_learning_phase=False, adapter=adapter
        )
        self.assertEqual(12000, scaled["desired_spec"]["daily_budget_minor"])

        # Offline pack export works
        pack = export_offline_execution_pack(self.store, plan_id=plan["plan_id"])
        self.assertEqual(1, len(pack["rows"]))

        # Circuit breaker pauses live ad set on SKU stockout
        cb = run_circuit_breaker_tick(
            self.store,
            live_telemetry={"a1": {"spend_minor": 4000, "verified_orders": 1, "sku_in_stock": False}},
            adapter=adapter,
        )
        self.assertEqual(1, cb["paused_count"])
        self.assertIn("storefront_sku_out_of_stock", cb["resolutions"][0]["reasons"])

    def test_three_tier_attribution_and_family_verovo_askovo_exports(self) -> None:
        self._create_signed_mandate()
        proj = project_from_askovo_reasoning(self.store, self._write_reasoning())
        plan = compile_experiment_plan(
            self.store,
            projection_id=proj["projection_id"],
            channel="meta",
            campaign_name="Reconcile_Test",
            arms=[
                {
                    "arm_id": "a_win",
                    "pain_node_id": "pain_zipper_burst",
                    "proof_mechanism": "defect_comparison",
                    "creative_format": "video_9x16",
                    "hook_headline": "200lb burst-proof YKK zipper",
                    "first_3s_script": "Zipper pull test",
                    "primary_copy": "Built tough.",
                    "landing_url": "https://shop.example.com/bag",
                    "daily_budget_minor": 10000,
                },
                {
                    "arm_id": "a_lander_leak",
                    "pain_node_id": "pain_oversize_fee",
                    "proof_mechanism": "founder_walkthrough",
                    "creative_format": "static_1x1",
                    "hook_headline": "Guaranteed 22x14x9 overhead sizer fit",
                    "first_3s_script": "Gate sizer box demo",
                    "primary_copy": "Skip gate check fees.",
                    "landing_url": "https://shop.example.com/sizer",
                    "daily_budget_minor": 10000,
                },
            ],
        )
        orders = normalize_storefront_orders(
            [
                {
                    "order_id": "O-1",
                    "utm_content": plan["arms"][0]["utm_content"],
                    "utm_source": "meta",
                    "customer": {"orders_count": 1},
                    "financial_status": "paid",
                    "gross_paid_minor": 25000,
                    "ordered_at": "2026-12-01T00:00:00Z",
                },
                {
                    "order_id": "O-2",
                    "utm_content": plan["arms"][0]["utm_content"],
                    "utm_source": "meta",
                    "customer": {"orders_count": 1},
                    "financial_status": "paid",
                    "gross_paid_minor": 25000,
                    "ordered_at": "2026-12-01T00:00:00Z",
                },
            ],
            platform="shopify",
            default_currency="USD",
        )
        ledger = reconcile_three_tier_ledger(
            self.store,
            plan_id=plan["plan_id"],
            platform_rows=[
                {"channel": "meta", "arm_id": "a_win", "spend_minor": 8000, "impressions": 5000, "clicks": 150, "click_conversions": 3, "claimed_revenue_minor": 75000},
                {"channel": "meta", "arm_id": "a_lander_leak", "spend_minor": 8000, "impressions": 5000, "clicks": 140, "click_conversions": 0, "claimed_revenue_minor": 0},
            ],
            observed_sessions=[
                {"utm_content": plan["arms"][0]["utm_content"], "sessions": 140, "add_to_cart": 20, "initiated_checkout": 6},
                {"utm_content": plan["arms"][1]["utm_content"], "sessions": 130, "add_to_cart": 1, "initiated_checkout": 0},
            ],
            storefront_orders=orders,
            as_of_date="2026-12-20T00:00:00Z",
        )
        self.assertEqual("MATURED", ledger["cohort_state"])
        self.assertEqual(2, ledger["summary"]["total_verified_new_customers"])

        verovo = export_verovo_economics_bundle(
            self.store, ledger_id=ledger["ledger_id"], task_id="t1", run_id="r1", model_tokens=5000, human_review_minutes=12.0
        )
        self.assertFalse(verovo["execution_usage"]["financialized"])
        self.assertEqual("ovo.execution-usage/1", verovo["execution_usage"]["schema"])

        fb = export_diagnostic_feedback(self.store, ledger_id=ledger["ledger_id"])
        by_arm = {s["arm_id"]: s["classification"] for s in fb["signals"]}
        self.assertEqual("SCALE_WINNER", by_arm["a_win"])
        self.assertEqual("STOREFRONT_CHECKOUT_BOTTLENECK", by_arm["a_lander_leak"])

        surfaces = project_family_task_surfaces(self.store, task_id="t1")
        self.assertEqual("completed", surfaces["task_result"]["status"])


if __name__ == "__main__":
    unittest.main()
