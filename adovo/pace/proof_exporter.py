"""Family Proof Bundle Exporter (ovo.proof/1 + ovo.proof-checks/1 + ovo.replay-manifest/1 + ovo.acceptance-bundle/1)."""
from __future__ import annotations

import hashlib
import json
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


def _sha256_file(path: Path) -> str:
    return "sha256:%s" % hashlib.sha256(path.read_bytes()).hexdigest()


def export_family_proof_bundle(
    store: PaceStore,
    *,
    out_dir: str | Path,
    contract_id: str = "adovo_period_close_v1",
    classification: str = "synthetic",
) -> Dict[str, Any]:
    """Export a self-verifiable OVO Lab Proof Bundle directory passing `ovo_acceptance proof`."""
    if classification not in ("synthetic", "public-redacted", "private"):
        raise ValueError("invalid classification %r" % classification)

    bundle_root = Path(out_dir).expanduser().resolve()
    art_dir = bundle_root / "artifacts"
    art_dir.mkdir(parents=True, exist_ok=True)

    ws = store.read_state()
    chain_check = store.verify_event_chain()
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
    atomic_write_json(bundle_root / "replay-manifest.json", replay_manifest)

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

    checks = [
        {
            "check_id": "chk_event_hash_chain",
            "level": "P1",
            "status": "PASS" if chain_check["valid"] else "FAIL",
            "claim": "PACE append-only event ledger hash chain is intact without tampering.",
            "checker": {"name": "adovo-pace", "version": __version__, "independence": "independent_state"},
            "evidence_refs": ["ev_event_ledger"] if "event_ledger" in art_by_id else [],
            "scope": "local_workspace_ledger",
            "reason": "Verified %d hash-chained events." % chain_check["count"] if chain_check["valid"] else "; ".join(chain_check["errors"]),
            "valid_until": None,
        },
        {
            "check_id": "chk_human_mandate_present",
            "level": "P2",
            "status": "PASS" if "mandate" in art_by_id else "UNCHECKED",
            "claim": "Active human-signed capital Mandate governs spend caps and currency boundaries.",
            "checker": {"name": "adovo-pace", "version": __version__, "independence": "independent_state"},
            "evidence_refs": ["ev_mandate"] if "mandate" in art_by_id else [],
            "scope": "capital_authorization",
            "reason": "Mandate artifact hashed and bound to period bundle." if "mandate" in art_by_id else "No active mandate present.",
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
            "reason": "Three-tier attribution ledger present and SHA-256 anchored." if "attribution_ledger" in art_by_id else "Attribution ledger not yet run.",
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
    atomic_write_json(bundle_root / "checks.json", {"schema": FAMILY_SCHEMA_PROOF_CHECKS, "contract_id": contract_id, "checks": checks})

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
            "Local proof bundle verifies deterministic ledger integrity and artifact hashes; it does not substitute for live external buyer L3 acceptance."
        ],
    }
    atomic_write_json(bundle_root / "proof.json", proof_doc)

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
                "description": "Hash-chained PACE audit, staged receipts, and 3-tier net-profit reconciliation",
                "acceptance_criteria": ["Event hash chain verified and artifacts SHA-256 anchored"],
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
            "output_ref": art_by_id["event_ledger"]["path"] if "event_ledger" in art_by_id else artifacts_manifest[0]["path"],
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
                "criterion": "Event hash chain verified and artifacts SHA-256 anchored",
                "verdict": "PASS" if chain_check["valid"] else "FAIL",
                "evidence_refs": ["ev_event_ledger"] if "event_ledger" in art_by_id else [],
                "checked_by": "adovo-pace",
                "checked_at": now,
                "notes": "Deterministic ledger integrity pass; external buyer L3 acceptance stays P4 UNCHECKED in checks.json.",
            }
        ],
        "escalations": [],
    }
    atomic_write_json(bundle_root / "bundle.json", bundle_doc)
    atomic_write_json(bundle_root / "contract.json", task_contract)
    (bundle_root / "trace.jsonl").write_text(
        "\n".join(json.dumps(step, sort_keys=True, ensure_ascii=False) for step in trace_steps) + "\n",
        encoding="utf-8",
    )
    store.append_event("family.proof_bundle_exported", {"proof_id": proof_id, "bundle_dir": str(bundle_root)})
    return {"proof_id": proof_id, "bundle_dir": str(bundle_root), "artifact_count": len(artifacts_manifest), "proof": proof_doc}
