"""Tickets AD-1305 and AD-1306 controlled write and honest external L3 gates."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from adovo.adapters.ads_channels import LoopbackAdPlatformAdapter
from adovo.adapters.read_base import record_connector_smoke
from adovo.pace.angle_projection import project_from_askovo_reasoning
from adovo.pace.controlled_write import run_controlled_write_canary
from adovo.pace.experiment_ir import compile_experiment_plan
from adovo.mcp import handle_jsonrpc_message
from adovo.pace.l3_acceptance import attach_l3_evidence, create_l3_pilot_protocol, evaluate_l3_pilot, export_l3_protocol_bundle, issue_l3_review_token
from adovo.pace.mandate import CONFIRMATION_PHRASE, create_draft_mandate, issue_signoff_token, sign_mandate_cli_only
from adovo.pace.message_match import check_experiment_message_match
from adovo.store import PaceStore


class ControlledAndL3Test(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.ws = Path(self.tmp.name)
        self.store = PaceStore(self.ws)
        draft = create_draft_mandate(
            self.store, brand_name="Canary", storefront_platform="shopify", storefront_domain="canary.example.com",
            currency="USD", channels=[{"channel": "meta", "account_id": "act_1"}],
            daily_account_cap_minor=50000, arm_stop_loss_minor=15000, target_nc_cac_minor=5000,
            exclude_existing_customers_sha256="buyerhash",
        )
        tok = issue_signoff_token(self.store, draft["mandate_id"])
        self.mandate = sign_mandate_cli_only(self.store, draft["mandate_id"], signed_by="owner", token_nonce=tok["nonce"], confirmation_phrase=CONFIRMATION_PHRASE)
        reasoning = self.ws / "reasoning.json"
        reasoning.write_text(json.dumps({"chains": [{
            "chain_id": "CN", "status": "validated", "scene": {"trigger": "sizing"},
            "user": {"role": "runner"}, "pain": {"id": "p1", "statement": "blisters", "evidence_ids": ["e1"], "evidence_grade": "E2"},
            "need": {"desired_outcome": "comfort", "backed_claims": ["fit test"]},
        }]}), encoding="utf-8")
        proj = project_from_askovo_reasoning(self.store, str(reasoning))
        self.plan = compile_experiment_plan(
            self.store, projection_id=proj["projection_id"], channel="meta", campaign_name="Canary",
            arms=[{"arm_id": "arm_c", "pain_node_id": "p1", "proof_mechanism": "unboxing_ugc_demo", "creative_format": "video_9x16",
                   "hook_headline": "blisters fit test", "offer_price_minor": 19900, "sku_id": "SKU1",
                   "landing_url": "https://canary.example.com/p", "daily_budget_minor": 10000}],
        )
        html = ('<html><body><h1>Comfort fit test</h1><script type="application/ld+json">'
                '{"@type":"Product","sku":"SKU1","offers":{"price":"199.00","priceCurrency":"USD","availability":"https://schema.org/InStock"}}'
                '</script></body></html>')
        self.match = check_experiment_message_match(self.store, plan_id=self.plan["plan_id"], page_snapshots={
            "arm_c": {"http_status": 200, "final_url": self.plan["arms"][0]["tagged_url"], "html": html},
        })
        self.assertEqual("PASS", self.match["verdict"])

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_1305_canary_preflight_timeout_and_no_auto_activate(self) -> None:
        live_block = run_controlled_write_canary(self.store, plan_id=self.plan["plan_id"], match_id=self.match["match_id"], candidate_channel="meta", adapter=LoopbackAdPlatformAdapter())
        self.assertEqual("BLOCKED", live_block["verdict"])
        self.assertEqual([], live_block["created_receipts"])

        adapter = LoopbackAdPlatformAdapter(simulate_timeout_once=True, state_file=self.store.root / "canary-remote.json")
        result = run_controlled_write_canary(
            self.store, plan_id=self.plan["plan_id"], match_id=self.match["match_id"],
            candidate_channel="meta", adapter=adapter, mode="injected_test",
        )
        self.assertEqual("INJECTED_TEST_VERIFIED", result["status"])
        self.assertFalse(result["activated"])
        self.assertEqual("readback_verified", result["created_receipts"][0]["state"])
        with (self.store.root / "canary-remote.json").open() as handle:
            self.assertEqual(1, len(json.load(handle)["by_remote_id"]))

        live_proof = {
            "environment": "production", "live_permission_verified": True, "scopes": ["ads_write"],
            "pause_semantics_supported": True, "readback_supported": True, "evidence_sha256": "d" * 64,
        }
        # Same plan reuses idempotent claim; live canary still requires a named human confirmation.
        missing_human = run_controlled_write_canary(
            self.store, plan_id=self.plan["plan_id"], match_id=self.match["match_id"], candidate_channel="meta",
            adapter=adapter, permission_proof=live_proof, mode="live_candidate", canary_confirmed_by="",
        )
        self.assertEqual("BLOCKED", missing_human["verdict"])

    def test_smoke_evidence_and_l3_never_self_certify(self) -> None:
        smoke = record_connector_smoke(self.store, provider="meta", mode="injected_test", http_status=200, endpoint="insights", response_sha256="e" * 64)
        self.assertFalse(smoke["connectivity_verified"])
        with self.assertRaises(ValueError):
            record_connector_smoke(self.store, provider="meta", mode="live_read", http_status=500, endpoint="insights", response_sha256="bad")

        spec = {"customer_name": "External Buyer", "objective": "sales", "control_definition": "prior cohort", "success_rule": "pre-registered", "stop_rule": "stop loss", "maturation_days": 0, "currency": "USD"}
        pilot = create_l3_pilot_protocol(self.store, global_scenario=spec, cn_scenario=spec, mandate_id=self.mandate["mandate_id"])
        file_path = self.ws / "evidence.txt"
        file_path.write_text("evidence", encoding="utf-8")
        acceptance_path = self.ws / "acceptance.json"
        acceptance_path.write_text(json.dumps({"verdict": "PASS", "signed_by": "Someone", "is_customer_authority": True, "evidence_classification": "synthetic"}), encoding="utf-8")
        for key in ("global_storefront", "cn_business"):
            for evidence_type in ("mandate", "execution_receipt", "orders", "settlements", "anomaly_log"):
                attach_l3_evidence(self.store, pilot_id=pilot["pilot_id"], scenario_key=key, evidence_type=evidence_type, source_path=str(file_path))
            attach_l3_evidence(self.store, pilot_id=pilot["pilot_id"], scenario_key=key, evidence_type="customer_acceptance", source_path=str(acceptance_path))
        status = evaluate_l3_pilot(self.store, pilot_id=pilot["pilot_id"])
        self.assertEqual("EXTERNAL_GATE_PENDING", status["status"])
        self.assertEqual("UNPROVEN", status["verdict"])
        exported = export_l3_protocol_bundle(self.store, pilot_id=pilot["pilot_id"], out_dir=str(self.ws / "l3_bundle"))
        self.assertEqual("EXTERNAL_GATE_PENDING", exported["status"])
        self.assertTrue((self.ws / "l3_bundle" / "evidence-references.json").is_file())
        mcp_token = handle_jsonrpc_message({"jsonrpc": "2.0", "id": 9, "method": "tools/call", "params": {"name": "adovo_export_family", "arguments": {"workspace": str(self.ws), "op": "l3_token", "payload": {"pilot_id": pilot["pilot_id"]}}}}, profile="task")
        self.assertTrue(mcp_token["result"]["isError"])
        token = issue_l3_review_token(self.store, pilot_id=pilot["pilot_id"])
        without_valid_token = evaluate_l3_pilot(self.store, pilot_id=pilot["pilot_id"], real_world_session=True, token_nonce="wrong", confirmation_phrase="VERIFY_REAL_EXTERNAL_L3")
        self.assertEqual("EXTERNAL_GATE_PENDING", without_valid_token["status"])
        with self.assertRaises(ValueError):
            create_l3_pilot_protocol(self.store, global_scenario={**spec, "customer_name": "TODO"}, cn_scenario=spec, mandate_id=self.mandate["mandate_id"])


if __name__ == "__main__":
    unittest.main()
