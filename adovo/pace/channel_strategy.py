"""Deterministic channel playbooks and budget-aware portfolio strategy for CLI and MCP."""
from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from ..schemas import LIVE_API_CHANNELS, require_currency, require_minor_int
from ..verdicts import aggregate_checks
from .channel_catalog import OBJECTIVES, get_playbook, list_playbooks, normalize_channel

OBJECTIVE_GUIDE: Dict[str, Dict[str, str]] = {
    "awareness": {
        "optimization_event": "qualified_reach_or_completed_view",
        "platform_metrics": "Reach, frequency, view quality and placement diagnostics",
        "decision_metrics": "Incremental reach, brand/search lift or geo-lift; never platform ROAS alone",
    },
    "consideration": {
        "optimization_event": "qualified_visit_or_engaged_view",
        "platform_metrics": "Engaged views, qualified visits, search intent and cost per visit",
        "decision_metrics": "Observed engaged sessions, return visits and downstream qualified outcomes",
    },
    "engagement": {
        "optimization_event": "meaningful_content_engagement",
        "platform_metrics": "Content interactions, follows, messages and audience retention",
        "decision_metrics": "Audience quality and later authorized conversion; interactions are not revenue",
    },
    "leads": {
        "optimization_event": "qualified_lead",
        "platform_metrics": "Form/message leads, validity, response time and cost per lead",
        "decision_metrics": "Verified qualified-lead CAC, SQL rate, attendance and settled revenue",
    },
    "sales": {
        "optimization_event": "verified_new_customer_order",
        "platform_metrics": "Platform conversions and claimed revenue kept as Tier-1 diagnostics",
        "decision_metrics": "Verified NC-CAC, NC-ROAS, POAS and MER after refunds and chargebacks",
    },
}


def _require_objective(objective: str) -> str:
    normalized = (objective or "sales").strip().lower()
    if normalized not in OBJECTIVES:
        raise ValueError("objective must be one of %s" % ", ".join(OBJECTIVES))
    return normalized


def get_channel_playbook(channel: str, *, objective: str = "sales") -> Dict[str, Any]:
    """Return one complete channel playbook with the selected business objective."""
    obj = _require_objective(objective)
    playbook = get_playbook(channel)
    guide = OBJECTIVE_GUIDE[obj]
    return {
        **playbook,
        "objective": obj,
        "recommended_campaign": playbook["campaign_by_objective"][obj],
        **guide,
        "execution_mode": "live_api_or_offline" if playbook["channel"] in LIVE_API_CHANNELS else "offline_only",
        "planning_policy": {
            "budget_unit": "integer minor currency units",
            "test_design": "Pre-register audience, pain, proof, format, primary event, stop loss and maturation window.",
            "scale_design": "Use the signed Mandate step limit and marginal verified economics; platform learning labels are diagnostic.",
        },
    }


def _allocate_integer_budget(total: int, weighted: Sequence[Tuple[str, int]]) -> Dict[str, int]:
    weight_sum = sum(weight for _, weight in weighted)
    if total <= 0 or weight_sum <= 0:
        raise ValueError("positive budget and objective weights are required")
    exact = [(channel, total * weight / float(weight_sum), weight) for channel, weight in weighted]
    allocated = {channel: int(total * weight // weight_sum) for channel, weight in weighted}
    remainder = total - sum(allocated.values())
    order = sorted(exact, key=lambda item: (-(item[1] - int(item[1])), -item[2], item[0]))
    for channel, _raw, _weight in order[:remainder]:
        allocated[channel] += 1
    return allocated


def build_portfolio_strategy(
    *,
    objective: str,
    currency: str,
    daily_budget_minor: int,
    target_nc_cac_minor: int,
    channels: Optional[Sequence[str]] = None,
    region: str = "GLOBAL",
    destination_type: str = "website",
    available_formats: Optional[Sequence[str]] = None,
    test_days: int = 7,
    min_verified_outcomes: int = 3,
    max_channels: Optional[int] = None,
) -> Dict[str, Any]:
    """Rank channels, cap fragmentation and allocate an exact integer-minor daily test budget."""
    obj = _require_objective(objective)
    curr = require_currency(currency)
    daily = require_minor_int(daily_budget_minor, "daily_budget_minor")
    target = require_minor_int(target_nc_cac_minor, "target_nc_cac_minor")
    if daily <= 0 or target <= 0:
        raise ValueError("daily_budget_minor and target_nc_cac_minor must be positive")
    if not isinstance(test_days, int) or isinstance(test_days, bool) or not 3 <= test_days <= 90:
        raise ValueError("test_days must be an integer between 3 and 90")
    if not isinstance(min_verified_outcomes, int) or isinstance(min_verified_outcomes, bool) or not 1 <= min_verified_outcomes <= 100:
        raise ValueError("min_verified_outcomes must be an integer between 1 and 100")
    if max_channels is not None and (isinstance(max_channels, bool) or not isinstance(max_channels, int) or max_channels <= 0):
        raise ValueError("max_channels must be a positive integer")

    destination = (destination_type or "website").strip().lower()
    candidates = list_playbooks(region)
    requested = [normalize_channel(ch) for ch in (channels or [])]
    if requested:
        unknown = sorted(set(requested) - {p["channel"] for p in list_playbooks()})
        if unknown:
            raise ValueError("unsupported channels: %s" % ", ".join(unknown))
        by_name = {p["channel"]: p for p in list_playbooks()}
        candidates = [by_name[ch] for ch in dict.fromkeys(requested)]
        wrong_region = [p["channel"] for p in candidates if p["market"] != (region or "").strip().upper()]
        if wrong_region:
            raise ValueError("channels outside requested region %s: %s" % (region, ", ".join(wrong_region)))

    rejected: List[Dict[str, str]] = []
    compatible: List[Dict[str, Any]] = []
    for playbook in candidates:
        if destination not in playbook["destination_types"]:
            rejected.append({"channel": playbook["channel"], "reason": "destination_type %s is not in the playbook" % destination})
        elif obj not in playbook["campaign_by_objective"]:
            rejected.append({"channel": playbook["channel"], "reason": "objective %s is not supported" % obj})
        else:
            compatible.append(playbook)
    compatible.sort(key=lambda p: (-int(p["objective_scores"][obj]), p["channel"]))

    required_test_budget = target * min_verified_outcomes
    affordable = (daily * test_days) // required_test_budget
    requested_cap = max_channels if max_channels is not None else len(compatible)
    if not channels and max_channels is None:
        requested_cap = min(3, requested_cap)
    capacity = max(0, min(affordable, requested_cap, len(compatible)))
    selected = compatible[:capacity]
    deferred = compatible[capacity:]
    formats = {str(f).strip() for f in (available_formats or []) if str(f).strip()}
    allocations = _allocate_integer_budget(
        daily,
        [(p["channel"], int(p["objective_scores"][obj])) for p in selected],
    ) if selected else {}

    plans: List[Dict[str, Any]] = []
    asset_gap_count = 0
    for playbook in selected:
        channel = playbook["channel"]
        missing_assets = sorted(set(playbook["creative_formats"]) - formats) if formats else []
        asset_gap = bool(formats and not set(playbook["creative_formats"]) & formats)
        asset_gap_count += int(asset_gap)
        channel_plan = get_channel_playbook(channel, objective=obj)
        channel_plan["strategies"] = [s for s in channel_plan["strategies"] if obj in s["objectives"]]
        channel_plan["matched_strategy_ids"] = [s["strategy_id"] for s in channel_plan["strategies"]]
        channel_plan.update({
            "daily_budget_minor": allocations[channel],
            "test_period_budget_minor": allocations[channel] * test_days,
            "test_days": test_days,
            "minimum_verified_outcomes": min_verified_outcomes,
            "recommended_stop_loss_minor": min(required_test_budget, allocations[channel] * test_days),
            "destination_type": destination,
            "asset_gap": asset_gap,
            "available_channel_formats": sorted(set(playbook["creative_formats"]) & formats) if formats else list(playbook["creative_formats"]),
            "missing_asset_note": "Produce a native supported format before launch." if asset_gap else "",
            "launch_gate": "Draft and human-sign the Mandate, compile the experiment, pass message match, then export the offline pack or use an explicitly supported live adapter.",
        })
        plans.append(channel_plan)

    warnings = int(bool(deferred or rejected or asset_gap_count))
    verdict = "BLOCKED" if not plans else aggregate_checks(errors=0, warnings=warnings)
    return {
        "schema": "adovo.channel-portfolio-strategy/1",
        "planning_status": "READY_FOR_HUMAN_MANDATE" if plans else "NEEDS_BUDGET_OR_COMPATIBLE_CHANNEL",
        "verdict": verdict,
        "objective": obj,
        "region": (region or "").strip().upper(),
        "currency": curr,
        "daily_budget_minor": daily,
        "target_nc_cac_minor": target,
        "test_days": test_days,
        "minimum_verified_outcomes_per_channel": min_verified_outcomes,
        "recommended_total_test_budget_minor": daily * test_days,
        "required_test_budget_per_channel_minor": required_test_budget,
        "allocated_total_daily_minor": sum(p["daily_budget_minor"] for p in plans),
        "plans": plans,
        "deferred_channels": [{"channel": p["channel"], "reason": "Preserve enough budget for verified outcomes in selected channels."} for p in deferred],
        "rejected_channels": rejected,
        "budget_basis": "The verified-outcome count and budget split are Adovo planning defaults, not platform learning thresholds or performance guarantees.",
        "next_steps": [
            "Confirm account eligibility, conversion destination, native assets and platform policy in the current account.",
            "Create the Mandate with the same currency and authorized channels; set binding stop losses and human approvals.",
            "Run signal audit and reconciliation with platform claims, observed behavior and verified net cash kept separate.",
        ],
    }


def build_scenario_comparison(
    *,
    objective: str,
    currency: str,
    daily_budget_minor: int,
    target_nc_cac_minor: int,
    channels: Optional[Sequence[str]] = None,
    region: str = "GLOBAL",
    destination_type: str = "website",
    available_formats: Optional[Sequence[str]] = None,
    industry: str = "general",
    average_order_value_minor: Optional[int] = None,
    contribution_margin_minor: Optional[int] = None,
    sales_cycle_days: int = 7,
    conversion_lag_days: int = 1,
    weekly_creative_capacity: int = 6,
    account_maturity: str = "new",
    data_quality: str = "unknown",
    verified_performance_scores: Optional[Mapping[str, float]] = None,
    min_verified_outcomes: int = 3,
) -> Dict[str, Any]:
    """Return focus, core-plus-support and portfolio scenarios under business constraints."""
    from .channel_capability import validate_channel_request

    if sales_cycle_days < 1 or conversion_lag_days < 0 or weekly_creative_capacity < 1:
        raise ValueError("sales_cycle_days >= 1, conversion_lag_days >= 0 and weekly_creative_capacity >= 1 are required")
    if account_maturity not in ("new", "established"):
        raise ValueError("account_maturity must be new or established")
    if data_quality not in ("unknown", "partial", "verified"):
        raise ValueError("data_quality must be unknown, partial or verified")
    for label, value in (("average_order_value_minor", average_order_value_minor), ("contribution_margin_minor", contribution_margin_minor)):
        if value is not None:
            require_minor_int(value, label)
    if average_order_value_minor is not None and contribution_margin_minor is not None and contribution_margin_minor > average_order_value_minor:
        raise ValueError("contribution_margin_minor cannot exceed average_order_value_minor")

    candidate_pool = list(channels or [p["channel"] for p in list_playbooks(region)])
    explanations: List[Dict[str, str]] = []
    eligible: List[str] = []
    static_scores: Dict[str, int] = {}
    for channel in candidate_pool:
        try:
            capability = validate_channel_request(channel, objective=objective, destination_type=destination_type)
        except ValueError as exc:
            explanations.append({"channel": normalize_channel(channel), "status": "excluded", "reason": str(exc)})
            continue
        playbook = get_playbook(channel)
        if weekly_creative_capacity < 2 and account_maturity == "new":
            explanations.append({"channel": capability["channel"], "status": "excluded", "reason": "Account needs at least two distinct creative concepts for an initial comparison."})
            continue
        score = int(playbook["objective_scores"][objective])
        static_scores[capability["channel"]] = score
        eligible.append(capability["channel"])

    def adjusted_scores(selected: Sequence[str]) -> Dict[str, float]:
        out: Dict[str, float] = {}
        for ch in selected:
            factor = (verified_performance_scores or {}).get(ch, 1.0)
            factor = max(0.25, min(4.0, float(factor)))
            out[ch] = static_scores[ch] * factor
        return out

    eligible = sorted(eligible, key=lambda ch: (-static_scores[ch], ch))

    def _lane(ch: str) -> str:
        return "search" if ch in ("google",) else ("lead_intent" if ch in ("xiaohongshu",) else "content_social")

    perf_scores = verified_performance_scores or {}
    use_history_for_allocation = bool(perf_scores) and data_quality == "verified"
    if use_history_for_allocation and eligible:
        focus_pick = sorted(eligible, key=lambda ch: (-adjusted_scores([ch])[ch], -static_scores[ch], ch))[0]
        ordered_eligible = [focus_pick] + [ch for ch in eligible if ch != focus_pick]
    else:
        ordered_eligible = eligible
    support = next((ch for ch in ordered_eligible[1:] if _lane(ch) != _lane(ordered_eligible[0])), None) if ordered_eligible else None
    portfolio_count = min(3, len(ordered_eligible))
    scenario_defs = [
        ("focus", "单渠道集中验证", ordered_eligible[:1]),
        ("core_plus_support", "主渠道加承接渠道", ([ordered_eligible[0]] + ([support] if support and support != ordered_eligible[0] else [])) if ordered_eligible else []),
        ("portfolio", "多渠道组合探索", ordered_eligible[:portfolio_count]),
    ]
    scenarios: List[Dict[str, Any]] = []
    required_test_budget_ref = target_nc_cac_minor * min_verified_outcomes
    for key, label, selected in scenario_defs:
        if selected:
            plan = build_portfolio_strategy(
                objective=objective, currency=currency, daily_budget_minor=daily_budget_minor,
                target_nc_cac_minor=target_nc_cac_minor, channels=selected, region=region,
                destination_type=destination_type, available_formats=available_formats,
                test_days=max(3, min(90, int(sales_cycle_days))),
                min_verified_outcomes=min_verified_outcomes, max_channels=len(selected),
            )
        else:
            plan = build_portfolio_strategy(
                objective=objective, currency=currency, daily_budget_minor=daily_budget_minor,
                target_nc_cac_minor=target_nc_cac_minor, channels=["meta" if region == "GLOBAL" else "douyin"], region=region,
                destination_type=destination_type, available_formats=available_formats,
                test_days=7, min_verified_outcomes=min_verified_outcomes,
            )
            plan.update({"verdict": "BLOCKED", "planning_status": "NO_COMPATIBLE_CHANNEL", "plans": []})
        scores = adjusted_scores([p["channel"] for p in plan["plans"]])
        static_alloc = {p["channel"]: p["daily_budget_minor"] for p in plan["plans"]}
        if use_history_for_allocation and len(plan["plans"]) > 1 and sum(scores.values()) > 0:
            reweighted = _allocate_integer_budget(daily_budget_minor, [(p["channel"], scores[p["channel"]]) for p in plan["plans"]])
            for item in plan["plans"]:
                item["daily_budget_minor"] = reweighted[item["channel"]]
                item["test_period_budget_minor"] = reweighted[item["channel"]] * int(plan["test_days"])
                item["recommended_stop_loss_minor"] = min(required_test_budget_ref, reweighted[item["channel"]] * int(plan["test_days"]))
            plan["allocated_total_daily_minor"] = sum(p["daily_budget_minor"] for p in plan["plans"])
            plan["budget_allocation_basis"] = "verified_performance_adjusted"
        elif perf_scores:
            plan["budget_allocation_basis"] = "static_objective_score_history_not_applied"
            plan["history_not_applied_reason"] = (
                "verified_performance_scores supplied, but data_quality is '%s' (requires 'verified' for direct budget weighting); factors shown side-by-side only."
                % data_quality
            )
        else:
            plan["budget_allocation_basis"] = "static_objective_score"
        for item in plan["plans"]:
            item["static_objective_score"] = static_scores[item["channel"]]
            item["verified_performance_factor"] = perf_scores.get(item["channel"], 1.0)
            item["combined_ranking_score"] = round(scores[item["channel"]], 3)
            item["static_only_budget_minor"] = static_alloc[item["channel"]]
            item["budget_delta_vs_static_minor"] = item["daily_budget_minor"] - static_alloc[item["channel"]]
        plan["plans"].sort(key=lambda x: (-x["combined_ranking_score"], x["channel"]))
        plan.update({
            "scenario_key": key,
            "scenario_label": label,
            "evaluation_window_days": int(sales_cycle_days + conversion_lag_days),
            "constraints": {
                "industry": industry, "average_order_value_minor": average_order_value_minor,
                "contribution_margin_minor": contribution_margin_minor,
                "sales_cycle_days": sales_cycle_days, "conversion_lag_days": conversion_lag_days,
                "weekly_creative_capacity": weekly_creative_capacity,
                "account_maturity": account_maturity, "data_quality": data_quality,
            },
            "tradeoff": {
                "focus": "Deepest signal per channel; misses channel-level synergy.",
                "core_plus_support": "Pairs discovery with intent capture; requires separate creative and measurement.",
                "portfolio": "Wider hypothesis coverage; dilutes event density fastest.",
            }[key],
        })
        scenarios.append(plan)
    return {
        "schema": "adovo.portfolio-scenario-comparison/1",
        "verdict": "PASS_WITH_GAP" if explanations or any(s["verdict"] != "PASS" for s in scenarios) else "PASS",
        "objective": objective, "region": (region or "").upper(), "currency": currency,
        "daily_budget_minor": daily_budget_minor, "target_nc_cac_minor": target_nc_cac_minor,
        "scenarios": scenarios, "explanations": explanations,
        "selection_policy": ("Verified performance factors reweight focus selection and scenario budgets because data_quality='verified'; static_only_budget_minor preserves the static-only replay." if use_history_for_allocation else "verified_performance_scores are an explicit optional input and remain separate from static objective scores; unchanged budgets are explained per scenario."),
        "history_used_for_budget_allocation": use_history_for_allocation,
    }
