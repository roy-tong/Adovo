"""OVO Family contract bridges: Verovo CPAO usage, Askovo/Growovo/Folovo feedback, TaskLedger projections."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from ..schemas import (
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
from .mandate import require_active_signed_mandate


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
    mandate = require_active_signed_mandate(store, mandate_id)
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
        "product": "adovo",
        "capability": "verovo_cpao_handoff",
        "task_id": task_id,
        "timestamp": now,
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
    mandate = require_active_signed_mandate(store, mandate_id)
    ledger = store.load_artifact("ledgers", ledger_id)
    target_cac = int(mandate["targets"]["target_nc_cac_minor"])
    min_poas = float(mandate["targets"]["min_poas_x100"]) / 100.0

    signals: List[Dict[str, Any]] = []
    for row in ledger["rows"]:
        if row["pain_node_id"] == "unattributed":
            continue
        t1 = row["tier1_platform"]
        t2 = row["tier2_observed"]
        t3 = row["tier3_verified"]
        clicks = int(t1["clicks"])
        impressions = int(t1["impressions"])
        ctr = (clicks / float(impressions)) if impressions > 0 else 0.0
        cac = t3["verified_nc_cac_minor"]
        poas = t3["verified_poas"]

        if cac is not None and poas is not None and cac <= target_cac and poas >= min_poas:
            classification = "SCALE_WINNER"
            askovo_action = "Promote pain_node_id=%s commercial evidence to observed paid conversion; prioritize product roadmap." % row["pain_node_id"]
            folovo_growovo_action = "Compile comparison SEO/GEO page in Folovo and syndicate winning pain hook to Growovo community/outbound."
        elif ctr >= 0.015 and (t3["verified_new_customers"] == 0 or (poas is not None and poas < min_poas)):
            classification = "STOREFRONT_CHECKOUT_BOTTLENECK"
            askovo_action = "High ad CTR (%.2f%%) but weak net checkout conversion; run Askovo PDP/checkout friction & pricing validation." % (ctr * 100.0)
            folovo_growovo_action = "Rewrite storefront PDP hero & shipping/trust block in Folovo before spending more media budget."
        else:
            classification = "PAIN_FALSIFIED"
            askovo_action = "Low hook engagement (CTR %.2f%%) and poor unit economics; record counter-evidence on pain_node_id=%s." % (ctr * 100.0, row["pain_node_id"])
            folovo_growovo_action = "Retire angle from paid rotation and outbound templates."

        signals.append(
            {
                "pain_node_id": row["pain_node_id"],
                "arm_id": row["arm_id"],
                "channel": row["channel"],
                "classification": classification,
                "observed_ctr": round(ctr, 4),
                "add_to_cart": t2["add_to_cart"],
                "verified_new_customers": t3["verified_new_customers"],
                "verified_nc_cac_minor": cac,
                "verified_poas": poas,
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
        "signals": signals,
        "created_at": utc_now_iso(),
    }
    store.save_artifact("exports", feedback_id, doc)
    store.append_event("family.feedback_exported", {"feedback_id": feedback_id, "signal_count": len(signals)})
    return doc


def project_family_task_surfaces(store: PaceStore, *, task_id: str = "task_adovo_default") -> Dict[str, Any]:
    """Project current workspace state to read-only ovo.task-state/1 and ovo.task-result/1 envelopes."""
    ws = store.read_state()
    canonical = ws["canonical_lifecycle"]
    plan_binding = None
    if ws.get("latest_plan_id"):
        plan = store.load_artifact("plans", str(ws["latest_plan_id"]))
        plan_binding = {
            "plan_ref": "plans/%s.json" % plan["plan_id"],
            "plan_schema": plan["schema"],
            "plan_sha256": plan["plan_sha256"],
            "plan_version": plan["plan_version"],
            "step_count": len(plan.get("arms", [])),
        }

    status_map = {
        "awaiting_authorization": "user_decision_required",
        "needs_input": "user_decision_required",
        "needs_review": "user_decision_required",
        "paused": "blocked_external",
        "partial": "partial_result",
        "delivered": "completed",
        "failed": "cannot_complete",
        "cancelled": "cannot_complete",
    }
    result_status = status_map.get(canonical, "in_progress")

    task_state = {
        "schema": FAMILY_SCHEMA_TASK_STATE,
        "task_id": task_id,
        "scenario_id": "crossborder_paid_acquisition",
        "status": canonical,
        "plan": plan_binding,
        "authorization_ref": ws.get("active_mandate_id"),
        "updated_at": ws["updated_at"],
    }
    task_result = {
        "schema": FAMILY_SCHEMA_TASK_RESULT,
        "task_id": task_id,
        "product": "adovo",
        "status": result_status,
        "user_decision_required": result_status == "user_decision_required",
        "summary": "Adovo lifecycle=%s (canonical=%s)" % (ws["lifecycle"], canonical),
        "updated_at": ws["updated_at"],
    }
    return {"task_state": task_state, "task_result": task_result}
