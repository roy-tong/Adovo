"""Post-delivery strategy learning with static and verified evidence kept separate."""
from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional, Sequence

from ..schemas import assert_same_currency, make_id, require_minor_int, utc_now_iso
from ..store import PaceStore
from ..verdicts import aggregate_checks
from .channel_catalog import get_playbook, normalize_channel


def compute_strategy_performance(
    *,
    records: Sequence[Mapping[str, Any]],
    channel: str,
    strategy_id: str,
    objective: str,
    min_mature_experiments: int = 3,
) -> Dict[str, Any]:
    normalized_channel = normalize_channel(channel)
    playbook = get_playbook(normalized_channel)
    static_strategy = next((s for s in playbook["strategies"] if s["strategy_id"] == strategy_id), None)
    if static_strategy is None:
        raise ValueError("unknown strategy %s for %s" % (strategy_id, normalized_channel))
    static_relevance = 1.0 if objective in static_strategy["objectives"] else 0.0
    scoped = [
        r for r in records
        if normalize_channel(str(r.get("channel") or "")) == normalized_channel
        and str(r.get("objective")) == objective and strategy_id in list(r.get("strategy_ids") or [])
    ]
    mature = [r for r in scoped if bool(r.get("mature", False))]
    currencies = [str(r.get("currency") or "USD") for r in mature]
    currency = assert_same_currency(currencies, "strategy_learning") if mature else "USD"
    spend = sum(require_minor_int(int(r.get("spend_minor") or 0), "spend_minor") for r in mature)
    profit = sum(int(r.get("gross_profit_minor") or 0) for r in mature)
    customers = sum(int(r.get("new_customers") or 0) for r in mature)
    qualified_leads = sum(int(r.get("qualified_leads") or 0) for r in mature)
    verified_outcomes = sum(int(r.get("verified_outcomes") or 0) for r in mature)
    poas = round(profit / float(spend), 3) if spend > 0 else None
    nc_cac = int(round(spend / float(customers))) if spend > 0 and customers > 0 else None
    sufficient = len(mature) >= min_mature_experiments and spend > 0
    target_poas = 1.3
    performance_factor = round(max(0.25, min(4.0, poas / target_poas)), 3) if sufficient and poas is not None else 1.0
    return {
        "schema": "adovo.strategy-performance-evidence/1",
        "channel": normalized_channel, "strategy_id": strategy_id, "objective": objective, "currency": currency,
        "static_relevance": static_relevance, "static_objective_score": static_strategy["objectives"].index(objective) + 1 if objective in static_strategy["objectives"] else 0,
        "observed_experiments": len(scoped), "mature_experiments": len(mature),
        "sample_status": "SUFFICIENT_FOR_SCOPED_PRIOR" if sufficient else "INSUFFICIENT_EVIDENCE",
        "performance_factor": performance_factor, "recommended_factor": performance_factor if sufficient else 1.0,
        "metrics": {
            "spend_minor": spend, "gross_profit_minor": profit, "verified_poas": poas,
            "verified_new_customers": customers, "verified_nc_cac_minor": nc_cac,
            "qualified_leads": qualified_leads, "verified_outcomes": verified_outcomes,
        },
        "verdict": "PASS" if sufficient else "UNPROVEN",
        "scope_note": "Evidence applies only to this channel, strategy and objective combination.",
    }


def save_strategy_performance(store: PaceStore, **kwargs: Any) -> Dict[str, Any]:
    doc = compute_strategy_performance(**kwargs)
    artifact_id = make_id("sln")
    doc["performance_id"] = artifact_id
    doc["created_at"] = utc_now_iso()
    store.save_artifact("exports", artifact_id, doc)
    store.append_event("strategy_performance.recorded", {"performance_id": artifact_id, "sample_status": doc["sample_status"]})
    return doc


def channel_verified_performance_factors(
    *,
    records: Sequence[Mapping[str, Any]],
    objective: str,
    channel: str,
    min_mature_experiments: int = 3,
) -> Dict[str, float]:
    playbook = get_playbook(channel)
    scores = []
    for item in playbook["strategies"]:
        if objective not in item["objectives"]:
            continue
        evidence = compute_strategy_performance(
            records=records, channel=channel, strategy_id=item["strategy_id"],
            objective=objective, min_mature_experiments=min_mature_experiments,
        )
        if evidence["sample_status"] == "SUFFICIENT_FOR_SCOPED_PRIOR":
            scores.append(evidence["performance_factor"])
    return {normalize_channel(channel): round(sum(scores) / float(len(scores)), 3)} if scores else {normalize_channel(channel): 1.0}
