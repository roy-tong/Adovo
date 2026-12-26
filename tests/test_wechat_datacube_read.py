"""Unit tests for WeChat Official Account `datacube` T+1 read-only connector."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from adovo.adapters.connector_router import PROVIDERS, run_connector_read
from adovo.adapters.wechat_datacube_read import (
    WeChatDataCubeError,
    WeChatDataCubeReadConnector,
    _chunk_date_range,
    merge_datacube_with_bean_spend,
)
from adovo.pace.pilot_workflow import (
    PILOT_CONFIRM_PHRASE,
    approve_pilot_plan,
    generate_pilot_plan,
    submit_pilot_step,
    sync_wechat_datacube_and_brief,
)
from adovo.store import PaceStore


def _mock_wechat_transport(method: str, url: str, headers, body, timeout):
    if "cgi-bin/token" in url:
        return 200, json.dumps({"access_token": "tok_test_123", "expires_in": 7200})
    req = json.loads(body.decode("utf-8")) if body else {}
    bd = req.get("begin_date", "2026-12-20")
    if "getusersummary" in url:
        return 200, json.dumps({"list": [
            {"ref_date": bd, "user_source": 100, "new_user": 30, "cancel_user": 3},
            {"ref_date": bd, "user_source": 1, "new_user": 15, "cancel_user": 2},
        ]})
    if "getusercumulate" in url:
        return 200, json.dumps({"list": [{"ref_date": bd, "cumulate_user": 1240}]})
    if "getuserreadhour" in url:
        return 200, json.dumps({"list": [
            {"ref_date": bd, "ref_hour": 800, "int_page_read_count": 400, "int_page_read_user": 350, "share_count": 32, "share_user": 28},
            {"ref_date": bd, "ref_hour": 1200, "int_page_read_count": 600, "int_page_read_user": 520, "share_count": 12, "share_user": 10},
        ]})
    if "getuserread" in url:
        return 200, json.dumps({"list": [{"ref_date": bd, "user_source": 0, "int_page_read_count": 1800, "int_page_read_user": 1500, "share_count": 44, "share_user": 38}]})
    if "getusersharehour" in url:
        return 200, json.dumps({"list": [{"ref_date": bd, "ref_hour": 800, "share_scene": 1, "share_count": 32, "share_user": 28}]})
    if "getusershare" in url:
        return 200, json.dumps({"list": [{"ref_date": bd, "share_scene": 1, "share_count": 44, "share_user": 38}]})
    if "getarticletotal" in url:
        return 200, json.dumps({"list": [{"ref_date": bd, "msgid": "m1", "title": "T1", "details": []}]})
    if "getarticlesummary" in url:
        return 200, json.dumps({"list": [{"ref_date": bd, "msgid": "m1", "title": "T1", "int_page_read_count": 1800}]})
    return 404, "{}"


class WeChatDataCubeReadTest(unittest.TestCase):
    def test_date_chunking_respects_wechat_span_limits(self) -> None:
        self.assertEqual(3, len(_chunk_date_range("2026-12-01", "2026-12-03", 1)))
        self.assertEqual(2, len(_chunk_date_range("2026-12-01", "2026-12-05", 3)))
        self.assertEqual(2, len(_chunk_date_range("2026-12-01", "2026-12-10", 7)))
        with self.assertRaises(ValueError):
            _chunk_date_range("2026-12-10", "2026-12-01", 7)

    def test_token_exchange_all_endpoints_and_error_hints(self) -> None:
        conn = WeChatDataCubeReadConnector(app_id="wx123", app_secret="sec456", transport=_mock_wechat_transport)
        self.assertEqual("tok_test_123", conn.access_token)
        bundle = conn.fetch_daily_snapshot_bundle(begin_date="2026-12-20", end_date="2026-12-21", include_hourly_date="2026-12-20")
        # Mock emits per-chunk rows for getusersummary/getusercumulate (1 chunk for 2 days)
        # and per-day rows for getarticletotal (2 days -> 2 rows)
        self.assertEqual(1, len(bundle["daily_totals"]))
        self.assertEqual(2, len(bundle["article_total"]))
        self.assertEqual(30, bundle["daily_totals"][0]["ad_follows"])
        self.assertEqual(45, bundle["daily_totals"][0]["follows"])
        self.assertEqual(5, bundle["daily_totals"][0]["unfollows"])
        self.assertEqual(2, len(bundle["time_slices"]))

        # errcode 48001 surfaces explicit personal-account hint
        def unauthorized_transport(method, url, headers, body, timeout):
            return 200, json.dumps({"errcode": 48001, "errmsg": "api unauthorized"})

        bad_conn = WeChatDataCubeReadConnector(access_token="tok", transport=unauthorized_transport)
        with self.assertRaises(WeChatDataCubeError) as ctx:
            bad_conn.fetch_user_summary(begin_date="2026-12-20", end_date="2026-12-20")
        self.assertEqual(48001, ctx.exception.errcode)
        self.assertIn("个人订阅号", str(ctx.exception))

        # Mutation-like paths remain blocked by ReadOnlyHttpClient
        with self.assertRaises(PermissionError):
            conn.client.request("POST", "cgi-bin/message/mass/send", payload={})

    def test_merge_with_bean_spend_router_and_pilot_sync(self) -> None:
        self.assertIn("wechat_datacube", PROVIDERS)
        import os
        os.environ["ADOVO_WECHAT_ACCESS_TOKEN"] = "env_tok"
        try:
            bundle = run_connector_read(
                "wechat_datacube",
                account_id="wx_acc_01",
                op="daily_bundle",
                params={"begin_date": "2026-12-20", "end_date": "2026-12-20", "include_hourly_date": "2026-12-20"},
                transport=_mock_wechat_transport,
            )
        finally:
            os.environ.pop("ADOVO_WECHAT_ACCESS_TOKEN", None)

        merged, rec = merge_datacube_with_bean_spend(
            bundle,
            spend_rows=[{"date": "2026-12-20", "spend_minor": 6000, "impressions": 20000, "clicks": 1000}],
            goal="G1_READ",
            baseline_daily_reads=300,
            currency="CNY",
        )
        self.assertIsNone(merged[0]["reads"])
        self.assertEqual(1800, rec["observed_tier"]["account_daily_totals"][0]["reads"])
        self.assertIsNone(rec["platform_tier"]["platform_results"])
        self.assertIsNone(rec["boost_dynamics"]["spillover_multiplier"])

        # Full pilot sync end-to-end
        with tempfile.TemporaryDirectory() as td:
            store = PaceStore(Path(td))
            submit_pilot_step(store, step=1, payload={
                "goal": "G1_READ",
                "audience_mode": "explore",
                "total_budget_minor": 50000,
                "daily_cap_minor": 20000,
                "auto_suggest_unit_cost": True,
                "currency": "CNY",
            })
            submit_pilot_step(store, step=2, payload={
                "account_name": "测试认证号",
                "positioning": "专注分享AI原生专业服务实测",
                "recent_articles": [{"reads": 2100, "shares": 100, "follows": 40}] * 5,
                "candidates": [{"title": "AI 时代投流先查什么？", "content": "很多人在公众号投流时直接跳过基线和承接检查，结果白花钱。这里总结 3 个必查项。"}],
            })
            submit_pilot_step(store, step=3, payload={
                "cta_type": "article_read",
                "isolation_method": "pre_post_baseline",
                "execution_mode": "operator_card",
                "pause_sla_minutes": 30,
            })
            generate_pilot_plan(store)
            approve_pilot_plan(store, signed_by="founder", confirmation_phrase=PILOT_CONFIRM_PHRASE)
            os.environ["ADOVO_WECHAT_ACCESS_TOKEN"] = "env_tok"
            try:
                out = sync_wechat_datacube_and_brief(
                    store,
                    begin_date="2026-12-20",
                    end_date="2026-12-20",
                    include_hourly_date="2026-12-20",
                    spend_rows=[{"date": "2026-12-20", "spend_minor": 6000, "impressions": 20000, "clicks": 1000}],
                    transport=_mock_wechat_transport,
                )
            finally:
                os.environ.pop("ADOVO_WECHAT_ACCESS_TOKEN", None)
            self.assertIn("Adovo 每日决策单", out["brief"]["markdown"])
            self.assertIn("真实增量未知", out["brief"]["sections"]["verified_results"])
            self.assertIsNone(out["reconciled"]["boost_dynamics"]["spillover_multiplier"])
            self.assertEqual(1800, out["reconciled"]["observed_tier"]["account_daily_totals"][0]["reads"])


if __name__ == "__main__":
    unittest.main()
