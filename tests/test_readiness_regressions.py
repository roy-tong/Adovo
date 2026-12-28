from __future__ import annotations

import unittest

from adovo.pace.outreach_composer import compose_audit_outreach
from adovo.pace.readiness_audit import run_readiness_audit

HTML = '<html><head><title>Review fixture</title><script type="application/ld+json">{"@context":"https://schema.org","@type":"Product","sku":"s1","offers":{"@type":"Offer","price":"100","priceCurrency":"USD","availability":"https://schema.org/InStock"}}</script></head></html>'


class ReadinessRegressionTest(unittest.TestCase):
    def test_normal_page_keeps_backend_facts_open(self):
        def fixture(url, timeout):
            return 200, {"Content-Type": "text/html"}, HTML, 30

        report = run_readiness_audit(url="https://example.com/products/test", fetcher=fixture)
        self.assertEqual(200, report["checks"][1]["evidence"]["http_status"])
        self.assertEqual("PASS_WITH_GAP", report["verdict"])
        self.assertIsNone(report["estimated_waste_pct_band"])
        self.assertEqual([], report["top_bad_findings"])
        self.assertNotIn("立即暂停", report["launch_banner"])
        draft = compose_audit_outreach(report, sender_name="Example")
        self.assertNotIn("20–35%", draft["rendered_body"])
        self.assertIn("待复核", draft["rendered_body"])

    def test_failed_page_reports_actual_http_status(self):
        def fixture(url, timeout):
            return 500, {}, "server error", 30

        report = run_readiness_audit(url="https://example.com/fail", fetcher=fixture)
        self.assertEqual("BLOCKED", report["verdict"])
        self.assertIn("HTTP 500", report["top_bad_findings"][0]["summary"])

    def test_redirect_drop_is_observed_without_inventing_backend_failures(self):
        def fixture(url, timeout):
            if "final" in url:
                return 200, {}, HTML, 30
            return 302, {"location": "https://example.com/final"}, "", 10

        report = run_readiness_audit(url="https://example.com/start?fbclid=abc", fetcher=fixture)
        self.assertIn("fbclid", report["checks"][0]["evidence"]["dropped_keys"])
        states = {item["check_id"]: item["status"] for item in report["checks"]}
        self.assertEqual("bad", states["tracking_click_id"])
        self.assertEqual("warn", states["net_cash_hygiene"])
        self.assertEqual("warn", states["mandate_guardrails"])

    def test_unstructured_page_is_unknown_stock_not_out_of_stock(self):
        def fixture(url, timeout):
            return 200, {}, "<html><title>Plain page</title>", 30

        report = run_readiness_audit(url="https://example.com/plain", fetcher=fixture)
        inventory = next(item for item in report["checks"] if item["check_id"] == "sku_inventory")
        self.assertEqual("warn", inventory["status"])
        self.assertIsNone(inventory["evidence"]["sku_in_stock"])


if __name__ == "__main__":
    unittest.main()
