"""Multi-Role Enterprise Approval & Separation of Duties (adovo.role-approval/1)."""
from __future__ import annotations

from typing import Any, Dict, FrozenSet, Mapping

from ..schemas import SCHEMA_ROLE_APPROVAL, canonical_sha256, make_id, utc_now_iso
from ..store import PaceStore

ROLE_PERMISSIONS: Mapping[str, FrozenSet[str]] = {
    "owner": frozenset(
        {"sign_mandate", "approve_fx_table", "approve_rebalance", "approve_stage_live", "approve_pdp_brief", "close_period"}
    ),
    "finance": frozenset({"sign_mandate", "approve_fx_table", "approve_rebalance", "close_period"}),
    "media_buyer": frozenset({"approve_stage_live", "approve_rebalance"}),
    "operator": frozenset({"approve_pdp_brief"}),
    "auditor": frozenset(),
}


def record_role_approval(
    store: PaceStore,
    *,
    actor: str,
    role: str,
    action: str,
    target_artifact_id: str,
    target_sha256: str = "",
    note: str = "",
) -> Dict[str, Any]:
    """Enforce role-based separation of duties and persist signed approval event into the hash chain."""
    norm_role = role.strip().lower()
    if norm_role not in ROLE_PERMISSIONS:
        raise ValueError("unknown role %r (allowed: %s)" % (role, ", ".join(sorted(ROLE_PERMISSIONS))))
    if action not in ROLE_PERMISSIONS[norm_role]:
        raise PermissionError(
            "role %r is not authorized to perform %r (permitted: %s)"
            % (norm_role, action, ", ".join(sorted(ROLE_PERMISSIONS[norm_role])) or "read-only")
        )
    if not actor or not actor.strip():
        raise ValueError("named actor is required for role approval")

    approval_id = make_id("apr")
    body = {
        "schema": SCHEMA_ROLE_APPROVAL,
        "approval_id": approval_id,
        "actor": actor.strip(),
        "role": norm_role,
        "action": action,
        "target_artifact_id": target_artifact_id.strip(),
        "target_sha256": target_sha256.strip(),
        "note": note.strip(),
        "approved_at": utc_now_iso(),
    }
    body["approval_sha256"] = canonical_sha256(body)
    store.save_artifact("exports", approval_id, body)
    store.append_event(
        "rbac.approved",
        {"approval_id": approval_id, "role": norm_role, "action": action, "target_artifact_id": target_artifact_id},
        actor=actor.strip(),
    )
    return body
