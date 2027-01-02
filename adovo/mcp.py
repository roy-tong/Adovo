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
from . import mcp_plane as _mcp_plane
from .adapters.ads_channels import export_offline_execution_pack
from .adapters.live_connectors import build_channel_adapter
from .adapters.live_probe import probe_storefront_url
from .adapters.notifier import dispatch_guard_alert
from .adapters.storefront_reconcile import normalize_storefront_orders
from .cli import compute_next_action
from .pace.angle_projection import project_from_askovo_reasoning, sync_upstream_invalidation
from .pace.attribution_ledger import reconcile_three_tier_ledger
from .pace.channel_catalog import list_playbooks
from .pace.channel_strategy import build_portfolio_strategy, get_channel_playbook
from .pace.creative_intelligence import (
    build_review_rubric,
    check_creative_dna_diversity,
    diagnose_creative_funnel,
    get_creative_dna_leaderboard,
    validate_and_store_creative_review,
)
from .pace.creative_playbooks import get_creative_playbook, list_creative_playbooks
from .pace.cross_channel import apply_approved_rebalance, compute_cross_channel_rebalance
from .pace.experiment_ir import compile_experiment_plan
from .ops import ALL_OPS, execute_operation
from .pace.family_bridge import (
    export_diagnostic_feedback,
    export_verovo_economics_bundle,
    project_family_task_surfaces,
)
from .pace.fatigue_and_survey import evaluate_creative_fatigue_and_survey, export_vidovo_multi_aspect_brief
from .pace.geo_lift import evaluate_geo_holdout_incrementality
from .pace.mandate import CONFIRMATION_PHRASE, create_draft_mandate, sign_mandate_cli_only, submit_mandate_approval_request
from .pace.matrix_sync import (
    evaluate_ovo_internal_margin_guard,
    export_folovo_lander_briefs,
    sync_growovo_organic_loop,
)
from .pace.message_match import check_experiment_message_match
from .pace.multi_market import consolidate_multi_market_storefronts
from .pace.mutation_gateway import activate_staged_adset, run_circuit_breaker_tick, stage_experiment_paused
from .pace.pilot_workflow import (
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
from .pace.outreach_composer import compose_audit_outreach
from .pace.rbac_approval import record_role_approval
from .pace.readiness_audit import run_readiness_audit
from .pace.signal_audit import run_signal_audit
from .store import PaceStore
from .mcp_validation import (
    McpInvalidParams,
    active_op_name,
    build_tool_schema,
    validate_tool_arguments,
)
from .pace.creative_intelligence import CreativeDnaInputError
from .pace.proof_exporter import ProofExportError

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
        "description": "Return deterministic next step, OR dispatch v2.0 5-step boss pilot operations (status, submit, plan, guide, ingest, brief, override, memory, eval; MCP cannot self-approve Step 4 budget).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "workspace": {"type": "string"},
                "pilot_op": {
                    "type": "string",
                    "enum": ["status", "submit", "plan", "approve", "guide", "ingest", "brief", "override", "memory", "eval", "creative_rubric", "creative_review", "creative_diversity", "creative_diagnose", "creative_leaderboard", "creative_playbook"],
                },
                "step": {"type": "integer"},
                "payload": {"type": "object"},
            },
        },
    },
    {
        "name": "adovo_draft_mandate",
        "description": "Draft a capital & storefront Mandate only; approval requests and signing are explicit separate operations.",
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
        "description": "Run 4-dimension cross-border tracking & storefront bleed audit, zero-login 8-check readiness audit (5 presets or live URL), or live storefront URL probe.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "workspace": {"type": "string"},
                "probe_url": {"type": "string"},
                "readiness_preset": {"type": "string", "description": "Zero-login readiness preset (shopify-dtc-bleed, oss-devtool-launch, wechat-mp-g3-leads, b2b-saas-stripe, apexrange-clean)"},
                "readiness_url": {"type": "string", "description": "Run 8-check 0-100 readiness audit against a live URL"},
                "include_outreach_template": {"type": "string", "description": "Optional outreach draft template_id (cold_email_zh, cold_email_en, x_dm_en, wechat_dm_zh)"},
                "channel": {"type": "string", "default": "meta"},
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
                "structured_only": {"type": "boolean"},
            },
        },
    },
    {
        "name": "adovo_plan_experiment",
        "description": "Read channel playbooks, build strategies, resume cross-session delegation (op=review), or compile an ExperimentPlan IR.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "op": {"type": "string", "description": "experiment_plan (default), channel_catalog, channel_playbook, portfolio_strategy, or an extended op from adovo.ops.ALL_OPS", "default": "experiment_plan"},
                "request": {"type": "object"},
                "workspace": {"type": "string"},
                "projection_id": {"type": "string"},
                "channel": {"type": "string"},
                "campaign_name": {"type": "string"},
                "objective": {"type": "string", "enum": ["awareness", "consideration", "engagement", "leads", "sales"], "default": "sales"},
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
                "activate_claim_key": {"type": "string"},
                "approval_id": {"type": "string"},
                "adapter": {"type": "string"},
            },
        },
    },
    {
        "name": "adovo_reconcile",
        "description": "Reconcile 3-tier ledgers or run order-window observation (op=observe), outcomes, strategy learning, incrementality and marginal rebalance ops.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "workspace": {"type": "string"},
                "op": {"type": "string", "description": "ledger (default), multi_market, geo_lift, rebalance, apply_rebalance, fatigue, or outcome/learning/marginal ops from adovo.ops.ALL_OPS"},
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
        "description": "Export family deliverables, retract feedback (op=feedback_retract), run action_state/custody_drill, or run pack/rights/L3 ops.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "workspace": {"type": "string"},
                "op": {"type": "string", "description": "economics_and_feedback (default), margin_guard, proof_bundle, matrix_briefs, vidovo_brief, or pack/rights/L3 ops from adovo.ops.ALL_OPS"},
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
                "plan_id": {"type": "string"},
                "export_offline_plan_id": {"type": "string"},
                "role_approval": {"type": "object"},
            },
        },
    },
]


for _tool in ALL_MCP_TOOLS:
    _tool["inputSchema"] = build_tool_schema(_tool)


def active_profile(profile: Optional[str] = None) -> str:
    return (profile or os.environ.get("ADOVO_MCP_PROFILE") or DEFAULT_MCP_PROFILE).strip().lower()


def visible_tools(profile: Optional[str] = None, plane: Optional[str] = None) -> List[Dict[str, Any]]:
    prof = active_profile(profile)
    if prof == "full":
        base = list(ALL_MCP_TOOLS)
    else:
        allowed = set(TASK_TOOL_NAMES)
        base = [t for t in ALL_MCP_TOOLS if t["name"] in allowed]
    return _mcp_plane.plane_tools(base, _mcp_plane.active_plane(plane))


def _dispatch_tool_call_inner(
    name: str, arguments: Dict[str, Any], *, profile: Optional[str] = None, plane: Optional[str] = None
) -> Dict[str, Any]:
    tools = visible_tools(profile, plane=plane)
    allowed_names = {t["name"] for t in tools}
    if name not in allowed_names:
        raise McpInvalidParams(
            "tool %r is unknown or not exposed in profile %r" % (name, active_profile(profile)),
            field="params.name", allowed=sorted(allowed_names),
        )
    schema = next(t["inputSchema"] for t in tools if t["name"] == name)
    validate_tool_arguments(name, arguments, schema)

    store = PaceStore(arguments.get("workspace") or None)

    if name == "adovo_status":
        return {"workspace": store.read_state(), "family": project_family_task_surfaces(store), "event_chain": store.verify_event_chain()}
    if name == "adovo_next":
        pilot_op = arguments.get("pilot_op")
        if not pilot_op:
            return compute_next_action(store)
        payload = arguments.get("payload") or {}
        if pilot_op == "status":
            return get_pilot_status(store)
        if pilot_op == "submit":
            return submit_pilot_step(store, step=int(arguments["step"]), payload=payload)
        if pilot_op == "plan":
            return generate_pilot_plan(store)
        if pilot_op == "approve":
            return approve_pilot_plan(store, signed_by=str(payload.get("signed_by") or "mcp_agent"), via_mcp=True)
        if pilot_op == "guide":
            return get_pilot_status(store).get("operator_card") or {}
        if pilot_op == "ingest":
            return ingest_pilot_metrics_and_brief(store, **payload)
        if pilot_op == "brief":
            st = get_pilot_status(store)
            bid = st["pilot"]["steps"]["5"].get("last_brief_id")
            return store.load_artifact("briefs", bid) if bid else {}
        if pilot_op == "override":
            return record_boss_override(store, **payload)
        if pilot_op == "memory":
            return summarize_memory_for_plan(store)
        if pilot_op == "eval":
            return run_10_case_buyer_exam(persist_store=store)
        if pilot_op == "creative_rubric":
            return build_review_rubric(str(payload.get("platform") or "wechat_official"), content_format=payload.get("content_format"), account_context=get_creative_dna_leaderboard(store))
        if pilot_op == "creative_review":
            return validate_and_store_creative_review(store, **payload)
        if pilot_op == "creative_diversity":
            return check_creative_dna_diversity(payload["creatives"])
        if pilot_op == "creative_diagnose":
            return diagnose_creative_funnel(store, **payload)
        if pilot_op == "creative_leaderboard":
            return get_creative_dna_leaderboard(store, account_id=str(payload.get("account_id") or "default"))
        if pilot_op == "creative_playbook":
            if payload.get("platform"):
                return get_creative_playbook(str(payload["platform"]))
            return list_creative_playbooks(str(payload.get("region") or ""))
        raise McpInvalidParams("unsupported pilot_op %r" % pilot_op, field="arguments.pilot_op")
    if name == "adovo_draft_mandate":
        if arguments.get("attempt_self_sign"):
            sign_mandate_cli_only(store, "forbidden", signed_by="mcp_agent", token_nonce="", confirmation_phrase=CONFIRMATION_PHRASE, via_mcp=True)
        clean_args = {k: v for k, v in arguments.items() if k not in ("workspace", "attempt_self_sign")}
        doc = create_draft_mandate(store, **clean_args)
        return {
            "mandate": doc,
            "approval_request": None,
            "human_approval_note": "Draft only. A separate explicit request and independent external approval are required; no token or signature was requested.",
        }
    if name == "adovo_audit_signals":
        if arguments.get("readiness_preset") or arguments.get("readiness_url"):
            rep = run_readiness_audit(
                store,
                preset_id=arguments.get("readiness_preset"),
                url=arguments.get("readiness_url"),
                channel=str(arguments.get("channel") or "meta"),
                currency=str(arguments.get("currency") or "USD"),
            )
            if arguments.get("include_outreach_template"):
                rep["outreach_draft"] = compose_audit_outreach(
                    rep, template_id=str(arguments["include_outreach_template"])
                )
            return rep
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
        op = str(arguments.get("op") or "experiment_plan")
        request = arguments.get("request") or {}
        if op in ALL_OPS:
            return _execute_extended_op(store, op, arguments, request)

        if op == "channel_catalog":
            return {"channels": list_playbooks(request.get("region"))}
        if op == "channel_playbook":
            ch = str(request.get("channel") or arguments.get("channel") or "")
            obj = str(request.get("objective") or arguments.get("objective") or "sales")
            return get_channel_playbook(ch, objective=obj)
        if op == "portfolio_strategy":
            return build_portfolio_strategy(**request)
        if op != "experiment_plan":
            raise McpInvalidParams("unsupported adovo_plan_experiment op %r" % op, field="arguments.op")
        return compile_experiment_plan(
            store,
            projection_id=arguments["projection_id"],
            channel=arguments["channel"],
            campaign_name=arguments["campaign_name"],
            arms=arguments["arms"],
            control_nc_cac_minor=arguments.get("control_nc_cac_minor"),
            objective=arguments.get("objective", "sales"),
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
        op = active_op_name("adovo_reconcile", arguments)
        payload = arguments.get("payload") or {}
        if op in ALL_OPS:
            return _execute_extended_op(store, op, arguments, payload)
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
        op = active_op_name("adovo_export_family", arguments)
        payload = arguments.get("payload") or {}
        if op in ALL_OPS:
            return _execute_extended_op(store, op, arguments, payload)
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
        branch = active_op_name("adovo_sync_upstream", arguments)
        if branch == "role_approval":
            return record_role_approval(store, **arguments["role_approval"])
        if branch == "export_offline":
            pid = arguments.get("export_offline_plan_id") or arguments.get("plan_id")
            return export_offline_execution_pack(store, plan_id=str(pid))
        return sync_upstream_invalidation(store, arguments["projection_id"], arguments["reasoning_path"])
    raise McpInvalidParams("unknown tool %r" % name, field="params.name")


def dispatch_tool_call(
    name: str, arguments: Dict[str, Any], *, profile: Optional[str] = None, plane: Optional[str] = None
) -> Dict[str, Any]:
    pl = _mcp_plane.active_plane(plane)
    _mcp_plane.guard_tool_arguments(name, arguments, pl, all_ops=ALL_OPS)
    result = _dispatch_tool_call_inner(name, arguments, profile=profile, plane=pl)
    return _mcp_plane.project_tool_result(name, result, pl, arguments=arguments)


def _execute_extended_op(store: PaceStore, op: str, arguments: Dict[str, Any], request: Dict[str, Any]) -> Dict[str, Any]:
    payload = {k: v for k, v in arguments.items() if k not in ("op", "request", "payload", "workspace")}
    payload.update(request)
    payload["_via_mcp"] = True
    if op == "canary":
        adapter_name = str(payload.pop("adapter", "loopback"))
        payload["_adapter"] = build_channel_adapter(adapter_name, store=store)
    return execute_operation(store, op, payload)


def _tool_error_result(payload: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False, sort_keys=True)}],
        "isError": True,
    }


def handle_jsonrpc_message(req: Dict[str, Any], *, profile: Optional[str] = None) -> Optional[Dict[str, Any]]:
    if not isinstance(req, dict):
        return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid Request: expected JSON-RPC object"}}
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
    if method == "ping":
        return {"jsonrpc": "2.0", "id": msg_id, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": msg_id, "result": {"tools": visible_tools(profile)}}
    if method == "tools/call":
        params = req.get("params")
        if not isinstance(params, dict) or not isinstance(params.get("name"), str) or not params.get("name"):
            return {
                "jsonrpc": "2.0", "id": msg_id,
                "error": McpInvalidParams("tools/call params.name must be a non-empty string", field="params.name").error_object(),
            }
        tool_name = params["name"]
        tool_args = params.get("arguments") if params.get("arguments") is not None else {}
        if not isinstance(tool_args, dict):
            return {
                "jsonrpc": "2.0", "id": msg_id,
                "error": McpInvalidParams("tool arguments must be a JSON object", field="params.arguments", expected="object").error_object(),
            }
        try:
            payload = dispatch_tool_call(tool_name, tool_args, profile=profile)
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {"content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False, sort_keys=True)}], "isError": False},
            }
        except McpInvalidParams as exc:
            return {"jsonrpc": "2.0", "id": msg_id, "error": exc.error_object()}
        except CreativeDnaInputError as exc:
            data = {k: v for k, v in exc.report.items() if k in ("input_count", "valid_count", "rejected", "rejected_indices")}
            err = McpInvalidParams("creative DNA input error: " + str(exc.report.get("message") or exc), field="arguments.creatives", details=data)
            return {"jsonrpc": "2.0", "id": msg_id, "error": err.error_object()}
        except ProofExportError as exc:
            return {"jsonrpc": "2.0", "id": msg_id, "result": _tool_error_result(exc.to_dict())}
        except PermissionError as exc:
            return {"jsonrpc": "2.0", "id": msg_id, "result": _tool_error_result({
                "ok": False, "kind": "business_rejected", "code": "AUTHORIZATION_OR_GATE_REFUSED",
                "error_type": "PermissionError", "message": str(exc),
                "next_step": "Check independent Mandate approval, scope, budget, revocation and RBAC approval.",
            })}
        except FileNotFoundError as exc:
            return {"jsonrpc": "2.0", "id": msg_id, "result": _tool_error_result({
                "ok": False, "kind": "business_rejected", "code": "FILE_OR_ARTIFACT_NOT_FOUND",
                "message": "referenced file or artifact not found: %s" % (exc.filename or str(exc)),
            })}
        except KeyError as exc:
            key = str(exc.args[0]) if exc.args else ""
            return {"jsonrpc": "2.0", "id": msg_id, "result": _tool_error_result({
                "ok": False, "kind": "business_rejected", "code": "UNKNOWN_REFERENCE",
                "field": key, "message": "referenced artifact or field %r is missing in workspace" % key,
            })}
        except (ValueError, TypeError) as exc:
            import re

            msg = str(exc) or type(exc).__name__
            m = re.match(r"^([a-z][a-z0-9_]*)\s+(?:is|must|cannot|missing|has)\b", msg)
            field = ("arguments." + m.group(1)) if m else "arguments"
            err = McpInvalidParams(msg, field=field)
            return {"jsonrpc": "2.0", "id": msg_id, "error": err.error_object()}
        except Exception as exc:
            return {"jsonrpc": "2.0", "id": msg_id, "result": _tool_error_result({
                "ok": False, "kind": "internal_error", "code": "INTERNAL_TOOL_ERROR",
                "message": "internal tool failure (%s)" % type(exc).__name__,
            })}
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
