from __future__ import annotations

import json
import unittest
from pathlib import Path

from adovo.pace import marginal_rebalance, multi_market, mutation_gateway, ed25519
from adovo.pace.rust_ir import kernel_binary


VECTORS = Path(__file__).parent / "conformance" / "pace_ir_vectors.json"


class PaceRustKernelTest(unittest.TestCase):
    def test_all_64_vectors_match_rust(self):
        binary = kernel_binary()
        if not binary:
            self.skipTest("optional Adovo Rust kernel binary not built")
        functions = {
            "review_rebalance_ir": marginal_rebalance.review_rebalance_ir,
            "review_fx_consolidation_ir": multi_market.review_fx_consolidation_ir,
            "stage_preflight_ir": mutation_gateway.stage_preflight_ir,
            "review_ed25519_ir": ed25519.review_ed25519_ir,
        }
        vectors = json.loads(VECTORS.read_text(encoding="utf-8"))["vectors"]
        self.assertEqual(64, len(vectors))
        for vector in vectors:
            with self.subTest(vector=vector["case_id"]):
                kwargs = dict(vector.get("kwargs") or {}, backend="rust", binary=binary)
                args = vector["input"] if vector["function"] == "stage_preflight_ir" else (vector["input"],)
                self.assertEqual(vector["expected"], functions[vector["function"]](*args, **kwargs))

    def test_shadow_mode_and_python_fallback(self):
        binary = kernel_binary()
        if not binary:
            self.skipTest("optional Adovo Rust kernel binary not built")
        sample = json.loads(VECTORS.read_text(encoding="utf-8"))["vectors"][0]["input"]
        self.assertEqual("PASS", marginal_rebalance.review_rebalance_ir(sample, backend="shadow", binary=binary)["verdict"])
        self.assertEqual(marginal_rebalance.review_rebalance_ir(sample, backend="python"),
                         marginal_rebalance.review_rebalance_ir(sample, backend="rust", binary="/missing/adovo-kernel"))


    def test_crate_python_and_version_file_match(self):
        import re
        cargo = (Path(__file__).parents[1] / "kernel-rs" / "Cargo.toml").read_text(encoding="utf-8")
        version = re.search(r'(?m)^version = "([^"]+)"', cargo).group(1)
        self.assertEqual(version, (Path(__file__).parents[1] / "VERSION").read_text().strip())


if __name__ == "__main__":
    unittest.main()
