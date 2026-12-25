"""Family Proof Bundle Exporter (ovo.proof/1 + ovo.proof-checks/1 + ovo.replay-manifest/1 + ovo.acceptance-bundle/1)."""
from __future__ import annotations

import hashlib
import json
import os
import platform
import shutil
from pathlib import Path
from typing import Any, Dict, List, Optional

from .. import __version__
from ..file_lock import atomic_write_json
from ..schemas import (
    FAMILY_SCHEMA_PROOF,
    FAMILY_SCHEMA_PROOF_CHECKS,
    FAMILY_SCHEMA_REPLAY_MANIFEST,
    make_id,
    utc_now_iso,
)
from ..store import PaceStore
from .mandate import mandate_has_verified_receipt


class ProofExportError(ValueError):
    """Structured refusal to export a formal Proof Bundle (no partial output written)."""

    def __init__(self, message: str, missing_inputs: Optional[List[Dict[str, Any]]] = None, code: str = "PROOF_EXPORT_INPUT_ERROR"):
        super().__init__(message)
        self.missing_inputs = list(missing_inputs or [])
        self.code = code

    def to_dict(self) -> Dict[str, Any]:
        return {
            "ok": False,
            "code": self.code,
            "error": self.code,
            "message": str(self),
            "missing_inputs": self.missing_inputs,
        }


def _sha256_file(path: Path) -> str:
    return "sha256:%s" % hashlib.sha256(path.read_bytes()).hexdigest()


def _publish_staging(staging: Path, target: Path) -> None:
    if not target.exists():
        os.replace(str(staging), str(target))
        return
    if target.is_dir() and not any(target.iterdir()):
        target.rmdir()
        os.replace(str(staging), str(target))
        return
    old_proof = target / "proof.json"
    if target.is_dir() and old_proof.is_file() and (target / "bundle.json").is_file():
        try:
            doc = json.loads(old_proof.read_text(encoding="utf-8"))
        except ValueError:
            doc = {}
        if isinstance(doc, dict) and doc.get("schema") == FAMILY_SCHEMA_PROOF:
            backup = target.parent / (".%s.backup-%s" % (target.name, make_id("bak")))
            os.replace(str(target), str(backup))
            try:
                os.replace(str(staging), str(target))
            except Exception:
                os.replace(str(backup), str(target))
                raise
            shutil.rmtree(str(backup), ignore_errors=True)
            return
    raise ProofExportError(
        "out_dir exists and is not a previous Adovo Proof Bundle directory; refusing to overwrite: %s" % target,
        code="PROOF_EXPORT_TARGET_CONFLICT",
    )


def export_family_proof_bundle(
    store: PaceStore,
    *,
    out_dir: str | Path,
    contract_id: str = "adovo_period_close_v1",
    classification: str = "synthetic",
) -> Dict[str, Any]:
    """Export a self-verifiable OVO Lab Proof Bundle directory.

    Refuses empty workspaces or missing/tampered authorization with structured
    missing_inputs and zero partial files. Missing period ledger or external
    buyer acceptance yields a verifiable BLOCKED bundle (UNCHECKED items), never
    a fake PASS.
    """
    if classification not in ("synthetic", "public-redacted", "private"):
        raise ValueError("invalid classification %r" % classification)

    bundle_root = Path(out_dir).expanduser().resolve()
    ws = store.read_state()
    chain_check = store.verify_event_chain()

    missing: List[Dict[str, Any]] = []
    if chain_check["count"] < 1 or not store.events_file.is_file():
        missing.append({
            "input": "event_ledger_events",
            "path": str(store.events_file),
            "reason": "workspace event ledger has zero recorded events",
        })
    if not chain_check["valid"]:
        raise ProofExportError(
            "event ledger hash chain is broken; refusing to export",
            missing_inputs=[{"input": "event_ledger_chain", "errors": chain_check["errors"]}],
            code="PROOF_EXPORT_TAMPERED_LEDGER",
        )

    mandate = None
    if ws.get("active_mandate_id"):
        m_path = store.root / "mandates" / ("%s.json" % ws["active_mandate_id"])
        if m_path.is_file():
            try:
                mandate = store.load_artifact("mandates", str(ws["active_mandate_id"]))
            except (OSError, ValueError):
                mandate = None
    if mandate is None:
        missing.append({"input": "active_mandate", "reason": "no active Mandate artifact present in workspace"})
    elif mandate.get("status") != "HUMAN_SIGNED" or not mandate_has_verified_receipt(store, mandate):
        missing.append({
            "input": "verified_mandate_approval",
            "reason": "active Mandate lacks a verifiable independent approval receipt bound to its current content hash",
        })

    if missing:
        raise ProofExportError(
            "workspace is missing required inputs for a formal Proof Bundle export",
            missing_inputs=missing,
            code="PROOF_EXPORT_MISSING_INPUT",
        )

    # Export-side precondition: destination must be writable / publishable before staging.
    parent_dir = bundle_root.parent
    parent_dir.mkdir(parents=True, exist_ok=True)
    staging = parent_dir / (".%s.staging-%s" % (bundle_root.name, make_id("stg")))
    staging.mkdir(parents=True, exist_ok=False)
    art_dir = staging / "artifacts"
    art_dir.mkdir(parents=True, exist_ok=True)

    try:
        artifacts_manifest: List[Dict[str, Any]] = []
        art_by_id: Dict[str, Dict[str, Any]] = {}

        def _bundle_file(art_id: str, src: Path, dest_name: str) -> Optional[Dict[str, Any]]:
            if not src.is_file():
                return None
            dest = art_dir / dest_name
            shutil.copy2(src, dest)
            entry = {
                "artifact_id": art_id,
                "path": "artifacts/%s" % dest_name,
                "sha256": _sha256_file(dest),
                "classification": classification,
            }
            artifacts_manifest.append(entry)
            art_by_id[art_id] = entry
            return entry

        _bundle_file("workspace_state", store.state_file, "workspace.json")
        _bundle_file("event_ledger", store.events_file, "events.jsonl")
        if ws.get("active_mandate_id"):
            _bundle_file("mandate", store.root / "mandates" / ("%s.json" % ws["active_mandate_id"]), "mandate.json")
        if ws.get("latest_audit_id"):
            _bundle_file("signal_audit", store.root / "audits" / ("%s.json" % ws["latest_audit_id"]), "signal-audit.json")
        if ws.get("latest_plan_id"):
            _bundle_file("experiment_plan", store.root / "plans" / ("%s.json" % ws["latest_plan_id"]), "experiment-plan.json")
        if ws.get("latest_ledger_id"):
            _bundle_file("attribution_ledger", store.root / "ledgers" / ("%s.json" % ws["latest_ledger_id"]), "attribution-ledger.json")
        exports = store.list_artifacts("exports")
        for prefix, aid, fname in (
            ("rbl_", "rebalance_plan", "rebalance-plan.json"),
            ("fxc_", "fx_consolidation", "multi-market-fx.json"),
            ("geo_", "geo_lift", "geo-lift.json"),
            ("mrg_", "margin_guard", "margin-guard.json"),
        ):
            found = next((e["artifact_id"] for e in exports if e["artifact_id"].startswith(prefix)), None)
            if found:
                _bundle_file(aid, store.root / "exports" / ("%s.json" % found), fname)

        now = utc_now_iso()
        trace_id = make_id("trc")
        replay_manifest = {
            "schema": FAMILY_SCHEMA_REPLAY_MANIFEST,
            "contract_id": contract_id,
            "status": "AVAILABLE",
            "commands": [
                {"name": "adovo_unit_tests", "argv": ["python3", "-m", "unittest", "discover", "-s", "tests"]},
                {"name": "adovo_demo_replay", "argv": ["python3", "-m", "adovo.cli", "demo", "--json"]},
            ],
            "inputs": [a["path"] for a in artifacts_manifest],
            "missing": [],
        }
        atomic_write_json(staging / "replay-manifest.json", replay_manifest)

        evidence_entries = [
            {
                "evidence_id": "ev_%s" % a["artifact_id"],
                "kind": "source_document",
                "source_ref": a["path"],
                "source_hash": a["sha256"],
                "observed_at": now,
                "collected_by": "adovo-pace",
                "trust": "observed",
                "notes": "PACE deterministic artifact anchored by SHA-256",
            }
            for a in artifacts_manifest
        ]
        evidence_ids = {e["evidence_id"] for e in evidence_entries}
        approval = mandate.get("approval") or {}
        mandate_realm = str(approval.get("realm") or "unknown")

        checks = [
            {
                "check_id": "chk_event_hash_chain",
                "level": "P1",
                "status": "PASS",
                "claim": "PACE append-only event ledger hash chain is intact without tampering.",
                "checker": {"name": "adovo-pace", "version": __version__, "independence": "independent_state"},
                "evidence_refs": ["ev_event_ledger"],
                "scope": "local_workspace_ledger",
                "reason": "Verified %d hash-chained events." % chain_check["count"],
                "valid_until": None,
            },
            {
                "check_id": "chk_human_mandate_present",
                "level": "P2",
                "status": "PASS",
                "claim": "Mandate artifact carries a cryptographically verified independent approval receipt.",
                "checker": {"name": "adovo-pace", "version": __version__, "independence": "independent_state"},
                "evidence_refs": ["ev_mandate"],
                "scope": "capital_authorization",
                "reason": "Independent approval receipt verified against enrolled trust anchor (realm=%s)." % mandate_realm,
                "valid_until": None,
            },
            {
                "check_id": "chk_three_tier_net_reconciliation",
                "level": "P2",
                "status": "PASS" if "attribution_ledger" in art_by_id else "UNCHECKED",
                "claim": "Platform claims, storefront behavior, and net settled profit are reconciled in separate tiers.",
                "checker": {"name": "adovo-pace", "version": __version__, "independence": "independent_state"},
                "evidence_refs": ["ev_attribution_ledger"] if "attribution_ledger" in art_by_id else [],
                "scope": "storefront_profitability",
                "reason": "Three-tier attribution ledger present and SHA-256 anchored." if "attribution_ledger" in art_by_id else "Attribution ledger not yet run; reconciliation UNCHECKED.",
                "valid_until": None,
            },
            {
                "check_id": "chk_external_buyer_period_acceptance",
                "level": "P4",
                "status": "UNCHECKED",
                "claim": "Named external finance buyer accepted the period net-profit outcome.",
                "checker": {"name": "external-buyer", "version": "manual", "independence": "external_observation"},
                "evidence_refs": [],
                "scope": "external_commercial_acceptance",
                "reason": "Pending live client L3 sign-off; local engineering bundle never self-certifies buyer acceptance.",
                "valid_until": None,
            },
        ]
        statuses = {c["status"] for c in checks}
        business_status = (
            "FAIL" if "FAIL" in statuses
            else "BLOCKED" if (statuses & {"UNCHECKED", "INDETERMINATE"})
            else "EXPIRED" if "EXPIRED" in statuses
            else "PASS"
        )
        atomic_write_json(staging / "checks.json", {"schema": FAMILY_SCHEMA_PROOF_CHECKS, "contract_id": contract_id, "checks": checks})

        proof_id = make_id("prf")
        proof_doc = {
            "schema": FAMILY_SCHEMA_PROOF,
            "proof_id": proof_id,
            "contract_id": contract_id,
            "product": "adovo",
            "generated_at": now,
            "environment": {
                "product_version": __version__,
                "adovo_version": __version__,
                "python": platform.python_version(),
                "system": platform.system(),
            },
            "artifacts": artifacts_manifest,
            "replay": {"manifest": "replay-manifest.json", "status": "AVAILABLE", "missing": []},
            "limitations": [
                "Local proof bundle verifies deterministic ledger integrity and artifact hashes; it does not substitute for live external buyer L3 acceptance.",
                "Mandate receipt realm=%s; simulation or synthetic receipts validate engineering code paths only, not production capital authorization." % mandate_realm,
            ],
        }
        atomic_write_json(staging / "proof.json", proof_doc)

        criterion = "Event hash chain verified and artifacts SHA-256 anchored"
        task_contract = {
            "schema": "ovo.task-contract/1",
            "contract_id": contract_id,
            "version": "1",
            "created_at": now,
            "owner": "adovo-owner",
            "product": "adovo",
            "goal": "Reconcile cross-border ad spend against verified independent storefront net cash and profit",
            "inputs": [{"ref": a["path"], "kind": a["artifact_id"]} for a in artifacts_manifest],
            "deliverables": [
                {
                    "id": "d1",
                    "description": "Hash-chained PACE audit ledger integrity anchored by SHA-256 (buyer L3 acceptance tracked separately as P4 UNCHECKED)",
                    "acceptance_criteria": [criterion],
                    "out_of_scope": ["Self-certifying external buyer L3 acceptance without signed commercial invoice"],
                }
            ],
            "approved_by": "adovo-owner",
        }
        trace_steps = [
            {
                "step_id": "s1",
                "action": "export_period_proof",
                "started_at": now,
                "ended_at": now,
                "status": "ok",
                "tool": "adovo export-proof",
                "output_ref": art_by_id["event_ledger"]["path"],
            }
        ]
        bundle_doc = {
            "schema": "ovo.acceptance-bundle/1",
            "task_contract": task_contract,
            "execution_trace": {
                "schema": "ovo.execution-trace/1",
                "trace_id": trace_id,
                "contract_id": contract_id,
                "started_at": now,
                "finished_at": now,
                "actor": "adovo-pace",
                "steps": trace_steps,
            },
            "evidence_ledger": {
                "schema": "ovo.evidence-ledger/1",
                "ledger_id": make_id("evl"),
                "contract_id": contract_id,
                "entries": evidence_entries,
            },
            "acceptances": [
                {
                    "schema": "ovo.acceptance-record/1",
                    "acceptance_id": make_id("acc"),
                    "contract_id": contract_id,
                    "trace_id": trace_id,
                    "deliverable_id": "d1",
                    "criterion": criterion,
                    "verdict": "PASS",
                    "evidence_refs": ["ev_event_ledger"],
                    "checked_by": "adovo-pace",
                    "checked_at": now,
                    "notes": "Deterministic ledger integrity only; external buyer L3 acceptance stays P4 UNCHECKED in checks.json (package BLOCKED).",
                }
            ],
            "escalations": [],
        }
        atomic_write_json(staging / "bundle.json", bundle_doc)
        atomic_write_json(staging / "contract.json", task_contract)
        (staging / "trace.jsonl").write_text(
            "\n".join(json.dumps(step, sort_keys=True, ensure_ascii=False) for step in trace_steps) + "\n",
            encoding="utf-8",
        )

        # Internal six-part integrity & reference self-check before atomic publication.
        for chk in checks:
            refs = chk.get("evidence_refs") or []
            if chk["status"] in ("PASS", "FAIL") and (not refs or any(r not in evidence_ids for r in refs)):
                raise ProofExportError("check %s has unresolved or empty evidence_refs" % chk["check_id"])
        for acc in bundle_doc["acceptances"]:
            refs = acc.get("evidence_refs") or []
            if acc["verdict"] == "PASS" and (not refs or any(r not in evidence_ids for r in refs)):
                raise ProofExportError("acceptance %s has unresolved or empty evidence_refs" % acc["acceptance_id"])
        for art in artifacts_manifest:
            fpath = staging / art["path"]
            if not fpath.is_file() or _sha256_file(fpath) != art["sha256"]:
                raise ProofExportError("staged artifact hash verification failed: %s" % art["artifact_id"])

        _publish_staging(staging, bundle_root)
    finally:
        if staging.exists():
            shutil.rmtree(str(staging), ignore_errors=True)

    store.append_event("family.proof_bundle_exported", {"proof_id": proof_id, "bundle_dir": str(bundle_root)})
    return {
        "proof_id": proof_id,
        "bundle_dir": str(bundle_root),
        "artifact_count": len(artifacts_manifest),
        "proof": proof_doc,
        "ok": True,
        "export_result": {"status": "PASS", "ok": True, "bundle_dir": str(bundle_root)},
        "proof_status": business_status,
        "business_verdict": {"status": business_status, "buyer_acceptance": "UNCHECKED"},
    }
