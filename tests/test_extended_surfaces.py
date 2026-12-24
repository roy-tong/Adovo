"""Extended CLI/MCP surfaces share one operation router."""
from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from adovo.cli import main as cli_main
from adovo.mcp import handle_jsonrpc_message


class ExtendedSurfacesTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.ws = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _call(self, args):
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = cli_main(args)
        return rc, json.loads(buf.getvalue())

    def test_cli_ops_strategy_compare_and_connector_route(self) -> None:
        rc, caps = self._call(["--workspace", str(self.ws), "ops", "--op", "channel_capabilities"])
        self.assertEqual(0, rc)
        self.assertEqual(11, len(caps["channels"]))

        spec = self.ws / "strategy.json"
        spec.write_text(json.dumps({
            "objective": "sales", "currency": "USD", "daily_budget_minor": 90000, "target_nc_cac_minor": 10000,
            "channels": ["meta", "google"], "region": "GLOBAL", "compare": True,
        }), encoding="utf-8")
        rc, scenarios = self._call(["strategy", "--input", str(spec)])
        self.assertEqual(0, rc)
        self.assertEqual(3, len(scenarios["scenarios"]))

        with patch("adovo.cli.run_connector_read", return_value=[{"channel": "x", "spend_minor": 100}]) as mocked:
            rc, result = self._call(["connector", "--provider", "x", "--op", "stats", "--account-id", "acct", "--input", str(spec)])
            self.assertEqual(0, rc)
            self.assertTrue(result["read_only"])
            self.assertTrue(mocked.called)

    def test_mcp_extended_ops_and_ten_tool_budget(self) -> None:
        def call(name, arguments):
            response = handle_jsonrpc_message({
                "jsonrpc": "2.0", "id": 1, "method": "tools/call",
                "params": {"name": name, "arguments": arguments},
            }, profile="task")
            assert response is not None
            return response["result"]

        result = call("adovo_plan_experiment", {"workspace": str(self.ws), "op": "channel_capabilities"})
        self.assertFalse(result["isError"])
        payload = json.loads(result["content"][0]["text"])
        self.assertEqual(11, len(payload["channels"]))

        result = call("adovo_reconcile", {
            "workspace": str(self.ws), "op": "outcomes",
            "payload": {"currency": "USD", "raw_events": [{"channel": "meta", "source_record_id": "O9", "outcome_event": "new_customer_order", "source_kind": "order_system", "gross_amount_minor": 5000}]},
        })
        self.assertFalse(result["isError"])
        outcome = json.loads(result["content"][0]["text"])
        self.assertEqual(5000, outcome["summary"]["verified_net_cash_minor"])

        tools = handle_jsonrpc_message({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, profile="task")["result"]["tools"]
        self.assertEqual(10, len(tools))


if __name__ == "__main__":
    unittest.main()
