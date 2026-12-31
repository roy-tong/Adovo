"""Preflight and one-candidate controlled write rollout with fail-closed recovery."""
from __future__ import annotations

from typing import Any, Dict, Mapping, Optional

from ..schemas import canonical_sha256, make_id, utc_now_iso
from ..store import PaceStore
from .channel_capability import get_channel_capability
from .mutation_gateway import recover_indeterminate_mutation, require_official_api_circuit_transport, stage_experiment_paused


def evaluate_write_candidate(
    *,
    candidate_channel: str,
    adapter: Any,
    permission_proof: Optional[Mapping[str, Any]],
    canary_confirmed_by: str = "",
    mode: str = "live_candidate",
) -> Dict[str, Any]:
    if mode == "injected_test":
        return {
            "schema": "adovo.controlled-write-preflight/1", "mode": mode, "verdict": "PASS",
            "status": "INJECTED_TEST_ONLY", "reason": "Synthetic/local adapter; does not certify a production write scope.",
        }
    capability = get_channel_capability(candidate_channel)
    reasons = []
    if not permission_proof:
        reasons.append("official permission proof is missing")
    else:
        if permission_proof.get("environment") != "production":
            reasons.append("permission proof is not bound to production")
        if not permission_proof.get("live_permission_verified"):
            reasons.append("live_permission_verified is not true")
        if not permission_proof.get("scopes"):
            reasons.append("granted OAuth/API scopes are empty")
        if not permission_proof.get("pause_semantics_supported"):
            reasons.append("platform/adapter cannot guarantee safe PAUSED creation and pause")
        if not permission_proof.get("readback_supported"):
            reasons.append("independent readback is not supported")
        if len(str(permission_proof.get("evidence_sha256") or "")) != 64:
            reasons.append("permission evidence_sha256 is missing")
    if not canary_confirmed_by.strip():
        reasons.append("named human canary confirmation is required")
    if adapter is None or not all(hasattr(adapter, name) for name in ("create_paused_adset", "readback_adset", "pause_adset", "find_by_claim_key")):
        reasons.append("adapter does not implement the full paused/readback/pause interface")
    if not capability["execution"]["paused_write_api"] and not getattr(adapter, "supports_pause_semantics", False):
        reasons.append("candidate channel is not an approved write-capable adapter")
    return {
        "schema": "adovo.controlled-write-preflight/1", "mode": mode,
        "verdict": "BLOCKED" if reasons else "PASS", "status": "BLOCKED" if reasons else "ELIGIBLE_FOR_ONE_CANARY",
        "reasons": reasons, "channel": capability["channel"],
        "proof_sha256": canonical_sha256(dict(permission_proof)) if permission_proof else None,
    }


def run_controlled_write_canary(
    store: PaceStore,
    *,
    plan_id: str,
    match_id: str,
    candidate_channel: str,
    adapter: Any,
    permission_proof: Optional[Mapping[str, Any]] = None,
    canary_confirmed_by: str = "",
    mode: str = "live_candidate",
) -> Dict[str, Any]:
    preflight = evaluate_write_candidate(
        candidate_channel=candidate_channel, adapter=adapter, permission_proof=permission_proof,
        canary_confirmed_by=canary_confirmed_by, mode=mode,
    )
    if preflight["verdict"] != "PASS":
        return {**preflight, "created_receipts": [], "activated": False}
    staged = stage_experiment_paused(store, plan_id=plan_id, match_id=match_id, adapter=adapter)
    receipts = list(staged["receipts"])
    for index, receipt in enumerate(receipts):
        if receipt.get("state") == "indeterminate":
            receipts[index] = recover_indeterminate_mutation(store, receipt["claim_key"], adapter)
    all_verified = all(r.get("state") == "readback_verified" for r in receipts)
    doc = {
        "schema": "adovo.controlled-write-canary-record/1",
        "canary_id": make_id("can"), "mode": mode, "channel": candidate_channel,
        "plan_id": plan_id, "match_id": match_id, "preflight": preflight,
        "status": ("INJECTED_TEST_VERIFIED" if mode == "injected_test" else "STAGED_PAUSED_VERIFIED") if all_verified else "NEEDS_REMOTE_RECOVERY_OR_FAILED",
        "verdict": "PASS" if all_verified and mode == "live_candidate" else ("PASS_WITH_GAP" if all_verified else "BLOCKED"),
        "created_receipts": receipts, "activated": False,
        "activation_policy": "Separate RBAC approve_stage_live and activate call remain mandatory; canary does not auto-activate.",
        "created_at": utc_now_iso(),
    }
    store.save_artifact("exports", doc["canary_id"], doc)
    store.append_event("controlled_write.canary_completed", {"canary_id": doc["canary_id"], "status": doc["status"]})
    return doc
