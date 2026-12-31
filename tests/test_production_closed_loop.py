"""Production-format closed loop: API clients -> Decimal normalization -> 3-tier ledger
-> adovo.media-spend/1 -> independent Verovo `recalculate-period` subprocess replay."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from adovo.adapters.live_connectors import (
    GoogleAdsClient,
    MetaMarketingClient,
    ShopifyAdminClient,
    StripeClient,
    normalize_google_search_terms,
    normalize_meta_insights,
    normalize_stripe_settlements,
)
from adovo.adapters.storefront_reconcile import normalize_storefront_orders
from adovo.pace import attribution_ledger as ledger_mod
from adovo.pace import family_bridge as bridge
from adovo.store import PaceStore

FAMILY_WT = Path(__file__).resolve().parents[2]
VEROVO_CANDIDATES = [
    Path(os.environ["OVO_VEROVO_ROOT"]) if os.environ.get("OVO_VEROVO_ROOT") else Path("/nonexistent"),
    FAMILY_WT / "Verovo" / "代码仓库",
] + [
    parent / "Verovo" / "代码仓库"
    for parent in [FAMILY_WT] + list(FAMILY_WT.parents)
]


class ProductionClosedLoopTests(unittest.TestCase):
    def test_shopify_stripe_meta_google_api_clients_to_verovo_recalculation(self):
        verovo_root = next((p for p in VEROVO_CANDIDATES if (p / "buyer-ledger" / "buyer_ledger").is_dir()), None)
        if verovo_root is None:
            self.skipTest("Verovo checkout not present for cross-process recalculation")

        calls = []

        def shopify_transport(method, url, headers, body, timeout):
            calls.append(("shopify", method, url))
            return 200, json.dumps({
                "orders": [
                    {
                        "id": 5001, "name": "#5001", "total_price": "100.00", "currency": "USD",
                        "financial_status": "paid", "created_at": "2026-12-01T00:00:00Z",
                        "landing_site": "https://brand.example.com/p/bag?utm_source=meta&utm_content=adovo__c__pain__arm",
                        "note_attributes": [{"name": "utm_content", "value": "adovo__c__pain__arm"}],
                        "customer": {"orders_count": 1},
                    },
                    {
                        "id": 5002, "name": "#5002", "total_price": "50.00", "currency": "USD",
                        "financial_status": "paid", "created_at": "2026-12-01T01:00:00Z",
                        "landing_site": "https://brand.example.com/p/bag?utm_source=meta&utm_content=adovo__c__pain__arm",
                        "note_attributes": [{"name": "utm_content", "value": "adovo__c__pain__arm"}],
                        "customer": {"orders_count": 1},
                    },
                ]
            })

        stripe_refunds = [
            {"id": "re_late", "status": "succeeded", "metadata": {"order_id": "5001"}, "amount": 2000, "currency": "usd", "charge": "ch_1"},
        ]

        def stripe_transport(method, url, headers, body, timeout):
            calls.append(("stripe", method, url))
            if url.endswith("/refunds?limit=100"):
                return 200, json.dumps({"object": "list", "data": stripe_refunds})
            if url.endswith("/disputes?limit=100"):
                return 200, json.dumps({"object": "list", "data": []})
            return 404, "{}"

        def meta_transport(method, url, headers, body, timeout):
            calls.append(("meta", method, url))
            return 200, json.dumps({
                "data": [{
                    "campaign_name": "Meta_Pain_Arm", "ad_name": "arm", "spend": "30.00",
                    "impressions": "1000", "clicks": "20", "optimization_goal": "PURCHASE",
                    "actions": [{"action_type": "purchase", "7d_click": "2"}],
                    "action_values": [{"action_type": "purchase", "value": "150.00"}],
                }]
            })

        def google_transport(method, url, headers, body, timeout):
            calls.append(("google", method, url))
            return 200, json.dumps({
                "results": [{
                    "campaign": {"name": "Google_Search_Brand"},
                    "searchTermView": {"searchTerm": "carry on sizer bag"},
                    "metrics": {"costMicros": "12345000", "impressions": "500", "clicks": "12", "conversions": "1.0", "conversionsValue": "50.00"},
                }]
            })

        shopify_orders = ShopifyAdminClient(
            shop_domain="brand.example.com", access_token="shpat_test", transport=shopify_transport
        ).fetch_orders(limit=100)
        stripe_payload = StripeClient(
            api_key="sk_test_123", transport=stripe_transport
        ).fetch_disputes_and_refunds(limit=100)
        meta_platform_rows = normalize_meta_insights(
            MetaMarketingClient(ad_account_id="act_123", access_token="tok", transport=meta_transport).fetch_insights(),
            currency="USD",
        )
        google_rows = normalize_google_search_terms(
            GoogleAdsClient(customer_id="1234567890", developer_token="dev", access_token="tok", transport=google_transport).query_search_terms(days=30),
            currency="USD",
        )

        # Read clients only used GET / read-query POST endpoints — never mutation endpoints.
        for provider, method, url in calls:
            if provider in ("shopify", "stripe", "meta"):
                self.assertEqual(method, "GET", calls)
            if provider == "google":
                self.assertEqual(method, "POST")
                self.assertIn("googleAds:search", url)
        self.assertEqual(google_rows[0]["spend_minor"], 1235)  # 12,345,000 micros -> 1234.5 -> 1235 half-up
        self.assertEqual(meta_platform_rows[0]["spend_minor"], 3000)

        with tempfile.TemporaryDirectory() as tmp:
            store = PaceStore(Path(tmp) / "adovo-home")
            store.save_artifact("plans", "demo", {"channel": "meta", "arms": [{"arm_id": "arm", "pain_node_id": "pain"}]})
            mandate = {
                "mandate_id": "synthetic",
                "currency": "USD",
                "storefront": {"default_cogs_bps": 4000, "default_shipping_minor": 500, "payment_fee_bps": 300},
                "targets": {"maturation_window_days": 7, "target_nc_cac_minor": 3500, "min_poas_x100": 150},
            }

            def produce(refunds_payload, supersedes=None):
                orders = normalize_storefront_orders(
                    shopify_orders, platform="shopify", default_currency="USD",
                    gateway_settlements=normalize_stripe_settlements(refunds_payload),
                )
                ledger = ledger_mod.reconcile_three_tier_ledger(
                    store, plan_id="demo", platform_rows=meta_platform_rows,
                    observed_sessions=[], storefront_orders=orders,
                    as_of_date="2026-12-28T00:00:00Z", supersedes_ledger_id=supersedes,
                )
                bundle = bridge.export_verovo_economics_bundle(
                    store, ledger_id=ledger["ledger_id"], task_id="task-prod-loop", run_id="run-" + ledger["ledger_id"]
                )
                return ledger, bundle

            with patch.object(ledger_mod, "load_mandate_for_planning", return_value=mandate), \
                    patch.object(bridge, "load_mandate_for_planning", return_value=mandate):
                ledger1, bundle1 = produce({"refunds": [], "disputes": []})
                ledger2, bundle2 = produce(stripe_payload, ledger1["ledger_id"])

            # Cash on order 5001 drops by exact refund (10000 -> 8000); partial refund also scales COGS relief,
            # so assert Adovo profit delta equals independent Verovo replay delta below instead of hardcoding formula.
            l1_net = next(r for r in ledger1["order_lines"] if str(r["order_id"]) == "5001")["net_cash_minor"]
            l2_row = next(r for r in ledger2["order_lines"] if str(r["order_id"]) == "5001")
            self.assertEqual(l1_net - 2000, l2_row["net_cash_minor"])
            self.assertEqual(l2_row["refunded_minor"], 2000)
            expected_profit_delta = ledger2["summary"]["total_verified_gross_profit_minor"] - ledger1["summary"]["total_verified_gross_profit_minor"]
            self.assertEqual(bundle1["media_spend"]["schema"], "adovo.media-spend/1")
            self.assertEqual(bundle2["media_spend"]["total_media_spend_minor"], 3000)
            self.assertEqual(bundle2["media_spend"]["supersedes_ledger_id"], ledger1["ledger_id"])

            # Independent buyer-side replay in a separate Verovo process.
            buyer_dir = verovo_root / "buyer-ledger"
            acceptance_file = Path(tmp) / "acceptance.json"
            acceptance_file.write_text(json.dumps({"5001": "ACCEPTED", "5002": "ACCEPTED"}), encoding="utf-8")
            current_path = Path(tmp) / "current.json"
            prev_path = Path(tmp) / "prev.json"
            current_path.write_text(json.dumps(bundle2), encoding="utf-8")
            prev_path.write_text(json.dumps(bundle1), encoding="utf-8")

            env = dict(os.environ, PYTHONPATH=str(buyer_dir))
            proc = subprocess.run(
                [sys.executable, "-m", "buyer_ledger", "recalculate-period",
                 "--current", str(current_path), "--previous", str(prev_path),
                 "--buyer-acceptance", str(acceptance_file)],
                cwd=str(buyer_dir), env=env, capture_output=True, text=True, timeout=120,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            recalc = json.loads(proc.stdout)
            self.assertEqual(recalc["verdict"], "PASS", recalc)
            self.assertEqual(recalc["financial_recalculation"]["verdict"], "PASS", recalc)
            self.assertEqual(recalc["financial_recalculation"].get("difference_minor"), 0, recalc)
            self.assertEqual(recalc["profit_delta_minor"], expected_profit_delta, recalc)


if __name__ == "__main__":
    unittest.main()
