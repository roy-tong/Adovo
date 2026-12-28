"""Tests for PLG Zero-Login Audit (/audit), Audit-First Outreach, Hamilton Pacing Sandbox (/campaigns/new), and Strict CSP."""
from __future__ import annotations

import json
import re
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from adovo.ops import execute_operation
from adovo.pace.outreach_composer import compose_audit_outreach
from adovo.pace.pacing import build_pacing_plan, compute_curve_weights, hamilton_allocate_int, hamilton_allocate_integer
from adovo.pace.readiness_audit import (
    AUDIT_PRESETS,
    READINESS_WARNING_THRESHOLD,
    list_readiness_presets,
    run_async_deep_review,
    run_readiness_audit,
)
from adovo.store import PaceStore
from adovo.web_console import create_server


class PlgAuditAndSandboxTest(unittest.TestCase):
    def setUp(self) -> None:
        self._td = tempfile.TemporaryDirectory()
        self.ws = Path(self._td.name)
        self.store = PaceStore(self.ws)

    def tearDown(self) -> None:
        self._td.cleanup()

    def test_hamilton_exact_integer_zero_drift_across_curves_and_days(self) -> None:
        for shape in ("flat", "ramp", "bell"):
            for days in (1, 3, 7, 14, 29, 30):
                weights = compute_curve_weights(days, shape)
                for total in (1, 7, 100, 9999, 123457):
                    alloc = hamilton_allocate_int(total, weights)
                    self.assertEqual(days, len(alloc))
                    self.assertEqual(total, sum(alloc))
                    self.assertTrue(all(isinstance(v, int) and v >= 0 for v in alloc))

        named = hamilton_allocate_integer(10001, [("meta", 3), ("google", 3), ("tiktok", 3)])
        self.assertEqual(10001, sum(named.values()))
        self.assertEqual(3334, named["meta"])
        self.assertEqual(3334, named["google"])
        self.assertEqual(3333, named["tiktok"])

    def test_pacing_sandbox_rollover_and_honest_boundaries(self) -> None:
        # Total $500, secondary google 15% = $75 < $150 (3 * $50 CAC) -> folds back into meta
        plan = build_pacing_plan(
            total_budget_minor=50000,
            currency="USD",
            days=14,
            shape="ramp",
            primary_channel="meta",
            secondary_channels=[{"channel": "google", "share_pct": 15}],
            target_nc_cac_minor=5000,
            readiness_score=64,
        )
        self.assertTrue(plan["exact_sum_verified"])
        self.assertEqual({"meta": 50000}, plan["channel_allocations_minor"])
        self.assertEqual(1, len(plan["rollovers"]))
        self.assertEqual("google", plan["rollovers"][0]["from_channel"])
        self.assertEqual("meta", plan["rollovers"][0]["to_channel"])
        self.assertTrue(plan["readiness_gate"]["pre_launch_warning"])
        self.assertTrue(plan["chart_contract"]["plots_deterministic_spend_only"])
        self.assertFalse(plan["chart_contract"]["projected_outcomes_plotted"])
        self.assertTrue(plan["estimated_outcomes"]["not_a_platform_guarantee"])
        self.assertTrue(plan["estimated_outcomes"]["display_range"].startswith("≈ "))

        # Larger budget: secondary $300 >= $150 survives and channel-day sums match exact total
        split_plan = build_pacing_plan(
            total_budget_minor=200003,
            currency="USD",
            days=17,
            shape="bell",
            primary_channel="meta",
            secondary_channels=[{"channel": "google", "share_pct": 25}],
            target_nc_cac_minor=5000,
        )
        self.assertTrue(split_plan["exact_sum_verified"])
        self.assertEqual(0, len(split_plan["rollovers"]))
        self.assertEqual(200003, sum(split_plan["channel_allocations_minor"].values()))
        for day in split_plan["schedule"]:
            self.assertEqual(day["committed_spend_minor"], sum(day["channel_spend_minor"].values()))
        self.assertEqual(200003, split_plan["schedule"][-1]["cumulative_spend_minor"])

    def test_five_presets_warning_gate_and_async_timeout_race(self) -> None:
        presets = list_readiness_presets()
        self.assertEqual(5, len(presets))
        self.assertEqual(5, len(AUDIT_PRESETS))

        bleed = run_readiness_audit(self.store, preset_id="shopify-dtc-bleed")
        self.assertLess(bleed["score"], READINESS_WARNING_THRESHOLD)
        self.assertTrue(bleed["pre_launch_warning"])
        self.assertEqual("BLOCKED", bleed["verdict"])
        bad_checks = [c for c in bleed["checks"] if c["status"] == "bad"]
        self.assertGreaterEqual(len(bad_checks), 3)
        self.assertTrue(all(c["auto_expand"] is True for c in bad_checks))

        clean = run_readiness_audit(self.store, preset_id="apexrange-clean")
        self.assertGreaterEqual(clean["score"], 90)
        self.assertFalse(clean["pre_launch_warning"])
        self.assertEqual("PASS", clean["verdict"])

        # Offline deep review degrades cleanly without blocking
        offline_deep = run_async_deep_review(bleed)
        self.assertEqual("UNCHECKED", offline_deep["verdict"])
        self.assertFalse(offline_deep["timed_out"])

        # Slow reviewer hits timeout ceiling and falls back cleanly
        def slow_reviewer(_report):
            time.sleep(0.30)
            return {"headline": "too late", "notes": []}

        timed = run_async_deep_review(bleed, timeout_ms=60, reviewer=slow_reviewer)
        self.assertTrue(timed["timed_out"])
        self.assertEqual("timeout_fallback", timed["status"])
        self.assertEqual("UNCHECKED", timed["verdict"])

    def test_outreach_composer_draft_only_and_hype_guard(self) -> None:
        report = run_readiness_audit(self.store, preset_id="oss-devtool-launch")
        draft = compose_audit_outreach(report, template_id="cold_email_en", prospect_name="Alex")
        self.assertEqual("draft_only", draft["delivery_mode"])
        self.assertFalse(draft["auto_send"])
        self.assertIn("VectorLite CLI", draft["rendered_subject"])
        self.assertIn(str(report["score"]), draft["rendered_body"])
        self.assertEqual("PASS", draft["verdict"])

        hype = compose_audit_outreach(
            report,
            template_id="cold_email_en",
            custom_body="Use us for 10x guaranteed return!",
        )
        self.assertEqual("PASS_WITH_GAP", hype["verdict"])
        self.assertGreaterEqual(len(hype["guard_warnings"]), 1)

        op_out = execute_operation(self.store, "outreach_draft", {"preset_id": "wechat-mp-g3-leads", "template_id": "cold_email_zh"})
        self.assertEqual("adovo.outreach-draft/1", op_out["schema"])
        self.assertFalse(op_out["auto_send"])

    def test_strict_csp_web_routes_and_end_to_end_apis(self) -> None:
        server, _app = create_server(host="127.0.0.1", port=0, workspace=self.ws / "console", preload_demo=True)
        port = server.server_address[1]
        base = "http://127.0.0.1:%d" % port
        th = threading.Thread(target=server.serve_forever, daemon=True)
        th.start()
        try:
            for route in ("/", "/audit", "/checkup", "/campaigns/new", "/app/campaigns/new", "/workbench", "/inbox", "/inbox/preview"):
                with urllib.request.urlopen(base + route, timeout=5) as resp:
                    self.assertEqual(200, resp.status)
                    csp = resp.headers.get("Content-Security-Policy", "")
                    self.assertIn("script-src 'self'", csp, f"Missing strict script-src on {route}")
                    self.assertIn("style-src 'self'", csp, f"Missing strict style-src on {route}")
                    self.assertEqual("nosniff", resp.headers.get("X-Content-Type-Options"))
                    self.assertEqual("DENY", resp.headers.get("X-Frame-Options"))
                    html = resp.read().decode("utf-8")
                    self.assertIsNone(re.search(r"<script(?![^>]*\bsrc=)", html, re.I), f"Inline script found on {route}")
                    self.assertIsNone(re.search(r"<style\b", html, re.I), f"Inline style tag found on {route}")
                    self.assertNotIn("onclick=", html.lower(), f"Inline onclick handler found on {route}")
                    self.assertIsNone(re.search(r"\sstyle=", html, re.I), f"Inline style attribute found on {route}")

            # Static assets served & traversal rejected
            for static_path in ("/static/adovo-ui.css", "/static/console.js", "/static/audit.js", "/static/sandbox.js", "/static/inbox.js"):
                with urllib.request.urlopen(base + static_path, timeout=5) as resp:
                    self.assertEqual(200, resp.status)
                    self.assertGreater(len(resp.read()), 100)

            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(base + "/static/../web_console.py", timeout=5)
            self.assertEqual(404, ctx.exception.code)

            # End-to-end API flow: /api/audit/run -> /api/audit/deep-review -> /api/audit/outreach -> /api/campaigns/simulate
            def post(path: str, payload: dict) -> dict:
                req = urllib.request.Request(
                    base + path,
                    data=json.dumps(payload).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=5) as r:
                    return json.loads(r.read().decode("utf-8"))

            audit_res = post("/api/audit/run", {"preset_id": "shopify-dtc-bleed"})
            self.assertTrue(audit_res["pre_launch_warning"])

            deep_res = post("/api/audit/deep-review", {"audit_id": audit_res["audit_id"]})
            self.assertEqual("UNCHECKED", deep_res["verdict"])

            outreach_res = post("/api/audit/outreach", {"audit_id": audit_res["audit_id"], "template_id": "cold_email_zh"})
            self.assertIn("TrailSpark Gear", outreach_res["rendered_subject"])

            # Sandbox auto-picks latest audit score (< 75) when readiness_score is omitted
            sim_res = post("/api/campaigns/simulate", {
                "total_budget_minor": 60000,
                "currency": "USD",
                "days": 10,
                "shape": "ramp",
                "primary_channel": "meta",
                "secondary_channels": [{"channel": "google", "share_pct": 15}],
                "target_nc_cac_minor": 5000,
            })
            self.assertTrue(sim_res["exact_sum_verified"])
            self.assertTrue(sim_res["readiness_gate"]["pre_launch_warning"])
            self.assertEqual(1, len(sim_res["rollovers"]))
        finally:
            server.shutdown()
            server.server_close()

    def test_cli_and_mcp_parity_and_learning_safe_days(self) -> None:
        import contextlib
        import io
        from adovo.cli import main as cli_main
        from adovo.demo import run_crossborder_demo
        from adovo.mcp import handle_jsonrpc_message

        # Short 4-day ramp exceeds 20% step lock and recommends safe duration
        steep = build_pacing_plan(total_budget_minor=120000, currency="USD", days=4, shape="ramp", primary_channel="meta")
        self.assertGreater(len(steep["learning_lock_warnings"]), 0)
        self.assertIsNotNone(steep["recommended_min_days_for_learning_lock"])
        safe_plan = build_pacing_plan(
            total_budget_minor=120000,
            currency="USD",
            days=int(steep["recommended_min_days_for_learning_lock"]),
            shape="ramp",
            primary_channel="meta",
        )
        self.assertEqual([], safe_plan["learning_lock_warnings"])

        # CLI checkup + pacing + inbox + export-profit-signals
        demo_ws = self.ws / "cli_ws"
        run_crossborder_demo(demo_ws)

        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = cli_main(["--workspace", str(demo_ws), "checkup", "--preset", "apexrange-clean", "--outreach", "cold_email_en", "--deep-review"])
        self.assertEqual(0, rc)
        chk_out = json.loads(buf.getvalue())
        self.assertEqual("PASS", chk_out["verdict"])
        self.assertIn("outreach_draft", chk_out)
        self.assertIn("deep_review", chk_out)

        buf2 = io.StringIO()
        with contextlib.redirect_stdout(buf2):
            rc2 = cli_main(["pacing", "--budget-minor", "150000", "--currency", "USD", "--days", "14", "--shape", "flat"])
        self.assertEqual(0, rc2)
        self.assertTrue(json.loads(buf2.getvalue())["exact_sum_verified"])

        preview_file = self.ws / "preview.html"
        buf3 = io.StringIO()
        with contextlib.redirect_stdout(buf3):
            rc3 = cli_main(["--workspace", str(demo_ws), "inbox", "--preview-out", str(preview_file)])
        self.assertEqual(0, rc3)
        self.assertTrue(preview_file.is_file())
        self.assertIn("/static/adovo-ui.css", preview_file.read_text(encoding="utf-8"))

        # MCP readiness preset parity & pacing_plan branch validation (-32602)
        mcp_ok = handle_jsonrpc_message({
            "jsonrpc": "2.0",
            "id": 10,
            "method": "tools/call",
            "params": {
                "name": "adovo_audit_signals",
                "arguments": {
                    "workspace": str(demo_ws),
                    "readiness_preset": "b2b-saas-stripe",
                    "include_outreach_template": "cold_email_en",
                },
            },
        })
        doc = json.loads(mcp_ok["result"]["content"][0]["text"])
        self.assertEqual("adovo.readiness-audit/1", doc["schema"])
        self.assertEqual(72, doc["score"])
        self.assertEqual("adovo.outreach-draft/1", doc["outreach_draft"]["schema"])

        mcp_bad = handle_jsonrpc_message({
            "jsonrpc": "2.0",
            "id": 11,
            "method": "tools/call",
            "params": {
                "name": "adovo_plan_experiment",
                "arguments": {"op": "pacing_plan", "request": {"currency": "USD"}},
            },
        })
        self.assertEqual(-32602, mcp_bad["error"]["code"])


if __name__ == "__main__":
    unittest.main()
