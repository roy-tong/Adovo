"""AdMutationGateway (adovo.mutation-receipt/1): idempotent Paused-first staging, learning lock & circuit breaker."""
from __future__ import annotations

import json
from typing import Any, Dict, List, Mapping, Optional

from ..schemas import (
    SCHEMA_GUARD_PAUSE,
    SCHEMA_MUTATION_RECEIPT,
    canonical_sha256,
    make_id,
    require_minor_int,
    utc_now_iso,
)
from ..store import PaceStore
from ..verdicts import is_passing
from .mandate import authorize_mutation_mandate, load_mandate_for_planning
from .rbac_approval import require_role_approval


class AdChannelTransportError(RuntimeError):
    """Raised when an external ad platform API times out or returns a transient 5xx."""


FORBIDDEN_CIRCUIT_TRANSPORT_KINDS = frozenset({"browser_bridge", "webbridge", "webmonitor", "cdp", "playwright", "dom_automation"})


def require_official_api_circuit_transport(adapter: Any) -> str:
    """Financial circuit-breaker pauses must use official Marketing API or loopback test adapters."""
    kind = str(getattr(adapter, "transport_kind", "official_marketing_api") or "").strip().lower()
    if kind in FORBIDDEN_CIRCUIT_TRANSPORT_KINDS or getattr(adapter, "uses_browser_bridge", False):
        raise PermissionError(
            "circuit-breaker pause requires official Marketing API transport; browser bridge/DOM automation is forbidden for financial stop-loss"
        )
    if adapter is None or not callable(getattr(adapter, "pause_adset", None)):
        raise PermissionError("circuit-breaker adapter must expose pause_adset API")
    return kind


def _reserve_claim_row(store: PaceStore, claim_row: tuple) -> Any:
    """Atomically reserve claim_key under BEGIN IMMEDIATE; return existing row if already reserved."""
    claim_key = claim_row[0]
    with store.immediate_transaction() as conn:
        existing = conn.execute("SELECT * FROM mutation_claims WHERE claim_key = ?", (claim_key,)).fetchone()
        if existing is not None:
            return existing
        conn.execute(
            """
            INSERT INTO mutation_claims(
                claim_key, mutation_id, plan_id, plan_sha256, arm_id, channel,
                state, remote_id, daily_budget_minor, currency, payload_json, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            claim_row,
        )
    conn = store._connect()
    try:
        return conn.execute("SELECT * FROM mutation_claims WHERE claim_key = ?", (claim_key,)).fetchone()
    finally:
        conn.close()



def _compute_claim_key(workspace_root: str, channel: str, plan_sha256: str, arm_id: str) -> str:
    return canonical_sha256(
        {"workspace": workspace_root, "channel": channel, "plan_sha256": plan_sha256, "arm_id": arm_id}
    )


def stage_experiment_paused(
    store: PaceStore,
    *,
    plan_id: str,
    match_id: str,
    adapter: Any,
    mandate_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Idempotently push verified experiment arms as PAUSED drafts and verify independent readback."""
    mandate = authorize_mutation_mandate(store, adapter=adapter, mandate_id=mandate_id, action="stage_paused")
    plan = store.load_artifact("plans", plan_id)
    match = store.load_artifact("matches", match_id)

    if plan.get("status") != "READY" or not is_passing(str(plan.get("verdict"))):
        raise PermissionError("ExperimentPlan %s is not READY (%s)" % (plan_id, plan.get("verdict")))
    if match.get("plan_sha256") != plan.get("plan_sha256"):
        raise PermissionError("MessageMatch %s does not match current plan_sha256" % match_id)
    if not is_passing(str(match.get("verdict"))):
        raise PermissionError("MessageMatch verdict is %s; staging refused" % match.get("verdict"))
    if not mandate.get("exclude_existing_customers_sha256"):
        raise PermissionError("Mandate lacks exclude_existing_customers_sha256; prospecting without buyer exclusion refused")

    receipts: List[Dict[str, Any]] = []
    for arm in plan["arms"]:
        claim_key = _compute_claim_key(str(store.root), plan["channel"], plan["plan_sha256"], arm["arm_id"])
        with store._connect() as conn:
            existing = conn.execute("SELECT * FROM mutation_claims WHERE claim_key = ?", (claim_key,)).fetchone()

        if existing is not None:
            existing_state = str(existing["state"])
            if existing_state == "indeterminate":
                raise RuntimeError(
                    "arm %s has an indeterminate in-flight mutation (%s); run recover_indeterminate before retrying"
                    % (arm["arm_id"], existing["mutation_id"])
                )
            receipts.append(json.loads(str(existing["payload_json"])))
            continue

        authorize_mutation_mandate(
            store,
            adapter=adapter,
            mandate_id=mandate["mandate_id"],
            action="stage_paused",
            channel=plan["channel"],
            amount_minor=int(arm["daily_budget_minor"]),
            plan_sha256=plan["plan_sha256"],
            idempotency_key=claim_key,
            consume_use=False,
        )

        mutation_id = make_id("mut")
        now = utc_now_iso()
        desired_spec = {
            "channel": plan["channel"],
            "campaign_name": plan["campaign_name"],
            "arm_id": arm["arm_id"],
            "status": "PAUSED",
            "daily_budget_minor": arm["daily_budget_minor"],
            "currency": plan["currency"],
            "destination_url": arm["tagged_url"],
            "excluded_customers_sha256": mandate["exclude_existing_customers_sha256"],
            "hook_headline": arm["hook_headline"],
            "primary_copy": arm["primary_copy"],
        }
        in_flight_doc = {
            "schema": SCHEMA_MUTATION_RECEIPT,
            "mutation_id": mutation_id,
            "claim_key": claim_key,
            "plan_id": plan_id,
            "plan_sha256": plan["plan_sha256"],
            "arm_id": arm["arm_id"],
            "channel": plan["channel"],
            "state": "in_flight",
            "desired_spec": desired_spec,
            "created_at": now,
            "updated_at": now,
        }
        reserved_row = _reserve_claim_row(store, (
            claim_key, mutation_id, plan_id, plan["plan_sha256"], arm["arm_id"], plan["channel"],
            "in_flight", None, int(arm["daily_budget_minor"]), plan["currency"],
            json.dumps(in_flight_doc, sort_keys=True), now, now,
        ))
        if str(reserved_row["mutation_id"]) != mutation_id:
            receipts.append(json.loads(str(reserved_row["payload_json"])))
            continue

        authorize_mutation_mandate(
            store,
            adapter=adapter,
            mandate_id=mandate["mandate_id"],
            action="stage_paused",
            channel=plan["channel"],
            amount_minor=int(arm["daily_budget_minor"]),
            plan_sha256=plan["plan_sha256"],
            idempotency_key=claim_key,
            consume_use=True,
        )

        try:
            created = adapter.create_paused_adset(claim_key=claim_key, spec=desired_spec)
            remote_id = str(created["remote_id"])
            readback = adapter.readback_adset(remote_id)
        except AdChannelTransportError as exc:
            in_flight_doc["state"] = "indeterminate"
            in_flight_doc["error"] = str(exc)
            in_flight_doc["updated_at"] = utc_now_iso()
            _persist_claim_update(store, claim_key, "indeterminate", None, in_flight_doc)
            store.append_event("mutation.indeterminate", {"mutation_id": mutation_id, "arm_id": arm["arm_id"], "error": str(exc)})
            receipts.append(in_flight_doc)
            continue

        drift = _verify_readback(desired_spec, readback)
        final_state = "readback_verified" if not drift else "failed"
        in_flight_doc["state"] = final_state
        in_flight_doc["remote_id"] = remote_id
        in_flight_doc["readback"] = readback
        in_flight_doc["readback_drift"] = drift
        in_flight_doc["updated_at"] = utc_now_iso()
        _persist_claim_update(store, claim_key, final_state, remote_id, in_flight_doc)
        store.save_artifact("mutations", mutation_id, in_flight_doc)
        store.append_event(
            "mutation.%s" % final_state,
            {"mutation_id": mutation_id, "remote_id": remote_id, "arm_id": arm["arm_id"], "drift": drift},
        )
        receipts.append(in_flight_doc)

    store.update_state(lifecycle="awaiting_stage_signoff")
    return {"plan_id": plan_id, "receipts": receipts}


def _verify_readback(desired: Mapping[str, Any], actual: Mapping[str, Any]) -> List[str]:
    drift: List[str] = []
    if str(actual.get("status") or "") != "PAUSED":
        drift.append("remote status is %r instead of PAUSED" % actual.get("status"))
    if int(actual.get("daily_budget_minor") or -1) != int(desired["daily_budget_minor"]):
        drift.append("daily_budget_minor drift: desired %s vs remote %s" % (desired["daily_budget_minor"], actual.get("daily_budget_minor")))
    if str(actual.get("destination_url") or "") != str(desired["destination_url"]):
        drift.append("destination_url drift")
    if str(actual.get("excluded_customers_sha256") or "") != str(desired["excluded_customers_sha256"]):
        drift.append("excluded_customers_sha256 missing or mismatched on remote ad set")
    return drift


def _persist_claim_update(
    store: PaceStore,
    claim_key: str,
    state: str,
    remote_id: Optional[str],
    doc: Dict[str, Any],
) -> None:
    with store.immediate_transaction() as conn:
        conn.execute(
            """
            UPDATE mutation_claims
               SET state = ?, remote_id = ?, daily_budget_minor = ?, payload_json = ?, updated_at = ?
             WHERE claim_key = ?
            """,
            (
                state,
                remote_id,
                int(doc["desired_spec"]["daily_budget_minor"]),
                json.dumps(doc, sort_keys=True),
                doc["updated_at"],
                claim_key,
            ),
        )


def recover_indeterminate_mutation(store: PaceStore, claim_key: str, adapter: Any) -> Dict[str, Any]:
    """Resolve an indeterminate timeout via remote claim_key lookup without creating duplicate ad sets."""
    with store._connect() as conn:
        row = conn.execute("SELECT * FROM mutation_claims WHERE claim_key = ?", (claim_key,)).fetchone()
    if row is None:
        raise KeyError("unknown claim_key %s" % claim_key)
    doc = json.loads(str(row["payload_json"]))
    if doc["state"] != "indeterminate":
        return doc

    found = adapter.find_by_claim_key(claim_key)
    if found is None:
        doc["state"] = "failed"
        doc["resolution"] = "confirmed_absent_on_remote"
        doc["updated_at"] = utc_now_iso()
        _persist_claim_update(store, claim_key, "failed", None, doc)
    else:
        remote_id = str(found["remote_id"])
        drift = _verify_readback(doc["desired_spec"], found)
        new_state = "readback_verified" if not drift else "failed"
        doc["state"] = new_state
        doc["remote_id"] = remote_id
        doc["readback"] = found
        doc["readback_drift"] = drift
        doc["updated_at"] = utc_now_iso()
        _persist_claim_update(store, claim_key, new_state, remote_id, doc)
    store.save_artifact("mutations", doc["mutation_id"], doc)
    store.append_event("mutation.recovered", {"mutation_id": doc["mutation_id"], "state": doc["state"]})
    return doc


def activate_staged_adset(
    store: PaceStore,
    *,
    claim_key: str,
    approval_id: str,
    adapter: Any,
    mandate_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Activate a PAUSED readback-verified ad set only after verifying an RBAC `approve_stage_live` approval."""
    with store._connect() as conn:
        row = conn.execute("SELECT * FROM mutation_claims WHERE claim_key = ?", (claim_key,)).fetchone()
    if row is None:
        raise KeyError("unknown claim_key %s" % claim_key)
    doc = json.loads(str(row["payload_json"]))
    if doc["state"] != "readback_verified":
        raise PermissionError(
            "cannot activate mutation %s in state %r (must be readback_verified)" % (doc["mutation_id"], doc["state"])
        )
    approval = require_role_approval(
        store,
        approval_id=approval_id,
        expected_action="approve_stage_live",
        expected_target_ids=(doc["mutation_id"], doc["plan_id"], claim_key, doc["arm_id"]),
    )
    authorize_mutation_mandate(
        store,
        adapter=adapter,
        mandate_id=mandate_id,
        action="activate_stage",
        plan_sha256=doc.get("plan_sha256"),
        channel=doc.get("channel"),
        amount_minor=int(doc["desired_spec"]["daily_budget_minor"]),
        consume_use=False,
    )
    remote_id = str(doc["remote_id"])
    readback = adapter.activate_adset(remote_id)
    if str(readback.get("status") or "") != "ACTIVE":
        raise RuntimeError("remote activation readback failed: status=%r" % readback.get("status"))
    doc["state"] = "live_learning"
    doc["activation_approval_id"] = approval["approval_id"]
    doc["activated_by"] = approval["actor"]
    doc["readback"] = readback
    doc["updated_at"] = utc_now_iso()
    _persist_claim_update(store, claim_key, "live_learning", remote_id, doc)
    store.save_artifact("mutations", doc["mutation_id"], doc)
    store.update_state(lifecycle="experimenting")
    store.append_event(
        "mutation.activated_live",
        {"mutation_id": doc["mutation_id"], "remote_id": remote_id, "approval_id": approval["approval_id"]},
        actor=approval["actor"],
    )
    return doc


def adjust_budget_with_learning_lock(
    store: PaceStore,
    *,
    claim_key: str,
    new_daily_budget_minor: int,
    in_learning_phase: bool,
    adapter: Any,
    mandate_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Adjust ad set budget while enforcing Mandate cap and learning-phase max_scale_step_pct."""
    mandate = load_mandate_for_planning(store, mandate_id)
    new_budget = require_minor_int(new_daily_budget_minor, "new_daily_budget_minor")
    with store._connect() as conn:
        row = conn.execute("SELECT * FROM mutation_claims WHERE claim_key = ?", (claim_key,)).fetchone()
    if row is None:
        raise KeyError("unknown claim_key %s" % claim_key)
    doc = json.loads(str(row["payload_json"]))
    current_budget = int(doc["desired_spec"]["daily_budget_minor"])
    max_step_pct = int(mandate["budget_guards"]["max_scale_step_pct"])

    if new_budget > int(mandate["budget_guards"]["daily_account_cap_minor"]):
        raise PermissionError("new budget exceeds Mandate daily_account_cap_minor")

    if new_budget > current_budget:
        pct_jump = ((new_budget - current_budget) * 100.0) / float(current_budget)
        if in_learning_phase or pct_jump > max_step_pct:
            raise PermissionError(
                "learning-phase lock refused %.1f%% budget jump (in_learning=%s, max_scale_step_pct=%d%%)"
                % (pct_jump, in_learning_phase, max_step_pct)
            )

    authorize_mutation_mandate(
        store,
        adapter=adapter,
        mandate_id=mandate_id,
        action="adjust_budget",
        plan_sha256=doc.get("plan_sha256"),
        channel=doc.get("channel"),
        amount_minor=new_budget,
        consume_use=False,
    )
    remote_id = str(doc["remote_id"])
    updated_remote = adapter.update_budget(remote_id, new_budget)
    doc["desired_spec"]["daily_budget_minor"] = new_budget
    doc["readback"] = updated_remote
    doc["state"] = "live_learning" if in_learning_phase else "live_active"
    doc["updated_at"] = utc_now_iso()
    _persist_claim_update(store, claim_key, doc["state"], remote_id, doc)
    store.save_artifact("mutations", doc["mutation_id"], doc)
    store.append_event("mutation.budget_adjusted", {"mutation_id": doc["mutation_id"], "new_daily_budget_minor": new_budget})
    return doc


def run_circuit_breaker_tick(
    store: PaceStore,
    *,
    live_telemetry: Mapping[str, Mapping[str, Any]],
    adapter: Any,
    mandate_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Pause live ad sets immediately on SKU stockout, HTTP failure, CAPI outage, or stop-loss breach."""
    mandate = load_mandate_for_planning(store, mandate_id)
    transport_kind = require_official_api_circuit_transport(adapter)
    arm_stop_cap = int(mandate["budget_guards"]["arm_stop_loss_minor"])
    paused_actions: List[Dict[str, Any]] = []

    conn = store._connect()
    try:
        rows = conn.execute("SELECT * FROM mutation_claims WHERE remote_id IS NOT NULL").fetchall()
    finally:
        conn.close()

    for row in rows:
        doc = json.loads(str(row["payload_json"]))
        arm_id = doc["arm_id"]
        if arm_id not in live_telemetry or doc["state"] in ("paused_by_guard", "failed", "completed"):
            continue
        obs = live_telemetry[arm_id]
        spend_minor = int(obs.get("spend_minor") or 0)
        verified_orders = int(obs.get("verified_orders") or 0)
        in_stock = bool(obs.get("sku_in_stock", True))
        http_status = int(obs.get("landing_http_status") or 200)
        capi_healthy = bool(obs.get("capi_signal_healthy", True))

        reasons: List[str] = []
        if not in_stock:
            reasons.append("storefront_sku_out_of_stock")
        if http_status >= 400:
            reasons.append("landing_page_http_%d" % http_status)
        if not capi_healthy:
            reasons.append("capi_conversion_stream_broken")
        if spend_minor >= arm_stop_cap and verified_orders == 0:
            reasons.append("stop_loss_exceeded_zero_verified_orders")

        if reasons:
            remote_id = str(doc["remote_id"])
            readback = adapter.pause_adset(remote_id, reason=",".join(reasons))
            doc["state"] = "paused_by_guard"
            doc["guard_reasons"] = reasons
            doc["readback"] = readback
            doc["updated_at"] = utc_now_iso()
            _persist_claim_update(store, str(row["claim_key"]), "paused_by_guard", remote_id, doc)
            store.save_artifact("mutations", doc["mutation_id"], doc)
            resolution = {
                "schema": SCHEMA_GUARD_PAUSE,
                "mutation_id": doc["mutation_id"],
                "arm_id": arm_id,
                "remote_id": remote_id,
                "reasons": reasons,
                "action_taken": "PAUSED_REMOTE_ADSET",
                "timestamp": doc["updated_at"],
            }
            paused_actions.append(resolution)
            store.append_event("mutation.paused_by_guard", resolution)

    if paused_actions:
        store.update_state(lifecycle="guard_paused")
    return {"checked": len(rows), "paused_count": len(paused_actions), "resolutions": paused_actions, "pause_transport": transport_kind}


def stage_preflight_ir(
    plan: Mapping[str, Any],
    match: Mapping[str, Any],
    mandate: Mapping[str, Any],
    *,
    workspace_root: str = "ir-preflight",
    backend: Optional[str] = None,
    binary: Optional[str] = None,
) -> Dict[str, Any]:
    from .rust_ir import call_ir
    return call_ir("stage_preflight_ir", (plan, match, mandate), {"workspace_root": workspace_root},
                   _stage_preflight_ir_python, backend=backend, binary=binary)


def _stage_preflight_ir_python(
    plan: Mapping[str, Any],
    match: Mapping[str, Any],
    mandate: Mapping[str, Any],
    *,
    workspace_root: str = "ir-preflight",
) -> Dict[str, Any]:
    """Pure JSON staging preflight mirroring gate order; returns PAUSED plan claims without I/O."""
    reasons: List[str] = []
    if not isinstance(plan, Mapping) or not isinstance(match, Mapping) or not isinstance(mandate, Mapping):
        return {"verdict": "BLOCKED", "initial_status": "PAUSED", "reason_codes": ["input_not_object"], "claims": []}
    if plan.get("status") != "READY" or not is_passing(str(plan.get("verdict") or "")):
        reasons.append("PLAN_NOT_READY_OR_VERDICT_NOT_PASSING")
    plan_sha = plan.get("plan_sha256")
    if not plan_sha or match.get("plan_sha256") != plan_sha:
        reasons.append("MATCH_PLAN_SHA_MISMATCH")
    if not is_passing(str(match.get("verdict") or "")):
        reasons.append("MATCH_VERDICT_NOT_PASSING")
    if not mandate.get("exclude_existing_customers_sha256"):
        reasons.append("MANDATE_MISSING_EXCLUDE_EXISTING_CUSTOMERS")
    if mandate.get("currency") and plan.get("currency") and mandate["currency"] != plan["currency"]:
        reasons.append("MANDATE_CURRENCY_MISMATCH")
    channel = str(plan.get("channel") or "")
    arms = plan.get("arms")
    claims: List[Dict[str, Any]] = []
    if not channel or not isinstance(arms, list) or not arms:
        reasons.append("PLAN_CHANNEL_OR_ARMS_INVALID")
        arms = arms if isinstance(arms, list) else []
    for idx, arm in enumerate(arms):
        if not isinstance(arm, Mapping):
            reasons.append("ARM_%d_NOT_OBJECT" % idx)
            continue
        arm_id = str(arm.get("arm_id") or "")
        budget = arm.get("daily_budget_minor")
        if not arm_id:
            reasons.append("ARM_%d_MISSING_ARM_ID" % idx)
        if isinstance(budget, bool) or not isinstance(budget, int) or budget <= 0:
            reasons.append("ARM_%s_INVALID_DAILY_BUDGET_MINOR" % (arm_id or idx))
        if not arm.get("tagged_url") or not arm.get("hook_headline") or not arm.get("primary_copy"):
            reasons.append("ARM_%s_INCOMPLETE_CREATIVE_SPEC" % (arm_id or idx))
        if arm_id and plan_sha and channel:
            claims.append({
                "arm_id": arm_id,
                "claim_key": _compute_claim_key(workspace_root, channel, str(plan_sha), arm_id),
                "initial_status": "PAUSED",
                "daily_budget_minor": budget if isinstance(budget, int) and not isinstance(budget, bool) else None,
            })
    claims.sort(key=lambda c: c["arm_id"])
    reason_codes = sorted(set(reasons))
    return {
        "verdict": "PASS" if not reason_codes else "BLOCKED",
        "initial_status": "PAUSED",
        "reason_codes": reason_codes,
        "claims": claims,
    }
