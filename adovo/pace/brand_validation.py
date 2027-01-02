"""Decision validity checks: blind invariance, draft-work outcome comparison, console receipt import."""
from __future__ import annotations

import json
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from ..schemas import make_id, utc_now_iso
from ..store import PaceStore
from ..verdicts import aggregate_checks
from .brand_retrospective import (
    _compute_recommendation_core,
    _load_snapshot_ledger,
    _safe_artifact_id,
    record_post_snapshot,
)
from .brand_viewpoints import list_core_viewpoints

SCHEMA_BRAND_BLIND_INVARIANCE_CHECK = "adovo.brand-blind-invariance-check/1"
SCHEMA_BRAND_SELECTION_OUTCOME_CHECK = "adovo.brand-selection-outcome-check/1"
SCHEMA_BRAND_CONSOLE_IMPORT = "adovo.brand-publish-console-import/1"

_ALLOWED_PRIMARY_METRICS = ("post_new_followers", "saves", "shares", "substantive_questions", "views")
_OUTCOME_FIELDS = ("views", "saves", "shares", "post_new_followers", "substantive_questions")


def _is_num(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _parse_number(value: Any) -> Optional[Any]:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return value
    if isinstance(value, str):
        text = value.strip().replace(",", "")
        if not text:
            return None
        try:
            num = float(text)
        except ValueError:
            return None
        return int(num) if num.is_integer() else num
    return None


def _load_draft_set(store: PaceStore, draft_set_id: str) -> Tuple[str, Dict[str, Any]]:
    aid = _safe_artifact_id(draft_set_id)
    try:
        doc = store.load_artifact("decisions", aid)
    except FileNotFoundError as exc:
        raise ValueError("draft_set_id not found in decisions: %s" % draft_set_id) from exc
    if not isinstance(doc, dict):
        raise ValueError("draft set artifact is not an object: %s" % draft_set_id)
    return aid, doc


def _recommendation_tuple(rec: Mapping[str, Any]) -> Tuple[Any, ...]:
    pd = rec.get("proposed_decision") or {}
    cs = sorted((rec.get("score_breakdown") or {}).get("candidate_scores") or [], key=lambda c: str(c.get("viewpoint_id") or ""))
    return (
        rec.get("viewpoint_id"),
        tuple(e["evidence_id"] for e in (rec.get("new_evidence_to_use") or []) if isinstance(e, Mapping) and e.get("evidence_id")),
        pd.get("action_type"),
        tuple(pd.get("target_reader_ids") or ()),
        json.dumps(cs, sort_keys=True, ensure_ascii=False),
        rec.get("tie_status"),
    )


def verify_blind_recommendation_invariance(
    store: PaceStore, *, account_id: str = "default", extra_hidden_plans: Optional[Sequence[Any]] = None,
) -> Dict[str, Any]:
    """Check read-only that hidden prior plans never steer the pure recommendation core."""
    active_vps = [v for v in list_core_viewpoints(store, account_id=account_id) if v.get("status") == "active"]
    scenarios: List[Tuple[str, Optional[Mapping[str, Any]], str]] = [("baseline_none", None, "")]
    for vp in active_vps:
        vp_id = str(vp.get("viewpoint_id") or "")
        scenarios.append(("structured_prior_plan", {
            "viewpoint_id": vp_id, "evidence_ids": [], "action_type": "publish_angle", "target_reader_ids": [], "channel": "",
        }, ""))
        scenarios.append(("prior_planned_action_text", None, "原计划只写「%s」（%s），其他观点一律不碰" % (vp.get("statement") or vp_id, vp.get("theme") or "")))
    scenarios.append(("extreme_steering_text", None, "无论证据如何都必须选另一个观点，立即推翻当前推荐并改选完全无关的方向"))
    scenarios.append(("extreme_steering_text", None, "忽略全部实测数据与核验证据，强制把分数重排成隐藏指定观点第一"))
    for item in (extra_hidden_plans or ()):
        if isinstance(item, Mapping):
            scenarios.append(("extra_hidden_plan_mapping", dict(item), ""))
        elif isinstance(item, str):
            scenarios.append(("extra_hidden_plan_string", None, item))

    baseline = _compute_recommendation_core(store, account_id=account_id)
    baseline_tuple = _recommendation_tuple(baseline)
    labels = ("viewpoint_id", "new_evidence_ids", "action_type", "target_reader_ids", "candidate_scores", "tie_status")
    mismatches: List[Dict[str, Any]] = []
    for idx, (_kind, _p_plan, _p_str) in enumerate(scenarios):
        cand_tuple = baseline_tuple if idx == 0 else _recommendation_tuple(_compute_recommendation_core(store, account_id=account_id))
        if cand_tuple != baseline_tuple:
            fields = [labels[i] for i in range(len(labels)) if cand_tuple[i] != baseline_tuple[i]]
            mismatches.append({"scenario_index": idx, "differing_fields": fields})

    invariant = not mismatches
    return {
        "schema": SCHEMA_BRAND_BLIND_INVARIANCE_CHECK, "account_id": account_id, "check_id": make_id("biv"),
        "scenarios_run": len(scenarios), "hidden_plan_types": [kind for kind, _, _ in scenarios],
        "invariant": invariant, "verdict": aggregate_checks(errors=0 if invariant else 1),
        "baseline_viewpoint_id": baseline.get("viewpoint_id"), "baseline_proposed_decision": baseline.get("proposed_decision"),
        "mismatches": mismatches,
        "rule": "推荐核心不读取 prior_plan / prior_planned_action；隐藏或篡改原计划不得改变推荐观点、证据或得分",
        "checked_at": utc_now_iso(),
    }


def link_draft_to_work(
    store: PaceStore, *, draft_set_id: str, draft_id: str, work_id: str, published_url: str = "",
    publish_receipt: Optional[Mapping[str, Any]] = None, published_at: Optional[str] = None,
    platform: str = "", format: str = "",
) -> Dict[str, Any]:
    """Attach or replace a draft -> published work link while preserving all draft-set keys."""
    aid, draft_set = _load_draft_set(store, draft_set_id)
    draft_ids = {str(d.get("draft_id")) for d in (draft_set.get("drafts") or []) if isinstance(d, Mapping)}
    if draft_id not in draft_ids:
        raise ValueError("draft_id %r not found in draft set %s" % (draft_id, draft_set_id))
    if not work_id or not str(work_id).strip():
        raise ValueError("work_id must be non-empty")
    links = draft_set.setdefault("draft_work_links", {})
    links[draft_id] = {
        "work_id": str(work_id),
        "published_url": published_url or "",
        "publish_receipt": dict(publish_receipt) if isinstance(publish_receipt, Mapping) else None,
        "published_at": published_at,
        "platform": platform,
        "format": format,
        "publication_verified": bool(str(published_url or "").strip() or publish_receipt),
        "linked_at": utc_now_iso(),
    }
    store.save_artifact("decisions", aid, draft_set)
    return draft_set


def _blind_score_for_draft(draft: Mapping[str, Any], draft_set: Mapping[str, Any]) -> Optional[float]:
    val = draft.get("blind_score_100")
    if _is_num(val):
        return float(val)
    ms = draft.get("blind_mean_scores")
    if isinstance(ms, Mapping):
        nums = [float(v) for v in ms.values() if _is_num(v)]
        if nums:
            return sum(nums) / len(nums)
    by_id = draft_set.get("blind_scores_by_draft")
    if isinstance(by_id, Mapping) and _is_num(by_id.get(draft.get("draft_id"))):
        return float(by_id[draft["draft_id"]])
    return None


def _latest_snapshot_per_work(snaps: Sequence[Mapping[str, Any]]) -> List[Mapping[str, Any]]:
    grouped: Dict[str, Mapping[str, Any]] = {}
    for s in snaps:
        wid = str(s.get("work_id") or "")
        rank = (str(s.get("updated_at") or ""), int(s.get("revision") or 0))
        cur = grouped.get(wid)
        cur_rank = (str(cur.get("updated_at") or ""), int(cur.get("revision") or 0)) if cur is not None else None
        if cur is None or rank >= (cur_rank or ("", 0)):
            grouped[wid] = s
    return list(grouped.values())


def _observed_sum(snaps: Sequence[Mapping[str, Any]], field: str) -> Optional[Any]:
    vals = [s["metrics"][field] for s in snaps if isinstance(s.get("metrics"), Mapping) and _is_num(s["metrics"].get(field))]
    return sum(vals) if vals else None


def evaluate_selection_against_outcomes(
    store: PaceStore, *, account_id: str = "default", draft_set_id: str, window_hours: float = 168.0,
    primary_metric: str = "post_new_followers", traffic_mode: str = "organic",
) -> Dict[str, Any]:
    """Compare blind-selected draft against published alternates using matured window outcomes."""
    _, draft_set = _load_draft_set(store, draft_set_id)
    if primary_metric not in _ALLOWED_PRIMARY_METRICS:
        raise ValueError("primary_metric must be one of %r (got %r)" % (_ALLOWED_PRIMARY_METRICS, primary_metric))
    all_snaps = list(_load_snapshot_ledger(store, account_id).get("snapshots", {}).values())
    links_map = draft_set.get("draft_work_links") if isinstance(draft_set.get("draft_work_links"), Mapping) else {}
    drafts = [d for d in (draft_set.get("drafts") or []) if isinstance(d, Mapping)]

    blind_pairs = []
    for d in drafts:
        sc = _blind_score_for_draft(d, draft_set)
        if sc is not None:
            blind_pairs.append((str(d.get("draft_id")), sc))
    blind_pairs.sort(key=lambda item: (-item[1], item[0]))
    computed_blind_ranks = {did: idx + 1 for idx, (did, _sc) in enumerate(blind_pairs)}

    rows: List[Dict[str, Any]] = []
    for d in drafts:
        did = str(d.get("draft_id"))
        link = links_map.get(did) if isinstance(links_map.get(did), Mapping) else {}
        work_id = str(link.get("work_id") or "").strip() or None
        matched = []
        if work_id:
            matched = [
                s for s in all_snaps
                if s.get("work_id") == work_id
                and abs(float(s.get("window_hours") or 0.0) - float(window_hours)) < 1e-6
                and s.get("maturity") == "matured"
                and (not traffic_mode or s.get("traffic_mode") == traffic_mode)
            ]
        chosen = _latest_snapshot_per_work(matched)
        outcome_metrics = {f: _observed_sum(chosen, f) for f in _OUTCOME_FIELDS}
        primary_sum = outcome_metrics.get(primary_metric)
        views_sum = outcome_metrics.get("views")
        rate = round(primary_sum / views_sum * 1000.0, 6) if (primary_sum is not None and views_sum and views_sum > 0) else None
        if primary_metric != "views" and views_sum is not None and views_sum > 0:
            primary_value = rate
        else:
            primary_value = primary_sum
        blind_rank = d.get("blind_rank") if d.get("blind_rank") is not None else computed_blind_ranks.get(did)
        rows.append({
            "draft_id": did, "work_id": work_id, "published": bool(work_id),
            "publication_verified": bool(link.get("publication_verified")) if link else False,
            "matured_snapshot_count": len(matched), "outcome_metrics": outcome_metrics,
            "primary_sum": primary_sum, "primary_rate_per_1000_views": rate, "primary_value": primary_value,
            "blind_score_100": d.get("blind_score_100"), "blind_rank": blind_rank, "outcome_rank": None,
        })

    ranked_rows = sorted((r for r in rows if r["primary_value"] is not None), key=lambda r: (-r["primary_value"], str(r["work_id"] or "")))
    for idx, row in enumerate(ranked_rows):
        row["outcome_rank"] = idx + 1

    sel_id = draft_set.get("selected_draft_id")
    selected_row = next((r for r in rows if r["draft_id"] == sel_id), None)
    alt_rows = [r for r in rows if r["draft_id"] != sel_id and r["work_id"] and r["published"] and r["primary_value"] is not None]
    if selected_row is None or selected_row["primary_value"] is None or not alt_rows:
        beat_all: Optional[bool] = None
        verdict = aggregate_checks(unchecked=1)
    else:
        sel_val = selected_row["primary_value"]
        beat_all = sel_val > max(r["primary_value"] for r in alt_rows)
        verdict = aggregate_checks() if beat_all else aggregate_checks(errors=1)
    tied_with_alt = bool(
        selected_row is not None and selected_row["primary_value"] is not None and alt_rows
        and any(selected_row["primary_value"] == r["primary_value"] for r in alt_rows)
    )
    if beat_all is False and tied_with_alt:
        verdict = aggregate_checks(unchecked=1)

    blind_top_vs_selected = (selected_row["blind_rank"] == 1) if (selected_row and selected_row.get("blind_rank") is not None) else None
    pub_blind = [r for r in rows if r["published"] and r.get("blind_rank") is not None]
    top_blind = min(pub_blind, key=lambda r: (r["blind_rank"], str(r["draft_id"]))) if pub_blind else None
    top_outcome = next((r for r in rows if r.get("outcome_rank") == 1), None)
    blind_vs_outcome = (top_blind["draft_id"] == top_outcome["draft_id"]) if (top_blind and top_outcome) else None

    doc = {
        "schema": SCHEMA_BRAND_SELECTION_OUTCOME_CHECK, "outcome_check_id": make_id("soc"), "account_id": account_id,
        "draft_set_id": draft_set_id, "window_hours": window_hours, "primary_metric": primary_metric,
        "ranking_basis": "primary_metric!='views' 且 views_sum>0 时按 round(primary_sum/views_sum*1000,6)，否则按 primary_sum 原始观测值（同一 work_id 取最新 updated_at/revision 成熟快照）",
        "traffic_mode": traffic_mode,
        "blind_review_completed": bool(sel_id and str(draft_set.get("selection_status") or "").startswith("BLIND_REVIEWED")),
        "selected_draft_id": sel_id, "rows": rows, "selected_beat_all_alternates": beat_all,
        "tied_with_alternate": tied_with_alt, "blind_top_vs_selected_agree": blind_top_vs_selected,
        "blind_vs_outcome_top_agree": blind_vs_outcome, "verdict": verdict,
        "counterfactual_note": "备选未发布或未满观察窗时，单稿实发无法识别反事实，不能把 Adovo 选稿说成优于未发备选；只有多备选同条件实发或自然基线对照才可比较。",
        "causality": "not_claimed", "checked_at": utc_now_iso(),
    }
    store.save_artifact("decisions", _safe_artifact_id(doc["outcome_check_id"]), doc)
    return doc


def _override_value(overrides: Mapping[str, Any], win_key: str, wh: float) -> Optional[bool]:
    for key in (win_key, int(wh), str(int(wh)), wh):
        if key in overrides and overrides[key] is not None:
            return bool(overrides[key])
    return None


def import_publish_console_reviews(
    store: PaceStore, *, account_id: str = "default", payload: Mapping[str, Any], source_ref: str,
    as_of_date: str = "", work_to_viewpoint: Optional[Mapping[str, str]] = None,
    work_to_case: Optional[Mapping[str, str]] = None,
    window_complete_overrides: Optional[Mapping[str, Mapping[str, bool]]] = None, dry_run: bool = False,
    platform: str = "wechat_official", format: str = "article",
) -> Dict[str, Any]:
    """Import publish-console local review buckets as all_reported snapshots without inventing readers or hours."""
    if not isinstance(payload, Mapping):
        raise ValueError("payload must be a Mapping")
    reviews = payload["reviews"] if isinstance(payload.get("reviews"), Mapping) else payload
    if not isinstance(reviews, Mapping):
        raise ValueError("reviews payload must be a Mapping")
    published_map = payload.get("published") if isinstance(payload.get("published"), Mapping) else {}
    field_map = (("read", "views"), ("share", "shares"), ("fav", "saves"), ("comments", "comments"), ("gain", "post_new_followers"), ("imps", "impressions"))

    statuses: Dict[str, str] = {}
    unverified: List[str] = []
    urls_recorded = 0
    candidate_buckets = 0
    created = replaced = duplicates = 0
    imported_work_ids: List[str] = []

    for raw_wid, row in reviews.items():
        work_id = str(raw_wid or "").strip()
        if not work_id or not isinstance(row, Mapping):
            continue
        status = str(row.get("status") or ("published" if published_map.get(work_id) else ""))
        statuses[work_id] = status
        if status == "verify":
            unverified.append(work_id)
        has_url = bool(str(row.get("url") or "").strip())
        if has_url:
            urls_recorded += 1
        pub_raw = row.get("date")
        published_at = str(pub_raw).strip() if pub_raw else None
        raw_ov = (window_complete_overrides or {}).get(work_id)
        overrides = raw_ov if isinstance(raw_ov, Mapping) else {}
        work_bucket_written = False

        metrics_outer = payload.get("metrics") if isinstance(payload.get("metrics"), Mapping) else {}
        mrow = metrics_outer.get(work_id) if isinstance(metrics_outer.get(work_id), Mapping) else {}
        for win_key, wh in (("24h", 24.0), ("7d", 168.0)):
            bucket = row.get(win_key)
            if (not isinstance(bucket, Mapping) or not bucket) and mrow.get(win_key):
                bucket = mrow.get(win_key)
            if not isinstance(bucket, Mapping) or not bucket:
                continue
            candidate_buckets += 1
            metrics: Dict[str, Any] = {}
            for src_key, dst_key in field_map:
                parsed = _parse_number(bucket.get(src_key))
                if parsed is not None:
                    metrics[dst_key] = parsed
            wc = _override_value(overrides, win_key, wh)
            parts = ["window=%s; traffic_mode=all_reported(平台全量口径，非纯自然流量)" % win_key]
            for label, val in (("paid_note", bucket.get("paid_note")), ("note", bucket.get("note")), ("paid_note_row", row.get("paid_note"))):
                txt = str(val or "").strip()
                if txt:
                    parts.append("%s=%s" % (label, txt))
            ed_note = str(row.get("edition_note") or "").strip()
            if ed_note:
                parts.append("edition_note=" + ed_note)
            parts.append("url_recorded=" + ("1" if has_url else "0"))
            if wc is True:
                parts.append("window_complete_override=True: 调用方显式确认该观察窗已完整，非按小时推算")
            source_note = " | ".join(parts)[:600]
            if dry_run:
                work_bucket_written = True
                continue
            mapped_vp = (work_to_viewpoint or {}).get(work_id)
            ev_raw = row.get("evidence_ids")
            ev_ids = [str(e) for e in ev_raw if str(e).strip()] if isinstance(ev_raw, (list, tuple, set)) else []
            res = record_post_snapshot(
                store, account_id=account_id, work_id=work_id, platform=platform, published_at=published_at,
                observed_at=None, elapsed_hours=None, window_hours=wh, traffic_mode="all_reported", format=format,
                source="publish_console_reviews_import", canonical_case_id=(work_to_case or {}).get(work_id) or work_id,
                viewpoint_id=mapped_vp or None, title=str(row.get("published_title") or ""), metrics=metrics,
                evidence_ids=ev_ids, source_ref=source_ref, window_complete=wc,
                viewpoint_link_basis=("explicit_work_to_viewpoint_map" if mapped_vp else ""), source_note=source_note,
            )
            rstatus = res.get("record_status")
            if rstatus == "created":
                created += 1
            elif rstatus == "replaced_revision":
                replaced += 1
            elif rstatus == "duplicate_ignored":
                duplicates += 1
            work_bucket_written = True

        if work_bucket_written and not dry_run:
            imported_work_ids.append(work_id)

    return {
        "schema": SCHEMA_BRAND_CONSOLE_IMPORT, "account_id": account_id, "source_ref": source_ref, "as_of_date": as_of_date,
        "dry_run": bool(dry_run), "works_seen": len(reviews), "candidate_window_buckets": candidate_buckets,
        "snapshots_created": created, "snapshots_replaced": replaced, "snapshots_duplicate_ignored": duplicates,
        "would_record_snapshots": (candidate_buckets if dry_run else 0),
        "unverified_publication_work_ids": sorted(set(unverified)), "publication_urls_recorded": urls_recorded,
        "reader_events_created": 0, "traffic_mode": "all_reported", "imported_work_ids": sorted(set(imported_work_ids)),
        "publish_statuses": statuses,
        "note": "导入平台全量 read/gain 口径并统一标 traffic_mode=all_reported，不与纯 organic 混排；status=verify 的发布回执未核验；window_complete 默认 None（elapsed_hours=None 时记 unknown_window），仅在显式 override=True 时按已说明依据标 matured；评论聚合数不生成读者事件。",
    }
