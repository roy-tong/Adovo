"""Geo-Holdout / Geo-Lift Incrementality Engine (adovo.geo-lift/1): Difference-in-Differences true iROAS/iPOAS."""
from __future__ import annotations

import itertools
import math
from typing import Any, Dict, List, Mapping, Optional, Sequence

from ..schemas import SCHEMA_GEO_LIFT, make_id, require_currency, require_minor_int, utc_now_iso
from ..store import PaceStore


def _mean_and_var(values: Sequence[float]) -> tuple[float, float]:
    n = len(values)
    if n == 0:
        return 0.0, 0.0
    mu = sum(values) / float(n)
    if n == 1:
        return mu, 0.0
    var = sum((x - mu) ** 2 for x in values) / float(n - 1)
    return mu, var


def evaluate_geo_holdout_incrementality(
    store: PaceStore,
    *,
    experiment_name: str,
    channel: str,
    currency: str,
    incremental_ad_spend_minor: int,
    cogs_bps: int = 3200,
    treatment_regions: Sequence[Mapping[str, Any]],
    holdout_regions: Sequence[Mapping[str, Any]],
    alpha: float = 0.05,
    assignment_mechanism: str = "unspecified",
) -> Dict[str, Any]:
    """Compute matched-region Difference-in-Differences incremental revenue, iROAS, iPOAS & two-sided p-value."""
    curr = require_currency(currency)
    spend = require_minor_int(incremental_ad_spend_minor, "incremental_ad_spend_minor")
    if len(treatment_regions) < 2 or len(holdout_regions) < 2:
        raise ValueError("Geo-Holdout requires at least 2 treatment and 2 holdout regions for variance estimation")

    t_deltas: List[float] = []
    h_deltas: List[float] = []
    t_post_total = 0
    h_post_total = 0

    for reg in treatment_regions:
        pre = require_minor_int(int(reg["pre_net_revenue_minor"]), "treatment.pre_net_revenue_minor")
        post = require_minor_int(int(reg["post_net_revenue_minor"]), "treatment.post_net_revenue_minor")
        t_deltas.append(float(post - pre))
        t_post_total += post

    for reg in holdout_regions:
        pre = require_minor_int(int(reg["pre_net_revenue_minor"]), "holdout.pre_net_revenue_minor")
        post = require_minor_int(int(reg["post_net_revenue_minor"]), "holdout.post_net_revenue_minor")
        h_deltas.append(float(post - pre))
        h_post_total += post

    mean_t, var_t = _mean_and_var(t_deltas)
    mean_h, var_h = _mean_and_var(h_deltas)
    did_per_region = mean_t - mean_h
    se_per_region = math.sqrt((var_t / len(t_deltas)) + (var_h / len(h_deltas)))

    n_treat = len(t_deltas)
    incremental_rev_minor = int(round(did_per_region * n_treat))
    se_total_minor = se_per_region * n_treat
    ci95_low_minor = int(round(incremental_rev_minor - 1.96 * se_total_minor))
    ci95_high_minor = int(round(incremental_rev_minor + 1.96 * se_total_minor))

    p_method = "normal_approximation_z"
    comb_n = math.comb(n_treat + len(h_deltas), n_treat)
    if se_per_region > 0:
        z_stat = did_per_region / se_per_region
        p_value = math.erfc(abs(z_stat) / math.sqrt(2.0))
        if n_treat + len(h_deltas) < 12:
            p_method = "normal_approximation_small_sample_caution"
    else:
        z_stat = 0.0
        pooled = t_deltas + h_deltas
        n_all = len(pooled)
        if comb_n <= 50000:
            extreme = 0
            abs_obs = abs(did_per_region)
            for idxs in itertools.combinations(range(n_all), n_treat):
                chosen = set(idxs)
                mean_a = sum(pooled[i] for i in chosen) / float(n_treat)
                rest = [pooled[i] for i in range(n_all) if i not in chosen]
                mean_b = sum(rest) / float(len(rest))
                if abs(mean_a - mean_b) >= abs_obs - 1e-6:
                    extreme += 1
            p_value = extreme / float(comb_n)
            p_method = "exact_permutation_two_sided_zero_variance"
        elif did_per_region != 0:
            p_value = max(2.0 / comb_n, 1.0 / comb_n)
            p_method = "combinatorial_extreme_bound_zero_variance"
        else:
            p_value = 1.0
            p_method = "exact_zero_difference"

    gross_margin_ratio = max(0.0, 1.0 - (int(cogs_bps) / 10000.0))
    incremental_profit_minor = int(round(incremental_rev_minor * gross_margin_ratio))
    iroas = round(incremental_rev_minor / float(spend), 3) if spend > 0 else None
    ipoas = round(incremental_profit_minor / float(spend), 3) if spend > 0 else None

    small_regions = (len(t_deltas) + len(h_deltas)) < 12
    zero_var = se_per_region == 0
    design_limitations: List[str] = []
    if small_regions:
        design_limitations.append("Few geographic units assigned; asymptotic z/t approximation is unreliable and randomization precision is bounded.")
    if zero_var:
        design_limitations.append("Zero within-group variance observed; parametric standard error degenerates to zero and must not be read as p=0 certainty.")
    if assignment_mechanism == "unspecified":
        design_limitations.append("Region assignment mechanism not supplied; p-value assumes exchangeable random assignment of regions.")

    if p_value <= alpha and incremental_rev_minor > 0 and (ipoas is None or ipoas >= 1.0):
        verdict = "PASS"
        summary = "Statistically significant positive incrementality (iROAS=%sx, iPOAS=%sx, p=%.4f)." % (iroas, ipoas, p_value)
    elif p_value <= alpha and incremental_rev_minor <= 0:
        verdict = "FAIL"
        summary = "Geo-Holdout proved zero or negative incremental lift (p=%.4f); ad spend cannibalized organic demand." % p_value
    else:
        verdict = "UNPROVEN"
        summary = "Observed lift (iROAS=%sx) did not clear statistical significance (p=%.4f > %.2f); extend holdout window." % (iroas, p_value, alpha)

    geo_id = make_id("geo")
    doc = {
        "schema": SCHEMA_GEO_LIFT,
        "geo_lift_id": geo_id,
        "experiment_name": experiment_name.strip(),
        "channel": channel.strip().lower(),
        "currency": curr,
        "verdict": verdict,
        "summary": summary,
        "design": {
            "treatment_region_count": len(t_deltas),
            "holdout_region_count": len(h_deltas),
            "alpha": alpha,
            "cogs_bps": int(cogs_bps),
            "assignment_mechanism": assignment_mechanism,
            "p_value_method": p_method,
            "design_limitations": design_limitations,
        },
        "incrementality_claim_exportable": bool(verdict == "PASS" and not (small_regions and zero_var) and assignment_mechanism != "unspecified"),
        "metrics": {
            "incremental_ad_spend_minor": spend,
            "treatment_post_revenue_minor": t_post_total,
            "holdout_post_revenue_minor": h_post_total,
            "incremental_net_revenue_minor": incremental_rev_minor,
            "incremental_profit_minor": incremental_profit_minor,
            "ci95_low_minor": ci95_low_minor,
            "ci95_high_minor": ci95_high_minor,
            "z_statistic": round(z_stat, 3),
            "p_value": round(p_value, 5),
            "incremental_roas": iroas,
            "incremental_poas": ipoas,
        },
        "created_at": utc_now_iso(),
    }
    store.save_artifact("exports", geo_id, doc)
    store.append_event("geo_lift.evaluated", {"geo_lift_id": geo_id, "verdict": verdict, "iroas": iroas})
    return doc
