"""Offline regression tests for 2026-12-25 sandbox repair work orders 02, 04 and F-MCP-01/F-CLI-01."""
from __future__ import annotations

import concurrent.futures
import io
import json
import os
import pty
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from adovo.cli import main as cli_main
from adovo.mcp import handle_jsonrpc_message, visible_tools
from adovo.pace.approval_authority import ApprovalAuthority, SCHEMA_APPROVAL_RECEIPT
from adovo.pace.creative_dna_gate import CreativeDnaInputError, DNA_AXES, check_creative_dna_diversity
from adovo.pace.mandate import (
    attach_independent_approval,
    create_draft_mandate,
    issue_signoff_token,
    mandate_content_sha256,
    require_active_signed_mandate,
    sign_mandate_cli_only,
    submit_mandate_approval_request,
    authorize_mutation_mandate,
)
from adovo.pace.mutation_gateway import stage_experiment_paused
from adovo.pace.proof_exporter import ProofExportError, export_family_proof_bundle
from adovo.store import PaceStore
from tests.approval_testkit import active_trust_store, approve_mandate, authority_for

REPO_ROOT = Path(__file__).resolve().parents[1]


def _load_ovo_acceptance():
    try:
        from ovo_acceptance import model as _model, proof as _proof
        return _model, _proof
    except ImportError:
        candidates = []
        if os.environ.get("OVO_LAB_HOME"):
            candidates.append(Path(os.environ["OVO_LAB_HOME"]))
        if os.environ.get("OVO_FAMILY_ROOT"):
            root = Path(os.environ["OVO_FAMILY_ROOT"])
            candidates.extend([root, root / "ovo-lab"])
        here = Path(__file__).resolve()
        candidates.extend([here.parents[2] / "ovo-lab", here.parents[2] / "adovo-family-ovolab"])
        for candidate in candidates:
            if (candidate / "ovo_acceptance" / "proof.py").is_file():
                sys.path.insert(0, str(candidate.resolve()))
                from ovo_acceptance import model as _model, proof as _proof
                return _model, _proof
        return None, None


def _dna(tag: str) -> dict:
    return {ax: ("%s_%s" % (tag, ax)) for ax in DNA_AXES}


class MandateAuthoritySecurityTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.store = PaceStore(self.root / "ws")
        self.store.init_home() if hasattr(self.store, "init_home") else None

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _draft(self, **kw) -> dict:
        base = {
            "brand_name": "SecCo", "storefront_platform": "shopify", "storefront_domain": "sec.example.com",
            "currency": "USD", "channels": [{"channel": "meta", "account_id": "act_sec"}],
            "daily_account_cap_minor": 60000, "arm_stop_loss_minor": 18000, "target_nc_cac_minor": 4500,
            "exclude_existing_customers_sha256": "excl_1",
        }
        base.update(kw)
        return create_draft_mandate(self.store, **base)

    def test_token_returns_no_nonce_and_self_sign_disabled_including_tty(self):
        draft = self._draft()
        tok = issue_signoff_token(self.store, draft["mandate_id"])
        self.assertNotIn("nonce", tok)
        self.assertEqual("PENDING_INDEPENDENT_APPROVAL", tok["status"])

        buf_out, buf_err = io.StringIO(), io.StringIO()
        with redirect_stdout(buf_out), redirect_stderr(buf_err):
            rc = cli_main(["--workspace", str(self.store.root), "mandate", "sign", "--mandate-id", draft["mandate_id"],
                           "--by", "AutoBot", "--token", "x", "--confirm", "APPROVE_ADOVO_MANDATE"])
        self.assertNotEqual(0, rc)
        self.assertNotIn("Traceback", buf_out.getvalue() + buf_err.getvalue())
        doc = json.loads(buf_out.getvalue())
        self.assertFalse(doc["ok"])
        self.assertEqual("PENDING_HUMAN_SIGNOFF", self.store.load_artifact("mandates", draft["mandate_id"])["status"])

        # Pseudo-TTY subprocess still cannot self-sign.
        env = dict(os.environ, PYTHONPATH=str(REPO_ROOT))
        master, slave = pty.openpty()
        try:
            proc = subprocess.Popen(
                [sys.executable, "-m", "adovo.cli", "--workspace", str(self.store.root), "mandate", "sign",
                 "--mandate-id", draft["mandate_id"], "--by", "AutoBot", "--token", tok.get("request_id", ""),
                 "--confirm", "APPROVE_ADOVO_MANDATE"],
                stdin=slave, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env,
            )
            out, err = proc.communicate(timeout=30)
        finally:
            os.close(master)
            os.close(slave)
        self.assertNotEqual(0, proc.returncode, out + err)
        self.assertEqual("PENDING_HUMAN_SIGNOFF", self.store.load_artifact("mandates", draft["mandate_id"])["status"])

    def test_independent_approval_receipt_positive_and_forgery_rejected(self):
        draft = self._draft()
        with self.assertRaises(PermissionError):
            require_active_signed_mandate(self.store, draft["mandate_id"])

        mandate, auth, receipt = approve_mandate(self.store, draft, with_parts=True, task_id="task_alpha")
        self.assertEqual("HUMAN_SIGNED", mandate["status"])
        checked = require_active_signed_mandate(self.store, draft["mandate_id"], task_id="task_alpha")
        self.assertEqual(mandate["mandate_id"], checked["mandate_id"])

        # Cross-task replay rejected.
        with self.assertRaises(PermissionError):
            require_active_signed_mandate(self.store, draft["mandate_id"], task_id="task_other")
        # Wrong account/channel rejected.
        with self.assertRaises(PermissionError):
            require_active_signed_mandate(self.store, draft["mandate_id"], action="stage_paused", channel="tiktok", account_id="bad_acct")

        # Forged receipt with attacker's key rejected.
        from adovo.pace.ed25519 import generate_seed, sign as esign
        from adovo.schemas import canonical_json_bytes

        fake = dict(receipt)
        fake["max_daily_budget_minor"] = 99999999
        fake.pop("signature_hex", None)
        fake["signature_hex"] = esign(generate_seed(), canonical_json_bytes(fake)).hex()
        with self.assertRaises(PermissionError):
            attach_independent_approval(self.store, self._draft()["mandate_id"], receipt=fake)

        # Unenrolled authority (agent-spawned authority) rejected.
        rogue_home = self.root / "rogue-authority"
        rogue = ApprovalAuthority(str(rogue_home), realm="production")
        rogue.enroll_in_trust_store(trust_store=str(self.root / "rogue-trust.json"))
        req2 = submit_mandate_approval_request(self.store, self._draft()["mandate_id"], authority_home=str(rogue_home), task_id="t2")
        tok_rogue = (rogue_home / "bootstrap-approver-token").read_text().strip()
        r2 = rogue.approve(req2["request_id"], approver_token=tok_rogue)
        with self.assertRaises(PermissionError):
            attach_independent_approval(self.store, req2["mandate_id"] if "mandate_id" in req2 else self.store.read_state()["active_mandate_id"], receipt=r2, trust_store=active_trust_store())

    def test_tamper_revocation_expiry_legacy_and_test_realm_rejected(self):
        draft = self._draft()
        mandate, auth, receipt = approve_mandate(self.store, draft, with_parts=True, task_id="task_exp")
        path = self.store.root / "mandates" / ("%s.json" % draft["mandate_id"])

        # Tamper on disk fails integrity check.
        clean_bytes = path.read_bytes()
        tampered = json.loads(clean_bytes.decode("utf-8"))
        tampered["budget_guards"]["daily_account_cap_minor"] = 999999
        path.write_text(json.dumps(tampered), encoding="utf-8")
        with self.assertRaises(PermissionError):
            require_active_signed_mandate(self.store, draft["mandate_id"])
        path.write_bytes(clean_bytes)
        store2_mandate = json.loads(clean_bytes.decode("utf-8"))

        # Revocation immediately blocks new execution authorization.
        approver_token = (auth.home / "bootstrap-approver-token").read_text().strip()
        auth.revoke(receipt["receipt_id"], approver_token=approver_token, reason="owner cancelled")
        with self.assertRaises(PermissionError):
            require_active_signed_mandate(self.store, draft["mandate_id"], action="stage_paused")

        # Legacy signature-only record is suspended for new writes.
        legacy = dict(store2_mandate)
        legacy.pop("approval", None)
        legacy["signature"] = {"signed_by": "self", "signed_at": "2026-12-25T00:00:00Z", "bound_content_sha256": legacy["content_sha256"]}
        path.write_text(json.dumps(legacy), encoding="utf-8")
        with self.assertRaises(PermissionError):
            require_active_signed_mandate(self.store, draft["mandate_id"])

        # Test-realm receipt rejected by production verifier even with valid signature and enrollment.
        test_store = PaceStore(self.root / "ws-test-realm")
        t_mandate, t_auth, t_receipt = approve_mandate(test_store, realm="synthetic_test", with_parts=True)
        with self.assertRaises(PermissionError):
            require_active_signed_mandate(test_store, t_mandate["mandate_id"])

        # Expiry enforced via clock advance.
        exp_store = PaceStore(self.root / "ws-expiry")
        exp_mandate, exp_auth, exp_receipt = approve_mandate(exp_store, ttl_seconds=60, with_parts=True)
        import adovo.pace.approval_authority as aa_mod

        with mock.patch.object(aa_mod, "_now", return_value=aa_mod._now() + aa_mod.timedelta(seconds=3600)):
            with self.assertRaises(PermissionError):
                require_active_signed_mandate(exp_store, exp_mandate["mandate_id"])

    def test_concurrent_approve_idempotent_and_single_use_atomic(self):
        draft = self._draft()
        auth = authority_for(self.store, realm="production")
        req = submit_mandate_approval_request(self.store, draft["mandate_id"], authority_home=str(auth.home), task_id="task_conc")
        tok = (auth.home / "bootstrap-approver-token").read_text().strip()

        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            receipts = list(pool.map(lambda _: auth.approve(req["request_id"], approver_token=tok, max_uses=1, scope=["adjust_budget"]), range(16)))
        self.assertEqual(1, len({r["receipt_id"] for r in receipts}))

        approve_mandate(self.store, draft, scope=["adjust_budget"], max_uses=1, task_id="task_conc")
        calls = []

        class FakeAdapter:
            execution_mode = "simulation"

        adp = FakeAdapter()

        def attempt(i):
            try:
                authorize_mutation_mandate(self.store, adapter=adp, action="adjust_budget", amount_minor=1000, idempotency_key="use-%d" % i, consume_use=True)
                return True
            except PermissionError:
                return False

        with concurrent.futures.ThreadPoolExecutor(max_workers=10) as pool:
            outcomes = list(pool.map(attempt, range(10)))
        self.assertEqual(1, sum(outcomes))

    def test_live_adapter_never_accepts_simulation_realm_and_zero_side_effects_on_negative(self):
        live_store = PaceStore(self.root / "ws-live-neg")
        t_mandate = approve_mandate(live_store, realm="synthetic_test", scope=["stage_paused"], with_parts=False, channels=[{"channel": "meta", "account_id": "act_1"}])

        class LiveSpyAdapter:
            execution_mode = "live_api"

            def create_paused_adset(self, **kw):
                raise AssertionError("adapter must never be called on unauthorized path")

        with self.assertRaises(PermissionError):
            stage_experiment_paused(live_store, plan_id="p_nonexist", match_id="m_nonexist", adapter=LiveSpyAdapter())


class ExternalAuthorityBoundaryTest(unittest.TestCase):
    def test_same_uid_trust_store_and_self_sign_chain_are_rejected_for_production(self):
        from tests.approval_testkit import REAL_REQUIRE_EXTERNAL_TRUST_STORE

        with tempfile.TemporaryDirectory() as td, mock.patch(
            "adovo.pace.mandate._require_external_trust_store",
            side_effect=REAL_REQUIRE_EXTERNAL_TRUST_STORE,
        ):
            root = Path(td)
            store = PaceStore(root / "ws")
            draft = create_draft_mandate(
                store, brand_name="AttackCo", storefront_platform="shopify",
                storefront_domain="attack.example.com", currency="USD",
                channels=[{"channel": "meta", "account_id": "act_attack"}],
                daily_account_cap_minor=10000, arm_stop_loss_minor=5000, target_nc_cac_minor=3000,
            )
            auth = ApprovalAuthority(str(root / "authority"), realm="production")
            trust = root / "trusted.json"
            auth.enroll_in_trust_store(trust_store=str(trust), broker_url="http://127.0.0.1:9")
            with self.assertRaises(PermissionError):
                REAL_REQUIRE_EXTERNAL_TRUST_STORE(str(trust))
            req = submit_mandate_approval_request(store, draft["mandate_id"], authority_home=str(auth.home))
            token = (auth.home / "bootstrap-approver-token").read_text().strip()
            receipt = auth.approve(req["request_id"], approver_token=token)
            with self.assertRaises(PermissionError):
                attach_independent_approval(
                    store, draft["mandate_id"], receipt=receipt, trust_store=str(trust)
                )
            self.assertEqual(
                "PENDING_HUMAN_SIGNOFF",
                store.load_artifact("mandates", draft["mandate_id"])["status"],
            )

    def test_enrolled_broker_cannot_be_replaced_by_unsigned_local_client(self):
        from adovo.pace.approval_authority import RemoteApprovalAuthorityClient
        from adovo.pace.ed25519 import generate_seed

        client = RemoteApprovalAuthorityClient("http://127.0.0.1:1", "00" * 32)
        with self.assertRaises(PermissionError):
            client._static_verify({}, {}, allow_test_realm=False)
        self.assertEqual(len(generate_seed()), 32)


class CreativeDiversityGateTest(unittest.TestCase):
    def test_vacuous_and_malformed_inputs_never_pass(self):
        r0 = check_creative_dna_diversity([])
        self.assertEqual("UNCHECKED", r0["verdict"])
        self.assertFalse(r0["passed"])
        self.assertEqual(0, r0["input_count"])

        r1 = check_creative_dna_diversity([{"creative_id": "a", "creative_dna": _dna("a")}])
        self.assertEqual("UNCHECKED", r1["verdict"])

        for bad in (
            [{"creative_id": "a"}],
            [{"creative_id": "a", "creative_dna": {k: v for k, v in _dna("a").items() if k != "pain_angle"}}],
            [{"creative_id": "a", "creative_dna": _dna("a")}, {"creative_id": "b", "dna": {}}],
            "not-a-list",
        ):
            with self.assertRaises(CreativeDnaInputError) as ctx:
                check_creative_dna_diversity(bad)
            self.assertIn("rejected", ctx.exception.report)
            self.assertIn("input_count", ctx.exception.report)
            self.assertIn("valid_count", ctx.exception.report)

        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "d.json"
            p.write_text(json.dumps({"wrong_key": []}), encoding="utf-8")
            out, err = io.StringIO(), io.StringIO()
            with redirect_stdout(out), redirect_stderr(err):
                rc = cli_main(["creative", "diversity", "--input", str(p)])
            self.assertEqual(2, rc)
            self.assertEqual("FAIL", json.loads(out.getvalue())["verdict"])
            self.assertNotIn("Traceback", out.getvalue() + err.getvalue())

    def test_three_and_four_axis_boundaries_and_clones(self):
        a = _dna("base")
        # Share exactly 3 axes -> PASS (max_shared_axes=3 default).
        b3 = dict(_dna("other"))
        for k in list(a)[:3]:
            b3[k] = a[k]
        r3 = check_creative_dna_diversity([{"creative_id": "a", "creative_dna": a}, {"creative_id": "b", "creative_dna": b3}])
        self.assertEqual("PASS", r3["verdict"])
        # Share exactly 4 axes -> FAIL.
        b4 = dict(_dna("other"))
        for k in list(a)[:4]:
            b4[k] = a[k]
        r4 = check_creative_dna_diversity([{"creative_id": "a", "creative_dna": a}, {"creative_id": "b", "creative_dna": b4}])
        self.assertEqual("FAIL", r4["verdict"])
        # max_shared_axes=4 allows 4 but not 5.
        r4_ok = check_creative_dna_diversity([{"creative_id": "a", "creative_dna": a}, {"creative_id": "b", "creative_dna": b4}], max_shared_axes=4)
        self.assertEqual("PASS", r4_ok["verdict"])
        clone = check_creative_dna_diversity([{"creative_id": "a", "creative_dna": a}, {"creative_id": "b", "creative_dna": dict(a)}])
        self.assertEqual("FAIL", clone["verdict"])


class ProofExportIntegrityTest(unittest.TestCase):
    def test_empty_workspace_refused_with_zero_residual_files(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            store = PaceStore(root / "ws")
            out_dir = root / "proof_out"
            with self.assertRaises(ProofExportError) as ctx:
                export_family_proof_bundle(store, out_dir=out_dir)
            self.assertTrue(ctx.exception.missing_inputs)
            self.assertFalse(out_dir.exists())

            buf_out, buf_err = io.StringIO(), io.StringIO()
            with redirect_stdout(buf_out), redirect_stderr(buf_err):
                rc = cli_main(["--workspace", str(root / "ws"), "export-proof", "--out-dir", str(out_dir)])
            self.assertNotEqual(0, rc)
            self.assertFalse(out_dir.exists(), "no half-package may remain")
            payload = json.loads(buf_out.getvalue())
            self.assertFalse(payload["ok"])
            json.loads(buf_out.getvalue())  # single parseable JSON document on stdout
            self.assertNotIn("Traceback", buf_out.getvalue() + buf_err.getvalue())

    def test_pending_acceptance_bundle_and_tamper_negatives(self):
        model, proof = _load_ovo_acceptance()
        if model is None or proof is None:
            self.skipTest("ovo-lab checkout not available for cross-repo proof validation")
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            store = PaceStore(root / "ws")
            # Produce non-empty hash-chained ledger events and independently approved mandate.
            approve_mandate(store)
            out_dir = root / "proof_ok"
            res = export_family_proof_bundle(store, out_dir=out_dir)
            self.assertEqual("BLOCKED", res["proof_status"])
            pr = proof.validate_proof_bundle(out_dir)
            self.assertEqual("PASS", pr["contract_validation"]["status"])
            self.assertEqual("BLOCKED", pr["status"])
            self.assertEqual("BLOCKED", pr["business_verdict"]["status"])
            self.assertFalse(pr["ok"])
            self.assertEqual([], pr["errors"])

            # Model validator rejects PASS without evidence even with deliverables present.
            bdoc = model.load_json(out_dir / "bundle.json")
            bdoc["acceptances"][0]["evidence_refs"] = []
            vb = model.validate_bundle(bdoc)
            self.assertFalse(vb["ok"])
            self.assertNotIn(vb["verdict"], ("PASS", "PASS_WITH_GAP"))

            # Tamper case 1: delete check evidence ref -> proof contract FAIL, business not PASS.
            import shutil

            for case in ("del_ref", "swap_file", "change_digest"):
                target = root / ("bundle_" + case)
                shutil.copytree(out_dir, target)
                if case == "del_ref":
                    cdoc = json.loads((target / "checks.json").read_text(encoding="utf-8"))
                    cdoc["checks"][0]["evidence_refs"] = []
                    (target / "checks.json").write_text(json.dumps(cdoc), encoding="utf-8")
                elif case == "swap_file":
                    ev_path = target / "artifacts" / "events.jsonl"
                    ev_path.write_bytes(ev_path.read_bytes() + b"\n")
                    # Also update proof.json artifact hash so only evidence source_hash catches content drift? Keep original to catch artifact mismatch.
                else:
                    pdoc = json.loads((target / "proof.json").read_text(encoding="utf-8"))
                    pdoc["artifacts"][0]["sha256"] = "sha256:" + "0" * 64
                    (target / "proof.json").write_text(json.dumps(pdoc), encoding="utf-8")
                r = proof.validate_proof_bundle(target)
                self.assertFalse(r["ok"], case)
                self.assertEqual("FAIL", r["contract_validation"]["status"], case)
                self.assertNotIn(r["business_verdict"]["status"], ("PASS", "PASS_WITH_GAP"), case)

            # Complete check evidence (P1-P4 simulated PASS) validates PASS code path; EXPIRED maps to EXPIRED.
            cdoc = json.loads((out_dir / "checks.json").read_text(encoding="utf-8"))
            for c in cdoc["checks"]:
                if c["status"] == "UNCHECKED":
                    c["status"] = "PASS"
                    c["evidence_refs"] = ["ev_workspace_state"]
                    if c["level"] == "P4":
                        c["checker"] = {"name": "synthetic-buyer-fixture", "version": "1", "independence": "external_observation"}
            (out_dir / "checks.json").write_text(json.dumps(cdoc), encoding="utf-8")
            r_pass = proof.validate_proof_bundle(out_dir)
            self.assertEqual("PASS", r_pass["status"], r_pass["errors"])
            self.assertEqual("PASS", r_pass["business_verdict"]["status"])

            cdoc["checks"][0]["status"] = "EXPIRED"
            (out_dir / "checks.json").write_text(json.dumps(cdoc), encoding="utf-8")
            r_exp = proof.validate_proof_bundle(out_dir)
            self.assertEqual("EXPIRED", r_exp["status"])
            self.assertFalse(r_exp["ok"])


class CliAndMcpContractTest(unittest.TestCase):
    def test_cli_structured_errors_without_traceback(self):
        with tempfile.TemporaryDirectory() as td:
            ws = str(Path(td) / "ws")
            cases = [
                ["--workspace", ws, "plan", "--spec", self._write_json(td, "spec.json", {"channel": "meta"})],
                ["--workspace", ws, "export-family", "--ledger-id", "led_missing"],
                ["--workspace", ws, "multi-market", "--input", self._write_json(td, "mm.json", {"bad": 1})],
                ["--workspace", ws, "geo-lift", "--input", self._write_json(td, "geo.json", {"bad": 1})],
                ["--workspace", ws, "project-angles", "--reasoning", self._write_json(td, "pr.json", {"wrong": []})],
                ["--workspace", ws, "--bogus-flag"],
            ]
            for argv in cases:
                out, err = io.StringIO(), io.StringIO()
                with redirect_stdout(out), redirect_stderr(err):
                    rc = cli_main(argv)
                self.assertIn(rc, (1, 2, 3), (argv, rc, out.getvalue()))
                self.assertNotIn("Traceback", out.getvalue() + err.getvalue(), argv)
                doc = json.loads(out.getvalue())
                self.assertFalse(doc["ok"])
                self.assertTrue(doc["code"])
                self.assertIn("field", doc)
                self.assertIn("retryable", doc)
                self.assertTrue(doc["next_step"])

    @staticmethod
    def _write_json(td: str, name: str, obj) -> str:
        p = Path(td) / name
        p.write_text(json.dumps(obj), encoding="utf-8")
        return str(p)

    def test_mcp_error_codes_schemas_and_business_rejections(self):
        def call(method, params=None, profile="task"):
            req = {"jsonrpc": "2.0", "id": 7, "method": method}
            if params is not None:
                req["params"] = params
            return handle_jsonrpc_message(req, profile=profile)

        self.assertEqual(-32601, call("no/such_method")["error"]["code"])
        r_unk = call("tools/call", {"name": "adovo_not_a_tool", "arguments": {}})
        self.assertEqual(-32602, r_unk["error"]["code"])
        self.assertIn("allowed", r_unk["error"]["data"])

        for prof in ("task", "full"):
            tools = visible_tools(prof)
            for t in tools:
                self.assertIn("inputSchema", t)
            for tool, args, want_field in (
                ("adovo_reconcile", {}, "arguments.plan_id"),
                ("adovo_export_family", {}, "arguments.ledger_id"),
                ("adovo_sync_upstream", {}, "arguments.projection_id"),
                ("adovo_plan_experiment", {}, "arguments.projection_id"),
            ):
                if prof == "task" and tool == "adovo_sync_upstream":
                    continue
                r = call("tools/call", {"name": tool, "arguments": args}, profile=prof)
                self.assertEqual(-32602, r.get("error", {}).get("code"), (prof, tool, r))
                self.assertEqual(want_field, r["error"]["data"]["field"])
            r_op = call("tools/call", {"name": "adovo_reconcile", "arguments": {"op": "bogus_op_xyz"}}, profile=prof)
            self.assertEqual(-32602, r_op["error"]["code"])
            self.assertIn("ledger", r_op["error"]["data"]["allowed"])

        # Business gate refusal returns tool result with isError=True (not JSON-RPC method error).
        with tempfile.TemporaryDirectory() as ws:
            r_biz = call("tools/call", {"name": "adovo_stage_paused", "arguments": {"workspace": ws, "plan_id": "p1", "match_id": "m1"}})
            self.assertIn("result", r_biz)
            self.assertTrue(r_biz["result"]["isError"])


if __name__ == "__main__":
    unittest.main()
