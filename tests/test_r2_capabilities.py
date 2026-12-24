"""R2 tickets AD-1201 through AD-1206 verification."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from adovo.pace.attribution_profiles import build_qualified_lead_funnel, compare_attribution_periods, create_attribution_profile, deduplicate_conversion_events
from adovo.pace.creative_baseline import diagnose_creative_window
from adovo.pace.cross_channel import apply_approved_rebalance
from adovo.pace.incrementality_design import create_incrementality_design, evaluate_incrementality_design
from adovo.pace.mandate import CONFIRMATION_PHRASE, create_draft_mandate, issue_signoff_token, sign_mandate_cli_only
from adovo.pace.marginal_rebalance import compute_marginal_rebalance
from adovo.pace.strategy_learning import compute_strategy_performance, channel_verified_performance_factors
from adovo.adapters.overseas_read import InstagramReadConnector, YouTubeReadConnector, XAdsReadConnector
from adovo.store import PaceStore


class R2CapabilitiesTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.ws = Path(self.tmp.name)
        self.store = PaceStore(self.ws)
        draft = create_draft_mandate(
            self.store, brand_name="R2", storefront_platform="shopify", storefront_domain="r2.example.com",
            currency="USD", channels=[{"channel": "meta", "account_id": "m1"}, {"channel": "tiktok", "account_id": "t1"}],
            daily_account_cap_minor=100000, arm_stop_loss_minor=20000, target_nc_cac_minor=5000, min_poas_x100=120, max_scale_step_pct=20,
        )
        tok = issue_signoff_token(self.store, draft["mandate_id"])
        sign_mandate_cli_only(self.store, draft["mandate_id"], signed_by="owner", token_nonce=tok["nonce"], confirmation_phrase=CONFIRMATION_PHRASE)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_1201_strategy_learning_scopes_evidence(self) -> None:
        records = [
            {"channel": "meta", "objective": "sales", "strategy_ids": ["META-01"], "mature": True, "currency": "USD", "spend_minor": 10000, "gross_profit_minor": 30000, "new_customers": 4}
            for _ in range(3)
        ]
        strong = compute_strategy_performance(records=records, channel="meta", strategy_id="META-01", objective="sales")
        self.assertEqual("SUFFICIENT_FOR_SCOPED_PRIOR", strong["sample_status"])
        self.assertGreater(strong["performance_factor"], 1)
        wrong = compute_strategy_performance(records=records, channel="meta", strategy_id="META-01", objective="leads")
        self.assertEqual("INSUFFICIENT_EVIDENCE", wrong["sample_status"])
        self.assertEqual(1.0, wrong["recommended_factor"])
        self.assertEqual({"meta": strong["performance_factor"]}, channel_verified_performance_factors(records=records, objective="sales", channel="meta"))

    def test_1202_baseline_separates_hook_page_and_math(self) -> None:
        base = [{"impressions": 10000, "reach": 8000, "clicks": 500, "orders": 50, "spend_minor": 50000} for _ in range(3)]
        opening = diagnose_creative_window(baseline_rows=base, candidate_rows=[{"impressions": 10000, "reach": 8000, "clicks": 300, "orders": 29, "spend_minor": 50000} for _ in range(3)], relative_change_threshold=0.2)
        self.assertTrue(any(f["type"] == "creative_opening_or_fatigue" for f in opening["findings"]))
        page = diagnose_creative_window(baseline_rows=base, candidate_rows=[{"impressions": 10000, "reach": 8000, "clicks": 500, "orders": 20, "spend_minor": 50000} for _ in range(3)], relative_change_threshold=0.2)
        self.assertTrue(any(f["type"] == "post_click_bottleneck" for f in page["findings"]))
        math_case = diagnose_creative_window(baseline_rows=[{"impressions": 10000, "clicks": 200} for _ in range(2)], candidate_rows=[{"impressions": 20000, "clicks": 200} for _ in range(2)], relative_change_threshold=0.2)
        self.assertTrue(any(f["type"] == "rate_vs_count_math" for f in math_case["findings"]))
        small = diagnose_creative_window(baseline_rows=base, candidate_rows=[{"impressions": 10}], min_impressions=1000)
        self.assertEqual("UNPROVEN", small["verdict"])

    def test_1203_profiles_dedup_and_lead_funnel(self) -> None:
        p1 = create_attribution_profile(self.store, channel="x", event_name="purchase", actor="ops", effective_from="2026-11-01")
        p2 = create_attribution_profile(self.store, channel="x", event_name="purchase", actor="ops", effective_from="2026-12-01", overrides={"post_engagement_days": 7})
        self.assertEqual("BLOCKED", compare_attribution_periods(previous_profile=p1, current_profile=p2)["verdict"])
        dedup = deduplicate_conversion_events([
            {"event_name": "Purchase", "conversion_id": "c1", "source": "browser", "is_link_click": True},
            {"event_name": "Purchase", "conversion_id": "c1", "source": "server", "is_link_click": True},
            {"event_name": "Purchase", "conversion_id": "c2", "source": "server", "is_link_click": False, "interaction_type": "like"},
        ])
        self.assertEqual(1, dedup["duplicate_count"])
        self.assertEqual(1, dedup["social_engagement_conversions"])
        funnel = build_qualified_lead_funnel(
            currency="USD", spend_rows=[{"channel": "x", "strategy_id": "X-09", "spend_minor": 10000, "rights_and_service_fee_minor": 1000}],
            leads=[
                {"lead_id": "L1", "channel": "x", "strategy_id": "X-09", "is_valid": True, "sales_accepted": True, "closed_won": True, "revenue_minor": 50000},
                {"lead_id": "L2", "channel": "x", "strategy_id": "X-09", "is_valid": False},
                {"lead_id": "L2", "channel": "x", "strategy_id": "X-09", "is_valid": False},
            ],
        )
        row = funnel["rows"][0]
        self.assertEqual(2, funnel["unique_leads"])
        self.assertEqual(1, funnel["duplicate_leads_ignored"])
        self.assertEqual(11000, row["cost_per_valid_lead_minor"])
        self.assertEqual(11000, row["cost_per_closed_deal_minor"])

    def test_1204_incrementality_design_and_gates(self) -> None:
        design = create_incrementality_design(
            self.store, name="Holdout", channel="youtube", mode="geo", currency="USD", hypothesis="Video adds demand",
            treatment_units=["a", "b", "c", "d"], holdout_units=["e", "f", "g", "h"], cogs_bps=3000,
            min_observation_days=7, conversion_lag_days=7,
        )
        obs = []
        for u in "abcd":
            obs.append({"unit_id": u, "pre_net_revenue_minor": 100000, "post_net_revenue_minor": 200000, "ended_at": "2026-11-01T00:00:00Z"})
        for u in "efgh":
            obs.append({"unit_id": u, "pre_net_revenue_minor": 100000, "post_net_revenue_minor": 105000, "ended_at": "2026-11-01T00:00:00Z"})
        ok = evaluate_incrementality_design(self.store, design_id=design["design_id"], observations=obs, incremental_ad_spend_minor=100000, observation_days=20, as_of_date="2026-12-01T00:00:00Z")
        self.assertEqual("PASS", ok["verdict"])
        dirty = [dict(r, contaminated=(i == 0)) for i, r in enumerate(obs)]
        bad = evaluate_incrementality_design(self.store, design_id=design["design_id"], observations=dirty, incremental_ad_spend_minor=100000, observation_days=20, as_of_date="2026-12-01T00:00:00Z")
        self.assertEqual("UNPROVEN", bad["verdict"])

    def test_1205_marginal_rebalance_locks_and_approval(self) -> None:
        reb = compute_marginal_rebalance(
            self.store,
            channel_performance=[
                {"channel": "meta", "current_daily_minor": 40000, "marginal_points": [{"spend_minor": 10000, "gross_profit_minor": 20000, "new_customers": 2}, {"spend_minor": 20000, "gross_profit_minor": 40000, "new_customers": 4}]},
                {"channel": "tiktok", "current_daily_minor": 20000, "in_learning_phase": True, "marginal_points": [{"spend_minor": 10000, "gross_profit_minor": 20000, "new_customers": 2}, {"spend_minor": 20000, "gross_profit_minor": 40000, "new_customers": 4}]},
            ],
        )
        by = {p["channel"]: p for p in reb["proposals"]}
        self.assertEqual("HOLD_MATURITY_OR_LEARNING", by["tiktok"]["action"])
        self.assertEqual(20000, by["tiktok"]["proposed_daily_minor"])
        self.assertLessEqual(reb["proposed_total_daily_minor"], reb["daily_account_cap_minor"])
        with self.assertRaises(PermissionError):
            apply_approved_rebalance(self.store, rebalance_id=reb["rebalance_id"], approval_id="fake")

    def test_1206_overseas_read_connectors_and_zero_write(self) -> None:
        calls = []

        def fake_transport(method, url, headers, body, timeout):
            calls.append((method, url))
            if "graph.facebook.com" in url:
                return 200, json.dumps({"data": [{"publisher_platform": "instagram", "campaign_name": "C", "ad_name": "A", "spend": "12.34", "impressions": "1000", "clicks": "50", "account_currency": "USD", "actions": [{"action_type": "purchase", "7d_click": "3", "1d_view": "1"}], "action_values": [{"action_type": "purchase", "value": "200"}]}]})
            if "googleAds:search" in url:
                return 200, json.dumps({"results": [{"campaign": {"id": "1", "name": "V", "advertisingChannelType": "VIDEO"}, "segments": {"device": "MOBILE"}, "metrics": {"costMicros": "5000000", "impressions": "100", "clicks": "5", "conversions": "1", "conversionsValue": "20"}}]})
            if "/campaigns" in url:
                return 200, json.dumps({"data": [{"id": "x1", "name": "XC"}]})
            if "/stats/" in url:
                return 200, json.dumps({"data": [{"id": "x1", "metrics": {"impressions": [100], "url_clicks": [10], "billed_charge_local_micro": [2000000], "conversions": [2]}}]})
            if "conversion_events" in url:
                return 200, json.dumps({"data": [{"id": "ev1"}]})
            return 400, "{}"

        ig = InstagramReadConnector(ad_account_id="123", access_token="t", transport=fake_transport).fetch_insights()
        self.assertEqual("instagram", ig[0]["channel"])
        self.assertEqual(1234, ig[0]["spend_minor"])
        yt = YouTubeReadConnector(customer_id="123", developer_token="d", access_token="o", transport=fake_transport).fetch_video_report()
        self.assertEqual(500, yt[0]["spend_minor"])
        x = XAdsReadConnector(account_id="acct", access_token="t", transport=fake_transport)
        self.assertEqual(1, len(x.fetch_campaigns()))
        stats = x.fetch_campaign_stats(entity_ids=["x1"], start_time="2026-12-01", end_time="2026-12-20")
        self.assertEqual(200, stats[0]["spend_minor"])
        self.assertEqual("ev1", x.fetch_conversion_events()[0]["id"])
        for method, url in calls:
            self.assertIn(method, ("GET", "POST"))
            if method == "POST":
                self.assertIn("googleAds:search", url)
        with self.assertRaises(PermissionError):
            XAdsReadConnector(account_id="acct", access_token="")


if __name__ == "__main__":
    unittest.main()
