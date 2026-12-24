"""Structural architecture invariants for Adovo.

Enforces OVO family redlines (no private paths, <=800 lines/file, zero
cross-product imports, <=12 MCP tools), separate planning/live channel contracts,
and RBAC separation-of-duties enforcement on gated PACE actions.
"""
from __future__ import annotations

import ast
import tempfile
import unittest
from pathlib import Path

from adovo import cli, mcp, schemas
from adovo.adapters import live_connectors
from adovo.pace.matrix_sync import export_folovo_lander_briefs
from adovo.pace.multi_market import consolidate_multi_market_storefronts
from adovo.pace.rbac_approval import ROLE_PERMISSIONS, record_role_approval
from adovo.store import PaceStore

ADOVO_SRC = Path(schemas.__file__).resolve().parent
SIBLING_IMPORTS = {"askovo", "growovo", "verovo", "buyer_ledger", "verovo_healthcheck", "folovo", "vidovo", "uep", "agent360", "resovo"}
FORBIDDEN_MARKERS = ("/Users/roytong", "/Users/tongxiarui", "05-工具中心", "03-个人与求职", "03-个人思考")


class AdovoArchitectureInvariantsTest(unittest.TestCase):
    def test_ovo_redlines_paths_sizes_imports_and_mcp_budget(self):
        self.assertLessEqual(len(mcp.TASK_TOOL_NAMES), 12)
        all_names = {t["name"] for t in mcp.ALL_MCP_TOOLS}
        self.assertTrue(set(mcp.TASK_TOOL_NAMES) <= all_names, "TASK_TOOL_NAMES contains unregistered tool")
        for path in sorted(ADOVO_SRC.rglob("*.py")):
            text = path.read_text(encoding="utf-8")
            self.assertLessEqual(len(text.splitlines()), 800, f"{path.name} exceeded 800-line ceiling")
            for marker in FORBIDDEN_MARKERS:
                self.assertNotIn(marker, text, f"Personal path leak {marker!r} in {path}")
            tree = ast.parse(text)
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        self.assertNotIn(alias.name.split(".")[0], SIBLING_IMPORTS)
                elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                    self.assertNotIn(node.module.split(".")[0], SIBLING_IMPORTS)

    def test_supported_channels_ssot_in_cli_and_connectors(self):
        parser = cli.build_parser()
        sub = next(a for a in parser._actions if hasattr(a, "choices") and isinstance(a.choices, dict))
        expected_adapters = ("loopback", *schemas.LIVE_API_CHANNELS)
        for cmd in ("stage", "activate", "guard"):
            p = sub.choices[cmd]
            act = next(a for a in p._actions if a.dest == "adapter")
            self.assertEqual(expected_adapters, tuple(act.choices), f"CLI {cmd} --adapter drifted from LIVE_API_CHANNELS")
        off = sub.choices["export-offline"]
        plat = next(a for a in off._actions if a.dest == "platform")
        self.assertEqual(("generic", "auto", *schemas.SUPPORTED_CHANNELS), tuple(plat.choices))
        with self.assertRaises(ValueError) as ctx:
            live_connectors.build_channel_adapter("unsupported_channel")
        for ch in schemas.LIVE_API_CHANNELS:
            self.assertIn(ch, str(ctx.exception))
        self.assertIn("export-offline", str(ctx.exception))

    def test_rbac_gates_fx_consolidation_and_pdp_briefs_by_role(self):
        self.assertIn("approve_pdp_brief", ROLE_PERMISSIONS["operator"])
        self.assertIn("approve_fx_table", ROLE_PERMISSIONS["finance"])
        with tempfile.TemporaryDirectory() as td:
            store = PaceStore(Path(td))
            store.save_artifact("exports", "fb_001", {
                "feedback_id": "fb_001",
                "signals": [{"classification": "STOREFRONT_CHECKOUT_BOTTLENECK", "pain_node_id": "pain_1", "observed_ctr": 0.04}],
            })

            # Missing approval rejected when require_approval=True
            with self.assertRaises(PermissionError):
                consolidate_multi_market_storefronts(
                    store,
                    reporting_currency="USD",
                    fx_rates_to_reporting={"EUR": 1.1},
                    fx_effective_date="2026-12-20",
                    markets=[{"market": "US", "currency": "USD", "ad_spend_minor": 1000, "net_revenue_minor": 3000, "gross_profit_minor": 1500, "verified_new_customers": 10}],
                    require_approval=True,
                )

            # Finance role can approve FX table; operator role can approve PDP briefs
            fx_apr = record_role_approval(store, actor="cfo", role="finance", action="approve_fx_table", target_artifact_id="fx_202612")
            fx_doc = consolidate_multi_market_storefronts(
                store,
                reporting_currency="USD",
                fx_rates_to_reporting={"EUR": 1.1},
                fx_effective_date="2026-12-20",
                markets=[{"market": "US", "currency": "USD", "ad_spend_minor": 1000, "net_revenue_minor": 3000, "gross_profit_minor": 1500, "verified_new_customers": 10}],
                approval_id=fx_apr["approval_id"],
                require_approval=True,
            )
            self.assertEqual("APPROVED", fx_doc["approval_status"])
            self.assertEqual(fx_apr["approval_id"], fx_doc["approval_id"])

            pdp_apr = record_role_approval(store, actor="ops-lead", role="operator", action="approve_pdp_brief", target_artifact_id="fb_001")
            pdp_doc = export_folovo_lander_briefs(
                store,
                feedback_id="fb_001",
                storefront_domain="demo.example.com",
                approval_id=pdp_apr["approval_id"],
                require_approval=True,
            )
            self.assertEqual("APPROVED", pdp_doc["approval_status"])
            self.assertEqual(pdp_apr["approval_id"], pdp_doc["approval_id"])

            # Cross-action misuse rejected (FX approval cannot unlock PDP brief)
            with self.assertRaises(PermissionError):
                export_folovo_lander_briefs(
                    store,
                    feedback_id="fb_001",
                    storefront_domain="demo.example.com",
                    approval_id=fx_apr["approval_id"],
                    require_approval=True,
                )


if __name__ == "__main__":
    unittest.main()
