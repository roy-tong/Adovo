"""Tests for Adovo CLI surfaces, offline demo, and MCP task-profile security guards."""
from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from adovo.cli import main as cli_main
from adovo.mcp import (
    ALL_MCP_TOOLS,
    DEFAULT_MCP_PROFILE,
    TASK_TOOL_NAMES,
    handle_jsonrpc_message,
    visible_tools,
)


class CliAndMcpSurfaceTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.ws = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_mcp_task_profile_budget_and_hidden_tool_refusal(self) -> None:
        self.assertEqual("task", DEFAULT_MCP_PROFILE)
        self.assertEqual(10, len(TASK_TOOL_NAMES))
        self.assertLessEqual(len(ALL_MCP_TOOLS), 12)
        self.assertEqual(10, len(visible_tools("task")))
        self.assertEqual(12, len(visible_tools("full")))

        resp_list = handle_jsonrpc_message({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, profile="task")
        assert resp_list is not None
        self.assertEqual(10, len(resp_list["result"]["tools"]))

        # Hidden debug/full tool or unknown tool name is an invalid tools/call param (-32602, never -32601)
        resp_hidden = handle_jsonrpc_message(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {"name": "adovo_guard_tick", "arguments": {"workspace": str(self.ws), "live_telemetry": {}}},
            },
            profile="task",
        )
        assert resp_hidden is not None
        self.assertEqual(-32602, resp_hidden["error"]["code"])

    def test_mcp_draft_mandate_works_but_self_sign_is_blocked(self) -> None:
        base_args = {
            "workspace": str(self.ws),
            "brand_name": "CrossBorderCo",
            "storefront_platform": "shopify",
            "storefront_domain": "cb.example.com",
            "currency": "USD",
            "channels": [{"channel": "meta", "account_id": "act_9"}],
            "daily_account_cap_minor": 30000,
            "arm_stop_loss_minor": 10000,
            "target_nc_cac_minor": 4500,
        }
        ok_resp = handle_jsonrpc_message(
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": "adovo_draft_mandate", "arguments": base_args},
            },
            profile="task",
        )
        assert ok_resp is not None
        self.assertFalse(ok_resp["result"]["isError"])
        payload = json.loads(ok_resp["result"]["content"][0]["text"])
        self.assertEqual("PENDING_HUMAN_SIGNOFF", payload["mandate"]["status"])

        blocked_resp = handle_jsonrpc_message(
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {
                    "name": "adovo_draft_mandate",
                    "arguments": {**base_args, "attempt_self_sign": True},
                },
            },
            profile="task",
        )
        assert blocked_resp is not None
        self.assertTrue(blocked_resp["result"]["isError"])
        self.assertIn("forbidden", blocked_resp["result"]["content"][0]["text"])

    def test_cli_demo_and_status_roundtrip(self) -> None:
        demo_dir = self.ws / "demo_run"
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = cli_main(["demo", "--out-dir", str(demo_dir), "--json"])
        self.assertEqual(0, rc)
        summary = json.loads(buf.getvalue())
        self.assertTrue(summary["event_chain_integrity"]["valid"])
        self.assertEqual("PASS", summary["experiment_plan"]["verdict"])
        self.assertEqual("PASS", summary["message_match"]["verdict"])
        self.assertEqual(1, summary["circuit_breaker"]["paused_count"])
        self.assertEqual("completed", summary["family_task_result"]["status"])

        buf_status = io.StringIO()
        with redirect_stdout(buf_status):
            rc2 = cli_main(["--workspace", str(demo_dir), "status"])
        self.assertEqual(0, rc2)
        st = json.loads(buf_status.getvalue())
        self.assertEqual("reconciled", st["workspace"]["lifecycle"])


if __name__ == "__main__":
    unittest.main()
