"""Adovo v1.0.0 canonical CLI entry point."""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import __version__
from .adapters.ads_channels import LoopbackAdPlatformAdapter, export_offline_execution_pack
from .adapters.importers import render_offline_pack_csv
from .adapters.live_probe import probe_storefront_url
from .adapters.storefront_reconcile import normalize_storefront_orders
from .demo import run_crossborder_demo
from .pace.angle_projection import project_from_askovo_reasoning, sync_upstream_invalidation
from .pace.attribution_ledger import reconcile_three_tier_ledger
from .pace.cross_channel import compute_cross_channel_rebalance
from .pace.experiment_ir import compile_experiment_plan
from .pace.family_bridge import (
    export_diagnostic_feedback,
    export_verovo_economics_bundle,
    project_family_task_surfaces,
)
from .pace.geo_lift import evaluate_geo_holdout_incrementality
from .pace.mandate import CONFIRMATION_PHRASE, create_draft_mandate, issue_signoff_token, sign_mandate_cli_only
from .pace.matrix_sync import evaluate_ovo_internal_margin_guard
from .pace.message_match import check_experiment_message_match
from .pace.multi_market import consolidate_multi_market_storefronts
from .pace.mutation_gateway import run_circuit_breaker_tick, stage_experiment_paused
from .pace.proof_exporter import export_family_proof_bundle
from .pace.rbac_approval import record_role_approval
from .pace.signal_audit import run_signal_audit
from .report_html import render_executive_html_report
from .store import PaceStore


def compute_next_action(store: PaceStore) -> Dict[str, Any]:
    """Agent-native next-step router over PACE workspace state."""
    ws = store.read_state()
    if not ws.get("active_mandate_id"):
        return {"stage": "mandate", "requires_human_action": True, "next_command": "adovo mandate draft --spec mandate.json", "reason": "No HUMAN_SIGNED capital & storefront Mandate exists."}
    if not ws.get("latest_audit_id"):
        return {"stage": "signal_audit", "requires_human_action": False, "next_tool": "adovo_audit_signals", "next_command": "adovo audit --input audit-bundle.json", "reason": "Run Gate-0 tracking, CAPI dedup, brand cannibalization, and storefront net-cash audit."}
    if not ws.get("latest_projection_id"):
        return {"stage": "angle_projection", "requires_human_action": False, "next_tool": "adovo_project_angles", "next_command": "adovo project-angles --reasoning product-reasoning.json", "reason": "Project pain & need nodes read-only from Askovo product-reasoning.json."}
    if not ws.get("latest_plan_id"):
        return {"stage": "experiment_plan", "requires_human_action": False, "next_tool": "adovo_plan_experiment", "next_command": "adovo plan --spec experiment-spec.json", "reason": "Compile a 4-axis orthogonal creative experiment matrix."}
    if ws.get("lifecycle") == "match_blocked":
        return {"stage": "message_match_remediation", "requires_human_action": True, "next_tool": "adovo_check_match", "reason": "Storefront PDP/Lander check failed or SKU is OutOfStock."}
    if not ws.get("latest_ledger_id"):
        return {"stage": "stage_or_reconcile", "requires_human_action": False, "next_tool": "adovo_reconcile", "next_command": "adovo reconcile --input period-data.json", "reason": "Stage PAUSED drafts or reconcile storefront net-cash NC-CAC and POAS."}
    return {"stage": "family_handoff", "requires_human_action": False, "next_tool": "adovo_export_family", "next_command": "adovo export-family --ledger-id %s" % ws["latest_ledger_id"], "reason": "Export Verovo CPAO usage, Askovo/Folovo/Growovo feedback, and Proof Bundle."}


def _load_json_file(path_str: str) -> Dict[str, Any]:
    return json.loads(Path(path_str).expanduser().read_text(encoding="utf-8"))


def _emit(payload: Any, as_json: bool = True) -> None:
    if as_json:
        sys.stdout.write(json.dumps(payload, indent=2, ensure_ascii=False, sort_keys=True) + "\n")
    else:
        sys.stdout.write(str(payload) + "\n")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="adovo", description="Adovo v1.0.0 PACE CLI: cross-border paid acquisition & storefront conversion verification.")
    parser.add_argument("--version", action="version", version="adovo %s" % __version__)
    parser.add_argument("--workspace", default="", help="Workspace directory (defaults to ADOVO_HOME or ./.adovo)")
    sub = parser.add_subparsers(dest="cmd")

    p_demo = sub.add_parser("demo", help="Run zero-network v1.0 cross-border Shopify + Meta/Google/TikTok demo")
    p_demo.add_argument("--out-dir", default="")
    p_demo.add_argument("--json", action="store_true")

    p_serve = sub.add_parser("serve", help="Launch local interactive browser console (default http://127.0.0.1:8787)")
    p_serve.add_argument("--host", default="127.0.0.1")
    p_serve.add_argument("--port", type=int, default=8787)
    p_serve.add_argument("--no-demo", action="store_true", help="Do not preload cross-border demo workspace")

    p_probe = sub.add_parser("probe-url", help="Live HTTP probe for storefront redirects, UTM survival, SKU stockout & price")
    p_probe.add_argument("--url", required=True)

    p_rep = sub.add_parser("report", help="Render Executive HTML Profitability & Bleed Audit Report")
    p_rep.add_argument("--out", required=True)

    sub.add_parser("status", help="Read workspace status, family task projection, and event chain health")
    sub.add_parser("next", help="Return deterministic next action for host agent")

    p_mandate = sub.add_parser("mandate", help="Draft, issue token, or human-sign capital Mandate")
    m_sub = p_mandate.add_subparsers(dest="mandate_op", required=True)
    m_sub.add_parser("draft").add_argument("--spec", required=True)
    m_sub.add_parser("token").add_argument("--mandate-id", required=True)
    m_sign = m_sub.add_parser("sign")
    m_sign.add_argument("--mandate-id", required=True)
    m_sign.add_argument("--by", required=True)
    m_sign.add_argument("--token", required=True)
    m_sign.add_argument("--confirm", required=True)

    sub.add_parser("audit", help="Run 4-dimension cross-border Signal & Storefront Bleed Audit").add_argument("--input", required=True)
    p_proj = sub.add_parser("project-angles", help="Project angles read-only from Askovo product-reasoning.json")
    p_proj.add_argument("--reasoning", required=True)
    p_proj.add_argument("--study-id", default="askovo-study")

    p_sync = sub.add_parser("sync", help="Check Askovo reasoning SHA-256 and propagate STALE_UPSTREAM")
    p_sync.add_argument("--projection-id", required=True)
    p_sync.add_argument("--reasoning", required=True)

    sub.add_parser("plan", help="Compile 4-axis orthogonal ExperimentPlan IR").add_argument("--spec", required=True)
    p_mm = sub.add_parser("check-match", help="Verify storefront PDP/Lander stockout, price, promise & compliance")
    p_mm.add_argument("--plan-id", required=True)
    p_mm.add_argument("--snapshots", required=True)

    p_stage = sub.add_parser("stage", help="Idempotently stage verified arms as PAUSED with readback verification")
    p_stage.add_argument("--plan-id", required=True)
    p_stage.add_argument("--match-id", required=True)

    sub.add_parser("guard", help="Run circuit-breaker tick against live spend & storefront stock telemetry").add_argument("--telemetry", required=True)
    sub.add_parser("reconcile", help="Reconcile 3-tier attribution ledger (NC-CAC, NC-ROAS, POAS, MER)").add_argument("--input", required=True)
    sub.add_parser("rebalance", help="Compute Meta/Google/TikTok cross-channel POAS budget rebalance").add_argument("--input", required=True)
    sub.add_parser("multi-market", help="Consolidate multi-country storefronts under locked FX table").add_argument("--input", required=True)
    sub.add_parser("geo-lift", help="Evaluate Difference-in-Differences Geo-Holdout incrementality").add_argument("--input", required=True)
    sub.add_parser("margin-guard", help="Check OVO internal >=70% gross margin & human-hour guard").add_argument("--input", required=True)

    p_apr = sub.add_parser("approve", help="Record multi-role RBAC approval")
    p_apr.add_argument("--actor", required=True)
    p_apr.add_argument("--role", required=True)
    p_apr.add_argument("--action", required=True)
    p_apr.add_argument("--target", required=True)
    p_apr.add_argument("--note", default="")

    p_off = sub.add_parser("export-offline", help="Export offline media-buyer upload pack (JSON or CSV)")
    p_off.add_argument("--plan-id", required=True)
    p_off.add_argument("--format", choices=("json", "csv"), default="json")

    p_fam = sub.add_parser("export-family", help="Export Verovo CPAO usage bundle and Askovo/Folovo/Growovo feedback")
    p_fam.add_argument("--ledger-id", required=True)
    p_fam.add_argument("--task-id", default="task_adovo_cli")
    p_fam.add_argument("--run-id", default="run_adovo_01")

    p_prf = sub.add_parser("export-proof", help="Export OVO Lab ovo.proof/1 financial proof bundle")
    p_prf.add_argument("--out-dir", required=True)
    p_prf.add_argument("--contract-id", default="adovo_period_close_v1")
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not args.cmd:
        parser.print_help()
        return 0

    if args.cmd == "serve":
        from .web_console import create_server

        server, app = create_server(host=args.host, port=args.port, workspace=args.workspace or None, preload_demo=not args.no_demo)
        url = "http://%s:%d/" % (args.host, args.port)
        sys.stdout.write("Adovo v%s Interactive Console listening at %s (workspace: %s)\n" % (__version__, url, app.store.root))
        sys.stdout.flush()
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            server.server_close()
        return 0

    if args.cmd == "probe-url":
        res = probe_storefront_url(args.url)
        res.pop("html_snapshot", None)
        _emit(res)
        return 0 if res["verdict"] in ("PASS", "PASS_WITH_GAP") else 1

    if args.cmd == "demo":
        target = Path(args.out_dir).resolve() if args.out_dir else Path(tempfile.mkdtemp(prefix="adovo-demo-"))
        summary = run_crossborder_demo(target)
        if args.json:
            _emit(summary, as_json=True)
        else:
            m = summary["signal_audit"]["metrics"]
            ls = summary["attribution_ledger"]["summary"]
            lines = [
                "Adovo v%s · Cross-Border Storefront v1.0 Full Demo (%s)" % (__version__, summary["workspace"]),
                "1. SignalAudit [%s]: Spend=$%.2f | Broken-Pipe=$%.2f | Brand-Cannibal=$%.2f | Claimed ROAS=%sx vs Verified NC-ROAS=%sx"
                % (summary["signal_audit"]["verdict"], m["total_ad_spend_minor"] / 100.0, m["broken_pipe_spend_minor"] / 100.0, m["brand_cannibal_spend_minor"] / 100.0, m["platform_claimed_roas"], m["verified_nc_roas"]),
                "2. Plan [%s] + MessageMatch [%s] + Staged PAUSED=%d + CircuitBreaker Paused=%d"
                % (summary["experiment_plan"]["verdict"], summary["message_match"]["verdict"], summary["staged_paused_count"], summary["circuit_breaker"]["paused_count"]),
                "3. Three-Tier Attribution [%s]: New Customers=%d | NC-CAC=$%.2f | POAS=%sx | MER=%sx"
                % (summary["attribution_ledger"]["cohort_state"], ls["total_verified_new_customers"], (ls["blended_nc_cac_minor"] or 0) / 100.0, ls["blended_poas"], ls["storefront_mer"]),
                "4. Multi-Market POAS=%sx | Geo-Lift [%s] iROAS=%sx / iPOAS=%sx | OVO Margin [%s] %.1f%%"
                % (summary["multi_market_poas"], summary["geo_lift"]["verdict"], summary["geo_lift"]["iroas"], summary["geo_lift"]["ipoas"], summary["margin_guard"]["verdict"], summary["margin_guard"]["gross_margin_pct"]),
                "5. Executive Report: %s | Proof Bundle: %s" % (summary["executive_report_html"], summary["proof_bundle_dir"]),
            ]
            _emit("\n".join(lines), as_json=False)
        return 0

    store = PaceStore(args.workspace or None)
    if args.cmd == "status":
        _emit({"workspace": store.read_state(), "family": project_family_task_surfaces(store), "event_chain": store.verify_event_chain()})
        return 0
    if args.cmd == "next":
        _emit(compute_next_action(store))
        return 0
    if args.cmd == "report":
        ws = store.read_state()
        mandate = store.load_artifact("mandates", ws["active_mandate_id"]) if ws.get("active_mandate_id") else {}
        audit = store.load_artifact("audits", ws["latest_audit_id"]) if ws.get("latest_audit_id") else None
        ledger = store.load_artifact("ledgers", ws["latest_ledger_id"]) if ws.get("latest_ledger_id") else None
        out = Path(args.out).expanduser().resolve()
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(render_executive_html_report(brand_name=mandate.get("brand_name", "Brand"), audit=audit, ledger=ledger), encoding="utf-8")
        _emit({"written": str(out)})
        return 0
    if args.cmd == "mandate":
        if args.mandate_op == "draft":
            _emit(create_draft_mandate(store, **_load_json_file(args.spec)))
        elif args.mandate_op == "token":
            _emit(issue_signoff_token(store, args.mandate_id))
        elif args.mandate_op == "sign":
            _emit(sign_mandate_cli_only(store, args.mandate_id, signed_by=args.by, token_nonce=args.token, confirmation_phrase=args.confirm))
        return 0
    if args.cmd == "audit":
        bundle = _load_json_file(args.input)
        orders = normalize_storefront_orders(bundle.get("storefront_orders", []), platform=bundle.get("storefront_platform", "shopify"), default_currency=bundle.get("currency", "USD"), gateway_settlements=bundle.get("gateway_settlements"))
        res = run_signal_audit(store, currency=bundle.get("currency", "USD"), brand_terms=bundle.get("brand_terms", []), url_traces=bundle.get("url_traces", []), capi_events=bundle.get("capi_events", []), ad_rows=bundle.get("ad_rows", []), storefront_orders=orders)
        _emit(res)
        return 0 if res["verdict"] in ("PASS", "PASS_WITH_GAP") else 1
    if args.cmd == "project-angles":
        _emit(project_from_askovo_reasoning(store, args.reasoning, study_id=args.study_id))
        return 0
    if args.cmd == "sync":
        _emit(sync_upstream_invalidation(store, args.projection_id, args.reasoning))
        return 0
    if args.cmd == "plan":
        res = compile_experiment_plan(store, **_load_json_file(args.spec))
        _emit(res)
        return 0 if res["status"] == "READY" else 1
    if args.cmd == "check-match":
        res = check_experiment_message_match(store, plan_id=args.plan_id, page_snapshots=_load_json_file(args.snapshots))
        _emit(res)
        return 0 if res["verdict"] in ("PASS", "PASS_WITH_GAP") else 1
    if args.cmd == "stage":
        _emit(stage_experiment_paused(store, plan_id=args.plan_id, match_id=args.match_id, adapter=LoopbackAdPlatformAdapter()))
        return 0
    if args.cmd == "guard":
        _emit(run_circuit_breaker_tick(store, live_telemetry=_load_json_file(args.telemetry), adapter=LoopbackAdPlatformAdapter()))
        return 0
    if args.cmd == "reconcile":
        inp = _load_json_file(args.input)
        orders = normalize_storefront_orders(inp.get("storefront_orders", []), platform=inp.get("storefront_platform", "shopify"), default_currency=inp.get("currency", "USD"), gateway_settlements=inp.get("gateway_settlements"))
        _emit(reconcile_three_tier_ledger(store, plan_id=inp["plan_id"], platform_rows=inp.get("platform_rows", []), observed_sessions=inp.get("observed_sessions", []), storefront_orders=orders, as_of_date=inp.get("as_of_date")))
        return 0
    if args.cmd == "rebalance":
        _emit(compute_cross_channel_rebalance(store, **_load_json_file(args.input)))
        return 0
    if args.cmd == "multi-market":
        _emit(consolidate_multi_market_storefronts(store, **_load_json_file(args.input)))
        return 0
    if args.cmd == "geo-lift":
        _emit(evaluate_geo_holdout_incrementality(store, **_load_json_file(args.input)))
        return 0
    if args.cmd == "margin-guard":
        _emit(evaluate_ovo_internal_margin_guard(store, **_load_json_file(args.input)))
        return 0
    if args.cmd == "approve":
        _emit(record_role_approval(store, actor=args.actor, role=args.role, action=args.action, target_artifact_id=args.target, note=args.note))
        return 0
    if args.cmd == "export-offline":
        pack = export_offline_execution_pack(store, plan_id=args.plan_id)
        _emit(render_offline_pack_csv(pack), as_json=False) if args.format == "csv" else _emit(pack)
        return 0
    if args.cmd == "export-family":
        verovo = export_verovo_economics_bundle(store, ledger_id=args.ledger_id, task_id=args.task_id, run_id=args.run_id)
        feedback = export_diagnostic_feedback(store, ledger_id=args.ledger_id)
        _emit({"verovo_bundle": verovo, "diagnostic_feedback": feedback})
        return 0
    if args.cmd == "export-proof":
        _emit(export_family_proof_bundle(store, out_dir=args.out_dir, contract_id=args.contract_id))
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
