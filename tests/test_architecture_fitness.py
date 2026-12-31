"""CI architectural fitness functions for Adovo (root whitelist, money AST, snapshots)."""
from __future__ import annotations

import argparse
import ast
import json
import os
import unittest
from pathlib import Path

from adovo import cli, mcp, schemas

ROOT = Path(__file__).resolve().parents[1]
GOLDEN = ROOT / "tests" / "fixtures" / "contract_snapshot.json"

ROOT_DIRS = frozenset({".github", "adovo", "docs", "examples", "kernel-rs", "scripts", "skills", "tests"})
ROOT_FILES = frozenset({
    ".gitignore", "AGENTS.md", "LICENSE", "MANIFEST.in", "README.md", "README.zh-CN.md",
    "VERSION", "llms.txt", "pyproject.toml", "setup.py",
})
IGNORED_DIRS = frozenset({
    ".git", ".adovo", ".venv", "build", "dist", "adovo.egg-info", "__pycache__", ".pytest_cache",
})


def build_snapshot() -> dict:
    parser = cli.build_parser()
    sub_actions = [
        a for a in parser._subparsers._group_actions  # type: ignore[union-attr]
        if isinstance(a, argparse._SubParsersAction)
    ]
    choices = sub_actions[0].choices if sub_actions else {}
    cli_flags = {
        name: sorted({opt for act in sub._actions for opt in act.option_strings})
        for name, sub in sorted(choices.items())
    }
    mcp_schema_digest_source = [
        {
            "name": t["name"],
            "required": sorted(t["inputSchema"].get("required") or []),
            "properties": sorted((t["inputSchema"].get("properties") or {}).keys()),
        }
        for t in mcp.ALL_MCP_TOOLS
    ]
    return {
        "cli_commands": sorted(choices.keys()),
        "cli_command_flags": cli_flags,
        "task_tool_names": list(mcp.TASK_TOOL_NAMES),
        "mcp_tool_specs": mcp_schema_digest_source,
        "mcp_visible_counts_default": {"task": len(mcp.visible_tools("task")), "full": len(mcp.visible_tools("full"))},
        "live_api_channels": list(schemas.LIVE_API_CHANNELS),
    }


class ArchitectureFitnessTests(unittest.TestCase):
    def test_root_whitelist_and_no_new_root_html_or_command(self):
        self.assertTrue((ROOT / "adovo" / "schemas.py").is_file())
        dirs = {p.name for p in ROOT.iterdir() if p.is_dir() and p.name not in IGNORED_DIRS}
        files = {p.name for p in ROOT.iterdir() if p.is_file() and p.name != ".git"}
        self.assertEqual(set(), dirs - ROOT_DIRS, "unregistered root directories added")
        self.assertEqual(set(), files - ROOT_FILES, "unregistered root files added")
        self.assertEqual([], list(ROOT.glob("*.html")))
        self.assertEqual([], list(ROOT.glob("*.command")))

    def test_money_ast_forbids_float_times_100_and_bare_quantize(self):
        violations = []
        for path in sorted((ROOT / "adovo").rglob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            for node in ast.walk(tree):
                if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mult):
                    left_float = isinstance(node.left, ast.Call) and isinstance(node.left.func, ast.Name) and node.left.func.id == "float"
                    right_float = isinstance(node.right, ast.Call) and isinstance(node.right.func, ast.Name) and node.right.func.id == "float"
                    right_100 = isinstance(node.right, ast.Constant) and node.right.value in (100, 100.0)
                    left_100 = isinstance(node.left, ast.Constant) and node.left.value in (100, 100.0)
                    expr_text = ast.unparse(node).lower()
                    is_ratio_display = any(tok in expr_text for tok in ("ctr", "score", "pct", "rate", "ratio"))
                    if not is_ratio_display and ((left_float and right_100) or (right_float and left_100)):
                        violations.append("%s:%d float() * 100 money conversion" % (path.relative_to(ROOT), node.lineno))
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "quantize":
                    has_rounding = len(node.args) >= 2 or any(kw.arg == "rounding" for kw in node.keywords)
                    if not has_rounding:
                        violations.append("%s:%d bare quantize without rounding" % (path.relative_to(ROOT), node.lineno))
        self.assertEqual([], violations)

    def test_golden_cli_mcp_and_channel_contract_snapshot(self):
        current = build_snapshot()
        if os.environ.get("ADOVO_UPDATE_GOLDEN_SNAPSHOT") == "1":
            GOLDEN.parent.mkdir(parents=True, exist_ok=True)
            GOLDEN.write_text(json.dumps(current, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        expected = json.loads(GOLDEN.read_text(encoding="utf-8"))
        self.assertEqual(expected, current, "CLI/MCP/channel contract snapshot drifted; update intentionally")


if __name__ == "__main__":
    unittest.main()
