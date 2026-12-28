"""Shared MCP inputSchema and runtime parameter validation (F-MCP-01).

Every tool's JSON Schema (including conditional required fields) and runtime
branch checks derive from one declarative spec table. Unknown RPC methods map to
-32601; unknown tools/ops/missing branch params/types map to -32602 with field
path and allowed values; business refusals are tool results with isError=True.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence, Tuple

from .ops import ALL_OPS

JsonType = Optional[str]


class McpInvalidParams(Exception):
    def __init__(self, message: str, *, field: Optional[str] = None, allowed: Any = None, expected: Any = None, details: Optional[Dict[str, Any]] = None):
        super().__init__(message)
        self.field = field
        self.allowed = allowed
        self.expected = expected
        self.details = dict(details or {})

    def error_object(self) -> Dict[str, Any]:
        data: Dict[str, Any] = {}
        if self.field is not None:
            data["field"] = self.field
        if self.allowed is not None:
            data["allowed"] = list(self.allowed) if isinstance(self.allowed, (list, tuple, set)) else self.allowed
        if self.expected is not None:
            data["expected"] = self.expected
        data.update(self.details)
        return {"code": -32602, "message": str(self), "data": data}


def _req(path: str, expected: JsonType = "string", non_empty: bool = True) -> Dict[str, Any]:
    return {"path": tuple(path.split(".")), "field": "arguments." + path, "expected": expected, "non_empty": non_empty}


def _req_alt(label: str, alternatives: Sequence[str], expected: JsonType = "string") -> Dict[str, Any]:
    paths = [tuple(alt.split(".")) for alt in alternatives]
    return {"path": paths[0], "alt_paths": paths, "field": "arguments." + label, "expected": expected, "non_empty": True}


LEDGER_PAYLOAD_REQUIRED = [_req("payload.reporting_currency"), _req("payload.fx_rates_to_reporting", "object"), _req("payload.fx_effective_date"), _req("payload.markets", "array")]

BRANCH_SPECS: Dict[str, Dict[str, Any]] = {
    "adovo_next": {
        "op_field": "pilot_op",
        "ops": ("status", "submit", "plan", "approve", "guide", "ingest", "brief", "override", "memory", "eval",
                "creative_rubric", "creative_review", "creative_diversity", "creative_diagnose", "creative_leaderboard", "creative_playbook"),
        "default_op": "status",
        "branches": {
            "submit": {"required": [_req("step", "integer"), _req("payload", "object")], "json_required": ["step", "payload"]},
            "override": {"required": [_req("payload.decision_id"), _req("payload.adovo_action"), _req("payload.boss_action"), _req("payload.reason"), _req("payload.actor")], "json_required": ["payload"]},
            "ingest": {"required": [_req("payload", "object")], "json_required": ["payload"]},
            "creative_review": {"required": [_req("payload.title"), _req("payload.body"), _req("payload.dimension_scores", "object"), _req("payload.creative_dna", "object")], "json_required": ["payload"]},
            "creative_diversity": {"required": [_req("payload.creatives", "array")], "json_required": ["payload"]},
            "creative_diagnose": {"required": [_req("payload.platform"), _req("payload.creative_id")], "json_required": ["payload"]},
        },
    },
    "adovo_plan_experiment": {
        "op_field": "op",
        "ops": ("experiment_plan", "channel_catalog", "channel_playbook", "portfolio_strategy", *tuple(ALL_OPS)),
        "default_op": "experiment_plan",
        "branches": {
            "experiment_plan": {
                "required": [_req("projection_id"), _req("channel"), _req("campaign_name"), _req("arms", "array")],
                "json_required": ["projection_id", "channel", "campaign_name", "arms"],
            },
            "channel_playbook": {
                "required": [_req_alt("channel", ("request.channel", "channel"))],
                "json_required": [],
            },
            "portfolio_strategy": {
                "required": [_req("request", "object", non_empty=False)],
                "json_required": ["request"],
            },
            "pacing_plan": {
                "required": [
                    _req_alt("total_budget_minor", ("request.total_budget_minor", "total_budget_minor"), "integer"),
                    _req_alt("currency", ("request.currency", "currency")),
                    _req_alt("days", ("request.days", "days"), "integer"),
                ],
                "json_required": [],
            },
        },
    },
    "adovo_reconcile": {
        "op_field": "op",
        "ops": ("ledger", "multi_market", "geo_lift", "rebalance", "apply_rebalance", "fatigue", *tuple(ALL_OPS)),
        "default_op": "ledger",
        "branches": {
            "ledger": {"required": [_req("plan_id")], "json_required": ["plan_id"]},
            "multi_market": {
                "required": [_req("payload.reporting_currency"), _req("payload.fx_rates_to_reporting", "object"),
                             _req("payload.fx_effective_date"), _req("payload.markets", "array")],
                "json_required": ["payload"],
            },
            "geo_lift": {
                "required": [_req("payload.experiment_name"), _req("payload.channel"), _req("payload.currency"),
                             _req("payload.incremental_ad_spend_minor", "integer"), _req("payload.treatment_regions", "array"),
                             _req("payload.holdout_regions", "array")],
                "json_required": ["payload"],
            },
            "rebalance": {"required": [_req("payload.channel_performance", "array")], "json_required": ["payload"]},
            "apply_rebalance": {"required": [_req("payload.rebalance_id"), _req("payload.approval_id")], "json_required": ["payload"]},
            "fatigue": {
                "required": [_req("payload.arm_series", "array"), _req("payload.survey_responses", "array"),
                             _req("payload.tracked_paid_orders_by_channel", "object")],
                "json_required": ["payload"],
            },
            "profit_signals": {
                "required": [_req_alt("storefront_orders", ("payload.storefront_orders", "storefront_orders"), "array")],
                "json_required": [],
            },
        },
    },
    "adovo_export_family": {
        "op_field": "op",
        "ops": ("economics_and_feedback", "margin_guard", "proof_bundle", "matrix_briefs", "vidovo_brief", *tuple(ALL_OPS)),
        "default_op": "economics_and_feedback",
        "branches": {
            "economics_and_feedback": {"required": [_req("ledger_id")], "json_required": ["ledger_id"]},
            "margin_guard": {
                "required": [_req("payload.client_name"), _req("payload.currency"),
                             _req("payload.monthly_subscription_minor", "integer"), _req("payload.model_and_render_cost_minor", "integer"),
                             _req("payload.weekly_human_hours", "number")],
                "json_required": ["payload"],
            },
            "proof_bundle": {"required": [_req("payload.out_dir")], "json_required": ["payload"]},
            "matrix_briefs": {"required": [_req("payload.feedback_id"), _req("payload.storefront_domain")], "json_required": ["payload"]},
            "vidovo_brief": {"required": [_req("payload.plan_id"), _req("payload.source_footage_ref")], "json_required": ["payload"]},
            "profit_signals": {
                "required": [_req_alt("storefront_orders", ("payload.storefront_orders", "storefront_orders"), "array")],
                "json_required": [],
            },
        },
    },
    "adovo_sync_upstream": {
        "op_field": "op",
        "ops": ("sync_upstream", "export_offline", "role_approval"),
        "default_op": "sync_upstream",
        "branches": {
            "sync_upstream": {
                "required": [_req("projection_id"), _req_alt("reasoning_path", ("reasoning_path",))],
                "json_required": ["projection_id", "reasoning_path"],
            },
            "export_offline": {
                "required": [_req_alt("export_offline_plan_id", ("export_offline_plan_id", "plan_id"))],
                "json_required": [],
            },
            "role_approval": {
                "required": [_req("role_approval.actor"), _req("role_approval.role"), _req("role_approval.action"), _req("role_approval.target_artifact_id")],
                "json_required": [],
            },
        },
    },
    "adovo_stage_paused": {
        "op_field": None,
        "custom_branches": [
            {
                "name": "activate", "when": lambda a: a.get("activate_claim_key") is not None,
                "required": [_req("activate_claim_key"), _req("approval_id")], "json_required": ["activate_claim_key", "approval_id"],
            },
            {
                "name": "stage", "when": lambda a: True,
                "required": [_req("plan_id"), _req("match_id")], "json_required": ["plan_id", "match_id"],
            },
        ],
    },
}


def _lookup(arguments: Dict[str, Any], path: Tuple[str, ...]) -> Tuple[bool, Any]:
    cur: Any = arguments
    for part in path:
        if not isinstance(cur, dict) or part not in cur or cur[part] is None:
            return False, None
        cur = cur[part]
    return True, cur


def _type_ok(value: Any, expected: JsonType) -> bool:
    if expected is None:
        return True
    if expected == "string":
        return isinstance(value, str)
    if expected == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected == "boolean":
        return isinstance(value, bool)
    if expected == "object":
        return isinstance(value, dict)
    if expected == "array":
        return isinstance(value, list)
    return True


def _check_value_type(value: Any, expected: JsonType) -> bool:
    if not _type_ok(value, expected):
        return False
    if expected == "string" and not value.strip():
        return False
    return True


def resolve_branch(name: str, arguments: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    spec = BRANCH_SPECS.get(name)
    if spec is None:
        return None
    if spec.get("op_field"):
        field = spec["op_field"]
        raw = arguments.get(field)
        if raw is not None and not isinstance(raw, str):
            raise McpInvalidParams("parameter %s must be a string" % field, field="arguments." + field, expected="string")
        op = str(raw or spec["default_op"])
        if op not in spec["ops"]:
            raise McpInvalidParams("unsupported %s %r for %s" % (field, op, name), field="arguments." + field, allowed=spec["ops"])
        if name == "adovo_sync_upstream" and raw is None:
            if isinstance(arguments.get("role_approval"), dict):
                op = "role_approval"
            elif arguments.get("export_offline_plan_id") or arguments.get("plan_id"):
                op = "export_offline"
        return spec["branches"].get(op, {"required": [], "json_required": [], "op_value": op})
    for branch in spec.get("custom_branches", []):
        if branch["when"](arguments):
            return branch
    return None


def active_op_name(name: str, arguments: Dict[str, Any]) -> str:
    spec = BRANCH_SPECS.get(name) or {}
    field = spec.get("op_field")
    if field and isinstance(arguments.get(field), str) and arguments[field]:
        op = arguments[field]
        if name == "adovo_sync_upstream" and field not in arguments:
            return str(spec["default_op"])
        return op
    if field:
        if name == "adovo_sync_upstream":
            if isinstance(arguments.get("role_approval"), dict):
                return "role_approval"
            if arguments.get("export_offline_plan_id") or arguments.get("plan_id"):
                return "export_offline"
        return str(spec["default_op"])
    for branch in spec.get("custom_branches", []):
        if branch["when"](arguments):
            return branch["name"]
    return "default"


def validate_tool_arguments(name: str, arguments: Any, schema: Dict[str, Any]) -> None:
    if not isinstance(arguments, dict):
        raise McpInvalidParams("tool arguments must be a JSON object", field="arguments", expected="object")
    properties = schema.get("properties") or {}
    required = list(schema.get("required") or [])

    missing_common = [k for k in required if arguments.get(k) is None]
    if missing_common:
        raise McpInvalidParams(
            "missing required parameter(s): %s" % ", ".join(missing_common),
            field="arguments." + missing_common[0],
            expected=properties.get(missing_common[0], {}).get("type"),
            details={"missing": missing_common, "required": required},
        )

    branch = resolve_branch(name, arguments)
    active_branch = active_op_name(name, arguments)
    branch_extra_required = list((branch or {}).get("json_required") or [])
    for key in branch_extra_required:
        if arguments.get(key) is None and not any(r.get("field") == "arguments." + key for r in (branch or {}).get("required", [])):
            raise McpInvalidParams("branch %s requires parameter %s" % (active_branch, key), field="arguments." + key)

    branch_required = list((branch or {}).get("required") or [])
    if branch_required:
        missing_branch: List[str] = []
        first_rule: Optional[Dict[str, Any]] = None
        for rule in branch_required:
            if "alt_paths" in rule:
                found_ok = False
                for p in rule["alt_paths"]:
                    present, val = _lookup(arguments, p)
                    if present and _check_value_type(val, rule.get("expected")):
                        found_ok = True
                        break
                    if present and val is not None:
                        raise McpInvalidParams(
                            "parameter %s has wrong type or empty value" % p[-1],
                            field="arguments." + ".".join(p), expected=rule.get("expected"),
                        )
                if not found_ok:
                    missing_branch.append(rule["field"])
                    if first_rule is None:
                        first_rule = rule
            else:
                present, val = _lookup(arguments, rule["path"])
                if not present:
                    missing_branch.append(rule["field"])
                    if first_rule is None:
                        first_rule = rule
                elif not _check_value_type(val, rule.get("expected")):
                    raise McpInvalidParams(
                        "parameter %s is invalid (expected %s, non-empty)" % (rule["field"], rule.get("expected")),
                        field=rule["field"], expected=rule.get("expected"),
                    )
        if missing_branch:
            raise McpInvalidParams(
                "branch %r is missing required parameters: %s" % (active_branch, ", ".join(missing_branch)),
                field=missing_branch[0],
                expected=(first_rule or {}).get("expected"),
                details={"missing": missing_branch, "branch": active_branch},
            )

    for key, val in arguments.items():
        if val is None or key not in properties:
            continue
        prop = properties[key]
        jtype = prop.get("type")
        if jtype and not _type_ok(val, jtype):
            raise McpInvalidParams(
                "parameter %s must be of type %s" % (key, jtype),
                field="arguments." + key, expected=jtype,
            )
        if prop.get("enum") and val not in prop["enum"]:
            raise McpInvalidParams("parameter %s has unsupported value %r" % (key, val), field="arguments." + key, allowed=prop["enum"])


def build_tool_schema(tool: Dict[str, Any]) -> Dict[str, Any]:
    name = tool["name"]
    base = dict(tool["inputSchema"])
    base["properties"] = {k: dict(v) for k, v in (base.get("properties") or {}).items()}
    base["required"] = list(base.get("required") or [])
    spec = BRANCH_SPECS.get(name)
    all_of: List[Dict[str, Any]] = list(base.get("allOf") or [])

    if spec and spec.get("op_field"):
        op_field = spec["op_field"]
        default_op = spec["default_op"]
        ops = list(dict.fromkeys(spec["ops"]))
        prop = dict(base["properties"].get(op_field) or {})
        prop["type"] = "string"
        prop["enum"] = ops
        prop.setdefault("default", default_op)
        base["properties"][op_field] = prop
        for branch_name, branch in (spec.get("branches") or {}).items():
            req = [r for r in branch.get("required") or [] if "alt_paths" not in r and len(r["path"]) == 1]
            json_req = list(dict.fromkeys(
                list(branch.get("json_required") or []) + [r["path"][0] for r in req]
            ))
            json_req = [k for k in json_req if k in base["properties"]]
            cond_props: Dict[str, Any] = {}
            for r in req:
                if r.get("expected"):
                    cond_props[r["path"][0]] = {"type": r["expected"]}
            then_obj: Dict[str, Any] = {}
            if json_req:
                then_obj["required"] = json_req
            if cond_props:
                then_obj["properties"] = cond_props
            if not then_obj:
                continue
            if branch_name == default_op:
                cond = {
                    "anyOf": [
                        {"properties": {op_field: {"const": branch_name}}, "required": [op_field]},
                        {"not": {"required": [op_field]}},
                    ]
                }
            else:
                cond = {"properties": {op_field: {"const": branch_name}}, "required": [op_field]}
            all_of.append({"if": cond, "then": then_obj})
    elif spec and spec.get("custom_branches"):
        if name == "adovo_stage_paused":
            base["required"] = []
            all_of.append({
                "if": {"not": {"required": ["activate_claim_key"]}},
                "then": {"required": ["plan_id", "match_id"]},
            })
            all_of.append({
                "if": {"required": ["activate_claim_key"]},
                "then": {"required": ["activate_claim_key", "approval_id"]},
            })

    if all_of:
        base["allOf"] = all_of
    return base
