"""Account-baseline creative diagnostics comparing ratios and absolute volumes."""
from __future__ import annotations

from statistics import median
from typing import Any, Dict, List, Mapping, Sequence

from ..verdicts import aggregate_checks

METRICS = ("impressions", "reach", "views_3s", "thruplays", "skips", "watch_seconds", "shares", "saves", "comments", "clicks", "spend_minor", "orders", "followers")


def _metrics(rows: Sequence[Mapping[str, Any]]) -> Dict[str, float]:
    total = {m: float(sum(int(r.get(m) or 0) for r in rows)) for m in METRICS}
    impressions = total["impressions"] or 1.0
    reach = total["reach"] or 1.0
    clicks = total["clicks"] or 0.0
    spend = total["spend_minor"] or 0.0
    orders = total["orders"] or 0.0
    skips = total["skips"] or 0.0
    views_3s = total["views_3s"] or 0.0
    thruplays = total["thruplays"] or 0.0
    return {
        **total,
        "hook_rate_3s": round(views_3s / impressions, 5) if views_3s else None,
        "hold_rate": round(thruplays / views_3s, 5) if (views_3s and thruplays) else None,
        "skip_rate": round(skips / impressions, 5),
        "avg_watch_seconds": round(total["watch_seconds"] / max(1.0, total["reach"]), 3),
        "share_rate": round(total["shares"] / reach, 5),
        "save_rate": round(total["saves"] / reach, 5),
        "ctr": round(clicks / impressions, 5),
        "cvr": round(orders / clicks, 5) if clicks else None,
        "cpa_minor": round(spend / orders, 2) if orders else None,
    }


def diagnose_creative_window(
    *,
    baseline_rows: Sequence[Mapping[str, Any]],
    candidate_rows: Sequence[Mapping[str, Any]],
    relative_change_threshold: float = 0.25,
    min_impressions: int = 1000,
) -> Dict[str, Any]:
    if not baseline_rows or not candidate_rows:
        return {"schema": "adovo.creative-baseline-diagnosis/1", "verdict": "UNPROVEN", "reason": "baseline and candidate windows are required", "findings": []}
    base = _metrics(baseline_rows)
    current = _metrics(candidate_rows)
    current_nonzero = max(1.0, current["impressions"])
    if current["impressions"] < min_impressions:
        return {"schema": "adovo.creative-baseline-diagnosis/1", "verdict": "UNPROVEN", "reason": "candidate impressions below minimum sample", "baseline": base, "candidate": current, "findings": []}

    def rel(key: str) -> float:
        b = base.get(key)
        c = current.get(key)
        if b is None or c is None or b == 0:
            return 0.0
        return round((c - b) / float(b), 4)

    changes = {k: rel(k) for k in ("impressions", "reach", "hook_rate_3s", "hold_rate", "skip_rate", "share_rate", "save_rate", "ctr", "cvr", "cpa_minor", "clicks", "orders")}
    findings: List[Dict[str, str]] = []
    th = abs(float(relative_change_threshold))
    if current.get("hook_rate_3s") is not None and base.get("hook_rate_3s") is not None and changes["hook_rate_3s"] <= -0.20:
        findings.append({"type": "early_hook_fatigue", "detail": "3-second Hook Rate dropped >=20% vs baseline (leading indicator 3-5 days ahead of CPA rise); prepare fresh opening hooks."})
    if current.get("hook_rate_3s") is not None and current.get("hold_rate") is not None:
        if current["hook_rate_3s"] >= 0.25 and current["hold_rate"] < 0.20:
            findings.append({"type": "high_hook_low_hold", "detail": "Strong 3s hook but weak mid-video hold; rewrite middle proof and pacing rather than replacing the opening."})
        elif current["hook_rate_3s"] < 0.20 and current["hold_rate"] >= 0.30:
            findings.append({"type": "low_hook_high_hold", "detail": "Strong body retention buried by a weak first 3 seconds; recut only the opening hook."})
    if changes["skip_rate"] > th or (changes["ctr"] < -th and changes["cvr"] >= -th):
        findings.append({"type": "creative_opening_or_fatigue", "detail": "Relative skip rise or CTR drop suggests testing a new concept rather than only editing bids."})
    if changes["cvr"] < -th and abs(changes["ctr"]) <= th:
        findings.append({"type": "post_click_bottleneck", "detail": "CTR is comparatively stable while conversion rate falls; inspect offer, price, stock and page speed."})
    if changes["impressions"] < -th and abs(changes["ctr"]) <= th and abs(changes["share_rate"]) <= th:
        findings.append({"type": "distribution_or_reach_change", "detail": "Volume fell without matching response-rate change; compare placement, account status and auction conditions."})
    if abs(changes["clicks"]) <= th and changes["ctr"] < -th and current["impressions"] > base["impressions"]:
        findings.append({"type": "rate_vs_count_math", "detail": "Click volume held while impressions grew; lower CTR alone is not an absolute engagement decline."})
    cpa_worsening = current["cpa_minor"] is not None and base["cpa_minor"] is not None and current["cpa_minor"] > base["cpa_minor"] * (1.0 + th)
    return {
        "schema": "adovo.creative-baseline-diagnosis/1",
        "verdict": aggregate_checks(warnings=len(findings)),
        "baseline": base, "candidate": current, "relative_changes": changes,
        "findings": findings, "cpa_worsening": cpa_worsening,
        "decision_policy": "All comparisons are against this account's supplied baseline; thresholds are diagnostic settings, not platform rules.",
    }
