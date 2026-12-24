"""Domestic read-only connectors for tickets AD-1301 through AD-1304."""
from __future__ import annotations

import json
import unittest

from adovo.adapters.douyin_read import DouyinReadConnector, map_douyin_lead_quality
from adovo.adapters.tencent_read import TencentAdsReadConnector, link_wechat_attribution
from adovo.adapters.xiaohongshu_read import XiaohongshuReadConnector, build_note_keyword_ledger
from adovo.adapters.bilibili_read import BilibiliReadConnector, build_bilibili_full_cost


class R3ReadConnectorsTest(unittest.TestCase):
    def test_1301_douyin_read_and_deep_lead_results(self) -> None:
        calls = []

        def transport(method, url, headers, body, timeout):
            calls.append((method, url))
            return 200, json.dumps({"data": {"list": [{"campaign_id": "c1", "creative_id": "cr1", "campaign_name": "素材", "cost": "100.25", "show": 1000, "click": 50, "convert": 5, "pay_order_amount": "300"}]}})

        conn = DouyinReadConnector(advertiser_id="adv", access_token="tok", transport=transport)
        rows = conn.fetch_report(start_date="2026-12-01", end_date="2026-12-20", buying_product="巨量千川")
        self.assertEqual(10025, rows[0]["spend_minor"])
        self.assertEqual("巨量千川", rows[0]["buying_product"])
        self.assertTrue(all(m == "GET" for m, _ in calls))
        funnel = map_douyin_lead_quality([
            {"lead_id": "l1", "is_valid": True, "sales_accepted": True, "closed_won": True, "revenue_minor": 10000},
            {"lead_id": "l1", "is_valid": False}, {"lead_id": "l2", "is_valid": False},
        ], ad_rows=rows)
        self.assertEqual(1, funnel["duplicates"])
        self.assertEqual(1, funnel["valid_leads"])
        self.assertEqual(1, funnel["closed_won"])
        with self.assertRaises(PermissionError):
            conn.client.request("POST", "adgroup/update/", payload={})
        with self.assertRaises(ValueError):
            DouyinReadConnector(advertiser_id="adv", access_token="tok", transport=lambda *a: (200, "{}")).fetch_report(start_date="2026-01-01", end_date="2026-01-02", buying_product="巨量广告")

    def test_1302_tencent_report_and_wechat_link(self) -> None:
        def transport(method, url, headers, body, timeout):
            self.assertIn("daily_reports/get", url)
            return 200, json.dumps({"data": {"list": [{"campaign_id": "c1", "adgroup_id": "a1", "spend": 20.5, "view_count": 100, "click": 10, "conversions_count": 2, "conversions_value": 100}]}})

        conn = TencentAdsReadConnector(account_id="acc", access_token="tok", transport=transport)
        rows = conn.fetch_daily_report(start_date="2026-12-01", end_date="2026-12-20", placement="视频号")
        self.assertEqual(2050, rows[0]["spend_minor"])
        self.assertEqual("wechat_channels", rows[0]["channel"])
        linked = link_wechat_attribution(
            follow_events=[{"openid": "oABC", "aid": "ad1", "campaign_id": "c1", "trace_id": "t1"}],
            orders=[{"order_id": "o1", "wechat_openid": "oABC", "gross_amount_minor": 10000, "currency": "CNY"}, {"order_id": "o2", "wechat_openid": "oOTHER"}],
        )
        self.assertEqual(1, len(linked["linked_orders"]))
        self.assertEqual(1, linked["unlinked_order_count"])
        self.assertFalse(linked["raw_openid_stored"])
        self.assertNotIn("oABC", json.dumps(linked))

    def test_1303_xiaohongshu_feed_search_and_lead_quality(self) -> None:
        calls = []

        def transport(method, url, headers, body, timeout):
            calls.append((method, url))
            payload = json.loads(body.decode())
            lane = payload["placement"]
            return 200, json.dumps({"data": {"list": [{"campaign_id": "c1", "note_id": "n1", "placement_type": "search" if lane == "search" else "feed", "cost": "30.00", "impression": 500, "click": 20, "msg_leads_cnt": 4}]}})

        conn = XiaohongshuReadConnector(advertiser_id="adv", access_token="tok", transport=transport)
        rows = conn.fetch_report(report_path="/jg/report", start_date="2026-12-01", end_date="2026-12-20", lane="search")
        self.assertEqual("search", rows[0]["placement_lane"])
        self.assertEqual(["POST"], [m for m, _ in calls])
        ledger = build_note_keyword_ledger(rows, [{"note_id": "n1", "placement_lane": "search", "is_valid": True, "closed_won": True}])
        self.assertEqual(1, ledger["rows"][0]["valid_leads"])
        self.assertEqual(1, ledger["rows"][0]["orders"])
        self.assertFalse(ledger["interaction_is_revenue"])
        with self.assertRaises(ValueError):
            conn.fetch_report(report_path="/campaign/create", start_date="2026-12-01", end_date="2026-12-02", lane="feed")

    def test_1304_bilibili_full_cost_and_unknown_evidence(self) -> None:
        conn = BilibiliReadConnector(account_id="b1", access_token="tok", transport=lambda *args: (200, json.dumps({"data": {"list": [{"bvid": "BV1", "up_mid": "u1", "cost": "50", "show_count": 1000, "click_count": 30}]}})))
        rows = conn.fetch_report(report_path="/api/report/units", start_date="2026-12-01", end_date="2026-12-20")
        self.assertEqual(5000, rows[0]["spend_minor"])
        cost = build_bilibili_full_cost(media_rows=rows, huahuo_rows=[{"order_price": "200"}] , production_rows=[{"fee_minor": 10000}])
        self.assertEqual(5000, cost["media_spend_minor"])
        self.assertEqual(20000, cost["huahuo_cost_minor"])
        self.assertEqual(35000, cost["full_cost_minor"])
        self.assertIsNone(cost["media_roas_excluding_creator_cost"])
        self.assertIn("unproven", cost["note"])


if __name__ == "__main__":
    unittest.main()
