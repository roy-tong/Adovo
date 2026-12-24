"""Pre-registered incrementality designs with contamination and maturity gates."""
from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping, Sequence

from ..schemas import make_id, require_minor_int, utc_now_iso
from ..store import PaceStore
from .channel_catalog import normalize_channel


def create_incrementality_design(
    store: PaceStore,
    *,
    name: str,
    channel: str,
    mode: str,
    currency: str,
    hypothesis: str,
    treatment_units: Sequence[str],
    holdout_units: Sequence[str],
    cogs_bps: int,
    min_observation_days: int = 14,
    conversion_lag_days: int = 7,
    max_contamination_rate: float = 0.05,
    alpha: float = 0.05,
) -> Dict[str, Any]:
    if mode not in ("geo", "audience", "time"):
        raise ValueError("mode must be geo, audience or time")
    if len(set(treatment_units)) < 2 or len(set(holdout_units)) < 2:
        raise ValueError("each group needs at least two independent units")
    if set(treatment_units) & set(holdout_units):
        raise ValueError("treatment and holdout units must be disjoint")
    if not 0 <= cogs_bps <= 9500 or not 0 < max_contamination_rate < 1 or not 0 < alpha < 0.2:
        raise ValueError("invalid cogs, contamination or alpha parameter")
    doc = {
        "schema": "adovo.incrementality-design/1", "design_id": make_id("idn"),
        "name": name.strip(), "channel": normalize_channel(channel), "mode": mode, "currency": currency.upper(),
        "hypothesis": hypothesis.strip(), "treatment_units": sorted(set(treatment_units)), "holdout_units": sorted(set(holdout_units)),
        "cogs_bps": int(cogs_bps), "min_observation_days": int(min_observation_days), "conversion_lag_days": int(conversion_lag_days),
        "max_contamination_rate": float(max_contamination_rate), "alpha": float(alpha), "created_at": utc_now_iso(),
    }
    store.save_artifact("exports", doc["design_id"], doc)
    store.append_event("incrementality_design.registered", {"design_id": doc["design_id"], "mode": mode})
    return doc


def _mean_var(values: Sequence[float]) -> tuple[float, float]:
    mean = sum(values) / float(len(values))
    var = sum((v - mean) ** 2 for v in values) / float(max(1, len(values) - 1))
    return mean, var


def evaluate_incrementality_design(
    store: PaceStore,
    *,
    design_id: str,
    observations: Sequence[Mapping[str, Any]],
    incremental_ad_spend_minor: int,
    observation_days: int,
    as_of_date: str,
) -> Dict[str, Any]:
    design = store.load_artifact("exports", design_id)
    spend = require_minor_int(incremental_ad_spend_minor, "incremental_ad_spend_minor")
    if spend <= 0:
        raise ValueError("incremental_ad_spend_minor must be positive")
    by_unit = {str(r["unit_id"]): r for r in observations}
    expected_units = set(design["treatment_units"]) | set(design["holdout_units"])
    missing = sorted(expected_units - set(by_unit))
    contaminated = sum(1 for u in expected_units if by_unit.get(u, {}).get("contaminated"))
    contamination_rate = contaminated / float(len(expected_units))
    as_of = datetime.fromisoformat(as_of_date.replace("Z", "+00:00"))
    as_of = as_of.replace(tzinfo=timezone.utc) if as_of.tzinfo is None else as_of.astimezone(timezone.utc)
    latest_end = max((datetime.fromisoformat(str(by_unit[u].get("ended_at") or as_of.isoformat()).replace("Z", "+00:00")) for u in expected_units if u in by_unit), default=as_of)
    latest_end = latest_end.replace(tzinfo=timezone.utc) if latest_end.tzinfo is None else latest_end.astimezone(timezone.utc)
    lag_complete = (as_of - latest_end).total_seconds() >= design["conversion_lag_days"] * 86400

    reasons = []
    if missing:
        reasons.append("missing observations: %s" % ", ".join(missing))
    if observation_days < design["min_observation_days"]:
        reasons.append("observation period is shorter than pre-registered minimum")
    if contamination_rate > design["max_contamination_rate"]:
        reasons.append("holdout contamination exceeds pre-registered maximum")
    if not lag_complete:
        reasons.append("conversion lag window has not matured")
    if reasons:
        return {
            "schema": "adovo.incrementality-evaluation/1", "design_id": design_id,
            "verdict": "UNPROVEN", "decision_state": "MATURING" if not lag_complete else "BLOCKED_DESIGN",
            "reasons": reasons, "contamination_rate": round(contamination_rate, 4),
        }

    def deltas(group_key: str) -> List[float]:
        out = []
        for unit in design[group_key]:
            row = by_unit[unit]
            pre = require_minor_int(int(row["pre_net_revenue_minor"]), "pre_net_revenue_minor")
            post = require_minor_int(int(row["post_net_revenue_minor"]), "post_net_revenue_minor")
            out.append(float(post - pre))
        return out

    t = deltas("treatment_units")
    h = deltas("holdout_units")
    mean_t, var_t = _mean_var(t)
    mean_h, var_h = _mean_var(h)
    se = math.sqrt(var_t / len(t) + var_h / len(h))
    did_unit = mean_t - mean_h
    incr_rev = int(round(did_unit * len(t)))
    se_total = se * len(t)
    ci_low = int(round(incr_rev - 1.96 * se_total))
    ci_high = int(round(incr_rev + 1.96 * se_total))
    z = did_unit / se if se > 0 else (10.0 if incr_rev > 0 else (-10.0 if incr_rev < 0 else 0.0))
    p = math.erfc(abs(z) / math.sqrt(2.0))
    margin_ratio = 1.0 - design["cogs_bps"] / 10000.0
    incr_profit = int(round(incr_rev * margin_ratio))
    iroas = round(incr_rev / float(spend), 3)
    ipoas = round(incr_profit / float(spend), 3)
    significant = p <= design["alpha"]
    if significant and ipoas >= 1.0 and incr_rev > 0:
        verdict = "PASS"
    elif significant and incr_rev <= 0:
        verdict = "FAIL"
    else:
        verdict = "UNPROVEN"
    doc = {
        "schema": "adovo.incrementality-evaluation/1", "design_id": design_id, "channel": design["channel"],
        "verdict": verdict, "decision_state": "MATURED", "currency": design["currency"],
        "metrics": {
            "incremental_revenue_minor": incr_rev, "incremental_profit_minor": incr_profit,
            "ci95_low_minor": ci_low, "ci95_high_minor": ci_high, "p_value": round(p, 6),
            "iroas": iroas, "ipoas": ipoas, "contamination_rate": round(contamination_rate, 4),
        },
        "stopping_guidance": "Scale only if POAS/NC-CAC thresholds also clear after the maturation window.",
        "created_at": utc_now_iso(),
    }
    store.save_artifact("exports", make_id("iev"), doc)
    return doc
