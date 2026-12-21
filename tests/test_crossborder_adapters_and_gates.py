"""Extended cross-border storefront, CJK anti-collapse, readback-drift, and CLI subcommand tests."""
from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from adovo.adapters.ads_channels import LoopbackAdPlatformAdapter
from adovo.adapters.storefront_reconcile import normalize_storefront_orders
from adovo.cli import main as cli_main
from adovo.pace.angle_projection import project_from_askovo_reasoning
from adovo.pace.attribution_ledger import reconcile_three_tier_ledger
from adovo.pace.experiment_ir import bilingual_shingle_set, compile_experiment_plan, jaccard_similarity
from adovo.pace.family_bridge import export_diagnostic_feedback
from adovo.pace.mandate import CONFIRMATION_PHRASE, create_draft_mandate, issue_signoff_token, sign_mandate_cli_only
from adovo.pace.message_match import check_experiment_message_match
from adovo.pace.mutation_gateway import stage_experiment_paused
from adovo.store import PaceStore
from adovo.verdicts import CANONICAL_VERDICTS, CHECK_TO_CANONICAL, CHECK_VERDICTS, aggregate_checks


class CrossBorderAdaptersAndGatesTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.ws = Path(self.tmp.name)
        self.store = PaceStore(self.ws)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _sign_mandate(self, *, exclusion: str = "cust_excl_sha256") -> dict:
        draft = create_draft_mandate(
            self.store,
            brand_name="ShoplazzaBrand",
            storefront_platform="shoplazza",
            storefront_domain="global.example.com",
            currency="USD",
            channels=[
                {"channel": "meta", "account_id": "act_10"},
                {"channel": "google", "account_id": "g_10"},
                {"channel": "tiktok", "account_id": "tt_10"},
            ],
            daily_account_cap_minor=80000,
            arm_stop_loss_minor=20000,
            target_nc_cac_minor=5000,
            min_poas_x100=140,
            maturation_window_days=14,
            exclude_existing_customers_sha256=exclusion,
        )
        tok = issue_signoff_token(self.store, draft["mandate_id"])
        return sign_mandate_cli_only(
            self.store,
            draft["mandate_id"],
            signed_by="founder",
            token_nonce=tok["nonce"],
            confirmation_phrase=CONFIRMATION_PHRASE,
        )

    def _seed_projection(self) -> dict:
        p = self.ws / "reasoning.json"
        p.write_text(
            json.dumps(
                {
                    "chains": {
                        "PR01": {
                            "status": "validated",
                            "scene": {"trigger": "跨境露营夜间供电"},
                            "user": {"role": "海外房车露营买家"},
                            "pain": {
                                "id": "pain_noisy_generator",
                                "statement": "传统燃油发电机噪音大且有尾气无法在帐篷边使用",
                                "evidence_ids": ["EV-CN-01"],
                                "evidence_grade": "E2",
                            },
                            "need": {"desired_outcome": "静音磷酸铁锂户外电源快速补电", "backed_claims": ["45dB"]},
                        }
                    }
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        return project_from_askovo_reasoning(self.store, p)

    def test_verdict_vocabulary_stays_strictly_canonical(self) -> None:
        for check_word, mapped in CHECK_TO_CANONICAL.items():
            self.assertIn(check_word, CHECK_VERDICTS)
            self.assertIn(mapped, CANONICAL_VERDICTS)
        self.assertEqual("BLOCKED", aggregate_checks(blocked=1, errors=2, warnings=3))
        self.assertEqual("FAIL", aggregate_checks(errors=1, unchecked=2, warnings=3))
        self.assertEqual("EXPIRED", aggregate_checks(expired=1, unchecked=1))
        self.assertEqual("UNPROVEN", aggregate_checks(unchecked=1, warnings=4))
        self.assertEqual("PASS_WITH_GAP", aggregate_checks(warnings=1))
        self.assertEqual("PASS", aggregate_checks())

    def test_cjk_bigram_similarity_catches_chinese_cosmetic_rewrites(self) -> None:
        s1 = "传统燃油发电机噪音太大，露营帐篷根本睡不着觉"
        s2 = "传统燃油发电机噪音很大！露营帐篷里根本睡不着觉"
        self.assertGreater(len(bilingual_shingle_set(s1)), 10)
        self.assertGreater(jaccard_similarity(s1, s2), 0.65)

        self._sign_mandate()
        proj = self._seed_projection()
        plan = compile_experiment_plan(
            self.store,
            projection_id=proj["projection_id"],
            channel="tiktok",
            campaign_name="CJK_Collapse",
            arms=[
                {
                    "arm_id": "c1",
                    "pain_node_id": "pain_noisy_generator",
                    "proof_mechanism": "defect_comparison",
                    "creative_format": "video_9x16",
                    "hook_headline": s1,
                    "first_3s_script": "分贝仪实测静音户外电源 45dB",
                    "primary_copy": "磷酸铁锂安全电芯",
                    "landing_url": "https://global.example.com/power",
                    "daily_budget_minor": 10000,
                },
                {
                    "arm_id": "c2",
                    "pain_node_id": "pain_noisy_generator",
                    "proof_mechanism": "unboxing_ugc_demo",
                    "creative_format": "static_1x1",
                    "hook_headline": s2,
                    "first_3s_script": "分贝仪实测静音户外电源 45dB！",
                    "primary_copy": "磷酸铁锂安全电芯。",
                    "landing_url": "https://global.example.com/power",
                    "daily_budget_minor": 10000,
                },
            ],
        )
        self.assertEqual("REJECTED", plan["status"])

    def test_storefront_normalizer_handles_shoplazza_woocommerce_note_attributes_and_voids(self) -> None:
        orders = normalize_storefront_orders(
            [
                {
                    "order_id": "WC-1",
                    "note_attributes": [
                        {"name": "ttclid", "value": "tt_abc"},
                        {"name": "utm_content", "value": "adovo__PR01__p1__a1"},
                    ],
                    "customer_order_number": 1,
                    "gross_paid_minor": 30000,
                    "cogs_minor": 9000,
                    "shipping_cost_minor": 1500,
                },
                {
                    "order_id": "WC-VOID",
                    "financial_status": "voided",
                    "gross_paid_minor": 30000,
                },
                {
                    "order_id": "WC-TEST",
                    "is_test": True,
                    "gross_paid_minor": 30000,
                },
                {
                    "order_id": "WC-CB",
                    "landing_site": "https://global.example.com/?gclid=g_99",
                    "gross_paid_minor": 20000,
                },
            ],
            platform="woocommerce",
            default_currency="USD",
            gateway_settlements={"WC-CB": {"refunded_minor": 5000, "chargeback_minor": 20000}},
        )
        self.assertEqual("tiktok", orders[0]["channel"])
        self.assertEqual("adovo__PR01__p1__a1", orders[0]["utm_content"])
        self.assertEqual("google", orders[3]["channel"])
        self.assertEqual(20000, orders[3]["chargeback_minor"])

    def test_staging_refuses_missing_buyer_exclusion_and_catches_remote_status_drift(self) -> None:
        # First test missing exclusion list refusal
        self._sign_mandate(exclusion="")
        proj = self._seed_projection()
        plan = compile_experiment_plan(
            self.store,
            projection_id=proj["projection_id"],
            channel="meta",
            campaign_name="Drift_Check",
            arms=[
                {
                    "arm_id": "a1",
                    "pain_node_id": "pain_noisy_generator",
                    "proof_mechanism": "defect_comparison",
                    "creative_format": "video_9x16",
                    "hook_headline": "45dB 静音磷酸铁锂户外电源",
                    "first_3s_script": "夜间帐篷边分贝测试",
                    "primary_copy": "告别燃油发电机噪音尾气",
                    "landing_url": "https://global.example.com/power",
                    "daily_budget_minor": 12000,
                }
            ],
        )
        html = '<html><body><h1>静音磷酸铁锂户外电源快速补电</h1><script type="application/ld+json">{"@type":"Product","offers":{"price":"499.00","priceCurrency":"USD","availability":"https://schema.org/InStock"}}</script></body></html>'
        mm = check_experiment_message_match(
            self.store,
            plan_id=plan["plan_id"],
            page_snapshots={"a1": {"http_status": 200, "html": html, "final_url": plan["arms"][0]["tagged_url"]}},
        )
        with self.assertRaises(PermissionError):
            stage_experiment_paused(
                self.store, plan_id=plan["plan_id"], match_id=mm["match_id"], adapter=LoopbackAdPlatformAdapter()
            )

        # Now sign with valid exclusion hash, but inject remote ACTIVE drift instead of PAUSED
        self._sign_mandate(exclusion="valid_buyer_exclusion_sha256")
        plan2 = compile_experiment_plan(
            self.store,
            projection_id=proj["projection_id"],
            channel="meta",
            campaign_name="Drift_Check_2",
            arms=[
                {
                    "arm_id": "a1",
                    "pain_node_id": "pain_noisy_generator",
                    "proof_mechanism": "defect_comparison",
                    "creative_format": "video_9x16",
                    "hook_headline": "45dB 静音磷酸铁锂户外电源",
                    "first_3s_script": "夜间帐篷边分贝测试",
                    "primary_copy": "告别燃油发电机噪音尾气",
                    "landing_url": "https://global.example.com/power",
                    "daily_budget_minor": 12000,
                }
            ],
        )
        mm2 = check_experiment_message_match(
            self.store,
            plan_id=plan2["plan_id"],
            page_snapshots={"a1": {"http_status": 200, "html": html, "final_url": plan2["arms"][0]["tagged_url"]}},
        )
        drifted_adapter = LoopbackAdPlatformAdapter(inject_status_drift=True)
        staged = stage_experiment_paused(
            self.store, plan_id=plan2["plan_id"], match_id=mm2["match_id"], adapter=drifted_adapter
        )
        self.assertEqual("failed", staged["receipts"][0]["state"])
        self.assertTrue(any("PAUSED" in d for d in staged["receipts"][0]["readback_drift"]))

    def test_maturing_cohort_and_pain_falsified_feedback(self) -> None:
        self._sign_mandate()
        proj = self._seed_projection()
        plan = compile_experiment_plan(
            self.store,
            projection_id=proj["projection_id"],
            channel="meta",
            campaign_name="Maturing_Test",
            arms=[
                {
                    "arm_id": "a_weak",
                    "pain_node_id": "pain_noisy_generator",
                    "proof_mechanism": "defect_comparison",
                    "creative_format": "static_1x1",
                    "hook_headline": "45dB 静音磷酸铁锂户外电源",
                    "first_3s_script": "户外露营补电",
                    "primary_copy": "静音无尾气",
                    "landing_url": "https://global.example.com/power",
                    "daily_budget_minor": 10000,
                }
            ],
        )
        orders = normalize_storefront_orders(
            [
                {
                    "order_id": "RECENT-1",
                    "utm_content": plan["arms"][0]["utm_content"],
                    "utm_source": "meta",
                    "gross_paid_minor": 9900,
                    "ordered_at": "2026-12-19T12:00:00Z",  # Only 2 days old (< 14d maturation)
                }
            ]
        )
        ledger = reconcile_three_tier_ledger(
            self.store,
            plan_id=plan["plan_id"],
            platform_rows=[
                {"channel": "meta", "arm_id": "a_weak", "spend_minor": 25000, "impressions": 20000, "clicks": 80, "click_conversions": 1, "claimed_revenue_minor": 9900}
            ],
            observed_sessions=[],
            storefront_orders=orders,
            as_of_date="2026-12-21T00:00:00Z",
        )
        self.assertEqual("MATURING", ledger["cohort_state"])
        self.assertEqual("maturing", self.store.read_state()["lifecycle"])
        fb = export_diagnostic_feedback(self.store, ledger_id=ledger["ledger_id"])
        self.assertEqual("PAIN_FALSIFIED", fb["signals"][0]["classification"])

    def test_cli_step_by_step_workflow(self) -> None:
        work = self.ws / "cli_flow"
        buf = io.StringIO()
        with redirect_stdout(buf):
            self.assertEqual(0, cli_main(["--workspace", str(work), "next"]))
        self.assertEqual("mandate", json.loads(buf.getvalue())["stage"])

        mandate_spec = self.ws / "m.json"
        mandate_spec.write_text(
            json.dumps(
                {
                    "brand_name": "CliStore",
                    "storefront_platform": "shopify",
                    "storefront_domain": "cli.example.com",
                    "currency": "USD",
                    "channels": [{"channel": "meta", "account_id": "act_cli"}],
                    "daily_account_cap_minor": 40000,
                    "arm_stop_loss_minor": 12000,
                    "target_nc_cac_minor": 5000,
                    "exclude_existing_customers_sha256": "cli_excl_sha",
                }
            ),
            encoding="utf-8",
        )
        b_draft = io.StringIO()
        with redirect_stdout(b_draft):
            self.assertEqual(0, cli_main(["--workspace", str(work), "mandate", "draft", "--spec", str(mandate_spec)]))
        mid = json.loads(b_draft.getvalue())["mandate_id"]

        b_tok = io.StringIO()
        with redirect_stdout(b_tok):
            self.assertEqual(0, cli_main(["--workspace", str(work), "mandate", "token", "--mandate-id", mid]))
        nonce = json.loads(b_tok.getvalue())["nonce"]

        b_sign = io.StringIO()
        with redirect_stdout(b_sign):
            self.assertEqual(
                0,
                cli_main(
                    [
                        "--workspace",
                        str(work),
                        "mandate",
                        "sign",
                        "--mandate-id",
                        mid,
                        "--by",
                        "roy",
                        "--token",
                        nonce,
                        "--confirm",
                        CONFIRMATION_PHRASE,
                    ]
                ),
            )
        self.assertEqual("HUMAN_SIGNED", json.loads(b_sign.getvalue())["status"])


if __name__ == "__main__":
    unittest.main()
