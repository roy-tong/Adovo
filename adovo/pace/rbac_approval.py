"""Multi-Role Enterprise Approval & Separation of Duties (adovo.role-approval/1)."""
from __future__ import annotations

from typing import Any, Dict, FrozenSet, Mapping, Sequence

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


def require_role_approval(
    store: PaceStore,
    *,
    approval_id: str,
    expected_action: str,
    expected_target_ids: Sequence[str] = (),
) -> Dict[str, Any]:
    """Fail closed unless a tamper-free, authorized RBAC approval exists for the action and target."""
    if not approval_id or not str(approval_id).strip():
        raise PermissionError("missing approval_id for RBAC-gated action %r" % expected_action)
    try:
        doc = store.load_artifact("exports", str(approval_id).strip())
    except FileNotFoundError as exc:
        raise PermissionError("RBAC approval %r not found" % approval_id) from exc

    recorded_sha = str(doc.get("approval_sha256") or "")
    unsigned = {k: v for k, v in doc.items() if k != "approval_sha256"}
    if not recorded_sha or canonical_sha256(unsigned) != recorded_sha:
        raise PermissionError("RBAC approval %r failed SHA-256 integrity check" % approval_id)

    role = str(doc.get("role") or "").strip().lower()
    action = str(doc.get("action") or "")
    if role not in ROLE_PERMISSIONS or expected_action not in ROLE_PERMISSIONS[role]:
        raise PermissionError("RBAC approval %r role %r is not permitted for %r" % (approval_id, role, expected_action))
    if action != expected_action:
        raise PermissionError("RBAC approval %r is for %r, not %r" % (approval_id, action, expected_action))

    allowed_targets = {str(t).strip() for t in expected_target_ids if t and str(t).strip()}
    if allowed_targets and str(doc.get("target_artifact_id") or "").strip() not in allowed_targets:
        raise PermissionError(
            "RBAC approval %r targets %r, expected one of %s"
            % (approval_id, doc.get("target_artifact_id"), sorted(allowed_targets))
        )
    return doc
