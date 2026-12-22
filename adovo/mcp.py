"""Adovo v1.0.0 MCP Server (Stdio JSON-RPC 2.0, zero external dependencies).

Respects OVO Family MCP tool ceiling:
- DEFAULT_MCP_PROFILE = "task" exposes 10 high-level task tools (<= 12 cap).
- Full profile (ADOVO_MCP_PROFILE=full) exposes 12 tools (<= 12 cap).
- Agents can draft a Mandate via MCP, but CANNOT self-sign a Mandate (`PermissionError`).
"""
from __future__ import annotations

import json
import os
import sys
from typing import Any, Dict, List, Optional

from . import __version__
from .adapters.ads_channels import export_offline_execution_pack
from .adapters.live_connectors import build_channel_adapter
from .adapters.live_probe import probe_storefront_url
from .adapters.notifier import dispatch_guard_alert
from .adapters.storefront_reconcile import normalize_storefront_orders
from .cli import compute_next_action
from .pace.angle_projection import project_from_askovo_reasoning, sync_upstream_invalidation
from .pace.attribution_ledger import reconcile_three_tier_ledger
from .pace.cross_channel import apply_approved_rebalance, compute_cross_channel_rebalance
from .pace.experiment_ir import compile_experiment_plan
from .pace.family_bridge import (
    export_diagnostic_feedback,
    export_verovo_economics_bundle,
    project_family_task_surfaces,
)
from .pace.fatigue_and_survey import evaluate_creative_fatigue_and_survey, export_vidovo_multi_aspect_brief
from .pace.geo_lift import evaluate_geo_holdout_incrementality
from .pace.mandate import CONFIRMATION_PHRASE, create_draft_mandate, sign_mandate_cli_only
from .pace.matrix_sync import (
    evaluate_ovo_internal_margin_guard,
    export_folovo_lander_briefs,
    sync_growovo_organic_loop,
)
from .pace.message_match import check_experiment_message_match
from .pace.multi_market import consolidate_multi_market_storefronts
from .pace.mutation_gateway import activate_staged_adset, run_circuit_breaker_tick, stage_experiment_paused
from .pace.proof_exporter import export_family_proof_bundle
from .pace.rbac_approval import record_role_approval
from .pace.signal_audit import run_signal_audit
from .store import PaceStore

DEFAULT_MCP_PROFILE = "task"

TASK_TOOL_NAMES = (
    "adovo_status",
    "adovo_next",
    "adovo_draft_mandate",
    "adovo_audit_signals",
    "adovo_project_angles",
    "adovo_plan_experiment",
    "adovo_check_match",
    "adovo_stage_paused",
    "adovo_reconcile",
    "adovo_export_family",
)

ALL_MCP_TOOLS: List[Dict[str, Any]] = [
    {
        "name": "adovo_status",
        "description": "Read Adovo workspace lifecycle, family ovo.task-result/1 projection, and hash-chain integrity.",
        "inputSchema": {"type": "object", "properties": {"workspace": {"type": "string"}}},
    },
    {
        "name": "adovo_next",
        "description": "Return the deterministic next step, required inputs, and human gate status for the workspace.",
        "inputSchema": {"type": "object", "properties": {"workspace": {"type": "string"}}},
    },
    {
        "name": "adovo_draft_mandate",
        "description": "Draft a capital & storefront Mandate and return the CLI sign-off command (MCP cannot self-sign).",
        "inputSchema": {
            "type": "object",
            "required": [
                "brand_name", "storefront_platform", "storefront_domain", "currency",
                "channels", "daily_account_cap_minor", "arm_stop_loss_minor", "target_nc_cac_minor",
            ],
            "properties": {
                "workspace": {"type": "string"},
                "brand_name": {"type": "string"},
                "storefront_platform": {"type": "string"},
                "storefront_domain": {"type": "string"},
                "currency": {"type": "string"},
                "channels": {"type": "array", "items": {"type": "object"}},
                "daily_account_cap_minor": {"type": "integer"},
                "arm_stop_loss_minor": {"type": "integer"},
                "target_nc_cac_minor": {"type": "integer"},
                "exclude_existing_customers_sha256": {"type": "string"},
                "attempt_self_sign": {"type": "boolean", "default": False},
            },
        },
    },
    {
        "name": "adovo_audit_signals",
        "description": "Run 4-dimension cross-border tracking & storefront bleed audit or live storefront URL probe.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "workspace": {"type": "string"},
                "probe_url": {"type": "string"},
                "currency": {"type": "string", "default": "USD"},
                "storefront_platform": {"type": "string", "default": "shopify"},
                "brand_terms": {"type": "array", "items": {"type": "string"}},
                "url_traces": {"type": "array", "items": {"type": "object"}},
                "capi_events": {"type": "array", "items": {"type": "object"}},
                "ad_rows": {"type": "array", "items": {"type": "object"}},
                "storefront_orders": {"type": "array", "items": {"type": "object"}},
                "gateway_settlements": {"type": "object"},
            },
        },
    },
    {
        "name": "adovo_project_angles",
        "description": "Project scene/user/pain/need nodes read-only from Askovo product-reasoning.json with SHA-256 provenance.",
        "inputSchema": {
            "type": "object",
            "required": ["reasoning_path"],
            "properties": {
                "workspace": {"type": "string"},
                "reasoning_path": {"type": "string"},
                "study_id": {"type": "string", "default": "askovo-study"},
            },
        },
    },
    {
        "name": "adovo_plan_experiment",
        "description": "Compile a 4-axis orthogonal creative ExperimentPlan IR with anti-Andromeda collapse gate and spec fingerprint.",
        "inputSchema": {
            "type": "object",
            "required": ["projection_id", "channel", "campaign_name", "arms"],
            "properties": {
                "workspace": {"type": "string"},
                "projection_id": {"type": "string"},
                "channel": {"type": "string"},
                "campaign_name": {"type": "string"},
                "arms": {"type": "array", "items": {"type": "object"}},
                "control_nc_cac_minor": {"type": "integer"},
            },
        },
    },
    {
        "name": "adovo_check_match",
        "description": "Verify storefront PDP/Lander SKU stockout, price match, policy compliance, and hero promise alignment.",
        "inputSchema": {
            "type": "object",
            "required": ["plan_id", "page_snapshots"],
            "properties": {
                "workspace": {"type": "string"},
                "plan_id": {"type": "string"},
                "page_snapshots": {"type": "object"},
            },
        },
    },
    {
        "name": "adovo_stage_paused",
        "description": "Idempotently stage verified experiment arms as PAUSED drafts with independent readback verification.",
        "inputSchema": {
            "type": "object",
            "required": ["plan_id", "match_id"],
            "properties": {
                "workspace": {"type": "string"},
                "plan_id": {"type": "string"},
                "match_id": {"type": "string"},
            },
        },
    },
    {
        "name": "adovo_reconcile",
        "description": "Reconcile 3-tier attribution ledger (NC-CAC / POAS / MER), multi-market FX consolidation, or Geo-Holdout incrementality.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "workspace": {"type": "string"},
                "op": {"type": "string", "enum": ["ledger", "multi_market", "geo_lift", "rebalance", "apply_rebalance", "fatigue"], "default": "ledger"},
                "plan_id": {"type": "string"},
                "payload": {"type": "object"},
                "storefront_platform": {"type": "string", "default": "shopify"},
                "currency": {"type": "string", "default": "USD"},
                "platform_rows": {"type": "array", "items": {"type": "object"}},
                "observed_sessions": {"type": "array", "items": {"type": "object"}},
                "storefront_orders": {"type": "array", "items": {"type": "object"}},
                "gateway_settlements": {"type": "object"},
                "as_of_date": {"type": "string"},
            },
        },
    },
    {
        "name": "adovo_export_family",
        "description": "Export Verovo CPAO usage, Askovo/Folovo/Growovo matrix briefs, OVO 70% margin guard, or ovo.proof/1 Proof Bundle.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "workspace": {"type": "string"},
                "op": {"type": "string", "enum": ["economics_and_feedback", "margin_guard", "proof_bundle", "matrix_briefs", "vidovo_brief"], "default": "economics_and_feedback"},
                "ledger_id": {"type": "string"},
                "payload": {"type": "object"},
                "task_id": {"type": "string", "default": "task_adovo_mcp"},
                "run_id": {"type": "string", "default": "run_adovo_01"},
            },
        },
    },
    {
        "name": "adovo_guard_tick",
        "description": "Full-profile tool: evaluate circuit-breaker rules against live spend and storefront SKU stock telemetry.",
        "inputSchema": {
            "type": "object",
            "required": ["live_telemetry"],
            "properties": {
                "workspace": {"type": "string"},
                "live_telemetry": {"type": "object"},
            },
        },
    },
    {
        "name": "adovo_sync_upstream",
        "description": "Full-profile tool: verify Askovo hash, export offline pack, or record RBAC role approval.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "workspace": {"type": "string"},
                "projection_id": {"type": "string"},
                "reasoning_path": {"type": "string"},
                "export_offline_plan_id": {"type": "string"},
                "role_approval": {"type": "object"},
            },
        },
    },
]


def active_profile(profile: Optional[str] = None) -> str:
    return (profile or os.environ.get("ADOVO_MCP_PROFILE") or DEFAULT_MCP_PROFILE).strip().lower()


def visible_tools(profile: Optional[str] = None) -> List[Dict[str, Any]]:
    prof = active_profile(profile)
    if prof == "full":
        return list(ALL_MCP_TOOLS)
    allowed = set(TASK_TOOL_NAMES)
    return [t for t in ALL_MCP_TOOLS if t["name"] in allowed]


def dispatch_tool_call(name: str, arguments: Dict[str, Any], *, profile: Optional[str] = None) -> Dict[str, Any]:
    allowed_names = {t["name"] for t in visible_tools(profile)}
    if name not in allowed_names:
        raise LookupError("tool %r is not exposed in profile %r" % (name, active_profile(profile)))

    store = PaceStore(arguments.get("workspace") or None)

    if name == "adovo_status":
        return {"workspace": store.read_state(), "family": project_family_task_surfaces(store), "event_chain": store.verify_event_chain()}
    if name == "adovo_next":
        return compute_next_action(store)
    if name == "adovo_draft_mandate":
        if arguments.get("attempt_self_sign"):
            sign_mandate_cli_only(store, "forbidden", signed_by="mcp_agent", token_nonce="", confirmation_phrase=CONFIRMATION_PHRASE, via_mcp=True)
        clean_args = {k: v for k, v in arguments.items() if k not in ("workspace", "attempt_self_sign")}
        doc = create_draft_mandate(store, **clean_args)
        return {"mandate": doc, "human_signoff_command": "adovo mandate token --mandate-id %s && adovo mandate sign --mandate-id %s --by \"$USER\" --token <NONCE> --confirm %s" % (doc["mandate_id"], doc["mandate_id"], CONFIRMATION_PHRASE)}
    if name == "adovo_audit_signals":
        if arguments.get("probe_url"):
            res = probe_storefront_url(str(arguments["probe_url"]), store=store)
            res.pop("html_snapshot", None)
            return res
        orders = normalize_storefront_orders(
            arguments.get("storefront_orders", []),
            platform=arguments.get("storefront_platform", "shopify"),
            default_currency=arguments.get("currency", "USD"),
            gateway_settlements=arguments.get("gateway_settlements"),
        )
        return run_signal_audit(
            store,
            currency=arguments.get("currency", "USD"),
            brand_terms=arguments.get("brand_terms", []),
            url_traces=arguments.get("url_traces", []),
            capi_events=arguments.get("capi_events", []),
            ad_rows=arguments.get("ad_rows", []),
            storefront_orders=orders,
        )
    if name == "adovo_project_angles":
        return project_from_askovo_reasoning(store, arguments["reasoning_path"], study_id=arguments.get("study_id", "askovo-study"))
    if name == "adovo_plan_experiment":
        return compile_experiment_plan(
            store,
            projection_id=arguments["projection_id"],
            channel=arguments["channel"],
            campaign_name=arguments["campaign_name"],
            arms=arguments["arms"],
            control_nc_cac_minor=arguments.get("control_nc_cac_minor"),
        )
    if name == "adovo_check_match":
        return check_experiment_message_match(store, plan_id=arguments["plan_id"], page_snapshots=arguments["page_snapshots"])
    if name == "adovo_stage_paused":
        adapter = build_channel_adapter(str(arguments.get("adapter") or "loopback"), store=store)
        if arguments.get("activate_claim_key"):
            return activate_staged_adset(
                store,
                claim_key=str(arguments["activate_claim_key"]),
                approval_id=str(arguments.get("approval_id") or ""),
                adapter=adapter,
            )
        return stage_experiment_paused(store, plan_id=arguments["plan_id"], match_id=arguments["match_id"], adapter=adapter)
    if name == "adovo_reconcile":
        op = str(arguments.get("op") or "ledger")
        payload = arguments.get("payload") or {}
        if op == "multi_market":
            return consolidate_multi_market_storefronts(store, **payload)
        if op == "geo_lift":
            return evaluate_geo_holdout_incrementality(store, **payload)
        if op == "rebalance":
            return compute_cross_channel_rebalance(store, **payload)
        if op == "apply_rebalance":
            return apply_approved_rebalance(store, **payload)
        if op == "fatigue":
            return evaluate_creative_fatigue_and_survey(store, **payload)
        orders = normalize_storefront_orders(
            arguments.get("storefront_orders", []),
            platform=arguments.get("storefront_platform", "shopify"),
            default_currency=arguments.get("currency", "USD"),
            gateway_settlements=arguments.get("gateway_settlements"),
        )
        return reconcile_three_tier_ledger(
            store,
            plan_id=arguments["plan_id"],
            platform_rows=arguments.get("platform_rows", []),
            observed_sessions=arguments.get("observed_sessions", []),
            storefront_orders=orders,
            as_of_date=arguments.get("as_of_date"),
        )
    if name == "adovo_export_family":
        op = str(arguments.get("op") or "economics_and_feedback")
        payload = arguments.get("payload") or {}
        if op == "margin_guard":
            return evaluate_ovo_internal_margin_guard(store, **payload)
        if op == "proof_bundle":
            return export_family_proof_bundle(store, **payload)
        if op == "vidovo_brief":
            return export_vidovo_multi_aspect_brief(store, **payload)
        if op == "matrix_briefs":
            lander = export_folovo_lander_briefs(store, feedback_id=payload["feedback_id"], storefront_domain=payload["storefront_domain"])
            org = sync_growovo_organic_loop(store, inbound_organic_seeds=payload.get("inbound_organic_seeds", []), feedback_id=payload["feedback_id"])
            return {"lander_brief": lander, "organic_sync": org}
        verovo = export_verovo_economics_bundle(store, ledger_id=arguments["ledger_id"], task_id=arguments.get("task_id", "task_adovo_mcp"), run_id=arguments.get("run_id", "run_adovo_01"))
        feedback = export_diagnostic_feedback(store, ledger_id=arguments["ledger_id"])
        return {"verovo_bundle": verovo, "diagnostic_feedback": feedback}
    if name == "adovo_guard_tick":
        adapter = build_channel_adapter(str(arguments.get("adapter") or "loopback"), store=store)
        res = run_circuit_breaker_tick(store, live_telemetry=arguments["live_telemetry"], adapter=adapter)
        if arguments.get("notify_platform"):
            res["alerts"] = [dispatch_guard_alert(store, resolution=r, platform=str(arguments["notify_platform"])) for r in res["resolutions"]]
        return res
    if name == "adovo_sync_upstream":
        if arguments.get("role_approval"):
            return record_role_approval(store, **arguments["role_approval"])
        if arguments.get("export_offline_plan_id"):
            return export_offline_execution_pack(store, plan_id=arguments["export_offline_plan_id"])
        return sync_upstream_invalidation(store, arguments["projection_id"], arguments["reasoning_path"])
    raise LookupError("unknown tool %r" % name)


def handle_jsonrpc_message(req: Dict[str, Any], *, profile: Optional[str] = None) -> Optional[Dict[str, Any]]:
    method = req.get("method")
    msg_id = req.get("id")
    if method == "notifications/initialized":
        return None
    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": msg_id,
            "result": {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {}},
                "serverInfo": dict(name="adovo-mcp", version=__version__),
            },
        }
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": msg_id, "result": {"tools": visible_tools(profile)}}
    if method == "tools/call":
        params = req.get("params") or {}
        tool_name = str(params.get("name") or "")
        tool_args = params.get("arguments") or {}
        try:
            payload = dispatch_tool_call(tool_name, tool_args, profile=profile)
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {"content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False, sort_keys=True)}], "isError": False},
            }
        except LookupError as exc:
            return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": -32601, "message": str(exc)}}
        except Exception as exc:
            return {"jsonrpc": "2.0", "id": msg_id, "result": {"content": [{"type": "text", "text": json.dumps({"error": str(exc)}, ensure_ascii=False)}], "isError": True}}
    return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": -32601, "message": "Method not found: %r" % method}}


def main() -> int:
    for line in sys.stdin:
        stripped = line.strip()
        if not stripped:
            continue
        try:
            req = json.loads(stripped)
        except ValueError:
            continue
        resp = handle_jsonrpc_message(req)
        if resp is not None:
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
