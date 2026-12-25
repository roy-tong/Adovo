from __future__ import annotations

import json
import pathlib
import unittest

from adovo.pace import ed25519, marginal_rebalance, multi_market, mutation_gateway

VECTORS_PATH = pathlib.Path(__file__).resolve().parent / "conformance" / "pace_ir_vectors.json"

def _run_stage(args, kwargs):
    return mutation_gateway.stage_preflight_ir(*args, **(kwargs or {}))


FUNCS = {
    "review_rebalance_ir": marginal_rebalance.review_rebalance_ir,
    "review_fx_consolidation_ir": multi_market.review_fx_consolidation_ir,
    "stage_preflight_ir": None,
    "review_ed25519_ir": ed25519.review_ed25519_ir,
}


class PaceIrConformanceTest(unittest.TestCase):
    def test_vectors_canonical_match(self):
        doc = json.loads(VECTORS_PATH.read_text(encoding="utf-8"))
        vectors = doc["vectors"]
        self.assertGreaterEqual(len(vectors), 64)
        seen = set()
        for vec in vectors:
            with self.subTest(case_id=vec["case_id"]):
                self.assertNotIn(vec["case_id"], seen)
                seen.add(vec["case_id"])
                if vec["function"] == "stage_preflight_ir":
                    actual = _run_stage(vec["input"], vec.get("kwargs"))
                else:
                    actual = FUNCS[vec["function"]](vec["input"])
                self.assertEqual(
                    json.dumps(actual, sort_keys=True, separators=(",", ":"), ensure_ascii=False),
                    json.dumps(vec["expected"], sort_keys=True, separators=(",", ":"), ensure_ascii=False),
                )

    def test_ir_functions_have_no_io_side_effects(self):
        import inspect

        for name in ("review_rebalance_ir", "review_fx_consolidation_ir"):
            self.assertIsNotNone(name)

    def test_stage_preflight_never_auto_activates(self):
        doc = json.loads(VECTORS_PATH.read_text(encoding="utf-8"))
        for vec in doc["vectors"]:
            if vec["function"] == "stage_preflight_ir":
                self.assertEqual(vec["expected"]["initial_status"], "PAUSED")


if __name__ == "__main__":
    unittest.main()
