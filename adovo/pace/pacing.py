"""Deterministic campaign budget pacing, exact-integer Hamilton allocation, and anti-fragmentation rollover."""
from __future__ import annotations

import math
from datetime import date, timedelta
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from ..schemas import (
    SCHEMA_PACING_PLAN,
    canonical_sha256,
    make_id,
    require_currency,
    require_minor_int,
    utc_now_iso,
)
from ..verdicts import aggregate_checks
from .channel_catalog import normalize_channel

PACING_SHAPES = ("flat", "ramp", "bell")
SHAPE_DESCRIPTIONS: Dict[str, str] = {
    "flat": "Even daily budget across the entire test window to establish a clean baseline.",
    "ramp": "Start conservatively and scale progressively; checks learning-phase 20% step ceilings.",
    "bell": "Build up, peak around a launch or promotion window, then taper down.",
}
DEFAULT_MIN_OUTCOMES_PER_CHANNEL = 3
DEFAULT_LEARNING_STEP_LIMIT_PCT = 20.0
_WEIGHT_SCALE = 10000


def compute_curve_weights(days: int, shape: str) -> List[int]:
    """Return strictly positive integer daily pacing weights for ``flat``, ``ramp``, or ``bell``."""
    if isinstance(days, bool) or not isinstance(days, int) or not 1 <= days <= 90:
        raise ValueError("days must be an integer between 1 and 90")
    normalized = (shape or "flat").strip().lower()
    if normalized not in PACING_SHAPES:
        raise ValueError("shape must be one of %s" % ", ".join(PACING_SHAPES))
    if days == 1:
        return [_WEIGHT_SCALE]
    weights: List[int] = []
    for i in range(days):
        if normalized == "flat":
            w = _WEIGHT_SCALE
        elif normalized == "ramp":
            # Exact integer ramp from 5500 to 14500 (smooth progression without float drift)
            w = 5500 + (9000 * i) // (days - 1)
        else:
            x = i / float(days - 1)
            w = max(1000, int(round((math.exp(-(((x - 0.5) / 0.24) ** 2) / 2.0) + 0.15) * _WEIGHT_SCALE)))
        weights.append(w)
    return weights


def hamilton_allocate_integer(
    total_minor: int,
    weighted: Sequence[Tuple[str, int]],
) -> Dict[str, int]:
    """Allocate `total_minor` across keys using exact-integer Hamilton largest remainder (`divmod` only).

    Zero floating-point money drift: `sum(result.values()) == total_minor` always holds.
    """
    total = require_minor_int(total_minor, "total_minor")
    if not weighted:
        return {}
    cleaned: List[Tuple[int, str, int]] = []
    weight_sum = 0
    for idx, (key, raw_w) in enumerate(weighted):
        if isinstance(raw_w, bool) or not isinstance(raw_w, int) or raw_w < 0:
            raise ValueError("weight for %r must be a non-negative integer (got %r)" % (key, raw_w))
        cleaned.append((idx, str(key), raw_w))
        weight_sum += raw_w
    if weight_sum <= 0:
        raise ValueError("weights must sum to a positive integer")

    allocated: Dict[str, int] = {}
    remainders: List[Tuple[int, int, int, str]] = []
    base_sum = 0
    for idx, key, weight in cleaned:
        quot, rem = divmod(total * weight, weight_sum)
        allocated[key] = quot
        base_sum += quot
        remainders.append((rem, weight, -idx, key))

    leftover = total - base_sum
    remainders.sort(reverse=True)
    for _rem, _weight, _neg_idx, key in remainders[:leftover]:
        allocated[key] += 1
    return allocated


def hamilton_allocate_int(total_minor: int, weights: Sequence[float | int]) -> List[int]:
    """Exact largest-remainder (Hamilton) integer apportionment with zero rounding drift."""
    total = require_minor_int(total_minor, "total_minor")
    if not weights:
        raise ValueError("weights must be non-empty")
    int_weights: List[int] = []
    for w in weights:
        if isinstance(w, bool):
            raise ValueError("weights cannot be boolean")
        if isinstance(w, int):
            if w < 0:
                raise ValueError("weights must be non-negative")
            int_weights.append(w)
        else:
            fw = float(w)
            if fw < 0.0:
                raise ValueError("weights must be non-negative")
            int_weights.append(int(round(fw * _WEIGHT_SCALE)))
    weight_sum = sum(int_weights)
    if weight_sum <= 0:
        raise ValueError("weights must sum to a positive number")

    floors: List[int] = []
    remainders: List[Tuple[int, int, int, int]] = []
    for idx, w in enumerate(int_weights):
        quot, rem = divmod(total * w, weight_sum)
        floors.append(quot)
        remainders.append((rem, w, -idx, idx))

    leftover = total - sum(floors)
    remainders.sort(reverse=True)
    for k in range(leftover):
        floors[remainders[k][3]] += 1
    return floors


def _rough_estimate(value: float) -> int:
    q = max(0, int(round(value)))
    if q < 15:
        return q
    if q < 50:
        return int(round(q / 5.0)) * 5
    if q < 200:
        return int(round(q / 10.0)) * 10
    if q < 1000:
        return int(round(q / 25.0)) * 25
    return int(round(q / 50.0)) * 50


def _recommend_learning_safe_days(
    channel_allocations: Mapping[str, int],
    shape: str,
    start_days: int,
    limit_pct: float,
) -> Optional[int]:
    """Find smallest duration in (start_days, 90] whose max day-over-day step stays within limit_pct."""
    for cand in range(max(2, start_days + 1), 91):
        w = compute_curve_weights(cand, shape)
        per_ch = {ch: hamilton_allocate_int(tot, w) for ch, tot in channel_allocations.items()}
        totals = [sum(per_ch[ch][i] for ch in channel_allocations) for i in range(cand)]
        over = False
        for i in range(1, cand):
            prev = totals[i - 1]
            if prev > 0 and ((totals[i] - prev) * 100.0 / float(prev)) > limit_pct:
                over = True
                break
        if not over:
            return cand
    return None


def build_pacing_plan(
    *,
    total_budget_minor: int,
    currency: str,
    days: int,
    shape: str = "bell",
    primary_channel: str = "meta",
    secondary_channels: Optional[Sequence[Mapping[str, Any]]] = None,
    secondary_goals: Optional[Sequence[Mapping[str, Any]]] = None,
    target_nc_cac_minor: Optional[int] = None,
    min_outcomes_per_channel: int = DEFAULT_MIN_OUTCOMES_PER_CHANNEL,
    primary_min_budget_minor: Optional[int] = None,
    learning_step_limit_pct: float = DEFAULT_LEARNING_STEP_LIMIT_PCT,
    readiness_score: Optional[int] = None,
    start_date: Optional[str] = None,
) -> Dict[str, Any]:
    """Build a deterministic integer-minor pacing schedule with anti-fragmentation rollover and honest forecast separation."""
    total = require_minor_int(total_budget_minor, "total_budget_minor")
    if total <= 0:
        raise ValueError("total_budget_minor must be positive")
    curr = require_currency(currency)
    primary = normalize_channel(primary_channel)
    normalized_shape = (shape or "bell").strip().lower()
    weights = compute_curve_weights(days, normalized_shape)

    target_cac: Optional[int] = None
    if target_nc_cac_minor is not None:
        target_cac = require_minor_int(target_nc_cac_minor, "target_nc_cac_minor")
        if target_cac <= 0:
            raise ValueError("target_nc_cac_minor must be positive when provided")

    if isinstance(min_outcomes_per_channel, bool) or not isinstance(min_outcomes_per_channel, int) or min_outcomes_per_channel < 1:
        raise ValueError("min_outcomes_per_channel must be an integer >= 1")

    default_min_channel_budget = (target_cac * min_outcomes_per_channel) if target_cac else 0
    primary_floor = (
        require_minor_int(primary_min_budget_minor, "primary_min_budget_minor")
        if primary_min_budget_minor is not None
        else default_min_channel_budget
    )

    # Multi-channel / multi-goal allocation with deterministic minimum-threshold rollover back to primary.
    channel_allocations: Dict[str, int] = {}
    rollovers: List[Dict[str, Any]] = []
    remaining_for_primary = total
    seen_targets = {primary}
    total_secondary_bps = 0

    raw_secondaries: List[Mapping[str, Any]] = list(secondary_channels or ())
    if not raw_secondaries and secondary_goals:
        raw_secondaries = list(secondary_goals)

    for item in raw_secondaries:
        raw_name = str(item.get("channel") or item.get("goal") or "").strip()
        if not raw_name:
            continue
        ch = normalize_channel(raw_name) if item.get("channel") else raw_name.lower()
        if ch in seen_targets:
            continue
        seen_targets.add(ch)
        share_pct = float(item.get("share_pct") or 0.0)
        if share_pct <= 0.0:
            continue
        share_bps = int(round(share_pct * 100))
        total_secondary_bps += share_bps
        if total_secondary_bps > 8000:
            raise ValueError("secondary shares cannot exceed 80%% of total budget")
        allocated = (total * share_bps) // 10000
        raw_floor = item.get("min_budget_minor", item.get("min_threshold_minor"))
        floor_minor = (
            require_minor_int(int(raw_floor), "secondary.min_budget_minor")
            if raw_floor is not None
            else default_min_channel_budget
        )
        if allocated <= 0 or (floor_minor > 0 and allocated < floor_minor):
            rollovers.append({
                "from_channel": ch,
                "to_channel": primary,
                "requested_share_pct": round(share_pct, 2),
                "attempted_minor": allocated,
                "required_min_minor": floor_minor,
                "reason": "below_minimum_sample_threshold_rolled_to_primary",
            })
        else:
            channel_allocations[ch] = allocated
            remaining_for_primary -= allocated

    channel_allocations = {primary: remaining_for_primary, **channel_allocations}

    # Exact Hamilton daily schedule per active channel; daily totals are exact sum across channels
    # so per-day channel breakdown and total budget both satisfy zero-cent drift simultaneously.
    per_channel_daily = {
        ch: hamilton_allocate_int(ch_total, weights)
        for ch, ch_total in channel_allocations.items()
    }
    daily_totals = [
        sum(per_channel_daily[ch][idx] for ch in channel_allocations)
        for idx in range(days)
    ]

    start = date.fromisoformat(start_date) if start_date else (date.today() + timedelta(days=1))
    schedule: List[Dict[str, Any]] = []
    learning_lock_warnings: List[Dict[str, Any]] = []
    max_step_increase_pct = 0.0
    cumulative = 0

    for idx, day_minor in enumerate(daily_totals):
        cumulative += day_minor
        step_delta_pct: Optional[float] = None
        exceeds_lock = False
        if idx > 0 and daily_totals[idx - 1] > 0:
            step_delta_pct = round(((day_minor - daily_totals[idx - 1]) / float(daily_totals[idx - 1])) * 100.0, 2)
            if step_delta_pct > max_step_increase_pct:
                max_step_increase_pct = step_delta_pct
            if step_delta_pct > float(learning_step_limit_pct):
                exceeds_lock = True
                learning_lock_warnings.append({
                    "day_index": idx + 1,
                    "date": (start + timedelta(days=idx)).isoformat(),
                    "prev_minor": daily_totals[idx - 1],
                    "next_minor": day_minor,
                    "step_increase_pct": step_delta_pct,
                    "limit_pct": float(learning_step_limit_pct),
                })
        schedule.append({
            "day_index": idx + 1,
            "date": (start + timedelta(days=idx)).isoformat(),
            "committed_spend_minor": day_minor,
            "cumulative_spend_minor": cumulative,
            "weight": round(weights[idx] / float(_WEIGHT_SCALE), 4),
            "step_delta_pct": step_delta_pct,
            "exceeds_learning_lock": exceeds_lock,
            "channel_spend_minor": {ch: per_channel_daily[ch][idx] for ch in channel_allocations},
        })

    # Honest, coarsely rounded forecast range strictly separated from committed spend.
    readiness_factor = 1.0
    readiness_gate: Dict[str, Any] = {
        "score": readiness_score,
        "threshold": 75,
        "status": "NOT_PROVIDED",
        "pre_launch_warning": False,
        "warning": None,
    }
    if readiness_score is not None:
        if isinstance(readiness_score, bool) or not isinstance(readiness_score, int) or not 0 <= readiness_score <= 100:
            raise ValueError("readiness_score must be an integer between 0 and 100")
        readiness_factor = max(0.55, min(1.15, readiness_score / 85.0))
        if readiness_score >= 75:
            readiness_gate["status"] = "READY"
        else:
            readiness_gate["status"] = "NEEDS_FIX_BEFORE_SPEND"
            readiness_gate["pre_launch_warning"] = True
            readiness_gate["warning"] = (
                "投放前警告：体检得分 %d/100 低于 75 分门槛，建议先修复追踪/断货/承接页标红项再开投。"
                % readiness_score
            )

    estimated_outcomes: Optional[Dict[str, Any]] = None
    if target_cac:
        base_outcomes = (total / float(target_cac)) * readiness_factor
        low_rough = _rough_estimate(base_outcomes * 0.75)
        high_rough = max(low_rough, _rough_estimate(base_outcomes * 1.25))
        estimated_outcomes = {
            "metric": "verified_new_customer_outcomes",
            "target_nc_cac_minor": target_cac,
            "approx_low": low_rough,
            "approx_high": high_rough,
            "display_range": "≈ %d–%d" % (low_rough, high_rough),
            "not_a_platform_guarantee": True,
            "framing_note": "图表仅绘制确定性整数支出；预测转化故意粗取整并标 ≈，仅作规划参考，非平台承诺。",
        }

    insufficient_primary = primary_floor > 0 and channel_allocations[primary] < primary_floor
    gaps = 0
    if readiness_gate["status"] == "NEEDS_FIX_BEFORE_SPEND":
        gaps += 1
    if learning_lock_warnings:
        gaps += 1
    if rollovers:
        gaps += 1

    verdict = aggregate_checks(blocked=1 if insufficient_primary else 0, warnings=gaps)
    status = "BLOCKED_INSUFFICIENT_BUDGET" if insufficient_primary else ("READY_WITH_GAPS" if gaps else "READY")
    safe_days: Optional[int] = days if not learning_lock_warnings else _recommend_learning_safe_days(
        channel_allocations, normalized_shape, days, float(learning_step_limit_pct)
    )

    core = {
        "currency": curr,
        "total_budget_minor": total,
        "days": days,
        "shape": normalized_shape,
        "primary_channel": primary,
        "channel_allocations_minor": channel_allocations,
        "daily_totals_minor": daily_totals,
    }
    return {
        "schema": SCHEMA_PACING_PLAN,
        "pacing_id": make_id("pac"),
        "status": status,
        "verdict": verdict,
        "currency": curr,
        "committed_budget_minor": total,
        "average_daily_minor": total // days,
        "days": days,
        "shape": normalized_shape,
        "shape_description": SHAPE_DESCRIPTIONS[normalized_shape],
        "start_date": start.isoformat(),
        "end_date": (start + timedelta(days=days - 1)).isoformat(),
        "primary_channel": primary,
        "primary_min_budget_minor": primary_floor,
        "channel_allocations_minor": channel_allocations,
        "rollovers": rollovers,
        "learning_step_limit_pct": float(learning_step_limit_pct),
        "max_step_increase_pct": max_step_increase_pct,
        "learning_lock_warnings": learning_lock_warnings,
        "recommended_min_days_for_learning_lock": safe_days,
        "learning_safe_alternative_shape": "flat",
        "readiness_gate": readiness_gate,
        "chart_contract": {
            "plots_deterministic_spend_only": True,
            "projected_outcomes_plotted": False,
        },
        "estimated_outcomes": estimated_outcomes,
        "schedule": schedule,
        "exact_sum_verified": sum(daily_totals) == total and cumulative == total,
        "plan_fingerprint": canonical_sha256(core),
        "created_at": utc_now_iso(),
    }
