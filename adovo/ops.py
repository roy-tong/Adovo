"""Shared operation router for Adovo's extended planning, execution, outcome and L3 functions."""
from __future__ import annotations

import urllib.request
from typing import Any, Dict, Mapping

from .adapters.ads_channels import LoopbackAdPlatformAdapter
from .adapters.read_base import record_connector_smoke
from .pace.agent_inbox import build_agent_inbox
from .pace.brand_creation import build_blind_review_packet, build_three_draft_brief, submit_blind_draft_review, submit_three_drafts
from .pace.brand_positioning import confirm_brand_positioning, get_brand_positioning, propose_brand_positioning
from .pace.brand_relationships import (
    import_reader_feedback_rows,
    list_relationship_candidates,
    record_reader_event,
    summarize_relationships,
)
from .pace.brand_validation import (
    evaluate_selection_against_outcomes,
    import_publish_console_reviews,
    link_draft_to_work,
    verify_blind_recommendation_invariance,
)
from .pace.brand_retrospective import (
    build_weekly_review,
    recommend_next_week,
    record_post_snapshot,
    review_content_portfolio,
)
from .pace.brand_viewpoints import (
    add_viewpoint_evidence,
    check_viewpoint_continuity,
    list_core_viewpoints,
    upsert_core_viewpoint,
)
from .pace.attribution_profiles import build_qualified_lead_funnel, create_attribution_profile
from .pace.channel_capability import all_capability_profiles
from .pace.channel_strategy import build_scenario_comparison
from .pace.controlled_write import run_controlled_write_canary
from .pace.creative_baseline import diagnose_creative_window
from .pace.creative_rights import evaluate_creative_rights, record_creative_fees, register_creative_rights
from .pace.execution_packs import build_native_execution_pack, record_execution_receipt
from .pace.family_bridge import apply_decision_impact
from .pace.golden_replay import run_golden_replay
from .pace.incrementality_design import create_incrementality_design, evaluate_incrementality_design
from .pace.l3_acceptance import attach_l3_evidence, create_l3_pilot_protocol, evaluate_l3_pilot, export_l3_protocol_bundle, issue_l3_review_token
from .pace.marginal_rebalance import compute_marginal_rebalance
from .pace.continuation import (
    close_delegation_review,
    ingest_delegation_observation,
    record_delegation_action,
    resume_delegation,
)
from .pace.custody_drill import run_limited_custody_drill
from .pace.family_bridge import retract_diagnostic_feedback
from .pace.order_snapshots import compute_order_window
from .pace.outcomes import ingest_outcome_bundle
from .pace.outreach_composer import compose_audit_outreach
from .pace.pacing import build_pacing_plan
from .pace.profit_signals import export_profit_bidding_signals
from .pace.readiness_audit import run_readiness_audit
from .pace.strategy_governance import (
    list_strategy_versions, save_strategy_revision, source_review_report, supersede_or_retire_strategy,
)
from .pace.strategy_learning import channel_verified_performance_factors, compute_strategy_performance, save_strategy_performance
from .store import PaceStore

READ_OPS = ("channel_capabilities", "golden_replay", "agent_inbox", "readiness_audit")
PLAN_OPS = ("channel_capabilities", "scenarios", "pacing_plan", "readiness_audit", "outreach_draft", "golden_replay", "strategy_versions")
RECONCILE_OPS = ("outcomes", "strategy_learning", "strategy_channel_factors", "creative_baseline", "lead_funnel", "incrementality_design", "incrementality_eval", "marginal_rebalance", "profit_signals", "apply_impact")
EXPORT_OPS = ("native_pack", "execution_receipt", "rights_register", "rights_evaluate", "rights_fees", "connector_smoke", "profit_signals", "agent_inbox", "l3_protocol", "l3_evidence", "l3_eval", "l3_export")
CONTINUATION_OPS = ("review", "observe", "close", "delegation_resume", "delegation_observe", "delegation_close", "action_state", "order_window")
MISC_OPS = ("strategy_version", "strategy_retire", "source_review_live", "attribution_profile", "canary", "l3_token", "feedback_retract", "custody_drill")
BRAND_OPS = (
    "brand_positioning_propose", "brand_positioning_confirm", "brand_positioning_get",
    "brand_viewpoint_upsert", "brand_viewpoint_evidence_add", "brand_viewpoint_continuity", "brand_viewpoint_list",
    "brand_three_draft_brief", "brand_three_draft_submit",
    "brand_snapshot_record", "brand_portfolio_review", "brand_next_week_decision", "brand_weekly_review_build",
    "brand_reader_event", "brand_reader_candidates", "brand_relationship_summary",
    "brand_blind_review_packet", "brand_blind_review_submit", "brand_draft_work_link",
    "brand_selection_outcome_check", "brand_blind_invariance_check",
    "brand_reader_import", "brand_console_import",
)
ALL_OPS = tuple(dict.fromkeys(PLAN_OPS + RECONCILE_OPS + EXPORT_OPS + CONTINUATION_OPS + MISC_OPS + BRAND_OPS))


def _stored_rights(store: PaceStore) -> list[Dict[str, Any]]:
    return [
        store.load_artifact("exports", row["artifact_id"])
        for row in store.list_artifacts("exports") if row["artifact_id"].startswith("crt_")
    ]


def execute_operation(store: PaceStore, op: str, payload: Mapping[str, Any]) -> Dict[str, Any]:
    args = dict(payload)
    adapter = args.pop("_adapter", None)
    via_mcp = bool(args.pop("_via_mcp", False))
    if op in ("golden_replay",):
        return run_golden_replay()
    if op in ("channel_capabilities",):
        return {"schema": "adovo.channel-capability-collection/1", "channels": all_capability_profiles()}
    if op == "strategy_version":
        return save_strategy_revision(store, **args)
    if op == "strategy_retire":
        return supersede_or_retire_strategy(store, **args)
    if op == "strategy_versions":
        return {"schema": "adovo.strategy-version-history/1", "versions": list_strategy_versions(store, **args)}
    if op == "source_review_live":
        channel = args["channel"]

        def fetch(url: str) -> tuple[int, str]:
            with urllib.request.urlopen(url, timeout=10) as response:
                return int(response.getcode()), response.read(200_000).decode("utf-8", errors="replace")

        return source_review_report(channel, fetcher=fetch)
    if op == "scenarios":
        return build_scenario_comparison(**args)
    if op == "pacing_plan":
        return build_pacing_plan(**args)
    if op == "readiness_audit":
        return run_readiness_audit(store, **args)
    if op == "outreach_draft":
        audit_report = args.pop("audit_report", None)
        if audit_report is None:
            preset_id = args.pop("preset_id", None)
            url = args.pop("url", None)
            audit_report = run_readiness_audit(store, preset_id=preset_id, url=url)
        return compose_audit_outreach(audit_report, **args)
    if op == "agent_inbox":
        return build_agent_inbox(store)
    if op == "profit_signals":
        return export_profit_bidding_signals(store, **args)
    if op == "native_pack":
        return build_native_execution_pack(store, **args)
    if op == "execution_receipt":
        return record_execution_receipt(store, **args)
    if op == "rights_register":
        return register_creative_rights(store, **args)
    if op == "rights_evaluate":
        records = args.pop("records", None) or _stored_rights(store)
        return evaluate_creative_rights(records, **args)
    if op == "rights_fees":
        return record_creative_fees(store, **args)
    if op == "outcomes":
        return ingest_outcome_bundle(store, **args)
    if op == "apply_impact":
        return apply_decision_impact(store, dict(args.get("impact") or args))
    if op == "strategy_learning":
        return save_strategy_performance(store, **args) if args.pop("persist", False) else compute_strategy_performance(**args)
    if op == "strategy_channel_factors":
        return {"schema": "adovo.verified-performance-factors/1", "factors": channel_verified_performance_factors(**args)}
    if op == "creative_baseline":
        return diagnose_creative_window(**args)
    if op == "attribution_profile":
        return create_attribution_profile(store, **args)
    if op == "lead_funnel":
        return build_qualified_lead_funnel(**args)
    if op == "incrementality_design":
        return create_incrementality_design(store, **args)
    if op == "incrementality_eval":
        return evaluate_incrementality_design(store, **args)
    if op == "marginal_rebalance":
        return compute_marginal_rebalance(store, **args)
    if op == "connector_smoke":
        return record_connector_smoke(store, **args)
    if op == "canary":
        return run_controlled_write_canary(store, adapter=adapter or LoopbackAdPlatformAdapter(), **args)
    if op == "l3_protocol":
        return create_l3_pilot_protocol(store, **args)
    if op == "l3_evidence":
        return attach_l3_evidence(store, **args)
    if op == "l3_token":
        return issue_l3_review_token(store, via_mcp=via_mcp, **args)
    if op == "l3_eval":
        return evaluate_l3_pilot(store, via_mcp=via_mcp, **args)
    if op == "l3_export":
        return export_l3_protocol_bundle(store, via_mcp=via_mcp, **args)
    if op in ("review", "delegation_resume"):
        return resume_delegation(store, **args)
    if op in ("observe", "delegation_observe"):
        return ingest_delegation_observation(store, **args)
    if op in ("close", "delegation_close"):
        return close_delegation_review(store, **args)
    if op == "action_state":
        return record_delegation_action(store, **args)
    if op == "order_window":
        return compute_order_window(store, **args)
    if op == "feedback_retract":
        return retract_diagnostic_feedback(store, **args)
    if op == "custody_drill":
        return run_limited_custody_drill(store, **args)
    if op == "brand_positioning_propose":
        return propose_brand_positioning(store, **args)
    if op == "brand_positioning_confirm":
        return confirm_brand_positioning(store, **args)
    if op == "brand_positioning_get":
        doc = get_brand_positioning(store, **args)
        return {"positioning": doc, "verdict": "PASS" if doc else "UNPROVEN"}
    if op == "brand_viewpoint_upsert":
        return upsert_core_viewpoint(store, **args)
    if op == "brand_viewpoint_evidence_add":
        return add_viewpoint_evidence(store, **args)
    if op == "brand_viewpoint_continuity":
        return check_viewpoint_continuity(store, **args)
    if op == "brand_viewpoint_list":
        items = list_core_viewpoints(store, **args)
        return {"account_id": args.get("account_id", "default"), "viewpoints": items, "count": len(items), "verdict": "PASS"}
    if op == "brand_three_draft_brief":
        return build_three_draft_brief(store, **args)
    if op == "brand_three_draft_submit":
        return submit_three_drafts(store, **args)
    if op == "brand_snapshot_record":
        return record_post_snapshot(store, **args)
    if op == "brand_portfolio_review":
        return review_content_portfolio(store, **args)
    if op == "brand_next_week_decision":
        return recommend_next_week(store, **args)
    if op == "brand_weekly_review_build":
        return build_weekly_review(store, **args)
    if op == "brand_reader_event":
        return record_reader_event(store, **args)
    if op == "brand_reader_candidates":
        items = list_relationship_candidates(store, **args)
        return {"account_id": args.get("account_id", "default"), "candidates": items, "count": len(items), "verdict": "PASS"}
    if op == "brand_relationship_summary":
        return summarize_relationships(store, **args)
    if op == "brand_blind_review_packet":
        return build_blind_review_packet(store, **args)
    if op == "brand_blind_review_submit":
        return submit_blind_draft_review(store, **args)
    if op == "brand_draft_work_link":
        return link_draft_to_work(store, **args)
    if op == "brand_selection_outcome_check":
        return evaluate_selection_against_outcomes(store, **args)
    if op == "brand_blind_invariance_check":
        return verify_blind_recommendation_invariance(store, **args)
    if op == "brand_reader_import":
        return import_reader_feedback_rows(store, **args)
    if op == "brand_console_import":
        return import_publish_console_reviews(store, **args)
    raise ValueError("unknown Adovo extended op %r (allowed: %s)" % (op, ", ".join(ALL_OPS)))
