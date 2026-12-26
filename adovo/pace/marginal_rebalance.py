"""Marginal verified-profit budget rebalancing with Mandate and maturity locks."""
from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional, Sequence

from ..schemas import SCHEMA_REBALANCE_PLAN, SUPPORTED_CHANNELS, assert_same_currency, make_id, require_minor_int, utc_now_iso
from ..store import PaceStore
from .mandate import load_mandate_for_planning
from .channel_catalog import normalize_channel


def _marginal_economics(points: Sequence[Mapping[str, Any]]) -> tuple[float, Optional[int]]:
    if len(points) < 2:
        return 0.0, None
    ordered = sorted(points, key=lambda p: int(p["spend_minor"]))
    first, last = ordered[-2], ordered[-1]
    ds = int(last["spend_minor"]) - int(first["spend_minor"])
    if ds <= 0:
        return 0.0, None
    dp = int(last["gross_profit_minor"]) - int(first["gross_profit_minor"])
    dc = int(last.get("new_customers") or 0) - int(first.get("new_customers") or 0)
    return round(dp / float(ds), 3), int(round(ds / float(dc))) if dc > 0 else None


def _net_unsettled_commitments(
    reservations: Sequence[Mapping[str, Any]],
    receipts: Sequence[Mapping[str, Any]],
) -> Dict[str, int]:
    """Count unsettled reservations once, and settled receipts once when not already in current_daily."""
    settled_res_ids = {str(r.get("reservation_id")) for r in receipts if r.get("reservation_id")}
    receipt_ids = set()
    settled_spend = 0
    for r in receipts:
        rid = str(r.get("receipt_id") or r.get("idempotency_key") or "")
        if rid and rid in receipt_ids:
            continue
        receipt_ids.add(rid)
        settled_spend += require_minor_int(int(r.get("spend_minor") or r.get("amount_minor") or 0), "receipt.spend_minor")
    reserved_total = 0
    seen_res = set()
    for r in reservations:
        key = str(r.get("reservation_id") or r.get("idempotency_key") or "")
        if key and key in seen_res:
            continue
        seen_res.add(key)
        if key and key in settled_res_ids:
            continue
        if str(r.get("status") or "OPEN").upper() in ("RELEASED", "CANCELLED", "SETTLED"):
            continue
        reserved_total += require_minor_int(int(r.get("amount_minor") or r.get("daily_budget_minor") or 0), "reservation.amount_minor")
    return {"active_reserved_minor": reserved_total, "settled_receipt_spend_minor": settled_spend}


def compute_marginal_rebalance(
    store: PaceStore,
    *,
    channel_performance: Sequence[Mapping[str, Any]],
    mandate_id: Optional[str] = None,
    reservations: Sequence[Mapping[str, Any]] = (),
    receipts: Sequence[Mapping[str, Any]] = (),
) -> Dict[str, Any]:
    mandate = load_mandate_for_planning(store, mandate_id)
    curr = assert_same_currency(
        [mandate["currency"]] + [str(c.get("currency") or mandate["currency"]) for c in channel_performance],
        "marginal_rebalance",
    )
    cap = int(mandate["budget_guards"]["daily_account_cap_minor"])
    step_pct = int(mandate["budget_guards"]["max_scale_step_pct"])
    min_poas = float(mandate["targets"]["min_poas_x100"]) / 100.0
    target_cac = int(mandate["targets"]["target_nc_cac_minor"])

    prepared: List[Dict[str, Any]] = []
    for item in channel_performance:
        ch = normalize_channel(str(item.get("channel") or ""))
        if ch not in SUPPORTED_CHANNELS:
            raise ValueError("unsupported channel %s" % ch)
        cur = require_minor_int(int(item.get("current_daily_minor") or 0), "current_daily_minor")
        points = list(item.get("marginal_points") or [])
        for p in points:
            require_minor_int(int(p.get("spend_minor") or 0), "marginal.spend_minor")
        m_poas, m_cac = _marginal_economics(points)
        mature = str(item.get("cohort_state") or ("MATURING" if item.get("maturing") else "MATURED")) == "MATURED"
        prepared.append({"channel": ch, "cur": cur, "m_poas": m_poas, "m_cac": m_cac, "mature": mature, "in_learning": bool(item.get("in_learning_phase"))})

    proposals: List[Dict[str, Any]] = []
    freed = 0
    winners: List[Dict[str, Any]] = []
    for r in prepared:
        cur = r["cur"]
        hold_reason = None
        if not r["mature"]:
            hold_reason = "Cohort is still maturing; no budget change."
        elif r["in_learning"]:
            hold_reason = "Channel is in learning phase; budget stays locked."
        elif not r["m_cac"] and r["m_poas"] == 0:
            hold_reason = "Insufficient marginal data points; hold and collect evidence."
        if hold_reason:
            proposals.append({
                "channel": r["channel"], "current_daily_minor": cur, "proposed_daily_minor": cur,
                "delta_minor": 0, "delta_pct": "0.0%", "verified_poas": r["m_poas"], "verified_nc_cac_minor": r["m_cac"],
                "action": "HOLD_MATURITY_OR_LEARNING" if (not r["mature"] or r["in_learning"]) else "HOLD_NEEDS_MARGINAL_DATA",
                "reason": hold_reason, "marginal_poas": r["m_poas"], "marginal_cpa_minor": r["m_cac"],
            })
            continue
        trim = r["m_poas"] < min_poas or (r["m_cac"] is not None and r["m_cac"] > target_cac * 1.25)
        if trim:
            cut = int(round(cur * step_pct / 100.0))
            new = max(0, cur - cut)
            freed += cur - new
            proposals.append({
                "channel": r["channel"], "current_daily_minor": cur, "proposed_daily_minor": new,
                "delta_minor": new - cur, "delta_pct": "-%.1f%%" % ((cur - new) * 100.0 / cur if cur else 0),
                "verified_poas": r["m_poas"], "verified_nc_cac_minor": r["m_cac"],
                "action": "TRIM_DECLINING_MARGINAL_PROFIT",
                "reason": "Marginal POAS %.2fx or marginal CPA exceeds Mandate floor; trim within %d%%." % (r["m_poas"], step_pct),
                "marginal_poas": r["m_poas"], "marginal_cpa_minor": r["m_cac"],
            })
        else:
            winners.append(r)

    headroom = max(0, cap - sum(r["cur"] for r in prepared))
    pool = freed + headroom
    eligible_weights = {w["channel"]: max(0.01, w["m_poas"]) for w in winners}
    weight_sum = sum(eligible_weights.values())
    for w in winners:
        cur = w["cur"]
        max_add = int(round(cur * step_pct / 100.0))
        share_add = int(round(pool * eligible_weights[w["channel"]] / weight_sum)) if weight_sum > 0 else 0
        add = min(max_add, share_add)
        new = min(cap, cur + add)
        actual_delta = new - cur
        proposals.append({
            "channel": w["channel"], "current_daily_minor": cur, "proposed_daily_minor": new,
            "delta_minor": actual_delta, "delta_pct": "+%.1f%%" % (actual_delta * 100.0 / cur if cur else 0),
            "verified_poas": w["m_poas"], "verified_nc_cac_minor": w["m_cac"],
            "action": "SCALE_POSITIVE_MARGINAL_PROFIT" if actual_delta > 0 else "HOLD_AT_MANDATE_CAP",
            "reason": "Scale follows marginal verified POAS %.2fx within %d%% step." % (w["m_poas"], step_pct),
            "marginal_poas": w["m_poas"], "marginal_cpa_minor": w["m_cac"],
        })

    proposals.sort(key=lambda p: p["channel"])
    # Enforce global account cap with deterministic proportional reductions if integer rounding overshoots.
    overflow = max(0, sum(p["proposed_daily_minor"] for p in proposals) - cap)
    for p in proposals:
        if overflow <= 0:
            break
        reducible = p["proposed_daily_minor"] - p["current_daily_minor"]
        if reducible > 0:
            cut = min(overflow, reducible)
            p["proposed_daily_minor"] -= cut
            p["delta_minor"] -= cut
            overflow -= cut
    current_total = sum(r["cur"] for r in prepared)
    extra = _net_unsettled_commitments(reservations, receipts)
    committed_total = current_total + extra["active_reserved_minor"]
    total = sum(p["proposed_daily_minor"] for p in proposals)
    overcommitment_gap = max(0, committed_total - cap)
    new_allowance = max(0, cap - committed_total)
    overcommitted = overcommitment_gap > 0
    status = "OVERCOMMITTED_REQUIRES_REVIEW" if overcommitted else "PENDING_HUMAN_APPROVAL"
    rebalance_id = make_id("rbl")
    doc = {
        "schema": SCHEMA_REBALANCE_PLAN, "rebalance_id": rebalance_id, "mandate_id": mandate["mandate_id"],
        "currency": curr, "status": status, "method": "marginal_verified_profit",
        "current_total_daily_minor": current_total, "proposed_total_daily_minor": total,
        "daily_account_cap_minor": cap, "proposals": proposals, "created_at": utc_now_iso(),
        "preexisting_overcommitment": overcommitted,
        "overcommitment_gap_minor": overcommitment_gap,
        "committed_total_including_reservations_minor": committed_total,
        "new_commitment_allowance_minor": 0 if overcommitted else new_allowance,
        "active_reserved_minor": extra["active_reserved_minor"],
        "settled_receipt_spend_minor": extra["settled_receipt_spend_minor"],
        "reservation_policy": "Unsettled reservations counted once and released upon matching receipt; receipts deduplicated by receipt_id.",
        "approval_blocked_reason": ("Pre-existing commitments exceed daily mandate cap by %d minor units; freeze new commitments and require explicit trim review." % overcommitment_gap) if overcommitted else "",
    }
    store.save_artifact("exports", rebalance_id, doc)
    store.append_event("rebalance.marginal_proposed", {"rebalance_id": rebalance_id, "proposed_total_daily_minor": total})
    return doc


def review_rebalance_ir(plan: Mapping[str, Any], *, backend: Optional[str] = None,
                        binary: Optional[str] = None) -> Dict[str, Any]:
    from .rust_ir import call_ir
    return call_ir("review_rebalance_ir", (plan,), {}, _review_rebalance_ir_python,
                   backend=backend, binary=binary)


def _review_rebalance_ir_python(plan: Mapping[str, Any]) -> Dict[str, Any]:
    """Pure JSON IR review of a rebalance plan; no store, clock, or write access."""
    errors: List[str] = []
    if not isinstance(plan, Mapping):
        return {"verdict": "FAIL", "errors": ["plan_not_object"]}
    if plan.get("schema") != SCHEMA_REBALANCE_PLAN:
        errors.append("schema_mismatch")
    if plan.get("status") != "PENDING_HUMAN_APPROVAL":
        errors.append("status_not_pending_human_approval")
    try:
        curr = assert_same_currency([plan.get("currency")], "rebalance_ir")
    except ValueError:
        curr = ""
        errors.append("invalid_currency")
    cap = plan.get("daily_account_cap_minor")
    if isinstance(cap, bool) or not isinstance(cap, int) or cap < 0:
        errors.append("invalid_daily_account_cap_minor")
        cap = 0
    proposed_total = plan.get("proposed_total_daily_minor")
    if isinstance(proposed_total, bool) or not isinstance(proposed_total, int) or proposed_total < 0:
        errors.append("invalid_proposed_total_daily_minor")
        proposed_total = -1
    proposals = plan.get("proposals")
    if not isinstance(proposals, list) or not proposals:
        errors.append("proposals_missing_or_empty")
        proposals = []
    seen_channels = set()
    for idx, p in enumerate(proposals):
        if not isinstance(p, Mapping):
            errors.append("proposal_%d_not_object" % idx)
            continue
        ch = str(p.get("channel") or "")
        if not ch or ch in seen_channels:
            errors.append("proposal_%d_channel_invalid_or_duplicate" % idx)
        seen_channels.add(ch)
        cur = p.get("current_daily_minor")
        new = p.get("proposed_daily_minor")
        delta = p.get("delta_minor")
        for name, val in (("current_daily_minor", cur), ("proposed_daily_minor", new)):
            if isinstance(val, bool) or not isinstance(val, int) or val < 0:
                errors.append("proposal_%d_invalid_%s" % (idx, name))
        if isinstance(delta, bool) or not isinstance(delta, int):
            errors.append("proposal_%d_invalid_delta_minor" % idx)
        elif isinstance(cur, int) and isinstance(new, int) and not isinstance(cur, bool) and not isinstance(new, bool) and delta != new - cur:
            errors.append("proposal_%d_delta_mismatch" % idx)
    valid_values = [p["proposed_daily_minor"] for p in proposals if isinstance(p, Mapping) and isinstance(p.get("proposed_daily_minor"), int) and not isinstance(p.get("proposed_daily_minor"), bool)]
    if len(valid_values) == len(proposals) and proposals and sum(valid_values) != proposed_total:
        errors.append("proposed_total_mismatch")
    if proposed_total >= 0 and isinstance(cap, int) and proposed_total > cap:
        errors.append("exceeds_daily_account_cap_minor")
    if curr and "cross_currency" in plan and plan["cross_currency"]:
        errors.append("cross_currency_forbidden")
    return {"verdict": "PASS" if not errors else "FAIL", "errors": sorted(set(errors))}
