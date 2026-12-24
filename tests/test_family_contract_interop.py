"""Family contract interop: real Adovo exports must pass ovo-lab validators when a compatible checkout is present."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

from adovo.demo import run_crossborder_demo
from adovo.pace.family_bridge import project_family_task_surfaces
from adovo.store import PaceStore


def _find_ovo_lab() -> Path | None:
    candidates = []
    if os.environ.get("OVO_LAB_HOME"):
        candidates.append(Path(os.environ["OVO_LAB_HOME"]))
    if os.environ.get("OVO_FAMILY_ROOT"):
        root = Path(os.environ["OVO_FAMILY_ROOT"])
        candidates.extend([root, root / "ovo-lab"])
    here = Path(__file__).resolve()
    candidates.extend([here.parents[2] / "ovo-lab", here.parents[2] / "adovo-family-ovolab"])
    for candidate in candidates:
        schema = candidate / "contracts" / "task-state.schema.json"
        if schema.is_file() and (candidate / "ovo_acceptance" / "model.py").is_file():
            if '"adovo"' in schema.read_text(encoding="utf-8"):
                return candidate.resolve()
    return None


class TestFamilyContractInterop(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory()
        cls.ws = Path(cls._tmp.name) / "ws"
        cls.summary = run_crossborder_demo(cls.ws)
        cls.store = PaceStore(cls.ws)

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    def test_task_surfaces_local_shape(self) -> None:
        for lifecycle in ("draft", "awaiting_mandate", "match_blocked", "guard_paused", "maturing", "reconciled", "faulted"):
            self.store.update_state(lifecycle=lifecycle)
            surfaces = project_family_task_surfaces(self.store, task_id="task_interop_check")
            state = surfaces["task_state"]
            result = surfaces["task_result"]
            self.assertEqual(state["schema"], "ovo.task-state/1")
            self.assertEqual(state["product"], "adovo")
            self.assertIsInstance(state["authorization_ref"], str)
            self.assertTrue(state["contract_sha256"].startswith("sha256:"))
            self.assertTrue(state["last_event_hash"].startswith("sha256:"))
            self.assertEqual(result["status"] in ("running", "waiting_external", "needs_decision", "partial_result", "completed", "unable_to_complete"), True)
            self.assertEqual(result["user_decision_required"], result["status"] == "needs_decision")
            self.assertTrue(result["next_actions"])
        self.store.update_state(lifecycle="reconciled")

    def test_guard_pause_schema_is_product_local(self) -> None:
        text = (Path(__file__).resolve().parents[1] / "adovo" / "pace" / "mutation_gateway.py").read_text(encoding="utf-8")
        self.assertIn("SCHEMA_GUARD_PAUSE", text)
        self.assertNotIn("FAMILY_SCHEMA_PROBLEM_RESOLUTION", text)

    def test_exports_pass_shared_ovo_lab_validators(self) -> None:
        ovo_lab = _find_ovo_lab()
        if ovo_lab is None:
            self.skipTest("compatible local ovo-lab checkout not present")
        sys.path.insert(0, str(ovo_lab))
        try:
            from ovo_acceptance import adapters, execution_usage, model, proof
        finally:
            sys.path.pop(0)

        self.store.update_state(lifecycle="reconciled")
        surfaces = project_family_task_surfaces(self.store, task_id="task_demo_cb_01")
        self.assertEqual([], model.validate_task_state(surfaces["task_state"]))
        self.assertEqual([], model.validate_task_result(surfaces["task_result"]))

        for lifecycle in ("match_blocked", "awaiting_mandate", "faulted"):
            self.store.update_state(lifecycle=lifecycle)
            surfaces = project_family_task_surfaces(self.store, task_id="task_interop_state")
            self.assertEqual([], model.validate_task_state(surfaces["task_state"]), lifecycle)
            self.assertEqual([], model.validate_task_result(surfaces["task_result"]), lifecycle)
        self.store.update_state(lifecycle="reconciled")

        verovo_path = next((self.store.root / "exports").glob("verovo_*.json"))
        verovo = json.loads(verovo_path.read_text(encoding="utf-8"))
        self.assertEqual([], execution_usage.validate_execution_usage(verovo["execution_usage"]))

        cap = adapters.capability_descriptor("adovo")
        self.assertEqual([], model.validate_document(cap))

        bundle_result = model.validate_bundle(model.load_json(Path(self.summary["proof_bundle_dir"]) / "bundle.json"))
        self.assertTrue(bundle_result["ok"], bundle_result["errors"])
        proof_result = proof.validate_proof_bundle(Path(self.summary["proof_bundle_dir"]))
        self.assertEqual([], proof_result["errors"])
        self.assertEqual("PASS", proof_result["contract_validation"]["status"])
        self.assertEqual("BLOCKED", proof_result["status"], "P4 external buyer acceptance must stay UNCHECKED, never fake PASS")
        self.assertFalse(proof_result["ok"])


if __name__ == "__main__":
    unittest.main()
