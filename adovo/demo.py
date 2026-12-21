"""Zero-network cross-border independent storefront demonstration for `adovo demo`."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict

from .adapters.ads_channels import LoopbackAdPlatformAdapter, export_offline_execution_pack
from .adapters.storefront_reconcile import normalize_storefront_orders
from .pace.angle_projection import project_from_askovo_reasoning
from .pace.attribution_ledger import reconcile_three_tier_ledger
from .pace.experiment_ir import compile_experiment_plan
from .pace.family_bridge import (
    export_diagnostic_feedback,
    export_verovo_economics_bundle,
    project_family_task_surfaces,
)
from .pace.mandate import (
    CONFIRMATION_PHRASE,
    create_draft_mandate,
    issue_signoff_token,
    sign_mandate_cli_only,
)
from .pace.message_match import check_experiment_message_match
from .pace.mutation_gateway import run_circuit_breaker_tick, stage_experiment_paused
from .pace.signal_audit import run_signal_audit
from .store import PaceStore


def run_crossborder_demo(workspace_dir: str | Path) -> Dict[str, Any]:
    """Run an offline cross-border Shopify brand + Meta/Google/TikTok scenario end to end."""
    ws = Path(workspace_dir).expanduser().resolve()
    store = PaceStore(ws)

    # 1. Draft & human-sign cross-border Mandate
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
        daily_account_cap_minor=60000,   # $600/day cap
        arm_stop_loss_minor=18000,       # $180/arm stop-loss
        target_nc_cac_minor=6500,        # $65 target New-Customer CAC
        min_poas_x100=135,               # 1.35x minimum net profit on ad spend
        default_cogs_bps=3000,           # 30% COGS
        default_shipping_minor=800,      # $8 cross-border fulfillment
        payment_fee_bps=310,             # 3.1% Stripe/PayPal blended fee
        exclude_existing_customers_sha256="e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
        banned_claims=["instant miracle", "zero defect forever"],
    )
    tok = issue_signoff_token(store, draft["mandate_id"])
    mandate = sign_mandate_cli_only(
        store,
        draft["mandate_id"],
        signed_by="demo_founder",
        token_nonce=tok["nonce"],
        confirmation_phrase=CONFIRMATION_PHRASE,
    )

    # 2. Run 60-day Signal & Storefront Bleed Audit (Meta + Google PMax + TikTok vs Shopify + PayPal)
    raw_orders_hist = [
        {
            "order_id": "SHP-1001",
            "currency": "USD",
            "landing_site": "https://apexrange.example.com/products/pro?utm_source=meta&utm_content=legacy_1&fbclid=fb1",
            "customer": {"orders_count": 1},
            "gross_paid_minor": 19900,
        },
        {
            "order_id": "SHP-1002",
            "currency": "USD",
            "landing_site": "https://apexrange.example.com/products/pro?utm_source=meta&utm_content=legacy_1&fbclid=fb2",
            "customer": {"orders_count": 1},
            "gross_paid_minor": 19900,
        },
        {
            "order_id": "SHP-1003",
            "currency": "USD",
            "landing_site": "https://apexrange.example.com/?utm_source=google&gclid=g1",
            "customer": {"orders_count": 3},  # Repeat customer captured by PMax brand search!
            "gross_paid_minor": 19900,
        },
        {
            "order_id": "SHP-1004",
            "currency": "USD",
            "landing_site": "https://apexrange.example.com/products/pro?utm_source=tiktok&ttclid=tt1",
            "customer": {"orders_count": 1},
            "gross_paid_minor": 19900,
        },
    ]
    settlements_hist = {
        "SHP-1004": {"refunded_minor": 19900, "chargeback_minor": 0, "fee_minor": 580},  # Full refund!
    }
    norm_hist_orders = normalize_storefront_orders(
        raw_orders_hist, platform="shopify", default_currency="USD", gateway_settlements=settlements_hist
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
                "final_checkout_url": "https://apexrange.example.com/thank_you",  # PayPal return stripped UTMs!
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

    # 3. Write synthetic Askovo 7-node reasoning chain & project angles read-only
    reasoning_path = ws / "askovo-product-reasoning.json"
    reasoning_doc = {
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
                "need": {
                    "desired_outcome": "0.2s flag-lock red OLED readout with IP67 waterproof sealing",
                    "backed_claims": ["0.2s", "IP67", "2x"],
                },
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
                "need": {
                    "desired_outcome": "N52 dual magnetic mount with USB-C 40-round battery life",
                    "backed_claims": ["N52", "40-round"],
                },
            },
        ]
    }
    reasoning_path.write_text(json.dumps(reasoning_doc, indent=2), encoding="utf-8")
    projection = project_from_askovo_reasoning(store, reasoning_path, study_id="study_crossborder_golf")

    # 4. Compile 4-axis orthogonal Meta experiment plan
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

    # 5. Storefront PDP Message-Match & Stockout Check
    pdp_html_glare = """
    <html><body>
      <h1>0.2s Red OLED Flag-Lock Rangefinder with IP67 Waterproof Sealing</h1>
      <script type="application/ld+json">
      {"@type":"Product","sku":"APEX-PRO-BLK","offers":{"price":"199.00","priceCurrency":"USD","availability":"https://schema.org/InStock"}}
      </script>
    </body></html>
    """
    pdp_html_magnet = """
    <html><body>
      <h1>N52 Magnetic Golf Rangefinder with USB-C 40-Round Battery</h1>
      <script type="application/ld+json">
      {"@type":"Product","sku":"APEX-PRO-BLK","offers":{"price":"199.00","priceCurrency":"USD","availability":"https://schema.org/InStock"}}
      </script>
    </body></html>
    """
    snapshots = {
        "arm_glare_video": {"http_status": 200, "html": pdp_html_glare, "final_url": plan["arms"][0]["tagged_url"]},
        "arm_magnet_static": {"http_status": 200, "html": pdp_html_magnet, "final_url": plan["arms"][1]["tagged_url"]},
    }
    match = check_experiment_message_match(store, plan_id=plan["plan_id"], page_snapshots=snapshots)

    # 6. Controlled Paused-First Staging + Circuit Breaker Guard Tick + Offline Pack
    adapter = LoopbackAdPlatformAdapter()
    staged = stage_experiment_paused(store, plan_id=plan["plan_id"], match_id=match["match_id"], adapter=adapter)
    offline_pack = export_offline_execution_pack(
        store, plan_id=plan["plan_id"], negative_keywords=["[apexrange]", "[apex range login]"]
    )
    breaker = run_circuit_breaker_tick(
        store,
        live_telemetry={
            "arm_glare_video": {"spend_minor": 19000, "verified_orders": 4, "sku_in_stock": True, "landing_http_status": 200},
            "arm_magnet_static": {"spend_minor": 18500, "verified_orders": 0, "sku_in_stock": False, "landing_http_status": 200},
        },
        adapter=adapter,
    )

    # 7. Reconcile 3-Tier Net-Profit Ledger & Export Verovo CPAO + Askovo Feedback
    exp_orders = normalize_storefront_orders(
        [
            {"order_id": "SHP-2001", "utm_content": plan["arms"][0]["utm_content"], "utm_source": "meta", "customer": {"orders_count": 1}, "gross_paid_minor": 19900, "ordered_at": "2026-12-01T10:00:00Z"},
            {"order_id": "SHP-2002", "utm_content": plan["arms"][0]["utm_content"], "utm_source": "meta", "customer": {"orders_count": 1}, "gross_paid_minor": 19900, "ordered_at": "2026-12-01T12:00:00Z"},
            {"order_id": "SHP-2003", "utm_content": plan["arms"][0]["utm_content"], "utm_source": "meta", "customer": {"orders_count": 1}, "gross_paid_minor": 19900, "ordered_at": "2026-12-02T09:00:00Z"},
            {"order_id": "SHP-2004", "utm_content": plan["arms"][0]["utm_content"], "utm_source": "meta", "customer": {"orders_count": 1}, "gross_paid_minor": 19900, "ordered_at": "2026-12-02T15:00:00Z"},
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
    verovo_bundle = export_verovo_economics_bundle(
        store,
        ledger_id=ledger["ledger_id"],
        task_id="task_demo_cb_01",
        run_id="run_demo_01",
        model_tokens=18400,
        creative_renders=6,
        human_review_minutes=22.5,
        rework_attempts=1,
    )
    feedback = export_diagnostic_feedback(store, ledger_id=ledger["ledger_id"])
    family_surfaces = project_family_task_surfaces(store, task_id="task_demo_cb_01")
    chain_integrity = store.verify_event_chain()

    return {
        "workspace": str(ws),
        "mandate_id": mandate["mandate_id"],
        "signal_audit": {"audit_id": audit["audit_id"], "verdict": audit["verdict"], "metrics": audit["metrics"], "stop_loss_actions": audit["stop_loss_actions"]},
        "experiment_plan": {"plan_id": plan["plan_id"], "plan_sha256": plan["plan_sha256"], "verdict": plan["verdict"]},
        "message_match": {"match_id": match["match_id"], "verdict": match["verdict"]},
        "staged_paused_count": len(staged["receipts"]),
        "offline_pack_id": offline_pack["pack_id"],
        "circuit_breaker": breaker,
        "attribution_ledger": {"ledger_id": ledger["ledger_id"], "cohort_state": ledger["cohort_state"], "summary": ledger["summary"]},
        "diagnostic_feedback": feedback["signals"],
        "verovo_cpao_handoff": verovo_bundle["execution_usage"]["schema"],
        "family_task_result": family_surfaces["task_result"],
        "event_chain_integrity": chain_integrity,
    }
