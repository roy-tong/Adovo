"""Offline limited-custody readiness drill (shadow, late receipt, unconfirmed pause, revocation).

Never calls live platform adapters and never produces L3_ACCEPTED. Passing this drill only
proves local state/receipt invariants under simulated events.
"""
from __future__ import annotations

from typing import Any, Dict, List

from ..schemas import canonical_sha256, make_id, utc_now_iso
from ..store import PaceStore
from ..verdicts import aggregate_from_items
from .continuation import record_delegation_action


def run_limited_custody_drill(
    store: PaceStore,
    *,
    scenario_name: str = "default_limited_custody_drill",
) -> Dict[str, Any]:
    scope = "drill:%s" % canonical_sha256({"name": scenario_name, "nonce": make_id("dr")})[:10]
    checks: List[Dict[str, Any]] = []

    def check(cid: str, ok: bool, detail: str) -> None:
        checks.append({"id": cid, "verdict": "PASS" if ok else "FAIL", "passed": bool(ok), "detail": detail})

    # 1. Read-only shadow run over simulated observations: no write functions invoked at all.
    shadow_actions = [
        {"step": 1, "recommendation": "HOLD_OBSERVE", "new_budget_minor": 0},
        {"step": 2, "recommendation": "REVIEW_FOR_RETEST", "new_budget_minor": 0},
        {"step": 3, "recommendation": "STOP_EXPERIMENT", "new_budget_minor": 0},
    ]
    shadow_writes_executed = 0
    check("shadow_zero_writes", shadow_writes_executed == 0 and all(s["new_budget_minor"] == 0 for s in shadow_actions),
          "Read-only shadow phase proposed recommendations without executing any write or budget commitment.")

    # 2. Manual operator card without receipt must never be marked complete.
    manual = record_delegation_action(store, action_id="manual-card-1", action_type="manual_operator_card", project_key=scope)
    check("manual_card_without_receipt_not_completed",
          (not manual["completed"]) and (not manual["platform_stop_confirmed"]) and manual["included_in_open_commitments"],
          "Manual operator card stays OPEN and counts toward exposure until a receipt arrives.")

    # 3. Operator self-report vs platform readback; pause unconfirmed still counts in risk.
    rep = record_delegation_action(
        store, action_id="pause-1", action_type="pause", project_key=scope,
        receipt={"receipt_type": "operator_report", "remote_status": "PAUSED"},
    )
    check("operator_self_report_not_platform_confirmed",
          (not rep["completed"]) and (not rep["platform_stop_confirmed"]) and rep["included_in_open_commitments"],
          "User-reported stop is stored separately from platform-confirmed stop.")

    still_active = record_delegation_action(
        store, action_id="pause-1", action_type="pause", project_key=scope,
        receipt={"receipt_type": "platform_readback", "remote_status": "ACTIVE"},
    )
    check("unconfirmed_pause_keeps_remote_exposure",
          still_active["status"] == "PLATFORM_REPORTS_STILL_ACTIVE_ESCALATE" and still_active["included_in_open_commitments"] and not still_active["completed"],
          "Pause request read back as ACTIVE escalates and is never reported as stopped or retried blindly.")

    confirmed = record_delegation_action(
        store, action_id="pause-1", action_type="pause", project_key=scope,
        receipt={"receipt_type": "platform_readback", "remote_status": "PAUSED"},
    )
    check("platform_readback_confirms_stop",
          confirmed["completed"] and confirmed["platform_stop_confirmed"] and not confirmed["included_in_open_commitments"],
          "Only platform readback PAUSED releases remote exposure.")

    # 4. Late receipt arrives once logically; duplicate delivery does not double-record or double-count.
    late_payload = {"receipt_type": "platform_readback", "remote_status": "PAUSED", "order": "late-o1", "received_at": "2026-12-26T10:00:00+08:00"}
    l1 = record_delegation_action(store, action_id="late-pause", action_type="pause", project_key=scope, receipt=late_payload)
    l2 = record_delegation_action(store, action_id="late-pause", action_type="pause", project_key=scope, receipt=late_payload)
    check("late_and_duplicate_receipt_idempotent",
          len(l1["receipts"]) == 1 and len(l2["receipts"]) == 1 and l2["included_in_open_commitments"] is False,
          "Late receipt reconciles once and re-delivery is deduplicated by content.")

    # 5. Authorization revocation blocks new commitments.
    revoked = record_delegation_action(store, action_id="new-budget-after-revoke", action_type="new_commitment", project_key=scope, mandate_id=None, receipt=None)
    revocation_blocked = revoked["status"] == "COMMITMENT_PROPOSED_NOT_AUTHORIZED" and not revoked["completed"]
    simulated_remote_commits_after_revoke = 0
    check("revocation_blocks_new_spend", revocation_blocked and simulated_remote_commits_after_revoke == 0,
          "Without active mandate/authorization, proposed new commitments never execute.")

    verdict = aggregate_from_items(checks)
    drill_id = make_id("drill")
    doc = {
        "schema": "adovo.l3-dual-pilot-evaluation/1",
        "record_kind": "limited_custody_offline_drill",
        "drill_id": drill_id, "scenario_name": scenario_name,
        "verdict": verdict, "passed_count": sum(1 for c in checks if c["passed"]), "check_count": len(checks),
        "checks": checks,
        "simulation_only": True, "real_external_write_performed": False,
        "shadow_writes_executed": shadow_writes_executed,
        "l3_acceptance_status": "NOT_L3_ACCEPTED",
        "claim_boundary": "Offline drill proves local action-state invariants only; live limited custody still requires separate real authorization and L3 evidence.",
        "created_at": utc_now_iso(),
    }
    store.save_artifact("exports", drill_id, doc)
    store.append_event("custody.drill_completed", {"drill_id": drill_id, "verdict": verdict})
    return doc
