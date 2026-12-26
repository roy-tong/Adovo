"""OVO Family contract bridges: Verovo CPAO usage, Askovo/Growovo/Folovo feedback, TaskLedger projections."""
from __future__ import annotations

import hashlib
import json
import re
from typing import Any, Dict, List, Optional

from ..schemas import (
    canonical_sha256,
    FAMILY_SCHEMA_CAPABILITY_USAGE,
    FAMILY_SCHEMA_EXECUTION_USAGE,
    FAMILY_SCHEMA_TASK_RESULT,
    FAMILY_SCHEMA_TASK_STATE,
    SCHEMA_DIAGNOSTIC_FEEDBACK,
    SCHEMA_MEDIA_SPEND,
    make_id,
    utc_now_iso,
)
from ..store import PaceStore
from .mandate import load_mandate_for_planning


def export_verovo_economics_bundle(
    store: PaceStore,
    *,
    ledger_id: str,
    task_id: str,
    run_id: str,
    model_tokens: int = 0,
    tokens_in: Optional[int] = None,
    tokens_out: Optional[int] = None,
    wall_seconds: float = 12.0,
    creative_renders: int = 0,
    human_review_minutes: float = 0.0,
    rework_attempts: int = 0,
    failed_attempts: int = 0,
    provider_ref: str = "adovo-pace",
    capability_id: str = "paid_acquisition_reconciliation",
    started_at: Optional[str] = None,
    mandate_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Export Verovo-compatible unpriced ovo.execution-usage/1 + currency-strict adovo.media-spend/1."""
    mandate = load_mandate_for_planning(store, mandate_id)
    ledger = store.load_artifact("ledgers", ledger_id)
    now = utc_now_iso()
    t_in = int(tokens_in) if tokens_in is not None else int(model_tokens)
    t_out = int(tokens_out) if tokens_out is not None else 0
    retries = max(0, int(rework_attempts))
    failures = max(0, int(failed_attempts))

    execution_usage = {
        "schema": FAMILY_SCHEMA_EXECUTION_USAGE,
        "usage_id": make_id("usg"),
        "task_id": task_id,
        "run_id": run_id,
        "step_id": "adovo_experiment_cycle",
        "product": "adovo",
        "occurred_at": now,
        "timing": {"started_at": started_at or now, "completed_at": now},
        "provider": {"provider_ref": provider_ref, "capability_id": capability_id},
        "resources": {
            "wall_seconds": round(max(0.0, float(wall_seconds)), 3),
            "tokens_in": max(0, t_in),
            "tokens_out": max(0, t_out),
        },
        "attempts": {
            "count": 1 + retries,
            "retries": retries,
            "failures": failures,
        },
        "outcome": {
            "status": "ok",
            "acceptance_state": "accepted" if ledger["cohort_state"] == "MATURED" else "accepted_with_gap",
        },
        "financialized": False,
        "metadata": {
            "ledger_id": ledger_id,
            "cohort_state": ledger["cohort_state"],
            "creative_renders": int(creative_renders),
            "human_minutes": round(float(human_review_minutes), 2),
            "note": "Product-side reconciliation state only; buyer acceptance remains Verovo-controlled.",
        },
    }

    media_spend = {
        "schema": SCHEMA_MEDIA_SPEND,
        "spend_export_id": make_id("spd"),
        "task_id": task_id,
        "run_id": run_id,
        "ledger_id": ledger_id,
        "mandate_id": mandate["mandate_id"],
        "currency": ledger["currency"],
        "total_media_spend_minor": ledger["summary"]["total_ad_spend_minor"],
        "verified_new_customers": ledger["summary"]["total_verified_new_customers"],
        "verified_gross_profit_minor": ledger["summary"]["total_verified_gross_profit_minor"],
        "cohort_state": ledger["cohort_state"],
        "by_pain": ledger["by_pain"],
        "created_at": now,
    }

    cap_usage = {
        "schema": FAMILY_SCHEMA_CAPABILITY_USAGE,
        "at": now,
        "capability": "verovo_cpao_handoff",
        "product": "adovo",
        "host": "adovo-pace",
        "status": "ok",
        "duration_ms": round(max(0.0, float(wall_seconds)) * 1000.0, 3),
        "fallback": "",
        "detail": "task_id=%s; ledger_id=%s" % (task_id, ledger_id),
        "boundary": "Capability usage record is operational telemetry, not a business result.",
    }

    bundle = {"execution_usage": execution_usage, "media_spend": media_spend, "capability_usage": cap_usage}
    store.save_artifact("exports", "verovo_%s" % ledger_id, bundle)
    store.append_event("family.verovo_exported", {"ledger_id": ledger_id, "task_id": task_id})
    return bundle


def export_diagnostic_feedback(
    store: PaceStore,
    *,
    ledger_id: str,
    mandate_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Generate reverse diagnostic feedback for Askovo (pain chain), Folovo (PDP/content), and Growovo (organic)."""
    mandate = load_mandate_for_planning(store, mandate_id)
    ledger = store.load_artifact("ledgers", ledger_id)
    target_cac = int(mandate["targets"]["target_nc_cac_minor"])
    min_poas = float(mandate["targets"]["min_poas_x100"]) / 100.0

    signals: List[Dict[str, Any]] = []
    ledger_sha = canonical_sha256(ledger)
    for row in ledger["rows"]:
        if row["pain_node_id"] == "unattributed":
            continue
        t1 = row["tier1_platform"]
        t2 = row["tier2_observed"]
        t3 = row["tier3_verified"]
        spend = int(t1["spend_minor"])
        clicks = int(t1["clicks"])
        impressions = int(t1["impressions"])
        ctr = (clicks / float(impressions)) if impressions > 0 else 0.0
        cac = t3["verified_nc_cac_minor"]
        poas = t3["verified_poas"]
        export_policy = "conditional_recommendation"
        legacy_action_suppressed = False
        decision_scope = "Mature verified cohort in this channel, creative and attribution window only."

        if spend <= 0:
            classification = "INSUFFICIENT_SIGNAL"
            export_policy = "observation_only"
            legacy_action_suppressed = True
            decision_scope = "Zero or negative recorded spend; cannot support pain falsification or validation."
            askovo_action = "Observation only: zero paid spend recorded for pain_node_id=%s; treat as untested, not as counter-evidence." % row["pain_node_id"]
            folovo_growovo_action = "No angle retirement or content penalty; inspect delivery, review status and tracking first."
        elif t3.get("cohort_state", "MATURED") != "MATURED" or ledger.get("cohort_state") == "MATURING":
            classification = "MATURING_OBSERVE"
            export_policy = "observation_only"
            legacy_action_suppressed = True
            decision_scope = "Cohort still maturing (refunds/returns/LTV unsettled); no winner or falsification claim."
            askovo_action = "Observation only: cohort for pain_node_id=%s is still maturing; defer demand conclusion until settlement window closes." % row["pain_node_id"]
            folovo_growovo_action = "Hold scale/retire decisions until cohort maturation completes."
        elif impressions <= 0:
            classification = "INSUFFICIENT_SIGNAL"
            export_policy = "observation_only"
            legacy_action_suppressed = True
            decision_scope = "Spend exists but impression denominator is missing; CTR and exposure-based claims unproven."
            askovo_action = "Observation only: missing impressions denominator for pain_node_id=%s; do not infer falsification or winner." % row["pain_node_id"]
            folovo_growovo_action = "Collect full platform exposure metrics before judging creative or angle."
        elif cac is not None and poas is not None and cac <= target_cac and poas >= min_poas and int(t3["verified_new_customers"]) > 0:
            classification = "SCALE_WINNER"
            askovo_action = "Observed paid conversion support for pain_node_id=%s within this channel/creative/attribution window; combine with other research evidence." % row["pain_node_id"]
            folovo_growovo_action = "Conditional candidate: compile comparison page in Folovo and test hook with Growovo within independently authorized budget."
        elif ctr >= 0.015 and (t3["verified_new_customers"] == 0 or (poas is not None and poas < min_poas)):
            classification = "STOREFRONT_CHECKOUT_BOTTLENECK"
            askovo_action = "High ad CTR (%.2f%%) but weak net checkout conversion; run Askovo PDP/checkout friction & pricing validation." % (ctr * 100.0)
            folovo_growovo_action = "Conditional candidate: review storefront PDP hero & shipping/trust block in Folovo before spending more media budget."
        else:
            classification = "PAIN_COUNTER_EVIDENCE_CANDIDATE"
            export_policy = "observation_only"
            legacy_action_suppressed = True
            decision_scope = "Counter-evidence candidate for Askovo review only;Creative, audience, pricing or landing page can all explain weak results; pain not falsified directly."
            askovo_action = "Counter-evidence candidate (not research truth): CTR %.2f%% and unit economics below target on pain_node_id=%s; review alongside creative/audience/price context." % (ctr * 100.0, row["pain_node_id"])
            folovo_growovo_action = "Review creative hook and landing fit in Folovo; do not auto-blacklist topic from paid or organic rotation."

        signals.append(
            {
                "pain_node_id": row["pain_node_id"],
                "arm_id": row["arm_id"],
                "channel": row["channel"],
                "classification": classification,
                "observed_ctr": round(ctr, 4) if impressions > 0 else None,
                "add_to_cart": t2["add_to_cart"],
                "verified_new_customers": t3["verified_new_customers"],
                "verified_nc_cac_minor": cac,
                "verified_poas": poas,
                "signal_strength": "OBSERVATION_ONLY" if export_policy == "observation_only" else "MATURE_VERIFIED",
                "decision_scope": decision_scope,
                "export_policy": export_policy,
                "legacy_action_suppressed": legacy_action_suppressed,
                "source_ledger_id": ledger_id,
                "source_ledger_sha256": ledger_sha,
                "askovo_recommendation": askovo_action,
                "folovo_growovo_recommendation": folovo_growovo_action,
            }
        )

    feedback_id = make_id("fdb")
    doc = {
        "schema": SCHEMA_DIAGNOSTIC_FEEDBACK,
        "feedback_id": feedback_id,
        "ledger_id": ledger_id,
        "plan_id": ledger["plan_id"],
        "cohort_state": ledger["cohort_state"],
        "ledger_sha256": ledger_sha,
        "status": "ACTIVE",
        "signals": signals,
        "created_at": utc_now_iso(),
    }
    store.save_artifact("exports", feedback_id, doc)
    store.append_event("family.feedback_exported", {"feedback_id": feedback_id, "signal_count": len(signals)})
    return doc


def _task_state_id(value: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._:-]", "-", str(value or "").strip()).lstrip(".-:")[:80]
    if len(cleaned) < 3:
        cleaned = ("adovo-" + cleaned)[:80]
    if not cleaned[0].isalnum():
        cleaned = "a" + cleaned[1:]
    return cleaned


def project_family_task_surfaces(store: PaceStore, *, task_id: str = "task_adovo_default") -> Dict[str, Any]:
    """Project current workspace state to schema-valid ovo.task-state/1 and ovo.task-result/1 envelopes."""
    ws = store.read_state()
    canonical = str(ws.get("canonical_lifecycle") or "awaiting_authorization")
    state_task_id = _task_state_id(task_id)
    artifact_refs: List[str] = ["workspace.json"]
    notes: List[str] = ["adovo_lifecycle=%s" % ws.get("lifecycle", "")]
    if ws.get("latest_plan_id"):
        plan_rel = "plans/%s.json" % ws["latest_plan_id"]
        if (store.root / plan_rel).is_file():
            plan = store.load_artifact("plans", str(ws["latest_plan_id"]))
            artifact_refs.append(plan_rel)
            notes.append(
                "plan=%s version=%s sha256=%s steps=%d"
                % (
                    plan.get("plan_id", ws["latest_plan_id"]),
                    plan.get("plan_version", "1"),
                    plan.get("plan_sha256", ""),
                    len(plan.get("arms", [])),
                )
            )
    for key, folder in (("latest_audit_id", "audits"), ("latest_ledger_id", "ledgers")):
        if ws.get(key):
            rel = "%s/%s.json" % (folder, ws[key])
            if (store.root / rel).is_file():
                artifact_refs.append(rel)

    mandate_doc: Dict[str, Any] = {}
    if ws.get("active_mandate_id"):
        mandate_rel = "mandates/%s.json" % ws["active_mandate_id"]
        if (store.root / mandate_rel).is_file():
            mandate_doc = store.load_artifact("mandates", str(ws["active_mandate_id"]))
            artifact_refs.append(mandate_rel)

    contract_rel = next((r for r in artifact_refs if r.startswith("plans/")), "workspace.json")
    contract_sha256 = "sha256:" + hashlib.sha256((store.root / contract_rel).read_bytes()).hexdigest()
    last_event_hash = "sha256:" + ("0" * 64)
    if store.events_file.is_file():
        lines = [ln for ln in store.events_file.read_text(encoding="utf-8").splitlines() if ln.strip()]
        if lines:
            last_event_hash = "sha256:" + str(json.loads(lines[-1]).get("hash") or ("0" * 64))

    next_actor_map = {
        "awaiting_authorization": "user",
        "needs_input": "user",
        "needs_review": "reviewer",
        "paused": "user",
        "delivered": "none",
        "cancelled": "none",
        "failed": "none",
    }
    reason_code_map = {
        "awaiting_authorization": "AUTH_REQUIRED",
        "needs_input": "INPUT_REQUIRED",
        "needs_review": "REVIEW_REQUIRED",
        "paused": "INPUT_REQUIRED",
    }
    next_action_map = {
        "created": "Run signal audit and draft a capital Mandate",
        "awaiting_authorization": "Review and sign the capital Mandate via Adovo CLI",
        "ready": "Compile or review the ExperimentPlan before staging",
        "running": "Monitor active ad sets and storefront guard telemetry",
        "needs_input": "Resolve storefront message-match or input blockers",
        "needs_review": "Review staged PAUSED campaign before activation",
        "paused": "Inspect circuit-breaker guard reasons and decide resume or stop",
        "partial": "Wait for cohort maturation and verify refund/settlement windows",
        "delivered": "Review period proof bundle; external buyer L3 acceptance stays separate",
        "failed": "Inspect faulted workspace state and failure artifacts",
        "cancelled": "No further action; task was cancelled",
    }
    blocked_reason = reason_code_map.get(canonical, "")

    task_state = {
        "schema": FAMILY_SCHEMA_TASK_STATE,
        "task_id": state_task_id,
        "product": "adovo",
        "contract_ref": contract_rel,
        "contract_sha256": contract_sha256,
        "idempotency_key": "adovo:%s:%s" % (
            ws.get("active_mandate_id") or "no-mandate",
            ws.get("latest_plan_id") or "no-plan",
        ),
        "workspace_id": store.root.name or "adovo-workspace",
        "status": canonical,
        "created_at": ws.get("created_at") or ws["updated_at"],
        "updated_at": ws["updated_at"],
        "owner": str(mandate_doc.get("signed_by") or "adovo-owner"),
        "goal": str(
            mandate_doc.get("goal")
            or mandate_doc.get("objective")
            or "Cross-border paid acquisition and storefront net-profit verification"
        ),
        "authorization_ref": str(ws.get("active_mandate_id") or ""),
        "product_state_ref": "workspace.json",
        "runs": [],
        "checkpoints": [],
        "events_ref": "events.jsonl",
        "last_event_hash": last_event_hash,
        "next_actor": next_actor_map.get(canonical, "product"),
        "next_required_action": next_action_map.get(canonical, "Continue PACE workflow"),
        "blocked_reason_code": blocked_reason,
        "has_pending_external_effect": canonical == "running",
        "artifact_refs": artifact_refs,
        "acceptance": {"status": "pending"},
        "notes": notes,
    }

    status_map = {
        "created": "running",
        "ready": "running",
        "running": "running",
        "awaiting_authorization": "needs_decision",
        "needs_input": "needs_decision",
        "needs_review": "needs_decision",
        "paused": "needs_decision",
        "partial": "partial_result",
        "delivered": "completed",
        "failed": "unable_to_complete",
        "cancelled": "unable_to_complete",
    }
    result_status = status_map.get(canonical, "running")
    completed = ["Capital Mandate signed by %s" % mandate_doc["signed_by"]] if mandate_doc.get("signed_by") else []
    if ws.get("latest_audit_id"):
        completed.append("Signal and tracking audit completed")
    if ws.get("latest_plan_id"):
        completed.append("Experiment plan compiled with SHA-256 provenance")
    if ws.get("latest_ledger_id"):
        completed.append("Three-tier attribution reconciliation recorded")

    observations = ["Adovo lifecycle=%s (canonical=%s)" % (ws.get("lifecycle"), canonical)]
    if ws.get("latest_ledger_id") and (store.root / ("ledgers/%s.json" % ws["latest_ledger_id"])).is_file():
        ledger = store.load_artifact("ledgers", str(ws["latest_ledger_id"]))
        observations.append(
            "Attribution cohort=%s verified_new_customers=%s"
            % (ledger.get("cohort_state", "unknown"), ledger.get("summary", {}).get("total_verified_new_customers", 0))
        )
    observations.append("Local deterministic projection only; external client L3 acceptance is not self-certified.")

    missing_conditions = []
    if result_status != "completed":
        missing_conditions.append({
            "code": "lifecycle_not_delivered",
            "detail": "Current lifecycle %s has not reached delivered; %s" % (canonical, next_action_map.get(canonical, "continue workflow")),
            "blocking": True,
        })
    missing_conditions.append({
        "code": "external_buyer_l3_acceptance",
        "detail": "External client period acceptance must be recorded separately with named buyer evidence.",
        "blocking": False,
    })

    task_result = {
        "schema": FAMILY_SCHEMA_TASK_RESULT,
        "task_id": str(task_id),
        "product": "adovo",
        "status": result_status,
        "completed": completed,
        "observations": observations,
        "evidence_refs": artifact_refs,
        "missing_conditions": missing_conditions,
        "next_actions": [
            {
                "kind": "command",
                "description": next_action_map.get(canonical, "Continue PACE workflow"),
                "requires_user": result_status == "needs_decision",
                "command": "adovo next --json",
            }
        ],
        "user_decision_required": result_status == "needs_decision",
        "resume_ref": "workspace.json",
    }
    return {"task_state": task_state, "task_result": task_result}


def retract_diagnostic_feedback(
    store: PaceStore,
    *,
    feedback_id: str,
    reason: str,
    replacement_feedback_id: Optional[str] = None,
    corrected_ledger_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Retract a previously exported feedback record so downstream consumers stop citing stale claims."""
    doc = store.load_artifact("exports", feedback_id)
    now = utc_now_iso()
    doc["status"] = "RETRACTED"
    doc["retracted_at"] = now
    doc["retraction_reason"] = str(reason)
    if replacement_feedback_id:
        doc["replacement_feedback_id"] = replacement_feedback_id
    doc["export_policy"] = "retracted_do_not_consume"
    store.save_artifact("exports", feedback_id, doc)
    event = {
        "feedback_id": feedback_id, "action": "RETRACTED", "reason": str(reason),
        "replacement_feedback_id": replacement_feedback_id,
        "corrected_ledger_id": corrected_ledger_id, "at": now,
    }
    store.append_event("family.feedback_retracted", event)
    return {"retraction": event, "feedback": doc}
