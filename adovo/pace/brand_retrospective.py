"""Four-layer post outcome snapshots, portfolio review, next-week decision, weekly sheet."""
from __future__ import annotations

import copy
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from ..schemas import canonical_sha256, make_id, utc_now_iso
from ..store import PaceStore
from ..verdicts import aggregate_checks
from .brand_decision_rules import compare_decision_signatures
from .brand_positioning import get_brand_positioning
from .brand_relationships import list_reader_profiles, list_relationship_candidates, summarize_relationships
from .brand_viewpoints import list_core_viewpoints, load_viewpoint_ledger

SCHEMA_BRAND_SNAPSHOT_LEDGER = "adovo.brand-snapshot-ledger/1"
SCHEMA_BRAND_PORTFOLIO_REVIEW = "adovo.brand-portfolio-review/1"
SCHEMA_BRAND_NEXT_DECISION = "adovo.brand-next-week-decision/1"
SCHEMA_BRAND_WEEKLY_REVIEW = "adovo.brand-weekly-review/1"

TRAFFIC_MODES = ("organic", "boosted", "all_reported")
RECOMMENDATION_RULE = "reader_pull + organic trust_traction + fresh_evidence + continuity_penalty（信任分仅计 organic 满窗且缺失不当 0）；不读取原计划；总分降序、平分按 viewpoint_id 字典序并显式标 tie_status"
WINDOW_TOTAL_FIELDS = ("views", "shares", "saves", "post_new_followers", "substantive_questions")
MODE_METRICS = ("views", "saves", "shares", "post_new_followers", "followers_per_1000_views")
DEFAULT_STOP_CONDITIONS = [
    "连续两次满 7 天观察仍无具体提问、收藏或复验样本时，暂停扩成系列，只保留可复用验收单",
    "新证据在发布前未能核验来源时，暂停该选题，不把占位数字写成实测结果",
]


def _aid(prefix: str, account_id: Any) -> str:
    clean = re.sub(r"[^A-Za-z0-9_.-]", "_", str(account_id or "default"))
    return re.sub(r"[^A-Za-z0-9_.-]", "_", "%s_%s" % (prefix, clean))[:180]


def _safe_artifact_id(value: Any) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]", "_", str(value))


def _num(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _parse_dt(value: Optional[str]) -> Optional[datetime]:
    if not value or not isinstance(value, str):
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    return dt.astimezone(timezone.utc).replace(tzinfo=None) if dt.tzinfo is not None else dt


def _compute_elapsed(elapsed_hours: Optional[float], published_at: Optional[str], observed_at: Optional[str]) -> Optional[float]:
    if elapsed_hours is not None:
        return max(0.0, float(elapsed_hours))
    pub, obs = _parse_dt(published_at), _parse_dt(observed_at)
    if pub is not None and obs is not None:
        return max(0.0, (obs - pub).total_seconds() / 3600.0)
    return None


def _maturity_for(elapsed: Optional[float], window_hours: float) -> str:
    if elapsed is None:
        return "unknown_window"
    return "matured" if elapsed >= float(window_hours) else "immature"


def _resolve_maturity(elapsed_hours: Optional[float], window_hours: float, window_complete: Optional[bool], source_note: str) -> str:
    wc = bool(window_complete) if window_complete is not None else None
    if elapsed_hours is not None:
        if wc is True and float(elapsed_hours) < float(window_hours):
            raise ValueError("window_complete=True contradicts elapsed_hours < window_hours")
        return "matured" if (wc is True or float(elapsed_hours) >= float(window_hours)) else "immature"
    if wc is True:
        if not str(source_note or "").strip():
            raise ValueError("window_complete=True with elapsed_hours=None requires non-empty source_note")
        return "matured"
    return "unknown_window"


def _normalize_metrics(raw_metrics: Optional[Mapping[str, Any]], missing: Sequence[str] = ()) -> Tuple[Dict[str, Any], List[str]]:
    raw = dict(raw_metrics or {})
    missing_set = {str(k) for k in (missing or ())}
    out: Dict[str, Any] = {}
    for key, val in raw.items():
        if key not in ("new_followers", "followers") and val is not None and key not in missing_set and _num(val):
            out[str(key)] = val
    if "views" not in out and "views" not in missing_set and _num(out.get("impressions")):
        out["views"] = out["impressions"]
    if "post_new_followers" not in out and "post_new_followers" not in missing_set:
        for alias in ("new_followers", "followers"):
            if alias not in missing_set and _num(raw.get(alias)):
                out["post_new_followers"] = raw[alias]
                break
    missing_list = sorted(missing_set | {str(k) for k, v in raw.items() if v is None})
    return out, missing_list


def _metric_state(metrics: Mapping[str, Any], field: str) -> str:
    val = metrics.get(field)
    if val is None:
        return "not_observed"
    return "observed_zero" if val == 0 else "observed"


def _group_metric_state(snaps: Sequence[Mapping[str, Any]], field: str) -> str:
    values = [s["metrics"][field] for s in snaps if s["metrics"].get(field) is not None]
    if not values:
        return "not_observed"
    return "observed" if any(v != 0 for v in values) else "observed_zero"


def _sum_field(snaps: Sequence[Mapping[str, Any]], field: str) -> Tuple[Any, int]:
    vals = [s["metrics"][field] for s in snaps if s["metrics"].get(field) is not None]
    return (sum(vals) if vals else 0, len(vals))


def _load_snapshot_ledger(store: PaceStore, account_id: str) -> Dict[str, Any]:
    try:
        ledger = store.load_artifact("memory", _aid("brand_snapshots", account_id))
        ledger.setdefault("snapshots", {})
        ledger.setdefault("account_daily_deltas", [])
        ledger.setdefault("deduplicated_snapshots", 0)
        return ledger
    except FileNotFoundError:
        now = utc_now_iso()
        return {
            "schema": SCHEMA_BRAND_SNAPSHOT_LEDGER, "account_id": account_id, "snapshots": {},
            "account_daily_deltas": [], "deduplicated_snapshots": 0, "created_at": now, "updated_at": now,
        }


def _save_snapshot_ledger(store: PaceStore, ledger: Dict[str, Any]) -> None:
    ledger["updated_at"] = utc_now_iso()
    store.save_artifact("memory", _aid("brand_snapshots", ledger["account_id"]), ledger)


def _coerce_snapshot(row: Mapping[str, Any], default_window: float = 168.0) -> Dict[str, Any]:
    win = float(row.get("window_hours") if row.get("window_hours") is not None else default_window)
    raw_metrics = row.get("metrics") if isinstance(row.get("metrics"), Mapping) else row
    metrics, missing = _normalize_metrics(raw_metrics, row.get("metrics_missing") or ())
    pub, obs = row.get("published_at"), row.get("observed_at")
    elapsed = _compute_elapsed(row.get("elapsed_hours"), pub, obs)
    if row.get("maturity") in ("matured", "immature", "unknown_window"):
        maturity = str(row["maturity"])
    else:
        maturity = _maturity_for(elapsed, win)
    work_id = str(row.get("work_id") or "")
    key = row.get("snapshot_key") or canonical_sha256([work_id, row.get("platform") or "", win, row.get("traffic_mode") or "organic"])
    return {
        "snapshot_key": str(key), "work_id": work_id, "platform": str(row.get("platform") or ""),
        "format": str(row.get("format") or ""), "title": str(row.get("title") or ""),
        "classification": str(row.get("classification") or ""), "viewpoint_id": row.get("viewpoint_id"),
        "canonical_case_id": row.get("canonical_case_id"), "traffic_mode": str(row.get("traffic_mode") or "organic"),
        "window_hours": win, "elapsed_hours": elapsed, "maturity": maturity, "published_at": pub, "observed_at": obs,
        "metrics": metrics, "metrics_missing": missing, "evidence_ids": list(row.get("evidence_ids") or ()),
        "source_ref": str(row.get("source_ref") or ""), "source": str(row.get("source") or "manual"),
        "revision": int(row.get("revision") or 1), "updated_at": str(row.get("updated_at") or ""),
    }


def record_post_snapshot(
    store: PaceStore, *, account_id: str = "default", work_id: str, platform: str,
    published_at: Optional[str] = None, observed_at: Optional[str] = None, elapsed_hours: Optional[float] = None,
    window_hours: float = 168.0, traffic_mode: str = "organic", format: str = "", source: str = "manual",
    canonical_case_id: Optional[str] = None, viewpoint_id: Optional[str] = None, title: str = "", classification: str = "",
    metrics: Optional[Mapping[str, Any]] = None, metrics_missing: Sequence[str] = (), evidence_ids: Sequence[str] = (),
    source_ref: str = "", account_net_new_followers: Optional[int] = None, account_delta_date: Optional[str] = None,
    window_complete: Optional[bool] = None, viewpoint_link_basis: str = "", source_note: str = "",
) -> Dict[str, Any]:
    if not work_id or not str(work_id).strip():
        raise ValueError("work_id must be non-empty")
    if not platform or not str(platform).strip():
        raise ValueError("platform must be non-empty")
    if traffic_mode not in TRAFFIC_MODES:
        raise ValueError("traffic_mode must be one of %r (got %r)" % (TRAFFIC_MODES, traffic_mode))
    win = float(window_hours)
    wc = bool(window_complete) if window_complete is not None else None
    src_note, vp_basis = str(source_note or ""), str(viewpoint_link_basis or "")
    norm_metrics, missing_list = _normalize_metrics(metrics, metrics_missing)
    elapsed = _compute_elapsed(elapsed_hours, published_at, observed_at)
    maturity = _resolve_maturity(elapsed, win, wc, src_note)
    key = canonical_sha256([account_id, work_id, platform, win, traffic_mode, source])
    now = utc_now_iso()
    snap = {
        "snapshot_key": key, "work_id": str(work_id), "platform": str(platform), "format": format,
        "title": title, "classification": classification, "viewpoint_id": viewpoint_id, "canonical_case_id": canonical_case_id,
        "traffic_mode": traffic_mode, "window_hours": win, "elapsed_hours": elapsed, "maturity": maturity,
        "published_at": published_at, "observed_at": observed_at, "metrics": norm_metrics, "metrics_missing": missing_list,
        "evidence_ids": list(evidence_ids or ()), "source_ref": source_ref, "source": source, "revision": 1,
        "window_complete": wc, "viewpoint_link_basis": vp_basis, "source_note": src_note,
        "created_at": now, "updated_at": now,
    }
    ledger = _load_snapshot_ledger(store, account_id)
    snapshots = ledger["snapshots"]
    old = snapshots.get(key)
    if old is not None:
        old_sig = (old.get("metrics"), old.get("elapsed_hours"), old.get("maturity"), old.get("metrics_missing"),
                   old.get("viewpoint_id"), list(old.get("evidence_ids") or ()), old.get("window_complete"), old.get("viewpoint_link_basis") or "")
        if old_sig == (norm_metrics, elapsed, maturity, missing_list, viewpoint_id, list(evidence_ids or ()), wc, vp_basis):
            ledger["deduplicated_snapshots"] = int(ledger.get("deduplicated_snapshots") or 0) + 1
            _save_snapshot_ledger(store, ledger)
            out = copy.deepcopy(ledger)
            out["record_status"] = "duplicate_ignored"
            out["snapshot_key"] = key
            return out
        snap["revision"] = int(old.get("revision") or 1) + 1
        snap["created_at"] = old.get("created_at") or now
        status = "replaced_revision"
    else:
        status = "created"
    snapshots[key] = snap
    if account_net_new_followers is not None:
        date_str = account_delta_date or (observed_at or published_at or "")[:10]
        deltas = list(ledger.get("account_daily_deltas") or [])
        entry = {"date": date_str, "account_net_new_followers": account_net_new_followers, "platform": str(platform), "work_id": str(work_id)}
        for i, cur in enumerate(deltas):
            if (cur.get("date"), cur.get("platform"), cur.get("work_id")) == (date_str, str(platform), str(work_id)):
                deltas[i] = entry
                break
        else:
            deltas.append(entry)
        ledger["account_daily_deltas"] = deltas
    _save_snapshot_ledger(store, ledger)
    out = copy.deepcopy(ledger)
    out["record_status"] = status
    out["snapshot_key"] = key
    return out


def _saves_rate(metrics: Mapping[str, Any]) -> Optional[float]:
    saves, views = metrics.get("saves"), metrics.get("views")
    return round(float(saves) / float(views), 4) if saves is not None and views else None


def _follower_rate(metrics: Mapping[str, Any]) -> Optional[float]:
    followers, views = metrics.get("post_new_followers"), metrics.get("views")
    return round(float(followers) / float(views) * 1000.0, 3) if followers is not None and views and views > 0 else None


def _rank_value(metrics: Mapping[str, Any], metric: str) -> float:
    val = _follower_rate(metrics) if metric == "followers_per_1000_views" else metrics.get(metric)
    return float(val) if val is not None else -1.0


def _selection_mode_entry(snaps: Sequence[Mapping[str, Any]], metric: str, top_n: int) -> Dict[str, Any]:
    ordered = sorted(snaps, key=lambda s: (-_rank_value(s["metrics"], metric), str(s.get("work_id") or "")))
    chosen = ordered[: max(0, int(top_n))]
    items = [{
        "snapshot_key": s["snapshot_key"], "work_id": s["work_id"], "title": s.get("title") or "",
        "platform": s["platform"], "traffic_mode": s.get("traffic_mode") or "organic",
        "canonical_case_id": s.get("canonical_case_id"), "maturity": s["maturity"],
        "views": s["metrics"].get("views"), "saves": s["metrics"].get("saves"), "shares": s["metrics"].get("shares"),
        "post_new_followers": s["metrics"].get("post_new_followers"),
        "saves_rate": _saves_rate(s["metrics"]), "followers_per_1000_views": _follower_rate(s["metrics"]),
    } for s in chosen]
    sum_views, _ = _sum_field(chosen, "views")
    sum_followers, _ = _sum_field(chosen, "post_new_followers")
    totals = {
        "platform_post_count": len(items), "independent_case_count": len({it["canonical_case_id"] or it["work_id"] for it in items}),
        "views": _sum_field(chosen, "views")[0], "saves": _sum_field(chosen, "saves")[0],
        "shares": _sum_field(chosen, "shares")[0], "post_new_followers": sum_followers,
        "followers_per_1000_views": round(sum_followers / sum_views * 1000.0, 3) if sum_views > 0 else None,
    }
    return {
        "ranking_metric": metric, "items": items, "totals": totals,
        "missing_metric_counts": {m: sum(1 for it in items if it.get(m) is None) for m in MODE_METRICS},
    }


def _field_stat(snaps: Sequence[Mapping[str, Any]], field: str) -> Dict[str, Any]:
    total, count = _sum_field(snaps, field)
    n = len(snaps)
    zero_count = sum(1 for s in snaps if s["metrics"].get(field) == 0)
    return {"total": total, "observed_count": count, "missing_count": n - count, "zero_count": zero_count, "denominator": n}


def _build_goal_layer_summary(snaps: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    views_total, _ = _sum_field(snaps, "views")
    followers_total, _ = _sum_field(snaps, "post_new_followers")
    saves_total, _ = _sum_field(snaps, "saves")
    shares_total, _ = _sum_field(snaps, "shares")
    return {
        "exposure": {f: _field_stat(snaps, f) for f in ("views", "impressions", "reach")},
        "follower_growth": {
            "post_new_followers": _field_stat(snaps, "post_new_followers"),
            "followers_per_1000_views": round(followers_total / views_total * 1000.0, 3) if views_total > 0 else None,
            "denominator_views": views_total,
            "note": "单帖新粉只用 post_new_followers；账号日净涨粉在 account_level_deltas 单独呈现，从不摊派到单帖",
        },
        "professional_recognition": {
            "saves": _field_stat(snaps, "saves"), "shares": _field_stat(snaps, "shares"),
            "substantive_questions": _field_stat(snaps, "substantive_questions"),
            "likes": _field_stat(snaps, "likes"), "comments": _field_stat(snaps, "comments"),
            "saves_rate": round(saves_total / views_total, 4) if views_total > 0 else None,
            "share_rate": round(shares_total / views_total, 4) if views_total > 0 else None,
            "denominator_views": views_total, "note": "likes 与 comments 单列存储，不与专业信任指标混算",
        },
        "real_usage": {
            "usage_reports": _field_stat(snaps, "usage_reports"), "second_use": _field_stat(snaps, "second_use"),
            "attributed_github_stars": _field_stat(snaps, "attributed_github_stars"),
            "attributed_github_forks": _field_stat(snaps, "attributed_github_forks"),
            "note": "只统计显式 attributed_github_stars/forks；仓库日增 star/fork 归属 account_daily_deltas，不自动算到单帖",
        },
    }


def review_content_portfolio(
    store: PaceStore, *, account_id: str = "default", window_hours: Optional[float] = 168.0, top_n: int = 5,
    include_immature: bool = False, include_unknown_window: bool = True, include_boosted: bool = False,
    matured_only: bool = False, snapshots: Optional[Sequence[Mapping[str, Any]]] = None,
    account_daily_deltas: Optional[Sequence[Mapping[str, Any]]] = None, traffic_mode: Optional[str] = None,
    include_all_reported: bool = False,
) -> Dict[str, Any]:
    ledger = _load_snapshot_ledger(store, account_id)
    raw_rows = list(snapshots) if snapshots is not None else list(ledger["snapshots"].values())
    norm_rows = [_coerce_snapshot(r, window_hours if window_hours is not None else 168.0) for r in raw_rows]
    allowed_modes = {"organic"}
    if include_boosted:
        allowed_modes.add("boosted")
    if include_all_reported:
        allowed_modes.add("all_reported")
    filtered: List[Dict[str, Any]] = []
    for s in norm_rows:
        if window_hours is not None and float(s["window_hours"]) != float(window_hours):
            continue
        if traffic_mode is not None:
            if s["traffic_mode"] != traffic_mode:
                continue
        elif s["traffic_mode"] not in allowed_modes:
            continue
        if matured_only and s["maturity"] != "matured":
            continue
        if not matured_only:
            if s["maturity"] == "immature" and not include_immature:
                continue
            if s["maturity"] == "unknown_window" and not include_unknown_window:
                continue
        filtered.append(s)
    maturity_counts = {m: sum(1 for s in filtered if s["maturity"] == m) for m in ("matured", "immature", "unknown_window")}
    if not filtered:
        verdict, verdict_note = aggregate_checks(unchecked=1), "筛选条件下没有可用快照；缺数据返回 UNPROVEN，不用未成熟或缺失值冒充。"
    elif all(s["maturity"] == "matured" for s in filtered) and all(s["traffic_mode"] == "organic" for s in filtered):
        verdict, verdict_note = aggregate_checks(), "筛选后快照全部处于已满窗口且均为自然流量；四项目标层仍分开呈现，不合并打分。"
    else:
        verdict, verdict_note = aggregate_checks(warnings=1), "样本中含未知窗口快照或非纯自然流量（boosted/all_reported），仅作描述性参考；严格横向比较请用 matured_only=True。"
    deltas = list(account_daily_deltas) if account_daily_deltas is not None else list(ledger.get("account_daily_deltas") or [])
    doc = {
        "schema": SCHEMA_BRAND_PORTFOLIO_REVIEW, "review_id": make_id("bpr"), "account_id": account_id,
        "window_hours": window_hours, "verdict": verdict, "verdict_note": verdict_note,
        "sample_size": len(filtered), "filtered_out_count": len(norm_rows) - len(filtered), "maturity_counts": maturity_counts,
        "traffic_mode_note": "默认仅统计 organic 自然流量；boosted 需 include_boosted=True；all_reported 平台全量口径需 include_all_reported=True 或显式 traffic_mode='all_reported'。",
        "selection_modes": {m: _selection_mode_entry(filtered, m, top_n) for m in MODE_METRICS},
        "goal_layer_summary": _build_goal_layer_summary(filtered),
        "account_level_deltas": {
            "allocated_to_posts": False, "deltas": deltas,
            "account_net_new_followers_sum": sum(d["account_net_new_followers"] for d in deltas if isinstance(d, Mapping) and _num(d.get("account_net_new_followers"))),
        },
        "causality": "not_claimed",
        "observation_note": "快照对比只说明相关性，不主张因果；未知观察窗口不按 7 天折算；跨平台同 canonical_case_id 在独立案例数中只计一次；默认 include_boosted=False 仅保留 organic，平台全量 all_reported 不与纯自然流量混排，除非显式 include_all_reported=True 或指定 traffic_mode。",
        "created_at": utc_now_iso(),
    }
    store.save_artifact("decisions", _safe_artifact_id(doc["review_id"]), doc)
    return doc


def _reader_question_count(profile: Mapping[str, Any]) -> int:
    explicit = profile.get("specific_question_count")
    return int(explicit) if _num(explicit) else len(profile.get("specific_questions") or [])


def _vp_reader_signals(vp_id: str, vp_work_ids: set, profiles: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    matched = [p for p in profiles if vp_id in (p.get("viewpoint_ids") or []) or bool(set(p.get("work_ids") or []) & vp_work_ids)]
    specific_q = sum(_reader_question_count(p) for p in matched)
    counterex = sum(int(p.get("counterexample_count") or 0) for p in matched)
    verification_return = sum(int(p.get("verification_count") or 0) + int(p.get("second_use_count") or 0) for p in matched)
    repeat_readers = sum(1 for p in matched if p.get("is_repeat_reader"))
    open_questions: List[str] = []
    for p in matched:
        q = str(p.get("open_question") or "").strip()
        if q and q not in open_questions:
            open_questions.append(q)
    return {
        "matched_profiles": len(matched), "specific_question_count": specific_q, "counterexample_count": counterex,
        "verification_return_count": verification_return, "repeat_reader_count": repeat_readers, "open_questions": open_questions,
    }


def _vp_traction(vp_snaps: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    matured = [s for s in vp_snaps if s.get("maturity") == "matured" and s.get("traffic_mode") == "organic"]
    views, _ = _sum_field(matured, "views")
    followers, follower_count = _sum_field(matured, "post_new_followers")
    saves, save_count = _sum_field(matured, "saves")
    shares, share_count = _sum_field(matured, "shares")
    questions, _ = _sum_field(matured, "substantive_questions")
    fpv = (float(followers) / float(views) * 1000.0) if views > 0 and follower_count > 0 else None
    save_rate = (float(saves) / float(views)) if views > 0 and save_count > 0 else None
    share_rate = (float(shares) / float(views)) if views > 0 and share_count > 0 else None
    traffic_without_trust = bool(views >= 1000 and follower_count > 0 and followers == 0 and save_count > 0 and saves == 0)
    return {
        "matured_count": len(matured), "views": views, "post_new_followers": followers, "post_new_followers_observed_count": follower_count,
        "saves": saves, "save_observed_count": save_count, "shares": shares, "substantive_questions": questions,
        "followers_per_1000_views": round(fpv, 4) if fpv is not None else None,
        "save_rate": round(save_rate, 5) if save_rate is not None else None,
        "share_rate": round(share_rate, 5) if share_rate is not None else None,
        "traffic_without_trust": traffic_without_trust,
        "matured_traction_positive": bool(matured and (views > 0 or saves > 0 or followers > 0 or shares > 0)),
    }


def _score_vp(signals: Mapping[str, Any], traction: Mapping[str, Any], fresh_verified_count: int) -> Dict[str, Any]:
    reader_core = min(30.0, 4 * signals["verification_return_count"] + 3 * signals["counterexample_count"] + 2 * signals["specific_question_count"])
    reader_pull = min(40.0, reader_core + 2.0 * min(signals["repeat_reader_count"], 5))
    trust_base = min(12.0, traction["followers_per_1000_views"] or 0.0) + min(12.0, (traction["save_rate"] or 0.0) * 200.0) + min(8.0, (traction["share_rate"] or 0.0) * 200.0)
    trust_penalty = 5.0 if traction["traffic_without_trust"] else 0.0
    trust_score = max(0.0, trust_base - trust_penalty)
    fresh_score = min(3.0 * fresh_verified_count, 18.0)
    continuity_penalty = -10.0 if (fresh_verified_count == 0 and signals["specific_question_count"] == 0 and signals["counterexample_count"] == 0) else 0.0
    notes: List[str] = []
    if traction["traffic_without_trust"]:
        notes.append("views 已达 1000+ 但单帖新粉为 0 且收藏为 0，触发 traffic_without_trust 扣分（-5）")
    if continuity_penalty < 0:
        notes.append("无未用已核验证据且无新具体提问/反例，纯重复改写风险 continuity_penalty=-10")
    return {
        "reader_pull_score": round(reader_pull, 3), "trust_traction_score": round(trust_score, 3),
        "fresh_evidence_score": round(fresh_score, 3), "continuity_penalty": continuity_penalty,
        "total_score": round(reader_pull + trust_score + fresh_score + continuity_penalty, 3),
        "matured_traction": dict(traction), "reader_signals": {k: v for k, v in signals.items() if k != "open_questions"},
        "notes": notes,
    }


def _base_next_decision_doc(account_id: str, as_of_date: str, weekly_hour_budget: float, prior_planned_action: str) -> Dict[str, Any]:
    return {
        "decision_id": make_id("bnd"), "schema": SCHEMA_BRAND_NEXT_DECISION, "account_id": account_id, "as_of_date": as_of_date,
        "viewpoint_id": None, "statement": "", "theme": "", "verdict": aggregate_checks(unchecked=1), "score_breakdown": {},
        "new_evidence_to_use": [], "evidence_to_collect": [], "who_to_validate_with": [], "validation_candidate_gap": True,
        "validation_target_profile": "", "one_thing_to_do": "", "weekly_hour_budget": weekly_hour_budget, "counterfactual": None,
        "prior_planned_action": prior_planned_action, "changed_vs_prior_plan": None, "decision_change_dimensions": [],
        "positioning_confirmed": False, "tie_status": "unique_top", "tied_viewpoint_ids": [], "tie_disclosure": "",
        "proposed_decision": None, "stop_conditions": list(DEFAULT_STOP_CONDITIONS), "created_at": utc_now_iso(),
    }


def _compute_recommendation_core(store: PaceStore, account_id: str = "default", weekly_hour_budget: float = 6.0) -> Dict[str, Any]:
    """Pure non-persisting recommendation core computed only from store state; never reads prior plans."""
    core_vps = [v for v in list_core_viewpoints(store, account_id=account_id) if v.get("status") == "active"]
    pos = get_brand_positioning(store, account_id=account_id)
    positioning_confirmed = bool(pos and pos.get("status") == "CONFIRMED")
    if not core_vps:
        return {
            "viewpoint_id": None, "statement": "", "theme": "", "verdict": aggregate_checks(unchecked=1), "proposed_decision": None,
            "score_breakdown": {"candidate_scores": [], "rule": "先确认定位并录入 5-10 个真实决策观点后再评分；不读取原计划"},
            "new_evidence_to_use": [], "evidence_to_collect": [], "who_to_validate_with": [], "validation_candidate_gap": True,
            "validation_target_profile": "", "one_thing_to_do": "先确认品牌定位（核心主张与目标读者），再从真实决策记录中录入 5–10 条核心观点及各自实测证据，不在零观点状态下凭空选题。",
            "tie_status": "unique_top", "tied_viewpoint_ids": [], "tie_disclosure": "", "positioning_confirmed": positioning_confirmed,
            "weekly_hour_budget": weekly_hour_budget, "stop_conditions": list(DEFAULT_STOP_CONDITIONS),
        }

    ledger = _load_snapshot_ledger(store, account_id)
    profiles = list_reader_profiles(store, account_id=account_id)
    used_by_vp: Dict[str, set] = {}
    works_by_vp: Dict[str, set] = {}
    snaps_by_vp: Dict[str, List[Mapping[str, Any]]] = {}
    for s in ledger["snapshots"].values():
        vp_key = s.get("viewpoint_id")
        if vp_key:
            used_by_vp.setdefault(vp_key, set()).update(s.get("evidence_ids") or [])
            works_by_vp.setdefault(vp_key, set()).add(s.get("work_id"))
            snaps_by_vp.setdefault(vp_key, []).append(s)

    scored: List[Dict[str, Any]] = []
    for vp in core_vps:
        vp_id = str(vp["viewpoint_id"])
        used = used_by_vp.get(vp_id, set())
        evidence = list(vp.get("evidence") or [])
        fresh_verified = [e for e in evidence if e.get("verified") and not e.get("already_published") and e.get("evidence_id") not in used]
        fresh_unverified = [e for e in evidence if not e.get("verified") and not e.get("already_published") and e.get("evidence_id") not in used]
        signals = _vp_reader_signals(vp_id, works_by_vp.get(vp_id, set()), profiles)
        traction = _vp_traction(snaps_by_vp.get(vp_id, []))
        scored.append({"vp": vp, "fresh_verified": fresh_verified, "fresh_unverified": fresh_unverified,
                       "signals": signals, "traction": traction, "breakdown": _score_vp(signals, traction, len(fresh_verified))})
    scored.sort(key=lambda item: (-item["breakdown"]["total_score"], str(item["vp"]["viewpoint_id"])))
    top_score = scored[0]["breakdown"]["total_score"]
    tied_ids = sorted(str(item["vp"]["viewpoint_id"]) for item in scored if abs(item["breakdown"]["total_score"] - top_score) < 1e-9)
    tie_status = "tied" if len(tied_ids) > 1 else "unique_top"
    tie_disclosure = "多个观点总分相同，固定按 viewpoint_id 字典序破平；破平不代表该观点拥有更强证据或已被验证更优" if tie_status == "tied" else ""

    top = scored[0]
    vp, traction, signals = top["vp"], top["traction"], top["signals"]
    vp_id, fresh_verified, fresh_unverified = str(vp["viewpoint_id"]), top["fresh_verified"], top["fresh_unverified"]
    full_support = tie_status == "unique_top" and bool(fresh_verified) and bool(traction["matured_traction_positive"] or top["breakdown"]["reader_pull_score"] > 0)
    verdict = aggregate_checks(warnings=0 if full_support else 1)

    new_evidence_to_use = [{"evidence_id": e.get("evidence_id"), "kind": e.get("kind"), "summary": e.get("summary"), "source_ref": e.get("source_ref")} for e in fresh_verified[:3]]
    evidence_to_collect: List[Dict[str, Any]] = []
    if not new_evidence_to_use:
        if signals["open_questions"]:
            for q in signals["open_questions"][:3]:
                evidence_to_collect.append({"type": "reader_question_evidence_gap", "status": "to_collect_and_verify",
                                            "description": "收集并核验可回答读者问题「%s」的反例或实测样本" % q})
        else:
            evidence_to_collect.append({"type": "general_evidence_gap", "status": "to_collect_and_verify",
                                        "description": "为观点「%s」补一条尚未发布过的实测案例、反例或适用边界，核验后再写" % (vp.get("statement") or vp_id)})
    for e in fresh_unverified:
        evidence_to_collect.append({"type": "unverified_existing_evidence", "evidence_id": e.get("evidence_id"), "summary": e.get("summary"),
                                    "source_ref": e.get("source_ref"), "status": "pending_verification",
                                    "description": "已有线索「%s」尚未核验，核验通过后再作为论据使用" % (e.get("summary") or "")})

    candidates = list_relationship_candidates(store, account_id=account_id, viewpoint_id=vp_id, limit=3)
    who_to_validate_with = [{
        "reader_id": c.get("reader_id"), "channel": c.get("channel"),
        "reason": "%s；重复读者=%s" % (c.get("why_candidate") or "", "是" if c.get("is_repeat_reader") else "否"),
        "suggested_ask": c.get("suggested_ask") or "",
    } for c in (candidates or [])]
    validation_candidate_gap = not who_to_validate_with
    target_profile = "遇到同类决策的硬件/AI 产品同行，愿意拿一条真实样本按验收单复测并指出不成立步骤" if validation_candidate_gap else ""
    if new_evidence_to_use:
        evidence_desc = "使用尚未发布过的已核验新证据「%s」等 %d 条" % (new_evidence_to_use[0]["summary"], len(new_evidence_to_use))
    else:
        evidence_desc = "先补齐并核验新证据（%s），未核验前不写成事实" % (evidence_to_collect[0]["description"] if evidence_to_collect else "实测案例或反例")
    whom_desc = ("优先找读者 " + "、".join(str(w["reader_id"]) for w in who_to_validate_with)) if who_to_validate_with else ("找目标同行：" + target_profile)
    one_thing = "本周围绕「%s」（%s）这一件事推进：%s，并%s。" % (vp.get("theme") or vp_id, (vp.get("statement") or "")[:80], evidence_desc, whom_desc)
    proposed_decision = {
        "viewpoint_id": vp_id or "", "evidence_ids": sorted(str(e["evidence_id"]) for e in new_evidence_to_use if e.get("evidence_id")),
        "action_type": ("collect_evidence" if not new_evidence_to_use else ("validate_with_reader" if who_to_validate_with else "publish_angle")),
        "target_reader_ids": sorted(str(w["reader_id"]) for w in who_to_validate_with if w.get("reader_id")),
        "channel": str(who_to_validate_with[0].get("channel") or "") if who_to_validate_with else "",
    }
    breakdown_out = dict(top["breakdown"])
    breakdown_out["candidate_scores"] = [{
        "viewpoint_id": str(item["vp"]["viewpoint_id"]), "theme": item["vp"].get("theme") or "", "total_score": item["breakdown"]["total_score"],
        "breakdown": {k: item["breakdown"][k] for k in ("reader_pull_score", "trust_traction_score", "fresh_evidence_score", "continuity_penalty")},
    } for item in scored]
    breakdown_out.update({"rule": RECOMMENDATION_RULE, "tie_status": tie_status})
    return {
        "viewpoint_id": vp_id, "statement": vp.get("statement") or "", "theme": vp.get("theme") or "", "verdict": verdict,
        "score_breakdown": breakdown_out, "new_evidence_to_use": new_evidence_to_use, "evidence_to_collect": evidence_to_collect,
        "who_to_validate_with": who_to_validate_with, "validation_candidate_gap": validation_candidate_gap, "tie_status": tie_status,
        "validation_target_profile": target_profile, "one_thing_to_do": one_thing, "tied_viewpoint_ids": tied_ids,
        "tie_disclosure": tie_disclosure, "proposed_decision": proposed_decision, "stop_conditions": list(DEFAULT_STOP_CONDITIONS),
        "positioning_confirmed": positioning_confirmed, "weekly_hour_budget": weekly_hour_budget,
    }


def recommend_next_week(
    store: PaceStore, *, account_id: str = "default", as_of_date: str = "", weekly_hour_budget: float = 6.0,
    prior_planned_action: str = "", prior_plan: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    core = _compute_recommendation_core(store, account_id=account_id, weekly_hour_budget=weekly_hour_budget)
    prior_input: Optional[Mapping[str, Any]]
    if isinstance(prior_plan, Mapping):
        prior_input = prior_plan
    elif str(prior_planned_action or "").strip():
        prior_input = {"__unstructured__": str(prior_planned_action)}
    else:
        prior_input = None
    what_changed = compare_decision_signatures(prior_input, core.get("proposed_decision"), missing_status="PRIOR_PLAN_NOT_PROVIDED")
    doc = _base_next_decision_doc(account_id, as_of_date, weekly_hour_budget, str(prior_planned_action or ""))
    doc.update(core)
    doc.update({
        "changed_vs_prior_plan": what_changed["changed"],
        "decision_change_dimensions": list(what_changed["changed_dimensions"]),
        "counterfactual": {
            "without_adovo": what_changed["before"], "with_adovo": what_changed["after"], "what_changed": what_changed,
            "did_it_help": {"verdict": aggregate_checks(unchecked=1), "reason": "建议刚生成，尚未执行并经过完整观察窗；结果评估见 evaluate_selection_against_outcomes / 周复盘"},
        },
    })
    store.save_artifact("decisions", _safe_artifact_id(doc["decision_id"]), doc)
    return doc


def _window_block(snaps: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    groups: Dict[Tuple[str, str, str], List[Mapping[str, Any]]] = {}
    for s in snaps:
        gkey = (s["platform"], s.get("format") or "default", s.get("traffic_mode") or "organic")
        groups.setdefault(gkey, []).append(s)
    out: List[Dict[str, Any]] = []
    for (platform, fmt, traffic), group in sorted(groups.items()):
        totals, missing_counts, metric_states = {}, {}, {}
        for field in WINDOW_TOTAL_FIELDS:
            values = [s["metrics"][field] for s in group if s["metrics"].get(field) is not None]
            totals[field] = sum(values) if values else None
            missing_counts[field] = len(group) - len(values)
            metric_states[field] = _group_metric_state(group, field)
        totals["missing_counts"] = missing_counts
        maturities = [s["maturity"] for s in group]
        if group and all(m == "matured" for m in maturities):
            window_status = "settled_matured"
        elif any(m == "matured" for m in maturities):
            window_status = "partially_immature"
        elif group and all(m == "unknown_window" for m in maturities):
            window_status = "unknown_window"
        else:
            window_status = "immature"
        out.append({
            "platform": platform, "format": fmt, "traffic_mode": traffic,
            "observation_note": "同平台×同形式×同流量类型分组；缺失指标保持 None 不计 0；不同窗口成熟状态不合并折算。",
            "snapshots": [{
                "snapshot_key": s["snapshot_key"], "work_id": s["work_id"], "window_hours": s["window_hours"],
                "elapsed_hours": s["elapsed_hours"], "maturity": s["maturity"], "metrics": s["metrics"],
                "metric_states": {f: _metric_state(s["metrics"], f) for f in WINDOW_TOTAL_FIELDS},
                "source_ref": s.get("source_ref") or "",
            } for s in group],
            "totals": totals, "metric_states": metric_states, "window_status": window_status,
        })
    return out


def _load_latest_weekly_review(store: PaceStore, account_id: str) -> Optional[Dict[str, Any]]:
    try:
        ptr = store.load_artifact("memory", _aid("brand_weekly_review_latest", account_id))
    except FileNotFoundError:
        return None
    if isinstance(ptr, Mapping) and isinstance(ptr.get("next_week_decision"), Mapping):
        return dict(ptr)
    if isinstance(ptr, Mapping) and ptr.get("review_id"):
        try:
            return store.load_artifact("decisions", _safe_artifact_id(ptr["review_id"]))
        except FileNotFoundError:
            return None
    return None


def build_weekly_review(
    store: PaceStore, *, account_id: str = "default", period_label: str = "", work_ids: Sequence[str] = (),
    viewpoint_id: Optional[str] = None, goal_and_audience: str = "", claim: str = "",
    new_evidence_refs: Sequence[str] = (), planned_work_ids: Sequence[str] = (), related_asset_refs: Sequence[str] = (),
    published_links: Optional[Mapping[str, Any]] = None, prior_planned_action: str = "",
    next_action_override: Optional[str] = None, as_of_date: str = "", prior_plan: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    ledger = _load_snapshot_ledger(store, account_id)
    all_snaps = list(ledger["snapshots"].values())
    work_list = list(work_ids or ())
    work_set = set(work_list)
    vp_snaps = [s for s in all_snaps if s.get("viewpoint_id") == viewpoint_id] if viewpoint_id else []
    work_snaps = [s for s in all_snaps if s.get("work_id") in work_set] if work_set else []
    vp_id = viewpoint_id
    if not vp_id and work_snaps:
        vp_id = next((s["viewpoint_id"] for s in work_snaps if s.get("viewpoint_id")), None)

    vp_map = load_viewpoint_ledger(store, account_id=account_id).get("viewpoints") or {}
    vp = vp_map.get(vp_id) if vp_id else None
    vp_evidence = list(vp.get("evidence") or []) if vp else []
    global_evidence: Dict[str, Dict[str, Any]] = {}
    for item in vp_map.values():
        for e in item.get("evidence") or []:
            if e.get("evidence_id"):
                global_evidence[str(e["evidence_id"])] = e
    used_ids: set = set()
    for s in all_snaps:
        if vp_id and s.get("viewpoint_id") == vp_id:
            used_ids.update(s.get("evidence_ids") or [])
    refs = list(new_evidence_refs or ())
    if refs:
        selected_ev = [global_evidence[str(r)] for r in refs if str(r) in global_evidence]
        unresolved = [str(r) for r in refs if str(r) not in global_evidence]
    else:
        selected_ev = [e for e in vp_evidence if e.get("verified") and e.get("evidence_id") not in used_ids]
        unresolved = []

    new_evidence_items = [{
        "evidence_id": e.get("evidence_id"), "summary": e.get("summary"), "kind": e.get("kind"), "source_ref": e.get("source_ref"),
        "verified": bool(e.get("verified")), "evidence_label": "verified_observed" if e.get("verified") else "hypothesis_or_unverified",
    } for e in selected_ev]
    links = dict(published_links or {})
    pub_status = "receipt_or_link_recorded" if (any(bool(v) for v in links.values()) or any(s.get("source_ref") for s in work_snaps)) else "planned_or_unconfirmed"
    theme = (vp.get("theme") if vp else "") or ""
    line_goal = {"text": goal_and_audience or "", "viewpoint_id": vp_id, "theme": theme}
    line_claim = {
        "claim": claim or "", "viewpoint_id": vp_id, "new_evidence": new_evidence_items, "unresolved_evidence_refs": unresolved,
        "note": "evidence_label=verified_observed 为已核验实测；hypothesis_or_unverified 为假设或未核验材料，不得写成事实。",
    }
    line_works = {
        "planned_work_ids": list(planned_work_ids or ()), "actual_work_ids": work_list, "published_links": links,
        "related_asset_refs": list(related_asset_refs or ()), "publication_evidence_status": pub_status,
    }

    metric_snaps = work_snaps if work_list else (vp_snaps if vp_id else [])
    line_metrics = {
        "24h": _window_block([s for s in metric_snaps if float(s.get("window_hours") or 0) == 24.0]),
        "7d": _window_block([s for s in metric_snaps if float(s.get("window_hours") or 0) == 168.0]),
    }
    relevant_work_ids = set(work_list) | {s["work_id"] for s in vp_snaps}
    profiles = list_reader_profiles(store, account_id=account_id)
    if vp_id or work_list:
        profiles = [p for p in profiles if (vp_id and vp_id in (p.get("viewpoint_ids") or [])) or bool(set(p.get("work_ids") or []) & relevant_work_ids)]
    reader_rows = []
    for p in profiles:
        records = p.get("verification_records") or []
        first_rec = (records[0].get("evidence_ref") or records[0].get("summary") or None) if records else None
        second_use = int(p.get("second_use_count") or 0) > 0
        observed = bool(first_rec or second_use or p.get("second_feedback_on_different_date"))
        reader_rows.append({
            "reader_id": p.get("reader_id"), "channel": p.get("channel"), "first_specific_question": p.get("first_specific_question") or "",
            "second_feedback_on_different_date": bool(p.get("second_feedback_on_different_date")), "verification_record": first_rec,
            "second_use_observed": second_use, "repeat_reader": bool(p.get("is_repeat_reader")),
            "status": "observed" if observed else "pending_observation",
        })
    scope_snaps = work_snaps if work_list else vp_snaps
    has_28d_matured = any(float(s.get("window_hours") or 0) >= 672.0 and s.get("maturity") == "matured" for s in scope_snaps)
    line_readers = {
        "rows": reader_rows, "status_28d": "28d_window_matured" if has_28d_matured else "pending_28d_observation",
        "status_28d_rule": "存在窗口 >= 672h 且已满窗口的快照记为 28d_window_matured；否则记为 pending_28d_observation（含未满 28 天或未知窗口）。",
        "recall_check": summarize_relationships(store, account_id=account_id).get("recall_check") or {},
    }

    rec = recommend_next_week(store, account_id=account_id, as_of_date=as_of_date, prior_planned_action=prior_planned_action, prior_plan=prior_plan)
    current_one = next_action_override if (next_action_override and str(next_action_override).strip()) else rec["one_thing_to_do"]
    next_block = {
        "decision_id": rec["decision_id"], "viewpoint_id": rec["viewpoint_id"], "statement": rec["statement"], "theme": rec["theme"],
        "verdict": rec["verdict"], "one_thing_to_do": current_one, "recommended_one_thing_to_do": rec["one_thing_to_do"],
        "new_evidence_to_use": rec["new_evidence_to_use"], "evidence_to_collect": rec["evidence_to_collect"],
        "who_to_validate_with": rec["who_to_validate_with"], "changed_vs_prior_plan": rec["changed_vs_prior_plan"],
        "validation_candidate_gap": rec["validation_candidate_gap"], "proposed_decision": rec.get("proposed_decision"),
        "tie_status": rec.get("tie_status"), "counterfactual": rec.get("counterfactual"),
    }
    prior_review = _load_latest_weekly_review(store, account_id)
    last_sig = None
    if isinstance(prior_review, Mapping) and isinstance(prior_review.get("next_week_decision"), Mapping):
        last_sig = prior_review["next_week_decision"].get("proposed_decision")
    cmp_last = compare_decision_signatures(last_sig, next_block.get("proposed_decision"), missing_status="NO_PREVIOUS_REVIEW")
    decision_changed = cmp_last["changed"]
    has_observed_metric = any(s["metrics"].get(field) is not None for s in metric_snaps for field in WINDOW_TOTAL_FIELDS)
    verdict = aggregate_checks(warnings=0 if (pub_status == "receipt_or_link_recorded" and has_observed_metric) else 1)
    doc = {
        "schema": SCHEMA_BRAND_WEEKLY_REVIEW, "review_id": make_id("bwr"), "account_id": account_id,
        "period_label": period_label, "as_of_date": as_of_date,
        "six_lines": {
            "goal_audience": line_goal, "claim_evidence": line_claim, "works_assets": line_works,
            "metrics_24h_7d": line_metrics, "readers_28d_followup": line_readers, "next_week_decision": next_block,
        },
        "next_week_decision": next_block, "verdict": verdict, "weekly_hour_budget": rec["weekly_hour_budget"],
        "changed_vs_prior_plan": rec["changed_vs_prior_plan"], "decision_changed_vs_last_review": decision_changed,
        "decision_changed_dimensions_vs_last_review": list(cmp_last["changed_dimensions"]), "counterfactual": rec.get("counterfactual"),
        "evidence_boundary": (
            "发布回执以非空链接/快照 source_ref 为准，计划清单不算已发布。\n"
            "缺失指标保持 None，不用 0 填充；24h/7d 与付费/自然流量分开呈现。\n"
            "实测证据标 verified_observed，未核验材料标 hypothesis_or_unverified。\n"
            "相关性不作因果断言；停止条件沿用下周决策中的 stop_conditions。"
        ),
        "created_at": utc_now_iso(),
    }
    store.save_artifact("decisions", _safe_artifact_id(doc["review_id"]), doc)
    store.save_artifact("memory", _aid("brand_weekly_review_latest", account_id), {
        "schema": SCHEMA_BRAND_WEEKLY_REVIEW, "review_id": doc["review_id"], "account_id": account_id,
        "next_week_decision": next_block, "updated_at": utc_now_iso(),
    })
    return doc
