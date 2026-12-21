"""Adovo canonical CLI entry point."""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import __version__
from .adapters.ads_channels import LoopbackAdPlatformAdapter, export_offline_execution_pack
from .adapters.storefront_reconcile import normalize_storefront_orders
from .demo import run_crossborder_demo
from .pace.angle_projection import project_from_askovo_reasoning, sync_upstream_invalidation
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


def compute_next_action(store: PaceStore) -> Dict[str, Any]:
    """Agent-native next-step router over PACE workspace state."""
    ws = store.read_state()
    if not ws.get("active_mandate_id"):
        return {
            "stage": "mandate",
            "requires_human_action": True,
            "next_command": "adovo mandate draft --spec mandate.json && adovo mandate sign ...",
            "reason": "No HUMAN_SIGNED capital & storefront Mandate exists in this workspace.",
        }
    if not ws.get("latest_audit_id"):
        return {
            "stage": "signal_audit",
            "requires_human_action": False,
            "next_tool": "adovo_audit_signals",
            "next_command": "adovo audit --input audit-bundle.json",
            "reason": "Run Gate-0 tracking, CAPI dedup, brand cannibalization, and storefront net-cash audit before spending test budget.",
        }
    if not ws.get("latest_projection_id"):
        return {
            "stage": "angle_projection",
            "requires_human_action": False,
            "next_tool": "adovo_project_angles",
            "next_command": "adovo project-angles --reasoning product-reasoning.json",
            "reason": "Project pain & need nodes read-only from Askovo product-reasoning.json.",
        }
    if not ws.get("latest_plan_id"):
        return {
            "stage": "experiment_plan",
            "requires_human_action": False,
            "next_tool": "adovo_plan_experiment",
            "next_command": "adovo plan --spec experiment-spec.json",
            "reason": "Compile a 4-axis orthogonal creative experiment matrix.",
        }
    if ws.get("lifecycle") == "match_blocked":
        return {
            "stage": "message_match_remediation",
            "requires_human_action": True,
            "next_tool": "adovo_check_match",
            "reason": "Storefront PDP/Lander check failed or SKU is OutOfStock; fix storefront or offer before staging.",
        }
    if not ws.get("latest_ledger_id"):
        return {
            "stage": "stage_or_reconcile",
            "requires_human_action": False,
            "next_tool": "adovo_reconcile",
            "next_command": "adovo reconcile --input period-data.json",
            "reason": "Stage PAUSED drafts or reconcile storefront net-cash NC-CAC and POAS.",
        }
    return {
        "stage": "family_handoff",
        "requires_human_action": False,
        "next_tool": "adovo_export_family",
        "next_command": "adovo export-family --ledger-id %s" % ws["latest_ledger_id"],
        "reason": "Export Verovo CPAO usage bundle and Askovo/Folovo/Growovo diagnostic feedback.",
    }


def _load_json_file(path_str: str) -> Dict[str, Any]:
    return json.loads(Path(path_str).expanduser().read_text(encoding="utf-8"))


def _emit(payload: Any, as_json: bool = True) -> None:
    if as_json:
        sys.stdout.write(json.dumps(payload, indent=2, ensure_ascii=False, sort_keys=True) + "\n")
    else:
        sys.stdout.write(str(payload) + "\n")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="adovo", description="Adovo PACE CLI: cross-border paid acquisition & storefront conversion verification.")
    parser.add_argument("--version", action="version", version="adovo %s" % __version__)
    parser.add_argument("--workspace", default="", help="Workspace directory (defaults to ADOVO_HOME or ./.adovo)")
    sub = parser.add_subparsers(dest="cmd")

    p_demo = sub.add_parser("demo", help="Run zero-network cross-border Shopify + Meta/Google/TikTok demo")
    p_demo.add_argument("--out-dir", default="", help="Directory for demo artifacts (defaults to ./data/demo or temp)")
    p_demo.add_argument("--json", action="store_true", help="Output full JSON summary")

    p_status = sub.add_parser("status", help="Read workspace status, family task projection, and event chain health")
    p_status.add_argument("--json", action="store_true", default=True)

    p_next = sub.add_parser("next", help="Return deterministic next action for host agent")
    p_next.add_argument("--json", action="store_true", default=True)

    p_mandate = sub.add_parser("mandate", help="Draft, issue token, or human-sign capital Mandate")
    m_sub = p_mandate.add_subparsers(dest="mandate_op", required=True)
    m_draft = m_sub.add_parser("draft")
    m_draft.add_argument("--spec", required=True, help="Path to mandate spec JSON")
    m_tok = m_sub.add_parser("token")
    m_tok.add_argument("--mandate-id", required=True)
    m_sign = m_sub.add_parser("sign")
    m_sign.add_argument("--mandate-id", required=True)
    m_sign.add_argument("--by", required=True, help="Named human signer")
    m_sign.add_argument("--token", required=True, help="Nonce from `adovo mandate token`")
    m_sign.add_argument("--confirm", required=True, help="Must equal %s" % CONFIRMATION_PHRASE)

    p_audit = sub.add_parser("audit", help="Run 4-dimension cross-border Signal & Storefront Bleed Audit")
    p_audit.add_argument("--input", required=True, help="Path to audit bundle JSON")

    p_proj = sub.add_parser("project-angles", help="Project angles read-only from Askovo product-reasoning.json")
    p_proj.add_argument("--reasoning", required=True, help="Path to Askovo product-reasoning.json")
    p_proj.add_argument("--study-id", default="askovo-study")

    p_sync = sub.add_parser("sync", help="Check Askovo reasoning SHA-256 and propagate STALE_UPSTREAM")
    p_sync.add_argument("--projection-id", required=True)
    p_sync.add_argument("--reasoning", required=True)

    p_plan = sub.add_parser("plan", help="Compile 4-axis orthogonal ExperimentPlan IR")
    p_plan.add_argument("--spec", required=True, help="Path to experiment spec JSON")

    p_mm = sub.add_parser("check-match", help="Verify storefront PDP/Lander stockout, price, promise & compliance")
    p_mm.add_argument("--plan-id", required=True)
    p_mm.add_argument("--snapshots", required=True, help="Path to storefront page snapshots JSON")

    p_stage = sub.add_parser("stage", help="Idempotently stage verified arms as PAUSED with readback verification")
    p_stage.add_argument("--plan-id", required=True)
    p_stage.add_argument("--match-id", required=True)

    p_guard = sub.add_parser("guard", help="Run circuit-breaker tick against live spend & storefront stock telemetry")
    p_guard.add_argument("--telemetry", required=True, help="Path to live telemetry JSON")

    p_rec = sub.add_parser("reconcile", help="Reconcile 3-tier attribution ledger (NC-CAC, NC-ROAS, POAS, MER)")
    p_rec.add_argument("--input", required=True, help="Path to reconciliation input JSON")

    p_off = sub.add_parser("export-offline", help="Export offline media-buyer upload pack")
    p_off.add_argument("--plan-id", required=True)

    p_fam = sub.add_parser("export-family", help="Export Verovo CPAO usage bundle and Askovo/Folovo/Growovo feedback")
    p_fam.add_argument("--ledger-id", required=True)
    p_fam.add_argument("--task-id", default="task_adovo_cli")
    p_fam.add_argument("--run-id", default="run_adovo_01")

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not args.cmd:
        parser.print_help()
        return 0

    if args.cmd == "demo":
        target = Path(args.out_dir).resolve() if args.out_dir else Path(tempfile.mkdtemp(prefix="adovo-demo-"))
        summary = run_crossborder_demo(target)
        if args.json:
            _emit(summary, as_json=True)
        else:
            m = summary["signal_audit"]["metrics"]
            ls = summary["attribution_ledger"]["summary"]
            lines = [
                "Adovo v%s · Cross-Border Independent Storefront Demo (%s)" % (__version__, summary["workspace"]),
                "1. SignalAudit [%s]: Spend=$%.2f | Broken-Pipe=$%.2f | PMax Brand-Cannibal=$%.2f | Claimed ROAS=%sx vs Verified NC-ROAS=%sx (Inflation=%sx)"
                % (
                    summary["signal_audit"]["verdict"],
                    m["total_ad_spend_minor"] / 100.0,
                    m["broken_pipe_spend_minor"] / 100.0,
                    m["brand_cannibal_spend_minor"] / 100.0,
                    m["platform_claimed_roas"],
                    m["verified_nc_roas"],
                    m["inflation_multiplier"],
                ),
                "2. ExperimentPlan [%s]: sha256=%s... | MessageMatch [%s] | Staged PAUSED=%d arms"
                % (
                    summary["experiment_plan"]["verdict"],
                    summary["experiment_plan"]["plan_sha256"][:12],
                    summary["message_match"]["verdict"],
                    summary["staged_paused_count"],
                ),
                "3. CircuitBreaker: Paused %d arm(s) due to SKU OutOfStock / Stop-Loss breach"
                % summary["circuit_breaker"]["paused_count"],
                "4. Three-Tier Attribution [%s]: New Customers=%d | Blended NC-CAC=$%.2f | Blended POAS=%sx | MER=%sx"
                % (
                    summary["attribution_ledger"]["cohort_state"],
                    ls["total_verified_new_customers"],
                    (ls["blended_nc_cac_minor"] or 0) / 100.0,
                    ls["blended_poas"],
                    ls["storefront_mer"],
                ),
                "5. Ledger Integrity: valid=%s (%d hash-chained events)"
                % (summary["event_chain_integrity"]["valid"], summary["event_chain_integrity"]["count"]),
            ]
            _emit("\n".join(lines), as_json=False)
        return 0

    store = PaceStore(args.workspace or None)

    if args.cmd == "status":
        _emit(
            {
                "workspace": store.read_state(),
                "family": project_family_task_surfaces(store),
                "event_chain": store.verify_event_chain(),
            }
        )
        return 0

    if args.cmd == "next":
        _emit(compute_next_action(store))
        return 0

    if args.cmd == "mandate":
        if args.mandate_op == "draft":
            spec = _load_json_file(args.spec)
            _emit(create_draft_mandate(store, **spec))
        elif args.mandate_op == "token":
            _emit(issue_signoff_token(store, args.mandate_id))
        elif args.mandate_op == "sign":
            _emit(
                sign_mandate_cli_only(
                    store,
                    args.mandate_id,
                    signed_by=args.by,
                    token_nonce=args.token,
                    confirmation_phrase=args.confirm,
                )
            )
        return 0

    if args.cmd == "audit":
        bundle = _load_json_file(args.input)
        orders = normalize_storefront_orders(
            bundle.get("storefront_orders", []),
            platform=bundle.get("storefront_platform", "shopify"),
            default_currency=bundle.get("currency", "USD"),
            gateway_settlements=bundle.get("gateway_settlements"),
        )
        res = run_signal_audit(
            store,
            currency=bundle.get("currency", "USD"),
            brand_terms=bundle.get("brand_terms", []),
            url_traces=bundle.get("url_traces", []),
            capi_events=bundle.get("capi_events", []),
            ad_rows=bundle.get("ad_rows", []),
            storefront_orders=orders,
        )
        _emit(res)
        return 0 if res["verdict"] in ("PASS", "PASS_WITH_GAP") else 1

    if args.cmd == "project-angles":
        _emit(project_from_askovo_reasoning(store, args.reasoning, study_id=args.study_id))
        return 0

    if args.cmd == "sync":
        _emit(sync_upstream_invalidation(store, args.projection_id, args.reasoning))
        return 0

    if args.cmd == "plan":
        spec = _load_json_file(args.spec)
        res = compile_experiment_plan(store, **spec)
        _emit(res)
        return 0 if res["status"] == "READY" else 1

    if args.cmd == "check-match":
        snaps = _load_json_file(args.snapshots)
        res = check_experiment_message_match(store, plan_id=args.plan_id, page_snapshots=snaps)
        _emit(res)
        return 0 if res["verdict"] in ("PASS", "PASS_WITH_GAP") else 1

    if args.cmd == "stage":
        adapter = LoopbackAdPlatformAdapter()
        _emit(stage_experiment_paused(store, plan_id=args.plan_id, match_id=args.match_id, adapter=adapter))
        return 0

    if args.cmd == "guard":
        telemetry = _load_json_file(args.telemetry)
        adapter = LoopbackAdPlatformAdapter()
        _emit(run_circuit_breaker_tick(store, live_telemetry=telemetry, adapter=adapter))
        return 0

    if args.cmd == "reconcile":
        inp = _load_json_file(args.input)
        orders = normalize_storefront_orders(
            inp.get("storefront_orders", []),
            platform=inp.get("storefront_platform", "shopify"),
            default_currency=inp.get("currency", "USD"),
            gateway_settlements=inp.get("gateway_settlements"),
        )
        _emit(
            reconcile_three_tier_ledger(
                store,
                plan_id=inp["plan_id"],
                platform_rows=inp.get("platform_rows", []),
                observed_sessions=inp.get("observed_sessions", []),
                storefront_orders=orders,
                as_of_date=inp.get("as_of_date"),
            )
        )
        return 0

    if args.cmd == "export-offline":
        _emit(export_offline_execution_pack(store, plan_id=args.plan_id))
        return 0

    if args.cmd == "export-family":
        verovo = export_verovo_economics_bundle(
            store, ledger_id=args.ledger_id, task_id=args.task_id, run_id=args.run_id
        )
        feedback = export_diagnostic_feedback(store, ledger_id=args.ledger_id)
        _emit({"verovo_bundle": verovo, "diagnostic_feedback": feedback})
        return 0

    return 1


if __name__ == "__main__":
    sys.exit(main())
