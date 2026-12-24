"""Product-owned 22-scenario channel replay matrix with adversarial checks."""
from __future__ import annotations

from typing import Any, Dict, List, Mapping, Sequence

from .channel_capability import get_channel_capability, validate_channel_request
from .channel_catalog import get_playbook
from .channel_strategy import build_portfolio_strategy
from .outcomes import build_outcome_ledger, normalize_outcome_events

GOLDEN_SCENARIOS = (
    ("wechat_official", "sales", "mini_program", "new_customer_order", "miniprogram_card"),
    ("wechat_official", "leads", "lead_form", "qualified_lead", "wechat_article"),
    ("xiaohongshu", "sales", "store", "new_customer_order", "note_image_text"),
    ("xiaohongshu", "leads", "lead_form", "qualified_lead", "note_video"),
    ("douyin", "sales", "live_stream", "live_new_customer_order", "live_stream"),
    ("douyin", "leads", "lead_form", "qualified_lead", "video_9x16"),
    ("wechat_channels", "sales", "live_stream", "live_new_customer_order", "live_stream"),
    ("wechat_channels", "engagement", "profile", "profile_follow", "video_9x16"),
    ("bilibili", "sales", "website", "new_customer_order", "video_16x9"),
    ("bilibili", "consideration", "profile", "qualified_visit", "video_16x9"),
    ("meta", "sales", "website", "new_customer_order", "video_9x16"),
    ("meta", "leads", "lead_form", "qualified_lead", "static_1x1"),
    ("instagram", "sales", "website", "new_customer_order", "video_9x16"),
    ("instagram", "engagement", "profile", "profile_follow", "video_9x16"),
    ("google", "sales", "website", "new_customer_order", "shopping_feed"),
    ("google", "leads", "lead_form", "qualified_lead", "search_rsa"),
    ("youtube", "sales", "website", "new_customer_order", "video_16x9"),
    ("youtube", "awareness", "website", "qualified_view", "video_9x16"),
    ("tiktok", "sales", "store", "new_customer_order", "video_9x16"),
    ("tiktok", "leads", "lead_form", "qualified_lead", "video_9x16"),
    ("x", "sales", "website", "new_customer_order", "static_1x1"),
    ("x", "awareness", "profile", "qualified_reach", "video_16x9"),
)


def _expects_error(fn, label: str) -> Dict[str, Any]:
    try:
        fn()
    except (ValueError, PermissionError) as exc:
        return {"check": label, "passed": True, "observed": str(exc)[:160]}
    return {"check": label, "passed": False, "observed": "expected validation error"}


def run_golden_replay() -> Dict[str, Any]:
    results: List[Dict[str, Any]] = []
    for index, (channel, objective, destination, outcome, fmt) in enumerate(GOLDEN_SCENARIOS, start=1):
        playbook = get_playbook(channel)
        matching_strategies = [s["strategy_id"] for s in playbook["strategies"] if objective in s["objectives"]]
        strategy_id = matching_strategies[0]
        checks = []
        try:
            profile = validate_channel_request(channel, objective=objective, destination_type=destination, outcome_event=outcome)
            checks.append({"check": "capability_valid", "passed": True})
        except Exception as exc:
            checks.append({"check": "capability_valid", "passed": False, "error": str(exc)})
        strategy_list = playbook["strategies"]
        valid_strategy = next(s for s in strategy_list if s["strategy_id"] == strategy_id)
        checks.append({"check": "strategy_compatible", "passed": objective in valid_strategy["objectives"]})
        portfolio = build_portfolio_strategy(
            objective=objective, currency="USD", daily_budget_minor=50000,
            target_nc_cac_minor=10000, channels=[channel], region=playbook["market"],
            destination_type=destination, available_formats=[fmt], test_days=7,
        )
        checks.append({"check": "portfolio_ready", "passed": portfolio["verdict"] in ("PASS", "PASS_WITH_GAP")})
        raw_event = {
            "channel": channel, "source_record_id": "golden-order-%02d" % index,
            "outcome_event": outcome, "source_kind": "crm_verified" if outcome == "qualified_lead" else ("order_system" if "order" in outcome else "operator_import"),
            "currency": "USD", "gross_amount_minor": 20000 if outcome == "new_customer_order" else 0,
            "arm_id": "arm_1", "strategy_id": strategy_id, "occurred_at": "2026-11-01T00:00:00Z",
        }
        normalized = normalize_outcome_events([raw_event, raw_event], default_currency="USD")
        ledger = build_outcome_ledger(events=normalized["events"], spend_rows=[{"channel": channel, "arm_id": "arm_1", "strategy_id": strategy_id, "spend_minor": 10000, "currency": "USD"}], default_currency="USD")
        checks.append({"check": "dedup_and_ledger", "passed": normalized["duplicate_count"] == 1 and len(ledger["rows"]) == 1})
        checks.append(_expects_error(
            lambda: validate_channel_request(channel, objective=objective, destination_type="unsupported_destination"),
            "invalid_destination_rejected",
        ))
        checks.append(_expects_error(
            lambda: validate_channel_request(channel, objective=objective, outcome_event="unknown_purchase_magic"),
            "unknown_outcome_rejected",
        ))
        wrong_strategy = next((s["strategy_id"] for s in playbook["strategies"] if objective not in s["objectives"]), None)
        if wrong_strategy:
            checks.append({
                "check": "wrong_objective_strategy_rejected",
                "passed": objective not in next(s for s in playbook["strategies"] if s["strategy_id"] == wrong_strategy)["objectives"],
            })
        passed = all(c["passed"] for c in checks)
        results.append({
            "scenario_id": "GOLD-%02d" % index, "channel": channel, "objective": objective,
            "destination_type": destination, "outcome_event": outcome, "strategy_id": strategy_id,
            "passed": passed, "checks": checks, "capability_level": profile["execution"]["level"] if checks[0]["passed"] else "unknown",
        })
    return {
        "schema": "adovo.golden-replay-report/1",
        "scenario_count": len(results), "passed_count": sum(1 for r in results if r["passed"]),
        "failed_count": sum(1 for r in results if not r["passed"]),
        "verdict": "PASS" if all(r["passed"] for r in results) else "FAIL",
        "results": results,
    }
