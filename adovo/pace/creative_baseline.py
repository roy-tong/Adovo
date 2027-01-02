"""Account-baseline creative diagnostics comparing ratios and absolute volumes."""
from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional, Sequence

from ..verdicts import aggregate_checks

METRICS = ("impressions", "reach", "views_3s", "thruplays", "skips", "watch_seconds", "shares", "saves", "comments", "clicks", "spend_minor", "orders", "followers")
_TEXT_FORMATS = ("text", "text_post", "thread", "thread_post", "reply", "post", "long_text")
_STOCK_KEYS = ("follower_stock", "followers_total", "total_followers")


def _new_follows(rows: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    values = []
    stock_end = None
    for r in rows:
        if r.get("new_followers") is not None:
            values.append(float(r["new_followers"]))
        elif r.get("followers") is not None:
            values.append(float(r["followers"]))
        for k in _STOCK_KEYS:
            if r.get(k) is not None:
                stock_end = float(r[k])
                break
    has = bool(values)
    return {
        "has": has, "total": (sum(values) if has else None), "stock_end": stock_end,
        "immature": bool(rows) and all(r.get("window_matured") is False or r.get("observation_complete") is False for r in rows),
    }


def _metrics(rows: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    total = {m: float(sum(int(r.get(m) or 0) for r in rows)) for m in METRICS}
    nf = _new_follows(rows)
    impressions = total["impressions"] or 1.0
    reach = total["reach"] or 1.0
    clicks = total["clicks"] or 0.0
    spend = total["spend_minor"] or 0.0
    orders = total["orders"] or 0.0
    skips = total["skips"] or 0.0
    views_3s = total["views_3s"] or 0.0
    thruplays = total["thruplays"] or 0.0
    return {
        **total, "followers": nf["total"] if nf["has"] else 0.0, "new_followers": nf["total"],
        "follower_stock_end": nf["stock_end"],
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


def _follower_metrics(base_rows: Sequence[Mapping[str, Any]], cand_rows: Sequence[Mapping[str, Any]], matured: bool) -> Dict[str, Any]:
    b, c = _new_follows(base_rows), _new_follows(cand_rows)

    def state(info: Mapping[str, Any]) -> str:
        if not info["has"]:
            return "missing"
        if not matured or info["immature"]:
            return "window_immature"
        return "observed_zero" if info["total"] == 0 else "observed"

    b_state, c_state = state(b), state(c)
    bt, ct = (b["total"] if b["has"] else None), (c["total"] if c["has"] else None)
    bi, ci = float(sum(int(r.get("impressions") or 0) for r in base_rows)), float(sum(int(r.get("impressions") or 0) for r in cand_rows))
    return {
        "denominator": "impressions", "baseline_state": b_state, "candidate_state": c_state,
        "baseline_total": bt, "candidate_total": ct,
        "absolute_delta": (ct - bt) if (bt is not None and ct is not None) else None,
        "relative_change": round((ct - bt) / float(bt), 4) if (bt and ct is not None) else None,
        "baseline_per_1000_impressions": round(bt / (bi / 1000.0), 4) if (bt is not None and bi > 0) else None,
        "candidate_per_1000_impressions": round(ct / (ci / 1000.0), 4) if (ct is not None and ci > 0) else None,
        "follower_stock_end": c["stock_end"] if c["stock_end"] is not None else b["stock_end"],
        "_matured": matured and not b["immature"] and not c["immature"],
    }


def diagnose_creative_window(
    *,
    baseline_rows: Sequence[Mapping[str, Any]],
    candidate_rows: Sequence[Mapping[str, Any]],
    relative_change_threshold: float = 0.25,
    min_impressions: int = 1000,
    observation_complete: bool = True,
    platform: str = "",
    content_format: Optional[str] = None,
) -> Dict[str, Any]:
    matured = bool(observation_complete)
    if not baseline_rows or not candidate_rows:
        fm = _follower_metrics(baseline_rows or (), candidate_rows or (), matured)
        fm.pop("_matured")
        return {"schema": "adovo.creative-baseline-diagnosis/1", "verdict": "UNPROVEN", "reason": "baseline and candidate windows are required", "findings": [], "follower_metrics": fm, "follower_stock_end": None}
    base = _metrics(baseline_rows)
    current = _metrics(candidate_rows)
    fm = _follower_metrics(baseline_rows, candidate_rows, matured)
    matured = bool(fm.pop("_matured"))
    stock_end = current.get("follower_stock_end") if current.get("follower_stock_end") is not None else base.get("follower_stock_end")
    if current["impressions"] < min_impressions:
        return {"schema": "adovo.creative-baseline-diagnosis/1", "verdict": "UNPROVEN", "reason": "candidate impressions below minimum sample", "baseline": base, "candidate": current, "findings": [], "follower_metrics": fm, "follower_stock_end": stock_end}

    def rel(key: str) -> float:
        b = base.get(key)
        c = current.get(key)
        if b is None or c is None or b == 0:
            return 0.0
        return round((c - b) / float(b), 4)

    changes = {k: rel(k) for k in ("impressions", "reach", "hook_rate_3s", "hold_rate", "skip_rate", "share_rate", "save_rate", "ctr", "cvr", "cpa_minor", "clicks", "orders")}
    changes["new_followers"] = fm["relative_change"]
    findings: List[Dict[str, Any]] = []
    th = abs(float(relative_change_threshold))
    is_text = (content_format or "").strip().lower() in _TEXT_FORMATS
    if not is_text and current.get("hook_rate_3s") is not None and base.get("hook_rate_3s") is not None and changes["hook_rate_3s"] <= -0.20:
        findings.append({"type": "early_hook_fatigue", "detail": "3-second Hook Rate dropped >=20% vs baseline (leading indicator 3-5 days ahead of CPA rise); prepare fresh opening hooks."})
    if not is_text and current.get("hook_rate_3s") is not None and current.get("hold_rate") is not None:
        if current["hook_rate_3s"] >= 0.25 and current["hold_rate"] < 0.20:
            findings.append({"type": "high_hook_low_hold", "detail": "Strong 3s hook but weak mid-video hold; rewrite middle proof and pacing rather than replacing the opening."})
        elif current["hook_rate_3s"] < 0.20 and current["hold_rate"] >= 0.30:
            findings.append({"type": "low_hook_high_hold", "detail": "Strong body retention buried by a weak first 3 seconds; recut only the opening hook."})
    bt, ct = fm["baseline_total"], fm["candidate_total"]
    if matured and fm["baseline_state"] in ("observed", "observed_zero") and fm["candidate_state"] in ("observed", "observed_zero") and bt and bt > 0 and ct is not None:
        drop = (ct - bt) / float(bt)
        if drop <= -th and abs(bt - ct) >= 1:
            findings.append({
                "type": "follower_growth_decline", "verdict": "PASS_WITH_GAP",
                "detail": "New followers fell from baseline %g -> candidate %g (%+.1f%%); per 1000 impressions %.4f -> %.4f." % (bt, ct, drop * 100.0, fm["baseline_per_1000_impressions"] or 0.0, fm["candidate_per_1000_impressions"] or 0.0),
            })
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
        "baseline": base, "candidate": current, "relative_changes": changes, "changes": dict(changes),
        "findings": findings, "cpa_worsening": cpa_worsening, "follower_metrics": fm, "follower_stock_end": stock_end,
        "decision_policy": "All comparisons are against this account's supplied baseline; thresholds are diagnostic settings, not platform rules.",
    }
