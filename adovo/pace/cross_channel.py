"""Cross-Channel Budget Rebalancer across every registered planning channel."""
from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional, Sequence

from ..schemas import (
    SCHEMA_REBALANCE_PLAN,
    SUPPORTED_CHANNELS,
    assert_same_currency,
    make_id,
    require_minor_int,
    utc_now_iso,
)
from ..store import PaceStore
from .channel_catalog import normalize_channel
from .mandate import authorize_mutation_mandate, load_mandate_for_planning, require_active_signed_mandate
from .rbac_approval import require_role_approval


def compute_cross_channel_rebalance(
    store: PaceStore,
    *,
    channel_performance: Sequence[Mapping[str, Any]],
    mandate_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Shift daily budget from low-POAS channels to high-POAS channels within Mandate cap & learning-phase step limit."""
    mandate = load_mandate_for_planning(store, mandate_id)
    curr = assert_same_currency(
        [mandate["currency"]] + [str(c.get("currency") or mandate["currency"]) for c in channel_performance],
        "cross_channel_rebalance",
    )
    daily_cap = int(mandate["budget_guards"]["daily_account_cap_minor"])
    max_step_pct = int(mandate["budget_guards"]["max_scale_step_pct"])
    min_poas = float(mandate["targets"]["min_poas_x100"]) / 100.0
    target_cac = int(mandate["targets"]["target_nc_cac_minor"])

    rows: List[Dict[str, Any]] = []
    for item in channel_performance:
        ch = normalize_channel(str(item.get("channel") or ""))
        if ch not in SUPPORTED_CHANNELS:
            raise ValueError("unsupported channel %r" % ch)
        cur_daily = require_minor_int(int(item.get("current_daily_minor") or 0), "current_daily_minor")
        spend = require_minor_int(int(item.get("period_spend_minor") or 0), "period_spend_minor")
        profit = require_minor_int(int(item.get("period_gross_profit_minor") or 0), "period_gross_profit_minor", allow_negative=True)
        new_cust = int(item.get("period_new_customers") or 0)
        in_learning = bool(item.get("in_learning_phase", False))
        poas = round(profit / float(spend), 3) if spend > 0 else 0.0
        cac = int(round(spend / float(new_cust))) if new_cust > 0 and spend > 0 else None

        rows.append(
            {
                "channel": ch,
                "current_daily_minor": cur_daily,
                "in_learning_phase": in_learning,
                "verified_poas": poas,
                "verified_nc_cac_minor": cac,
            }
        )

    total_current_daily = sum(r["current_daily_minor"] for r in rows)
    freed_pool = 0
    proposals: List[Dict[str, Any]] = []
    winners: List[Dict[str, Any]] = []

    for r in rows:
        cur = r["current_daily_minor"]
        poas = r["verified_poas"]
        cac = r["verified_nc_cac_minor"]
        if poas < min_poas or (cac is not None and cac > int(target_cac * 1.25)):
            cut = int(round(cur * (max_step_pct / 100.0)))
            proposed = max(0, cur - cut)
            freed_pool += cur - proposed
            proposals.append(
                {
                    "channel": r["channel"],
                    "current_daily_minor": cur,
                    "proposed_daily_minor": proposed,
                    "delta_minor": proposed - cur,
                    "delta_pct": "-%.1f%%" % (((cur - proposed) * 100.0 / cur) if cur > 0 else 0.0),
                    "verified_poas": poas,
                    "verified_nc_cac_minor": cac,
                    "action": "TRIM_BLEEDING_CHANNEL",
                    "reason": "Verified POAS %.2fx below Mandate floor %.2fx; trim within %d%% safe step." % (poas, min_poas, max_step_pct),
                }
            )
        else:
            winners.append(r)

    # Distribute freed budget (plus spare headroom under daily_cap) to non-learning winners, capped by max_scale_step_pct
    headroom = max(0, daily_cap - total_current_daily)
    available_to_allocate = freed_pool + headroom
    total_winner_poas = sum(max(0.01, w["verified_poas"]) for w in winners if not w["in_learning_phase"])

    for w in winners:
        cur = w["current_daily_minor"]
        if w["in_learning_phase"]:
            proposals.append(
                {
                    "channel": w["channel"],
                    "current_daily_minor": cur,
                    "proposed_daily_minor": cur,
                    "delta_minor": 0,
                    "delta_pct": "0.0%",
                    "verified_poas": w["verified_poas"],
                    "verified_nc_cac_minor": w["verified_nc_cac_minor"],
                    "action": "HOLD_LEARNING_PHASE",
                    "reason": "Channel clears POAS (%.2fx) but is in learning phase; freeze budget to avoid reset." % w["verified_poas"],
                }
            )
            continue
        max_add = int(round(cur * (max_step_pct / 100.0)))
        share = (max(0.01, w["verified_poas"]) / total_winner_poas) if total_winner_poas > 0 else 0.0
        desired_add = min(max_add, int(round(available_to_allocate * share)))
        proposed = cur + desired_add
        proposals.append(
            {
                "channel": w["channel"],
                "current_daily_minor": cur,
                "proposed_daily_minor": proposed,
                "delta_minor": desired_add,
                "delta_pct": "+%.1f%%" % ((desired_add * 100.0 / cur) if cur > 0 else 0.0),
                "verified_poas": w["verified_poas"],
                "verified_nc_cac_minor": w["verified_nc_cac_minor"],
                "action": "SCALE_PROFITABLE_CHANNEL" if desired_add > 0 else "HOLD_AT_CAP",
                "reason": "Verified POAS %.2fx exceeds floor %.2fx; scale within %d%% learning-safe step." % (w["verified_poas"], min_poas, max_step_pct),
            }
        )

    proposed_total = sum(p["proposed_daily_minor"] for p in proposals)
    rebalance_id = make_id("rbl")
    doc = {
        "schema": SCHEMA_REBALANCE_PLAN,
        "rebalance_id": rebalance_id,
        "mandate_id": mandate["mandate_id"],
        "currency": curr,
        "status": "PENDING_HUMAN_APPROVAL",
        "current_total_daily_minor": total_current_daily,
        "proposed_total_daily_minor": proposed_total,
        "daily_account_cap_minor": daily_cap,
        "proposals": sorted(proposals, key=lambda x: x["channel"]),
        "created_at": utc_now_iso(),
    }
    store.save_artifact("exports", rebalance_id, doc)
    store.append_event("rebalance.proposed", {"rebalance_id": rebalance_id, "proposed_total_daily_minor": proposed_total})
    return doc


def apply_approved_rebalance(
    store: PaceStore,
    *,
    rebalance_id: str,
    approval_id: str,
    channel_adapters: Optional[Mapping[str, Any]] = None,
    channel_remote_ids: Optional[Mapping[str, str]] = None,
) -> Dict[str, Any]:
    """Execute a rebalance plan only with verified independent Mandate and RBAC approval."""
    doc = store.load_artifact("exports", rebalance_id)
    adapters = channel_adapters or {}
    any_live_adapter = any(getattr(a, "execution_mode", "simulation") == "live_api" for a in adapters.values())
    authorize_mutation_mandate(
        store, adapter=next(iter(adapters.values()), None), live_api=any_live_adapter,
        mandate_id=doc.get("mandate_id"), action="apply_rebalance", consume_use=False,
    )
    if doc.get("status") != "PENDING_HUMAN_APPROVAL":
        raise PermissionError("rebalance %s is in status %r, cannot re-apply" % (rebalance_id, doc.get("status")))
    if int(doc["proposed_total_daily_minor"]) > int(doc["daily_account_cap_minor"]):
        raise PermissionError("proposed total exceeds Mandate daily_account_cap_minor")

    approval = require_role_approval(
        store,
        approval_id=approval_id,
        expected_action="approve_rebalance",
        expected_target_ids=(rebalance_id,),
    )
    remotes = channel_remote_ids or {}
    applied_changes: List[Dict[str, Any]] = []
    for prop in doc.get("proposals") or []:
        ch = prop["channel"]
        target_budget = int(prop["proposed_daily_minor"])
        if int(prop["delta_minor"]) == 0:
            applied_changes.append({"channel": ch, "status": "UNCHANGED", "daily_budget_minor": target_budget})
            continue
        if ch in adapters and ch in remotes:
            authorize_mutation_mandate(
                store,
                adapter=adapters[ch],
                mandate_id=doc.get("mandate_id"),
                action="adjust_budget",
                channel=ch,
                amount_minor=target_budget,
                consume_use=False,
            )
            try:
                rb = adapters[ch].update_budget(remotes[ch], target_budget)
            except Exception as exc:
                applied_changes.append({
                    "channel": ch, "remote_id": remotes[ch], "status": "WRITE_OUTCOME_UNKNOWN",
                    "daily_budget_minor": target_budget, "error": str(exc),
                    "next_step": "Reconcile remote budget readback before any manual retry; never blind-retry writes.",
                })
                continue
            applied_changes.append(
                {"channel": ch, "remote_id": remotes[ch], "status": "APPLIED_REMOTE", "daily_budget_minor": target_budget, "readback": rb}
            )
        else:
            applied_changes.append(
                {"channel": ch, "status": "APPROVED_FOR_MANUAL_EXECUTION", "daily_budget_minor": target_budget}
            )

    unknown_writes = [c for c in applied_changes if c.get("status") == "WRITE_OUTCOME_UNKNOWN"]
    doc["status"] = "NEEDS_RECONCILIATION" if unknown_writes else "APPLIED"
    doc["approval_id"] = approval["approval_id"]
    doc["approved_by"] = approval["actor"]
    doc["applied_changes"] = applied_changes
    doc["applied_at"] = utc_now_iso()
    store.save_artifact("exports", rebalance_id, doc)
    store.append_event(
        "rebalance.applied",
        {"rebalance_id": rebalance_id, "approval_id": approval["approval_id"], "changes": len(applied_changes)},
        actor=approval["actor"],
    )
    return doc
