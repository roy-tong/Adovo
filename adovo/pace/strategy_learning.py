"""Post-delivery strategy learning with static and verified evidence kept separate."""
from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional, Sequence

from ..schemas import assert_same_currency, make_id, require_minor_int, utc_now_iso
from ..store import PaceStore
from ..verdicts import aggregate_checks
from .channel_catalog import get_playbook, normalize_channel


def _dedupe_records(records: Sequence[Mapping[str, Any]], as_of: Optional[str] = None) -> List[Mapping[str, Any]]:
    from datetime import datetime, timezone
    by_exp: Dict[str, Mapping[str, Any]] = {}
    out: List[Mapping[str, Any]] = []
    now_dt = datetime.fromisoformat(as_of.replace("Z", "+00:00")) if as_of else None

    def _is_active(r: Mapping[str, Any]) -> bool:
        if bool(r.get("retracted")) or str(r.get("status") or "").upper() in ("RETRACTED", "SUPERSEDED", "REVOKED"):
            return False
        if as_of and r.get("expires_at"):
            exp = datetime.fromisoformat(str(r["expires_at"]).replace("Z", "+00:00"))
            if now_dt and exp.tzinfo is None:
                exp = exp.replace(tzinfo=timezone.utc)
            if now_dt and exp < now_dt:
                return False
        return True

    active = [r for r in records if _is_active(r)]
    for r in active:
        eid = str(r.get("experiment_id") or "").strip()
        if not eid:
            out.append(r)
            continue
        prev = by_exp.get(eid)
        if prev is None:
            by_exp[eid] = r
            continue
        def rev_key(x: Mapping[str, Any]):
            v = x.get("revision", x.get("version", 0))
            try:
                return (0, int(v))
            except (TypeError, ValueError):
                return (1, str(v))
        if rev_key(r) > rev_key(prev):
            by_exp[eid] = r
        elif rev_key(r) == rev_key(prev):
            import json
            if json.dumps(r, sort_keys=True) < json.dumps(prev, sort_keys=True):
                by_exp[eid] = r
    out.extend(by_exp[eid] for eid in sorted(by_exp))
    return out


def compute_strategy_performance(
    *,
    records: Sequence[Mapping[str, Any]],
    channel: str,
    strategy_id: str,
    objective: str,
    min_mature_experiments: int = 3,
    target_qualified_lead_cost_minor: Optional[int] = None,
    as_of: Optional[str] = None,
) -> Dict[str, Any]:
    normalized_channel = normalize_channel(channel)
    playbook = get_playbook(normalized_channel)
    static_strategy = next((s for s in playbook["strategies"] if s["strategy_id"] == strategy_id), None)
    if static_strategy is None:
        raise ValueError("unknown strategy %s for %s" % (strategy_id, normalized_channel))
    static_relevance = 1.0 if objective in static_strategy["objectives"] else 0.0
    deduped = _dedupe_records(records, as_of=as_of)
    scoped = [
        r for r in deduped
        if normalize_channel(str(r.get("channel") or "")) == normalized_channel
        and str(r.get("objective")) == objective and strategy_id in list(r.get("strategy_ids") or [])
    ]
    mature = [r for r in scoped if bool(r.get("mature", False))]
    currencies = [str(r.get("currency") or "USD") for r in mature]
    currency = assert_same_currency(currencies, "strategy_learning") if mature else "USD"
    spend = sum(require_minor_int(int(r.get("spend_minor") or 0), "spend_minor") for r in mature)
    has_profit = bool(mature) and all(r.get("gross_profit_minor") is not None for r in mature)
    profit = sum(int(r.get("gross_profit_minor") or 0) for r in mature) if has_profit else None
    customers = sum(int(r.get("new_customers") or 0) for r in mature)
    qualified_leads = sum(int(r.get("qualified_leads") or 0) for r in mature)
    verified_outcomes = sum(int(r.get("verified_outcomes") or 0) for r in mature)
    poas = round(profit / float(spend), 3) if (spend > 0 and profit is not None) else None
    nc_cac = int(round(spend / float(customers))) if spend > 0 and customers > 0 else None
    cpl = int(round(spend / float(qualified_leads))) if spend > 0 and qualified_leads > 0 else None
    sufficient = len(mature) >= min_mature_experiments and spend > 0
    target_poas = 1.3
    learning_basis = "verified_poas"
    if objective in ("leads", "lead_gen", "local_service"):
        learning_basis = "qualified_lead_cost"
        if sufficient and cpl is not None and target_qualified_lead_cost_minor:
            performance_factor = round(max(0.25, min(4.0, float(target_qualified_lead_cost_minor) / float(cpl))), 3)
        else:
            performance_factor = 1.0
        factor_note = ("Leads objective uses qualified-lead cost; missing profit is never treated as zero." if has_profit is False else "Leads objective uses qualified-lead economics.") + (
            " Supply target_qualified_lead_cost_minor for directional scaling." if not target_qualified_lead_cost_minor else ""
        )
    elif profit is None:
        performance_factor = 1.0
        factor_note = "Profit fields missing on mature records; neutral factor 1.0 instead of zero-profit penalty."
    else:
        performance_factor = round(max(0.25, min(4.0, poas / target_poas)), 3) if sufficient and poas is not None else 1.0
        factor_note = "Factor derived from verified POAS vs target %.2f on deduplicated experiment_ids." % target_poas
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
            "qualified_leads": qualified_leads, "cost_per_qualified_lead_minor": cpl, "verified_outcomes": verified_outcomes,
        },
        "learning_basis": learning_basis, "factor_note": factor_note,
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
