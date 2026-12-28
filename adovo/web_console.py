"""Local-first Interactive Web Companion Console for Adovo v1.0.0 (`adovo serve`).

Pure Python stdlib HTTP server wired directly to real PACE deterministic primitives so a
founder or brand owner can interactively experience every v0.1-v1.0 capability in a browser.
"""
from __future__ import annotations

import json
import tempfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, Optional
from urllib.parse import parse_qs, urlparse

from . import __version__
from .adapters.ads_channels import LoopbackAdPlatformAdapter, export_offline_execution_pack
from .adapters.importers import (
    import_ad_platform_export,
    import_gateway_settlements,
    import_storefront_export,
    render_offline_pack_csv,
)
from .adapters.live_probe import probe_storefront_url
from .adapters.notifier import dispatch_guard_alert
from .demo import run_crossborder_demo
from .pace.agent_inbox import build_agent_inbox, render_prelaunch_preview_html
from .pace.cross_channel import apply_approved_rebalance, compute_cross_channel_rebalance
from .pace.channel_strategy import build_scenario_comparison
from .pace.channel_strategy import get_channel_playbook
from .pace.execution_packs import build_native_execution_pack, record_execution_receipt
from .pace.outcomes import ingest_outcome_bundle
from .pace.outreach_composer import compose_audit_outreach, list_outreach_templates
from .pace.pacing import build_pacing_plan
from .pace.profit_signals import export_profit_bidding_signals
from .pace.readiness_audit import (
    DEEP_REVIEW_TIMEOUT_MS,
    list_readiness_presets,
    run_async_deep_review,
    run_readiness_audit,
)
from .pace.creative_intelligence import (
    build_review_rubric,
    check_creative_dna_diversity,
    diagnose_creative_funnel,
    get_creative_dna_leaderboard,
    validate_and_store_creative_review,
)
from .pace.creative_playbooks import get_creative_playbook, list_creative_playbooks
from .pace.creative_rights import register_creative_rights
from .pace.fatigue_and_survey import evaluate_creative_fatigue_and_survey, export_vidovo_multi_aspect_brief
from .pace.geo_lift import evaluate_geo_holdout_incrementality
from .pace.matrix_sync import (
    evaluate_ovo_internal_margin_guard,
    export_folovo_lander_briefs,
    sync_growovo_organic_loop,
)
from .pace.message_match import check_experiment_message_match
from .pace.multi_market import consolidate_multi_market_storefronts
from .pace.mutation_gateway import activate_staged_adset, adjust_budget_with_learning_lock, run_circuit_breaker_tick
from .pace.pilot_workflow import (
    PILOT_CONFIRM_PHRASE,
    approve_pilot_plan,
    generate_pilot_plan,
    get_pilot_status,
    ingest_pilot_metrics_and_brief,
    record_boss_override,
    run_10_case_buyer_exam,
    submit_pilot_step,
    summarize_memory_for_plan,
)
from .pace.proof_exporter import export_family_proof_bundle
from .pace.rbac_approval import record_role_approval
from .pace.signal_audit import run_signal_audit
from .report_html import render_executive_html_report
from .store import PaceStore

ASSETS_DIR = Path(__file__).resolve().parent / "assets"
STATIC_DIR = ASSETS_DIR / "static"
STRICT_CSP = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self'; "
    "img-src 'self' data:; "
    "font-src 'self'; "
    "connect-src 'self'; "
    "object-src 'none'; "
    "base-uri 'self'; "
    "form-action 'self'; "
    "frame-ancestors 'none'"
)
_STATIC_MIME = {
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".svg": "image/svg+xml",
    ".json": "application/json; charset=utf-8",
}


class AdovoConsoleApp:
    """Stateful workspace controller backing the local browser console."""

    def __init__(self, workspace: Optional[str | Path] = None, *, preload_demo: bool = True) -> None:
        ws_path = Path(workspace).expanduser().resolve() if workspace else Path(tempfile.mkdtemp(prefix="adovo-console-"))
        self.store = PaceStore(ws_path)
        self.demo_summary: Optional[Dict[str, Any]] = None
        if preload_demo and not self.store.read_state().get("active_mandate_id"):
            self.demo_summary = run_crossborder_demo(ws_path)
            self.store = PaceStore(ws_path)
        self.adapter = LoopbackAdPlatformAdapter(state_file=self.store.root / "loopback_remote.json")

    def get_dashboard_payload(self) -> Dict[str, Any]:
        ws = self.store.read_state()
        mandate = self.store.load_artifact("mandates", ws["active_mandate_id"]) if ws.get("active_mandate_id") else None
        audit = self.store.load_artifact("audits", ws["latest_audit_id"]) if ws.get("latest_audit_id") else None
        projection = self.store.load_artifact("projections", ws["latest_projection_id"]) if ws.get("latest_projection_id") else None
        plan = self.store.load_artifact("plans", ws["latest_plan_id"]) if ws.get("latest_plan_id") else None
        ledger = self.store.load_artifact("ledgers", ws["latest_ledger_id"]) if ws.get("latest_ledger_id") else None
        exports = self.store.list_artifacts("exports")
        latest_feedback = next((self.store.load_artifact("exports", e["artifact_id"]) for e in exports if e["artifact_id"].startswith("fdb_")), None)
        latest_rebalance = next((self.store.load_artifact("exports", e["artifact_id"]) for e in exports if e["artifact_id"].startswith("rbl_")), None)
        latest_fx = next((self.store.load_artifact("exports", e["artifact_id"]) for e in exports if e["artifact_id"].startswith("fxc_")), None)
        latest_geo = next((self.store.load_artifact("exports", e["artifact_id"]) for e in exports if e["artifact_id"].startswith("geo_")), None)
        latest_margin = next((self.store.load_artifact("exports", e["artifact_id"]) for e in exports if e["artifact_id"].startswith("mrg_")), None)
        latest_fatigue = next((self.store.load_artifact("exports", e["artifact_id"]) for e in exports if e["artifact_id"].startswith("ftg_")), None)
        latest_lander = next((self.store.load_artifact("exports", e["artifact_id"]) for e in exports if e["artifact_id"].startswith("lbr_")), None)
        latest_organic = next((self.store.load_artifact("exports", e["artifact_id"]) for e in exports if e["artifact_id"].startswith("org_")), None)
        latest_vidovo = next((self.store.load_artifact("exports", e["artifact_id"]) for e in exports if e["artifact_id"].startswith("vbr_")), None)
        latest_verovo = next((self.store.load_artifact("exports", e["artifact_id"]) for e in exports if e["artifact_id"].startswith("verovo_")), None)
        latest_approval = next((self.store.load_artifact("exports", e["artifact_id"]) for e in exports if e["artifact_id"].startswith("apr_")), None)
        mutations = [self.store.load_artifact("mutations", m["artifact_id"]) for m in self.store.list_artifacts("mutations")]
        return {
            "version": __version__,
            "workspace_root": str(self.store.root),
            "workspace": ws,
            "event_chain": self.store.verify_event_chain(),
            "mandate": mandate,
            "audit": audit,
            "projection": projection,
            "plan": plan,
            "ledger": ledger,
            "mutations": mutations,
            "feedback": latest_feedback,
            "rebalance": latest_rebalance,
            "fx_consolidation": latest_fx,
            "geo_lift": latest_geo,
            "margin_guard": latest_margin,
            "fatigue": latest_fatigue,
            "lander_brief": latest_lander,
            "organic_sync": latest_organic,
            "vidovo_brief": latest_vidovo,
            "verovo_bundle": latest_verovo,
            "latest_approval": latest_approval,
        }

    def _latest_readiness_audit(self) -> Optional[Dict[str, Any]]:
        exports = self.store.list_artifacts("exports")
        for row in reversed(exports):
            if row["artifact_id"].startswith("rda_"):
                return self.store.load_artifact("exports", row["artifact_id"])
        return None

    def handle_api(self, path: str, body: Dict[str, Any]) -> Dict[str, Any]:
        if path == "/api/ops":
            from .ops import execute_operation
            op = str(body.get("op") or "")
            payload = dict(body.get("payload")) if isinstance(body.get("payload"), dict) else {k: v for k, v in body.items() if k != "op"}
            return execute_operation(self.store, op, payload)
        if path == "/api/portfolio-scenarios":
            return build_scenario_comparison(**body)
        if path in ("/api/campaign-pacing", "/api/campaigns/simulate"):
            params = dict(body)
            if params.get("readiness_score") is None:
                latest_audit = self._latest_readiness_audit()
                if latest_audit is not None:
                    params["readiness_score"] = int(latest_audit.get("score", 0))
            return build_pacing_plan(**params)
        if path in ("/api/readiness-audit", "/api/audit/run"):
            return run_readiness_audit(self.store, **body)
        if path == "/api/audit/deep-review":
            audit_report = body.get("audit_report")
            if audit_report is None and body.get("audit_id"):
                audit_report = self.store.load_artifact("exports", str(body["audit_id"]))
            if audit_report is None:
                audit_report = self._latest_readiness_audit() or {}
            timeout_ms = int(body.get("timeout_ms") or DEEP_REVIEW_TIMEOUT_MS)
            return run_async_deep_review(audit_report, timeout_ms=timeout_ms)
        if path == "/api/audit/outreach":
            params = dict(body)
            audit_report = params.pop("audit_report", None)
            audit_id = params.pop("audit_id", None)
            if audit_report is None and audit_id:
                audit_report = self.store.load_artifact("exports", str(audit_id))
            if audit_report is None:
                audit_report = self._latest_readiness_audit()
            if audit_report is None:
                audit_report = run_readiness_audit(self.store, preset_id="shopify-dtc-bleed")
            return compose_audit_outreach(audit_report, **params)
        if path == "/api/export-profit-signals":
            orders = body.get("storefront_orders")
            if not orders:
                orders = [
                    {
                        "order_id": "ORD-1001", "ordered_at": "2026-12-01T10:00:00Z", "currency": "USD", "financial_status": "paid",
                        "gross_paid_minor": 22900, "refunded_minor": 0, "chargeback_minor": 0,
                        "is_first_order": True, "fbclid": "fb.1.demo1001", "gclid": "gclid_demo_1001",
                        "customer_email": "alice@example.com",
                    },
                    {
                        "order_id": "ORD-1002", "ordered_at": "2026-12-03T14:30:00Z", "currency": "USD", "financial_status": "paid",
                        "gross_paid_minor": 22900, "refunded_minor": 3000, "chargeback_minor": 0,
                        "is_first_order": True, "fbclid": "fb.1.demo1002", "gclid": "gclid_demo_1002",
                        "customer_email": "bob@example.com",
                    },
                    {
                        "order_id": "ORD-1003", "ordered_at": "2026-12-27T08:00:00Z", "currency": "USD", "financial_status": "paid",
                        "gross_paid_minor": 22900, "refunded_minor": 0, "chargeback_minor": 0,
                        "is_first_order": True, "customer_email": "recent_maturing@example.com",
                    },
                ]
            return export_profit_bidding_signals(
                self.store,
                storefront_orders=orders,
                as_of_date=body.get("as_of_date") or "2026-12-28T00:00:00Z",
                new_customers_only=bool(body.get("new_customers_only", True)),
                loss_order_policy=str(body.get("loss_order_policy") or "clamp_zero"),
                conversion_name=str(body.get("conversion_name") or "Adovo_Verified_Gross_Profit"),
            )
        if path == "/api/channel-playbook":
            return get_channel_playbook(str(body.get("channel") or ""), objective=str(body.get("objective") or "sales"))
        if path == "/api/native-execution-pack":
            args = dict(body)
            plan_id = args.pop("plan_id")
            account_settings = args.pop("account_settings", None)
            if account_settings is None:
                account_settings = {k: v for k, v in args.items() if k not in ("required_right_types", "on_date")}
            return build_native_execution_pack(
                self.store, plan_id=str(plan_id), account_settings=account_settings,
                required_right_types=args.get("required_right_types") or (), on_date=args.get("on_date"),
            )
        if path == "/api/execution-receipt":
            return record_execution_receipt(self.store, **body)
        if path == "/api/outcomes":
            return ingest_outcome_bundle(self.store, **body)
        if path == "/api/creative-rights":
            return register_creative_rights(self.store, **body)
        if path == "/api/probe-url":
            res = probe_storefront_url(str(body.get("url") or ""), store=self.store)
            res.pop("html_snapshot", None)
            return res
        if path == "/api/simulate-stockout-block":
            ws = self.store.read_state()
            plan = self.store.load_artifact("plans", str(ws["latest_plan_id"]))
            oos_html = (
                '<html><body><h1>0.2s Red OLED Flag-Lock</h1>'
                '<script type="application/ld+json">'
                '{"@type":"Product","sku":"APEX-PRO-BLK","offers":{"price":"229.00","priceCurrency":"USD","availability":"https://schema.org/OutOfStock"}}'
                "</script></body></html>"
            )
            snaps = {arm["arm_id"]: {"http_status": 200, "html": oos_html, "final_url": arm["tagged_url"]} for arm in plan["arms"]}
            return check_experiment_message_match(self.store, plan_id=plan["plan_id"], page_snapshots=snaps)
        if path == "/api/rebalance":
            rows = body.get("channel_performance") or [
                {"channel": "meta", "current_daily_minor": 24000, "period_spend_minor": 180000, "period_gross_profit_minor": 324000, "period_new_customers": 32, "in_learning_phase": False},
                {"channel": "google", "current_daily_minor": 16000, "period_spend_minor": 120000, "period_gross_profit_minor": 114000, "period_new_customers": 14, "in_learning_phase": False},
                {"channel": "tiktok", "current_daily_minor": 10000, "period_spend_minor": 75000, "period_gross_profit_minor": 120000, "period_new_customers": 15, "in_learning_phase": True},
            ]
            return compute_cross_channel_rebalance(self.store, channel_performance=rows)
        if path == "/api/geo-lift":
            return evaluate_geo_holdout_incrementality(
                self.store,
                experiment_name=str(body.get("experiment_name") or "US_West_vs_Midwest_Meta_Holdout"),
                channel=str(body.get("channel") or "meta"),
                currency=str(body.get("currency") or "USD"),
                incremental_ad_spend_minor=int(body.get("incremental_ad_spend_minor") or 800000),
                cogs_bps=int(body.get("cogs_bps") or 3000),
                treatment_regions=body.get("treatment_regions") or [
                    {"region": "CA", "pre_net_revenue_minor": 1200000, "post_net_revenue_minor": 2050000},
                    {"region": "WA", "pre_net_revenue_minor": 600000, "post_net_revenue_minor": 1080000},
                    {"region": "TX", "pre_net_revenue_minor": 900000, "post_net_revenue_minor": 1590000},
                ],
                holdout_regions=body.get("holdout_regions") or [
                    {"region": "OH", "pre_net_revenue_minor": 500000, "post_net_revenue_minor": 540000},
                    {"region": "MI", "pre_net_revenue_minor": 480000, "post_net_revenue_minor": 510000},
                    {"region": "IL", "pre_net_revenue_minor": 720000, "post_net_revenue_minor": 770000},
                ],
            )
        if path == "/api/multi-market":
            return consolidate_multi_market_storefronts(
                self.store,
                reporting_currency=str(body.get("reporting_currency") or "USD"),
                fx_effective_date=str(body.get("fx_effective_date") or "2026-12-21"),
                fx_rates_to_reporting=body.get("fx_rates_to_reporting") or {"EUR": 1.09, "GBP": 1.27},
                markets=body.get("markets") or [
                    {"market": "US", "storefront_domain": "us.apexrange.example.com", "currency": "USD", "ad_spend_minor": 1500000, "net_revenue_minor": 4200000, "gross_profit_minor": 2400000, "verified_new_customers": 240},
                    {"market": "UK", "storefront_domain": "uk.apexrange.example.com", "currency": "GBP", "ad_spend_minor": 500000, "net_revenue_minor": 1600000, "gross_profit_minor": 920000, "verified_new_customers": 88},
                    {"market": "EU", "storefront_domain": "eu.apexrange.example.com", "currency": "EUR", "ad_spend_minor": 600000, "net_revenue_minor": 1550000, "gross_profit_minor": 810000, "verified_new_customers": 95},
                ],
            )
        if path == "/api/margin-guard":
            return evaluate_ovo_internal_margin_guard(
                self.store,
                client_name=str(body.get("client_name") or "ApexRange Global"),
                currency="USD",
                monthly_subscription_minor=int(body.get("monthly_subscription_minor") or 500000),
                model_and_render_cost_minor=int(body.get("model_and_render_cost_minor") or 22000),
                weekly_human_hours=float(body.get("weekly_human_hours") or 2.5),
                repeated_manual_tasks=int(body.get("repeated_manual_tasks") or 1),
            )
        if path == "/api/role-approve":
            return record_role_approval(
                self.store,
                actor=str(body.get("actor") or "cfo_alice"),
                role=str(body.get("role") or "finance"),
                action=str(body.get("action") or "approve_rebalance"),
                target_artifact_id=str(body.get("target_artifact_id") or "rbl_demo"),
                note=str(body.get("note") or "Verified POAS floor and signed off via console"),
            )
        if path == "/api/import-audit":
            ad_rows = import_ad_platform_export(
                str(body.get("ad_csv") or ""), channel=str(body.get("channel") or "meta"), default_currency=str(body.get("currency") or "USD")
            )
            gw_raw = str(body.get("gateway_csv") or "").strip()
            gw = import_gateway_settlements(gw_raw) if gw_raw else None
            orders = import_storefront_export(
                str(body.get("order_csv") or ""),
                platform=str(body.get("storefront_platform") or "shopify"),
                default_currency=str(body.get("currency") or "USD"),
                gateway_settlements=gw,
            )
            return run_signal_audit(
                self.store,
                currency=str(body.get("currency") or "USD"),
                brand_terms=[t.strip() for t in str(body.get("brand_terms") or "").split(",") if t.strip()],
                url_traces=[],
                capi_events=[],
                ad_rows=ad_rows,
                storefront_orders=orders,
            )
        if path == "/api/learning-lock-test":
            mutations = [self.store.load_artifact("mutations", m["artifact_id"]) for m in self.store.list_artifacts("mutations")]
            target = next((m for m in mutations if m.get("state") != "paused_by_guard"), mutations[0] if mutations else None)
            if not target:
                raise ValueError("no staged adset available in workspace")
            cur = int(target["desired_spec"]["daily_budget_minor"])
            jump_pct = float(body.get("jump_pct", 35.0))
            in_learning = bool(body.get("in_learning_phase", False))
            new_budget = int(round(cur * (1.0 + jump_pct / 100.0)))
            return adjust_budget_with_learning_lock(
                self.store,
                claim_key=target["claim_key"],
                new_daily_budget_minor=new_budget,
                in_learning_phase=in_learning,
                adapter=self.adapter,
            )
        if path == "/api/circuit-breaker-demo":
            mutations = [self.store.load_artifact("mutations", m["artifact_id"]) for m in self.store.list_artifacts("mutations")]
            target = next((m for m in mutations if m.get("state") != "paused_by_guard"), None)
            if not target:
                return {"checked": len(mutations), "paused_count": 0, "resolutions": [], "note": "all staged adsets are already paused_by_guard"}
            res = run_circuit_breaker_tick(
                self.store,
                live_telemetry={target["arm_id"]: {"spend_minor": 19500, "verified_orders": 0, "sku_in_stock": False, "landing_http_status": 200}},
                adapter=self.adapter,
            )
            res["alerts"] = [dispatch_guard_alert(self.store, resolution=r, platform="feishu") for r in res["resolutions"]]
            return res
        if path == "/api/apply-rebalance":
            return apply_approved_rebalance(
                self.store,
                rebalance_id=str(body.get("rebalance_id") or ""),
                approval_id=str(body.get("approval_id") or ""),
            )
        if path == "/api/activate-adset":
            return activate_staged_adset(
                self.store,
                claim_key=str(body.get("claim_key") or ""),
                approval_id=str(body.get("approval_id") or ""),
                adapter=self.adapter,
            )
        if path == "/api/export-proof":
            out_dir = self.store.root / "exports" / "proof_bundle_latest"
            return export_family_proof_bundle(self.store, out_dir=out_dir)
        if path == "/api/pilot/submit":
            return submit_pilot_step(self.store, step=int(body.get("step") or 1), payload=body.get("payload") or {})
        if path == "/api/pilot/plan":
            return generate_pilot_plan(self.store)
        if path == "/api/pilot/approve":
            return approve_pilot_plan(
                self.store,
                signed_by=str(body.get("signed_by") or "founder"),
                confirmation_phrase=str(body.get("confirmation_phrase") or PILOT_CONFIRM_PHRASE),
                note=str(body.get("note") or ""),
            )
        if path == "/api/pilot/ingest":
            return ingest_pilot_metrics_and_brief(
                self.store,
                rows=body.get("rows") or [],
                cumulative_spend_minor=body.get("cumulative_spend_minor"),
                elapsed_hours=float(body.get("elapsed_hours", 24.0)),
                tracking_healthy=bool(body.get("tracking_healthy", True)),
                stop_confirmed=bool(body.get("stop_confirmed", True)),
                link_http_status=int(body.get("link_http_status", 200)),
                policy_rejected=bool(body.get("policy_rejected", False)),
                date_label=str(body.get("date_label") or ""),
            )
        if path == "/api/pilot/override":
            return record_boss_override(
                self.store,
                decision_id=str(body.get("decision_id") or ""),
                adovo_action=str(body.get("adovo_action") or ""),
                boss_action=str(body.get("boss_action") or ""),
                reason=str(body.get("reason") or ""),
                actor=str(body.get("actor") or "founder"),
            )
        if path == "/api/pilot/eval":
            return run_10_case_buyer_exam(persist_store=self.store)
        if path == "/api/creative/rubric":
            return build_review_rubric(str(body.get("platform") or "wechat_official"), account_context=get_creative_dna_leaderboard(self.store))
        if path == "/api/creative/review":
            return validate_and_store_creative_review(self.store, **body)
        if path == "/api/creative/diversity":
            return check_creative_dna_diversity(body.get("creatives"))
        if path == "/api/creative/diagnose":
            return diagnose_creative_funnel(self.store, **body)
        raise KeyError("unknown API endpoint %s" % path)

    def render_report_html(self) -> str:
        data = self.get_dashboard_payload()
        brand = (data.get("mandate") or {}).get("brand_name") or "Cross-Border Brand"
        return render_executive_html_report(
            brand_name=brand,
            audit=data.get("audit"),
            ledger=data.get("ledger"),
            rebalance=data.get("rebalance"),
            fx_consolidation=data.get("fx_consolidation"),
            geo_lift=data.get("geo_lift"),
            fatigue=data.get("fatigue"),
            margin_guard=data.get("margin_guard"),
        )

    def render_offline_csv(self, platform: str = "generic") -> str:
        ws = self.store.read_state()
        if not ws.get("latest_plan_id"):
            return ""
        pack = export_offline_execution_pack(self.store, plan_id=str(ws["latest_plan_id"]), negative_keywords=["[apexrange]"])
        return render_offline_pack_csv(pack, target_platform=platform)


def create_server(
    host: str = "127.0.0.1",
    port: int = 8787,
    workspace: Optional[str | Path] = None,
    preload_demo: bool = True,
) -> tuple[ThreadingHTTPServer, AdovoConsoleApp]:
    app = AdovoConsoleApp(workspace=workspace, preload_demo=preload_demo)
    html_bytes = (ASSETS_DIR / "console.html").read_bytes()
    workbench_bytes = (ASSETS_DIR / "workbench.html").read_bytes()
    audit_path = ASSETS_DIR / "audit.html"
    audit_bytes = audit_path.read_bytes() if audit_path.is_file() else html_bytes
    inbox_path = ASSETS_DIR / "inbox.html"
    inbox_bytes = inbox_path.read_bytes() if inbox_path.is_file() else b"<h1>Inbox UI missing</h1>"
    pilot_html_path = ASSETS_DIR / "pilot.html"
    pilot_html_bytes = pilot_html_path.read_bytes() if pilot_html_path.is_file() else b"<h1>Pilot UI missing</h1>"

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: Any) -> None:  # pragma: no cover
            return

        def _send(self, code: int, ctype: str, raw: bytes, *, strict_csp: bool = False) -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy", "no-referrer")
            if strict_csp:
                self.send_header("Content-Security-Policy", STRICT_CSP)
            self.end_headers()
            self.wfile.write(raw)

        def _serve_static(self, rel_name: str) -> None:
            if not rel_name or "/" in rel_name or "\\" in rel_name or ".." in rel_name:
                self._send(404, "application/json; charset=utf-8", b'{"error":"not_found"}', strict_csp=True)
                return
            candidate = (STATIC_DIR / rel_name).resolve()
            try:
                candidate.relative_to(STATIC_DIR.resolve())
            except ValueError:
                self._send(404, "application/json; charset=utf-8", b'{"error":"not_found"}', strict_csp=True)
                return
            if not candidate.is_file():
                self._send(404, "application/json; charset=utf-8", b'{"error":"not_found"}', strict_csp=True)
                return
            ctype = _STATIC_MIME.get(candidate.suffix.lower(), "application/octet-stream")
            self._send(200, ctype, candidate.read_bytes(), strict_csp=True)

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            route = parsed.path
            qs = parse_qs(parsed.query)
            if route in ("/", "/index.html"):
                self._send(200, "text/html; charset=utf-8", html_bytes, strict_csp=True)
            elif route in ("/audit", "/checkup"):
                self._send(200, "text/html; charset=utf-8", audit_bytes, strict_csp=True)
            elif route in ("/campaigns/new", "/app/campaigns/new", "/workbench"):
                self._send(200, "text/html; charset=utf-8", workbench_bytes, strict_csp=True)
            elif route == "/inbox":
                self._send(200, "text/html; charset=utf-8", inbox_bytes, strict_csp=True)
            elif route.startswith("/static/"):
                self._serve_static(route[len("/static/"):])
            elif route == "/inbox/preview":
                preview_html = render_prelaunch_preview_html(build_agent_inbox(app.store))
                self._send(200, "text/html; charset=utf-8", preview_html.encode("utf-8"), strict_csp=True)
            elif route == "/api/agent-inbox":
                self._send(200, "application/json; charset=utf-8", json.dumps(build_agent_inbox(app.store), ensure_ascii=False).encode("utf-8"), strict_csp=True)
            elif route in ("/api/readiness-presets", "/api/audit/presets"):
                payload = {
                    "presets": list_readiness_presets(),
                    "outreach_templates": list_outreach_templates(),
                    "latest_audit": app._latest_readiness_audit(),
                    "deep_review_timeout_ms": DEEP_REVIEW_TIMEOUT_MS,
                }
                self._send(200, "application/json; charset=utf-8", json.dumps(payload, ensure_ascii=False).encode("utf-8"), strict_csp=True)
            elif route == "/pilot":
                self._send(200, "text/html; charset=utf-8", pilot_html_bytes)
            elif route == "/api/pilot/status":
                self._send(200, "application/json; charset=utf-8", json.dumps(get_pilot_status(app.store), ensure_ascii=False).encode("utf-8"))
            elif route == "/api/pilot/memory":
                self._send(200, "application/json; charset=utf-8", json.dumps(summarize_memory_for_plan(app.store), ensure_ascii=False).encode("utf-8"))
            elif route == "/api/creative/leaderboard":
                acct = (qs.get("account_id") or ["default"])[0]
                self._send(200, "application/json; charset=utf-8", json.dumps(get_creative_dna_leaderboard(app.store, account_id=acct), ensure_ascii=False).encode("utf-8"))
            elif route == "/api/creative/playbook":
                plat = (qs.get("platform") or [""])[0]
                reg = (qs.get("region") or [""])[0]
                out = get_creative_playbook(plat) if plat else list_creative_playbooks(reg)
                self._send(200, "application/json; charset=utf-8", json.dumps(out, ensure_ascii=False).encode("utf-8"))
            elif route == "/api/dashboard":
                self._send(200, "application/json; charset=utf-8", json.dumps(app.get_dashboard_payload(), ensure_ascii=False).encode("utf-8"))
            elif route == "/report.html":
                self._send(200, "text/html; charset=utf-8", app.render_report_html().encode("utf-8"))
            elif route == "/offline-pack.csv":
                plat = (qs.get("platform") or ["generic"])[0]
                self._send(200, "text/csv; charset=utf-8", app.render_offline_csv(platform=plat).encode("utf-8"))
            else:
                self._send(404, "application/json; charset=utf-8", b'{"error":"not_found"}')

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(length) if length > 0 else b"{}"
            try:
                body = json.loads(raw.decode("utf-8")) if raw.strip() else {}
                res = app.handle_api(self.path, body)
                self._send(200, "application/json; charset=utf-8", json.dumps(res, ensure_ascii=False).encode("utf-8"))
            except PermissionError as exc:
                self._send(403, "application/json; charset=utf-8", json.dumps({"error": str(exc)}, ensure_ascii=False).encode("utf-8"))
            except Exception as exc:
                self._send(400, "application/json; charset=utf-8", json.dumps({"error": str(exc)}, ensure_ascii=False).encode("utf-8"))

    server = ThreadingHTTPServer((host, port), Handler)
    return server, app
