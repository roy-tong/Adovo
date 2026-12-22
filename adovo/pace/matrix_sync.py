"""Five-Product Matrix Sync (v0.4.0): Folovo PDP/Lander Briefs, Growovo Organic Loop & OVO 70% Margin Guard."""
from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional, Sequence

from ..schemas import (
    SCHEMA_LANDER_BRIEF,
    SCHEMA_MARGIN_GUARD,
    SCHEMA_ORGANIC_SEED,
    make_id,
    require_currency,
    require_minor_int,
    utc_now_iso,
)
from ..store import PaceStore
from ..verdicts import aggregate_checks
from .rbac_approval import require_role_approval


def export_folovo_lander_briefs(
    store: PaceStore,
    *,
    feedback_id: str,
    storefront_domain: str,
    approval_id: Optional[str] = None,
    require_approval: bool = False,
) -> Dict[str, Any]:
    """Emit adovo.lander-brief/1 for Folovo to compile PDP hero rewrites, advertorials, and SEO/GEO comparison pages."""
    verified_approval = None
    if require_approval or (approval_id is not None and str(approval_id).strip()):
        verified_approval = require_role_approval(
            store,
            approval_id=str(approval_id or ""),
            expected_action="approve_pdp_brief",
            expected_target_ids=(feedback_id, storefront_domain),
        )
    feedback = store.load_artifact("exports", feedback_id)
    briefs: List[Dict[str, Any]] = []
    for sig in feedback.get("signals") or []:
        cls = sig["classification"]
        if cls == "STOREFRONT_CHECKOUT_BOTTLENECK":
            briefs.append(
                {
                    "deliverable_kind": "storefront_pdp_hero_rewrite",
                    "pain_node_id": sig["pain_node_id"],
                    "target_domain": storefront_domain,
                    "priority": "P0",
                    "objective": "Fix high-CTR (%.2f%%) / low-checkout drop-off by matching H1 promise, shipping clarity, and social proof."
                    % (float(sig.get("observed_ctr") or 0.0) * 100.0),
                    "constraints": ["Zero unverified numeric claims", "Preserve canonical UTM hidden fields"],
                }
            )
        elif cls == "SCALE_WINNER":
            briefs.append(
                {
                    "deliverable_kind": "seo_geo_comparison_and_advertorial",
                    "pain_node_id": sig["pain_node_id"],
                    "target_domain": storefront_domain,
                    "priority": "P1",
                    "objective": "Turn paid-verified winner (POAS %sx) into evergreen comparison page and advertorial pre-sell."
                    % sig.get("verified_poas"),
                    "constraints": ["Bind every metric to verified Askovo/Adovo receipts"],
                }
            )
    brief_id = make_id("lbr")
    doc = {
        "schema": SCHEMA_LANDER_BRIEF,
        "brief_id": brief_id,
        "feedback_id": feedback_id,
        "storefront_domain": storefront_domain,
        "briefs": briefs,
        "approval_status": "APPROVED" if verified_approval else "UNAPPROVED_DRAFT",
        "approval_id": verified_approval["approval_id"] if verified_approval else None,
        "created_at": utc_now_iso(),
    }
    store.save_artifact("exports", brief_id, doc)
    store.append_event("matrix.folovo_lander_brief_exported", {"brief_id": brief_id, "count": len(briefs)})
    return doc


def sync_growovo_organic_loop(
    store: PaceStore,
    *,
    inbound_organic_seeds: Sequence[Mapping[str, Any]],
    feedback_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Bidirectional Adovo <-> Growovo handoff: ingest high-reply organic pain seeds & export paid-winning hooks."""
    accepted_seeds: List[Dict[str, Any]] = []
    for seed in inbound_organic_seeds:
        replies = int(seed.get("qualified_replies") or 0)
        if replies <= 0:
            continue
        accepted_seeds.append(
            {
                "source_channel": str(seed.get("channel") or "reddit"),
                "pain_summary": str(seed.get("pain_summary") or ""),
                "verbatim_quote": str(seed.get("verbatim_quote") or ""),
                "qualified_replies": replies,
                "ready_for_paid_test": replies >= 3,
            }
        )

    outbound_paid_winners: List[Dict[str, Any]] = []
    if feedback_id:
        feedback = store.load_artifact("exports", feedback_id)
        for sig in feedback.get("signals") or []:
            if sig.get("classification") == "SCALE_WINNER":
                outbound_paid_winners.append(
                    {
                        "pain_node_id": sig["pain_node_id"],
                        "verified_poas": sig.get("verified_poas"),
                        "growovo_syndication_targets": ["reddit_problem_replies", "x_founder_threads", "influencer_outreach", "seo_geo_pages"],
                    }
                )

    seed_id = make_id("org")
    doc = {
        "schema": SCHEMA_ORGANIC_SEED,
        "sync_id": seed_id,
        "inbound_organic_seeds": accepted_seeds,
        "outbound_paid_winners_for_growovo": outbound_paid_winners,
        "created_at": utc_now_iso(),
    }
    store.save_artifact("exports", seed_id, doc)
    store.append_event("matrix.growovo_synced", {"sync_id": seed_id, "in": len(accepted_seeds), "out": len(outbound_paid_winners)})
    return doc


def evaluate_ovo_internal_margin_guard(
    store: PaceStore,
    *,
    client_name: str,
    currency: str,
    monthly_subscription_minor: int,
    model_and_render_cost_minor: int,
    weekly_human_hours: float,
    human_hourly_cost_minor: int = 8000,
    repeated_manual_tasks: int = 0,
    margin_floor_pct: float = 70.0,
    weekly_hours_ceiling: float = 3.0,
) -> Dict[str, Any]:
    """Enforce OVO Lab's anti-agency guardrail: software gross margin >= 70% & human labor <= 3h/week."""
    curr = require_currency(currency)
    rev = require_minor_int(monthly_subscription_minor, "monthly_subscription_minor")
    ai_cost = require_minor_int(model_and_render_cost_minor, "model_and_render_cost_minor")
    hourly = require_minor_int(human_hourly_cost_minor, "human_hourly_cost_minor")
    monthly_human_cost = int(round(float(weekly_human_hours) * 4.33 * hourly))
    total_delivery_cost = ai_cost + monthly_human_cost
    gross_margin_minor = rev - total_delivery_cost
    gross_margin_pct = round((gross_margin_minor / float(rev)) * 100.0, 2) if rev > 0 else 0.0

    errors = 0
    warnings = 0
    actions: List[str] = []
    if gross_margin_pct < margin_floor_pct:
        errors += 1
        actions.append("Gross margin %.1f%% breached %.1f%% SaaS floor; automate manual steps or reprice tier." % (gross_margin_pct, margin_floor_pct))
    if float(weekly_human_hours) > weekly_hours_ceiling:
        warnings += 1
        actions.append("Human effort %.1fh/week exceeded %.1fh ceiling; freeze custom edits and schedule PACE ticket." % (weekly_human_hours, weekly_hours_ceiling))
    if int(repeated_manual_tasks) >= 3:
        warnings += 1
        actions.append("%d repeated manual operations detected; mandate conversion into deterministic PACE rule." % repeated_manual_tasks)

    verdict = aggregate_checks(errors=errors, warnings=warnings)
    guard_id = make_id("mrg")
    doc = {
        "schema": SCHEMA_MARGIN_GUARD,
        "guard_id": guard_id,
        "client_name": client_name,
        "currency": curr,
        "verdict": verdict,
        "monthly_subscription_minor": rev,
        "model_and_render_cost_minor": ai_cost,
        "monthly_human_cost_minor": monthly_human_cost,
        "total_delivery_cost_minor": total_delivery_cost,
        "gross_margin_minor": gross_margin_minor,
        "gross_margin_pct": gross_margin_pct,
        "weekly_human_hours": round(float(weekly_human_hours), 2),
        "margin_floor_pct": margin_floor_pct,
        "weekly_hours_ceiling": weekly_hours_ceiling,
        "remediation_actions": actions,
        "created_at": utc_now_iso(),
    }
    store.save_artifact("exports", guard_id, doc)
    store.append_event("margin_guard.evaluated", {"guard_id": guard_id, "verdict": verdict, "margin_pct": gross_margin_pct})
    return doc
