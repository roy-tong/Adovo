"""Complete v1.0.0 zero-network cross-border independent storefront demonstration."""
from __future__ import annotations

import json
import os
import shutil
import tempfile
from pathlib import Path
from typing import Any, Dict

from .adapters.ads_channels import LoopbackAdPlatformAdapter, export_offline_execution_pack
from .adapters.notifier import dispatch_guard_alert
from .adapters.storefront_reconcile import normalize_storefront_orders
from .pace.angle_projection import project_from_askovo_reasoning
from .pace.attribution_ledger import reconcile_three_tier_ledger
from .pace.cross_channel import compute_cross_channel_rebalance
from .pace.experiment_ir import compile_experiment_plan
from .pace.family_bridge import (
    export_diagnostic_feedback,
    export_verovo_economics_bundle,
    project_family_task_surfaces,
)
from .pace.fatigue_and_survey import evaluate_creative_fatigue_and_survey, export_vidovo_multi_aspect_brief
from .pace.geo_lift import evaluate_geo_holdout_incrementality
from .pace.approval_authority import ApprovalAuthority
from .pace.mandate import attach_independent_approval, create_draft_mandate, submit_mandate_approval_request
from .pace.matrix_sync import (
    evaluate_ovo_internal_margin_guard,
    export_folovo_lander_briefs,
    sync_growovo_organic_loop,
)
from .pace.message_match import check_experiment_message_match
from .pace.multi_market import consolidate_multi_market_storefronts
from .pace.mutation_gateway import run_circuit_breaker_tick, stage_experiment_paused
from .pace.proof_exporter import export_family_proof_bundle
from .pace.rbac_approval import record_role_approval
from .pace.signal_audit import run_signal_audit
from .report_html import render_executive_html_report
from .store import PaceStore


def run_crossborder_demo(workspace_dir: str | Path) -> Dict[str, Any]:
    """Run an offline cross-border demo; authority is an external test-realm controller."""
    from .pace.mandate import simulation_trust_store_file

    ws = Path(workspace_dir).expanduser().resolve()
    sim_ts_path = simulation_trust_store_file(ws)
    # Keep simulation signing key in a separate temp authority store outside the workspace;
    # only the simulation trust anchor (public key + authority path) sits in the workspace.
    auth_tmp = Path(tempfile.mkdtemp(prefix="adovo-demo-authority-"))
    prev_trust = os.environ.get("ADOVO_TRUST_STORE")
    try:
        auth = ApprovalAuthority(str(auth_tmp / "authority"), realm="synthetic_test")
        auth.enroll_in_trust_store(trust_store=str(sim_ts_path))
        os.environ["ADOVO_TRUST_STORE"] = str(sim_ts_path)
        return _run_crossborder_demo_inner(ws, Path(auth.home), sim_ts_path)
    finally:
        if prev_trust is None:
            os.environ.pop("ADOVO_TRUST_STORE", None)
        else:
            os.environ["ADOVO_TRUST_STORE"] = prev_trust


def _run_crossborder_demo_inner(ws: Path, authority_home: Path, trust_store_path: Path) -> Dict[str, Any]:
    store = PaceStore(ws)

    # 1. Human-signed cross-border Mandate
    draft = create_draft_mandate(
        store,
        brand_name="ApexRange Global",
        storefront_platform="shopify",
        storefront_domain="apexrange.example.com",
        currency="USD",
        channels=[
            {"channel": "meta", "account_id": "act_901002"},
            {"channel": "google", "account_id": "gads_440910"},
            {"channel": "tiktok", "account_id": "tt_778812"},
        ],
        daily_account_cap_minor=60000,
        arm_stop_loss_minor=18000,
        target_nc_cac_minor=6500,
        min_poas_x100=135,
        default_cogs_bps=3000,
        default_shipping_minor=800,
        payment_fee_bps=310,
        exclude_existing_customers_sha256="e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
        banned_claims=["instant miracle", "zero defect forever"],
    )
    req = submit_mandate_approval_request(
        store, draft["mandate_id"], authority_home=str(authority_home), task_id="demo_crossborder_task"
    )
    approver_token = (authority_home / "bootstrap-approver-token").read_text(encoding="utf-8").strip()
    auth = ApprovalAuthority(str(authority_home), create=False)
    receipt = auth.approve(req["request_id"], approver_token=approver_token, ttl_seconds=3600)
    mandate = attach_independent_approval(store, draft["mandate_id"], receipt=receipt, trust_store=str(trust_store_path))

    # 2. 60-day Signal & Storefront Bleed Audit
    norm_hist_orders = normalize_storefront_orders(
        [
            {"order_id": "SHP-1001", "currency": "USD", "financial_status": "paid", "landing_site": "https://apexrange.example.com/products/pro?utm_source=meta&fbclid=fb1", "customer": {"orders_count": 1}, "gross_paid_minor": 19900},
            {"order_id": "SHP-1002", "currency": "USD", "financial_status": "paid", "landing_site": "https://apexrange.example.com/products/pro?utm_source=meta&fbclid=fb2", "customer": {"orders_count": 1}, "gross_paid_minor": 19900},
            {"order_id": "SHP-1003", "currency": "USD", "financial_status": "paid", "landing_site": "https://apexrange.example.com/?utm_source=google&gclid=g1", "customer": {"orders_count": 3}, "gross_paid_minor": 19900},
            {"order_id": "SHP-1004", "currency": "USD", "financial_status": "paid", "landing_site": "https://apexrange.example.com/products/pro?utm_source=tiktok&ttclid=tt1", "customer": {"orders_count": 1}, "gross_paid_minor": 19900},
        ],
        platform="shopify",
        default_currency="USD",
        gateway_settlements={"SHP-1004": {"refunded_minor": 19900, "chargeback_minor": 0, "fee_minor": 580}},
    )
    audit = run_signal_audit(
        store,
        currency="USD",
        brand_terms=["apexrange", "apex range"],
        url_traces=[
            {
                "ad_id": "meta_ad_paypal_drop",
                "spend_minor": 124000,
                "entry_url": "https://apexrange.example.com/products/pro?utm_source=meta&utm_medium=paid&utm_campaign=q4&utm_content=c1&fbclid=abc",
                "final_checkout_url": "https://apexrange.example.com/thank_you",
            }
        ],
        capi_events=[
            {"event_name": "Purchase", "source": "browser", "order_id": "SHP-1001", "event_id": ""},
            {"event_name": "Purchase", "source": "server", "order_id": "SHP-1001", "event_id": ""},
        ],
        ad_rows=[
            {"channel": "meta", "spend_minor": 180000, "click_conversions": 3, "view_conversions": 4, "claimed_revenue_minor": 139300},
            {"channel": "google", "campaign_name": "PMax_All", "search_term": "apexrange official store", "spend_minor": 95000, "click_conversions": 2, "view_conversions": 1, "claimed_revenue_minor": 59700},
            {"channel": "tiktok", "optimization_goal": "ADD_TO_CART", "spend_minor": 65000, "click_conversions": 0, "view_conversions": 2, "claimed_revenue_minor": 39800},
        ],
        storefront_orders=norm_hist_orders,
    )

    # 3. Askovo 7-node Projection -> Orthogonal Plan -> Storefront Message-Match
    reasoning_path = ws / "askovo-product-reasoning.json"
    reasoning_path.write_text(
        json.dumps(
            {
                "chains": [
                    {
                        "chain_id": "PR01",
                        "status": "validated",
                        "scene": {"trigger": "Outdoor golfer measuring slope distance in bright sunlight and rain"},
                        "user": {"role": "Weekend tournament golfer buying direct online"},
                        "pain": {
                            "id": "pain_glare_lock",
                            "statement": "Cheap rangefinders fail to lock the flagstick in glare and fog up in rain, wasting 2 strokes",
                            "evidence_ids": ["REV-AMZ-102", "RED-GOLF-88"],
                            "evidence_grade": "E2",
                        },
                        "need": {"desired_outcome": "0.2s flag-lock red OLED readout with IP67 waterproof sealing", "backed_claims": ["0.2s", "IP67", "2x"]},
                    },
                    {
                        "chain_id": "PR02",
                        "status": "validated",
                        "scene": {"trigger": "Walking 18 holes carrying clubs without losing rangefinder on cart path"},
                        "user": {"role": "Cart & walking golfer replacing lost unit"},
                        "pain": {
                            "id": "pain_magnet_drop",
                            "statement": "Weak cart magnets drop the rangefinder on bumpy paths and replaceable CR2 batteries die mid-round",
                            "evidence_ids": ["REV-AMZ-419"],
                            "evidence_grade": "E2",
                        },
                        "need": {"desired_outcome": "N52 dual magnetic mount with USB-C 40-round battery life", "backed_claims": ["N52", "40-round"]},
                    },
                ]
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    projection = project_from_askovo_reasoning(store, reasoning_path, study_id="study_crossborder_golf")
    plan = compile_experiment_plan(
        store,
        projection_id=projection["projection_id"],
        channel="meta",
        campaign_name="CB_US_Q4_PainMatrix",
        control_nc_cac_minor=8500,
        arms=[
            {
                "arm_id": "arm_glare_video",
                "pain_node_id": "pain_glare_lock",
                "proof_mechanism": "defect_comparison",
                "creative_format": "video_9x16",
                "hook_headline": "Stop losing strokes to glare and fogged lenses",
                "first_3s_script": "Split-screen rain test: generic lens blurs vs 0.2s red OLED flag-lock.",
                "primary_copy": "IP67 waterproof sealing locks the pin in 0.2s even in direct sun.",
                "offer_price_minor": 19900,
                "sku_id": "APEX-PRO-BLK",
                "landing_url": "https://apexrange.example.com/products/pro",
                "daily_budget_minor": 15000,
            },
            {
                "arm_id": "arm_magnet_static",
                "pain_node_id": "pain_magnet_drop",
                "proof_mechanism": "unboxing_ugc_demo",
                "creative_format": "static_1x1",
                "hook_headline": "Built-in N52 cart magnet + USB-C battery that never dies mid-round",
                "first_3s_script": "Cart bump shake test showing N52 magnetic grip holding firm.",
                "primary_copy": "Forget dead CR2 batteries and dropped units. One USB-C charge lasts 40-round play.",
                "offer_price_minor": 19900,
                "sku_id": "APEX-PRO-BLK",
                "landing_url": "https://apexrange.example.com/products/pro-magnet",
                "daily_budget_minor": 15000,
            },
        ],
    )
    pdp_1 = '<html><body><h1>0.2s Red OLED Flag-Lock Rangefinder with IP67 Waterproof Sealing</h1><script type="application/ld+json">{"@type":"Product","sku":"APEX-PRO-BLK","offers":{"price":"199.00","priceCurrency":"USD","availability":"https://schema.org/InStock"}}</script></body></html>'
    pdp_2 = '<html><body><h1>N52 Magnetic Golf Rangefinder with USB-C 40-Round Battery</h1><script type="application/ld+json">{"@type":"Product","sku":"APEX-PRO-BLK","offers":{"price":"199.00","priceCurrency":"USD","availability":"https://schema.org/InStock"}}</script></body></html>'
    match = check_experiment_message_match(
        store,
        plan_id=plan["plan_id"],
        page_snapshots={
            "arm_glare_video": {"http_status": 200, "html": pdp_1, "final_url": plan["arms"][0]["tagged_url"]},
            "arm_magnet_static": {"http_status": 200, "html": pdp_2, "final_url": plan["arms"][1]["tagged_url"]},
        },
    )

    # 4. Controlled Paused-First Staging + Circuit Breaker + Alert Outbox + Offline Pack
    adapter = LoopbackAdPlatformAdapter(state_file=store.root / "loopback_remote.json")
    staged = stage_experiment_paused(store, plan_id=plan["plan_id"], match_id=match["match_id"], adapter=adapter)
    offline_pack = export_offline_execution_pack(store, plan_id=plan["plan_id"], negative_keywords=["[apexrange]"])
    breaker = run_circuit_breaker_tick(
        store,
        live_telemetry={
            "arm_glare_video": {"spend_minor": 19000, "verified_orders": 4, "sku_in_stock": True, "landing_http_status": 200},
            "arm_magnet_static": {"spend_minor": 18500, "verified_orders": 0, "sku_in_stock": False, "landing_http_status": 200},
        },
        adapter=adapter,
    )
    alert = dispatch_guard_alert(store, resolution=breaker["resolutions"][0], platform="feishu") if breaker["resolutions"] else None

    # 5. Three-Tier Attribution + Fatigue & Survey + Vidovo Multi-Aspect Brief
    exp_orders = normalize_storefront_orders(
        [
            {"order_id": "SHP-200%d" % i, "utm_content": plan["arms"][0]["utm_content"], "utm_source": "meta", "customer": {"orders_count": 1}, "financial_status": "paid", "gross_paid_minor": 19900, "ordered_at": "2026-12-01T10:00:00Z"}
            for i in range(1, 5)
        ],
        platform="shopify",
        default_currency="USD",
    )
    ledger = reconcile_three_tier_ledger(
        store,
        plan_id=plan["plan_id"],
        platform_rows=[
            {"channel": "meta", "arm_id": "arm_glare_video", "spend_minor": 19000, "impressions": 14000, "clicks": 380, "click_conversions": 5, "view_conversions": 2, "claimed_revenue_minor": 139300},
            {"channel": "meta", "arm_id": "arm_magnet_static", "spend_minor": 18500, "impressions": 15000, "clicks": 110, "click_conversions": 0, "view_conversions": 1, "claimed_revenue_minor": 19900},
        ],
        observed_sessions=[
            {"utm_content": plan["arms"][0]["utm_content"], "sessions": 360, "add_to_cart": 42, "initiated_checkout": 16, "survey_mentions": 3},
            {"utm_content": plan["arms"][1]["utm_content"], "sessions": 102, "add_to_cart": 4, "initiated_checkout": 1, "survey_mentions": 0},
        ],
        storefront_orders=exp_orders,
        as_of_date="2026-12-21T00:00:00Z",
    )
    fatigue = evaluate_creative_fatigue_and_survey(
        store,
        arm_series=[
            {"arm_id": "arm_glare_video", "pain_node_id": "pain_glare_lock", "frequency": 2.1, "baseline_thumbstop_rate": 0.36, "current_thumbstop_rate": 0.34, "baseline_nc_cac_minor": 4600, "current_nc_cac_minor": 4750},
            {"arm_id": "arm_magnet_static", "pain_node_id": "pain_magnet_drop", "frequency": 4.2, "baseline_thumbstop_rate": 0.28, "current_thumbstop_rate": 0.17, "baseline_nc_cac_minor": 6000, "current_nc_cac_minor": 9600},
        ],
        survey_responses=[{"attributed_channel": "meta", "count": 6}, {"attributed_channel": "tiktok", "count": 3}],
        tracked_paid_orders_by_channel={"meta": 4, "tiktok": 1},
    )
    vidovo_brief = export_vidovo_multi_aspect_brief(store, plan_id=plan["plan_id"], source_footage_ref="footage/apexrange_rain_test.insv")

    # 6. Cross-Channel Rebalance + Multi-Market FX + Geo-Holdout + 5-Product Matrix + Proof Bundle
    rebalance = compute_cross_channel_rebalance(
        store,
        channel_performance=[
            {"channel": "meta", "current_daily_minor": 24000, "period_spend_minor": 180000, "period_gross_profit_minor": 324000, "period_new_customers": 32, "in_learning_phase": False},
            {"channel": "google", "current_daily_minor": 16000, "period_spend_minor": 120000, "period_gross_profit_minor": 114000, "period_new_customers": 14, "in_learning_phase": False},
            {"channel": "tiktok", "current_daily_minor": 10000, "period_spend_minor": 75000, "period_gross_profit_minor": 120000, "period_new_customers": 15, "in_learning_phase": True},
        ],
    )
    fx = consolidate_multi_market_storefronts(
        store,
        reporting_currency="USD",
        fx_effective_date="2026-12-21",
        fx_rates_to_reporting={"EUR": 1.09, "GBP": 1.27},
        markets=[
            {"market": "US", "storefront_domain": "us.apexrange.example.com", "currency": "USD", "ad_spend_minor": 1500000, "net_revenue_minor": 4200000, "gross_profit_minor": 2400000, "verified_new_customers": 240},
            {"market": "UK", "storefront_domain": "uk.apexrange.example.com", "currency": "GBP", "ad_spend_minor": 500000, "net_revenue_minor": 1600000, "gross_profit_minor": 920000, "verified_new_customers": 88},
            {"market": "EU", "storefront_domain": "eu.apexrange.example.com", "currency": "EUR", "ad_spend_minor": 600000, "net_revenue_minor": 1550000, "gross_profit_minor": 810000, "verified_new_customers": 95},
        ],
    )
    geo = evaluate_geo_holdout_incrementality(
        store,
        experiment_name="US_West_vs_Midwest_Meta_Holdout",
        channel="meta",
        currency="USD",
        incremental_ad_spend_minor=800000,
        cogs_bps=3000,
        treatment_regions=[
            {"region": "CA", "pre_net_revenue_minor": 1200000, "post_net_revenue_minor": 2050000},
            {"region": "WA", "pre_net_revenue_minor": 600000, "post_net_revenue_minor": 1080000},
            {"region": "TX", "pre_net_revenue_minor": 900000, "post_net_revenue_minor": 1590000},
        ],
        holdout_regions=[
            {"region": "OH", "pre_net_revenue_minor": 500000, "post_net_revenue_minor": 540000},
            {"region": "MI", "pre_net_revenue_minor": 480000, "post_net_revenue_minor": 510000},
            {"region": "IL", "pre_net_revenue_minor": 720000, "post_net_revenue_minor": 770000},
        ],
    )
    verovo_bundle = export_verovo_economics_bundle(
        store, ledger_id=ledger["ledger_id"], task_id="task_demo_cb_01", run_id="run_demo_01", model_tokens=18400, creative_renders=6, human_review_minutes=22.5, rework_attempts=1
    )
    feedback = export_diagnostic_feedback(store, ledger_id=ledger["ledger_id"])
    lander_brief = export_folovo_lander_briefs(store, feedback_id=feedback["feedback_id"], storefront_domain="apexrange.example.com")
    organic_sync = sync_growovo_organic_loop(
        store,
        inbound_organic_seeds=[{"channel": "reddit", "pain_summary": "Slope switch tournament legality", "verbatim_quote": "Need visible LED toggle so partners see slope is off", "qualified_replies": 7}],
        feedback_id=feedback["feedback_id"],
    )
    margin = evaluate_ovo_internal_margin_guard(
        store, client_name="ApexRange Global", currency="USD", monthly_subscription_minor=500000, model_and_render_cost_minor=22000, weekly_human_hours=2.4, repeated_manual_tasks=1
    )
    approval = record_role_approval(
        store, actor="cfo_alice", role="finance", action="approve_rebalance", target_artifact_id=rebalance["rebalance_id"], note="Verified POAS & Geo-Lift"
    )
    proof = export_family_proof_bundle(store, out_dir=ws / "exports" / "proof_bundle_demo")
    report_path = ws / "exports" / "executive-report.html"
    report_path.write_text(
        render_executive_html_report(
            brand_name="ApexRange Global",
            audit=audit,
            ledger=ledger,
            rebalance=rebalance,
            fx_consolidation=fx,
            geo_lift=geo,
            fatigue=fatigue,
            margin_guard=margin,
        ),
        encoding="utf-8",
    )
    family_surfaces = project_family_task_surfaces(store, task_id="task_demo_cb_01")

    return {
        "workspace": str(ws),
        "mandate_id": mandate["mandate_id"],
        "signal_audit": {"audit_id": audit["audit_id"], "verdict": audit["verdict"], "metrics": audit["metrics"], "stop_loss_actions": audit["stop_loss_actions"]},
        "experiment_plan": {"plan_id": plan["plan_id"], "plan_sha256": plan["plan_sha256"], "verdict": plan["verdict"]},
        "message_match": {"match_id": match["match_id"], "verdict": match["verdict"]},
        "staged_paused_count": len(staged["receipts"]),
        "offline_pack_id": offline_pack["pack_id"],
        "circuit_breaker": breaker,
        "alert_id": alert["alert_id"] if alert else None,
        "attribution_ledger": {"ledger_id": ledger["ledger_id"], "cohort_state": ledger["cohort_state"], "summary": ledger["summary"]},
        "fatigue_verdict": fatigue["verdict"],
        "vidovo_cuts": len(vidovo_brief["cuts"]),
        "rebalance_id": rebalance["rebalance_id"],
        "multi_market_poas": fx["consolidated"]["consolidated_poas"],
        "geo_lift": {"verdict": geo["verdict"], "iroas": geo["metrics"]["incremental_roas"], "ipoas": geo["metrics"]["incremental_poas"]},
        "diagnostic_feedback": feedback["signals"],
        "folovo_lander_briefs": len(lander_brief["briefs"]),
        "growovo_organic_synced": len(organic_sync["outbound_paid_winners_for_growovo"]),
        "margin_guard": {"verdict": margin["verdict"], "gross_margin_pct": margin["gross_margin_pct"]},
        "role_approval_id": approval["approval_id"],
        "proof_bundle_dir": proof["bundle_dir"],
        "executive_report_html": str(report_path),
        "verovo_cpao_handoff": verovo_bundle["execution_usage"]["schema"],
        "family_task_result": family_surfaces["task_result"],
        "event_chain_integrity": store.verify_event_chain(),
    }
