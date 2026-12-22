"""Creative Fatigue, Zero-Party Survey Calibration & Vidovo Multi-Aspect Video Brief (v0.3.0)."""
from __future__ import annotations

from typing import Any, Dict, List, Mapping, Sequence

from ..schemas import SCHEMA_FATIGUE_REPORT, SCHEMA_VIDEO_BRIEF, make_id, utc_now_iso
from ..store import PaceStore
from ..verdicts import aggregate_from_items


def evaluate_creative_fatigue_and_survey(
    store: PaceStore,
    *,
    arm_series: Sequence[Mapping[str, Any]],
    survey_responses: Sequence[Mapping[str, Any]],
    tracked_paid_orders_by_channel: Mapping[str, int],
) -> Dict[str, Any]:
    """Detect ad creative fatigue (frequency, 3s thumbstop decay, NC-CAC slope) & calibrate dark-funnel survey lift."""
    arm_results: List[Dict[str, Any]] = []
    findings: List[Dict[str, Any]] = []

    for row in arm_series:
        arm_id = str(row["arm_id"])
        freq = float(row.get("frequency") or 1.0)
        thumbstop_base = float(row.get("baseline_thumbstop_rate") or 0.30)
        thumbstop_now = float(row.get("current_thumbstop_rate") or thumbstop_base)
        cac_base = int(row.get("baseline_nc_cac_minor") or 0)
        cac_now = int(row.get("current_nc_cac_minor") or cac_base)

        thumb_drop_pct = ((thumbstop_base - thumbstop_now) / thumbstop_base * 100.0) if thumbstop_base > 0 else 0.0
        cac_rise_pct = ((cac_now - cac_base) / float(cac_base) * 100.0) if cac_base > 0 else 0.0

        if (freq >= 4.0 and cac_rise_pct >= 35.0) or cac_rise_pct >= 50.0:
            state = "EXHAUSTED"
            verdict = "FAIL"
            action = "Rotate out immediately and request fresh pain angle from Askovo + Vidovo multi-aspect cuts."
            findings.append({"id": "FATIGUE-EXHAUSTED-%s" % arm_id, "severity": "error", "verdict": "FAIL", "summary": "Arm %s is EXHAUSTED (freq=%.2f, NC-CAC +%.1f%%)." % (arm_id, freq, cac_rise_pct)})
        elif freq >= 2.8 or thumb_drop_pct >= 25.0 or cac_rise_pct >= 20.0:
            state = "FATIGUING"
            verdict = "PASS_WITH_GAP"
            action = "Queue new 3-second visual hook variants while current arm still clears POAS floor."
            findings.append({"id": "FATIGUE-EARLY-%s" % arm_id, "severity": "warning", "verdict": "PASS_WITH_GAP", "summary": "Arm %s is FATIGUING (freq=%.2f, thumbstop -%.1f%%, NC-CAC +%.1f%%)." % (arm_id, freq, thumb_drop_pct, cac_rise_pct)})
        else:
            state = "HEALTHY"
            verdict = "PASS"
            action = "Keep running inside Mandate learning-phase budget guard."

        arm_results.append(
            {
                "arm_id": arm_id,
                "pain_node_id": str(row.get("pain_node_id") or ""),
                "state": state,
                "verdict": verdict,
                "frequency": round(freq, 2),
                "thumbstop_drop_pct": round(thumb_drop_pct, 1),
                "nc_cac_rise_pct": round(cac_rise_pct, 1),
                "recommended_action": action,
            }
        )

    # Zero-party post-purchase survey ("Where did you first hear about us?") calibration
    survey_counts: Dict[str, int] = {}
    total_responses = 0
    for resp in survey_responses:
        ch = str(resp.get("attributed_channel") or "other").strip().lower()
        cnt = int(resp.get("count") or 1)
        survey_counts[ch] = survey_counts.get(ch, 0) + cnt
        total_responses += cnt

    calibration: Dict[str, Dict[str, Any]] = {}
    for ch, tracked_orders in tracked_paid_orders_by_channel.items():
        ch_l = ch.lower()
        survey_mentions = survey_counts.get(ch_l, 0)
        dark_funnel_multiplier = round(survey_mentions / float(tracked_orders), 3) if tracked_orders > 0 and survey_mentions > tracked_orders else 1.0
        calibration[ch_l] = {
            "tracked_click_orders": int(tracked_orders),
            "survey_reported_orders": survey_mentions,
            "dark_funnel_calibration_multiplier": dark_funnel_multiplier,
            "note": "Survey responses indicate cross-device/dark-social lift above last-click UTM." if dark_funnel_multiplier > 1.0 else "No additional dark-funnel lift observed.",
        }

    report_id = make_id("ftg")
    report = {
        "schema": SCHEMA_FATIGUE_REPORT,
        "report_id": report_id,
        "verdict": aggregate_from_items(findings),
        "arms": arm_results,
        "zero_party_survey_total": total_responses,
        "dark_funnel_calibration": calibration,
        "findings": findings,
        "created_at": utc_now_iso(),
    }
    store.save_artifact("exports", report_id, report)
    store.append_event("fatigue.evaluated", {"report_id": report_id, "verdict": report["verdict"]})
    return report


def export_vidovo_multi_aspect_brief(
    store: PaceStore,
    *,
    plan_id: str,
    source_footage_ref: str,
    target_aspects: Sequence[str] = ("9:16", "1:1", "16:9"),
) -> Dict[str, Any]:
    """Emit adovo.video-brief/1 handoff so Vidovo compiles 9:16 / 1:1 / 16:9 paid creative cuts from one shoot."""
    plan = store.load_artifact("plans", plan_id)
    cuts: List[Dict[str, Any]] = []
    for arm in plan["arms"]:
        for aspect in target_aspects:
            cuts.append(
                {
                    "arm_id": arm["arm_id"],
                    "pain_node_id": arm["pain_node_id"],
                    "aspect_ratio": aspect,
                    "hook_overlay_text": arm["hook_headline"],
                    "first_3s_direction": arm["first_3s_script"],
                    "target_duration_seconds": 15 if aspect == "9:16" else 30,
                    "utm_content": arm["utm_content"],
                }
            )
    brief_id = make_id("vbr")
    brief = {
        "schema": SCHEMA_VIDEO_BRIEF,
        "brief_id": brief_id,
        "plan_id": plan_id,
        "plan_sha256": plan["plan_sha256"],
        "source_footage_ref": source_footage_ref,
        "target_aspects": list(target_aspects),
        "cuts": cuts,
        "created_at": utc_now_iso(),
    }
    store.save_artifact("exports", brief_id, brief)
    store.append_event("family.vidovo_brief_exported", {"brief_id": brief_id, "cut_count": len(cuts)})
    return brief
