"""Reader relationship ledger with deduplication and cross-platform identity rules."""
from __future__ import annotations

import hashlib
import re
from datetime import date
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from ..schemas import canonical_sha256, make_id, utc_now_iso
from ..store import PaceStore

SCHEMA_BRAND_RELATIONSHIP_LEDGER = "adovo.brand-relationship-ledger/1"
SCHEMA_BRAND_RELATIONSHIP_SUMMARY = "adovo.brand-relationship-summary/1"
SCHEMA_BRAND_READER_IMPORT = "adovo.brand-reader-import/1"

MEANINGFUL_EVENT_TYPES = (
    "specific_question",
    "counterexample",
    "verification",
    "second_use",
    "collaboration",
    "paraphrase",
)
LOW_SIGNAL_EVENT_TYPES = ("like", "generic_comment", "self_reply", "bot")
_COUNTED_TYPES = (
    "specific_question",
    "counterexample",
    "verification",
    "second_use",
    "collaboration",
    "paraphrase",
)

_IMPORT_FALLBACKS: Dict[str, Tuple[str, ...]] = {
    "reader_id": ("reader_id", "reader_anon_id", "anon_reader_id"),
    "event_id": ("comment_id", "event_id", "id", "msg_id"),
    "channel": ("channel",),
    "occurred_on": ("occurred_on", "date", "published_at", "created_at"),
    "event_type": ("event_type", "event", "type"),
    "work_id": ("work_id",),
    "viewpoint_id": ("viewpoint_id",),
    "summary": ("summary", "text", "content", "comment", "excerpt"),
    "evidence_ref": ("evidence_ref", "receipt_ref", "url"),
    "asset_ref": ("asset_ref", "asset_id"),
}


def _aid(account_id: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_.-]", "_", str(account_id or "default"))
    return "brand_relationships_%s" % cleaned


def _compute_cross_work_usage_links(events: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    groups: Dict[str, List[Mapping[str, Any]]] = {}
    for ev in events:
        groups.setdefault(str(ev.get("person_key") or ""), []).append(ev)

    raw_links: List[Dict[str, Any]] = []
    for person_key in sorted(groups):
        group = groups[person_key]
        for ev in group:
            if ev.get("event_type") not in ("verification", "second_use"):
                continue
            usage_date = str(ev.get("occurred_on") or "")
            if not usage_date:
                continue
            try:
                usage_d = date.fromisoformat(usage_date)
            except ValueError:
                continue
            ev_work = str(ev.get("work_id") or "")
            ev_asset = str(ev.get("asset_ref") or "")
            candidates: List[Mapping[str, Any]] = []
            for prior in group:
                src_date = str(prior.get("occurred_on") or "")
                if not src_date or src_date >= usage_date:
                    continue
                prior_work = str(prior.get("work_id") or "")
                prior_asset = str(prior.get("asset_ref") or "")
                cross_work = bool(prior_work and ev_work and prior_work != ev_work)
                same_asset = bool(ev_asset and prior_asset == ev_asset and prior_work != ev_work)
                if cross_work or same_asset:
                    candidates.append(prior)

            candidates.sort(key=lambda p: (str(p.get("occurred_on") or ""), str(p.get("work_id") or "")))
            distinct_priors: List[Mapping[str, Any]] = []
            seen_touch: set = set()
            for prior in reversed(candidates):
                touch_key = (str(prior.get("work_id") or ""), str(prior.get("occurred_on") or ""))
                if touch_key not in seen_touch:
                    seen_touch.add(touch_key)
                    distinct_priors.append(prior)
                if len(distinct_priors) >= 20:
                    break

            for prior in distinct_priors:
                src_date = str(prior.get("occurred_on") or "")
                try:
                    src_d = date.fromisoformat(src_date)
                except ValueError:
                    continue
                raw_links.append({
                    "reader_id": str(ev.get("reader_id") or ""),
                    "person_key": person_key,
                    "source_work_id": str(prior.get("work_id") or ""),
                    "source_date": src_date,
                    "usage_work_id": ev_work,
                    "usage_date": usage_date,
                    "asset_ref": str(ev.get("asset_ref") or prior.get("asset_ref") or ""),
                    "outcome_type": str(ev.get("event_type") or ""),
                    "evidence_ref": str(ev.get("evidence_ref") or ""),
                    "days_between": (usage_d - src_d).days,
                })

    deduped: Dict[Tuple[Any, ...], Dict[str, Any]] = {}
    for link in raw_links:
        key = (
            link["person_key"], link["source_work_id"], link["source_date"],
            link["usage_work_id"], link["usage_date"], link["outcome_type"], link["evidence_ref"],
        )
        deduped.setdefault(key, link)
    ordered = sorted(
        deduped.values(),
        key=lambda l: (l["usage_date"], l["person_key"], l["source_date"], l["source_work_id"]),
    )
    return ordered


def _load_ledger(store: PaceStore, account_id: str) -> Dict[str, Any]:
    try:
        ledger = store.load_artifact("memory", _aid(account_id))
    except FileNotFoundError:
        now = utc_now_iso()
        ledger = {
            "schema": SCHEMA_BRAND_RELATIONSHIP_LEDGER,
            "account_id": account_id,
            "readers": {},
            "events": [],
            "ignored_event_keys": [],
            "deduplicated_events": 0,
            "ignored_low_signal_events": 0,
            "cross_work_usage_links": [],
            "created_at": now,
            "updated_at": now,
        }
    ledger.setdefault("readers", {})
    ledger.setdefault("events", [])
    ledger.setdefault("ignored_event_keys", [])
    ledger.setdefault("deduplicated_events", 0)
    ledger.setdefault("ignored_low_signal_events", 0)
    ledger.setdefault("cross_work_usage_links", _compute_cross_work_usage_links(ledger["events"]))
    return ledger


def _rebuild_reader_profiles(events: Sequence[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    groups: Dict[str, List[Dict[str, Any]]] = {}
    for ev in events:
        groups.setdefault(ev["person_key"], []).append(ev)
    links = _compute_cross_work_usage_links(events)

    profiles: Dict[str, Dict[str, Any]] = {}
    for person_key in sorted(groups):
        raw_group = groups[person_key]
        group = sorted(
            enumerate(raw_group),
            key=lambda pair: (str(pair[1].get("occurred_on") or ""), pair[0]),
        )
        ordered = [ev for _, ev in group]
        reader_ids = list(dict.fromkeys(str(e["reader_id"]) for e in ordered))
        channels = list(dict.fromkeys(str(e["channel"]) for e in ordered))
        linked_identities: List[Dict[str, str]] = []
        seen_ident: set = set()
        for e in ordered:
            ident = (str(e["reader_id"]), str(e["channel"]))
            if ident not in seen_ident:
                seen_ident.add(ident)
                linked_identities.append({"reader_id": ident[0], "channel": ident[1]})

        dates = sorted({str(e["occurred_on"]) for e in ordered})
        work_ids = sorted({str(e.get("work_id") or "") for e in ordered if str(e.get("work_id") or "")})
        viewpoint_ids = sorted({str(e.get("viewpoint_id") or "") for e in ordered if str(e.get("viewpoint_id") or "")})
        counts = {
            "%s_count" % t: sum(1 for e in ordered if e["event_type"] == t)
            for t in _COUNTED_TYPES
        }
        verified_usage_count = sum(
            1 for e in ordered
            if e["event_type"] in ("verification", "second_use") and str(e.get("evidence_ref") or "").strip()
        )
        cross_work_usage_count = sum(1 for l in links if l["person_key"] == person_key)
        sq_events = [e for e in ordered if e["event_type"] == "specific_question"]
        specific_questions = [str(e.get("summary") or "") for e in sq_events if str(e.get("summary") or "")]
        verification_records = [
            {
                "occurred_on": e["occurred_on"],
                "work_id": e.get("work_id") or "",
                "evidence_ref": e.get("evidence_ref") or "",
                "summary": e.get("summary") or "",
            }
            for e in ordered
            if e["event_type"] == "verification"
        ]
        verification_count = counts["verification_count"]
        second_use_count = counts["second_use_count"]
        second_feedback_other_date = (
            len(dates) >= 2 and any(d > min(dates) for d in dates)
        ) or verification_count >= 1 or second_use_count >= 1
        is_repeat = (
            len(dates) >= 2 and len(work_ids) >= 2
        ) or verification_count >= 1 or second_use_count >= 1

        profile: Dict[str, Any] = {
            "reader_id": reader_ids[0],
            "person_key": person_key,
            "linked_identities": linked_identities,
            "channel": channels[0],
            "channels": sorted(channels),
            "interaction_dates": dates,
            "work_ids": work_ids,
            "viewpoint_ids": viewpoint_ids,
            "specific_questions": specific_questions,
            "first_specific_question": specific_questions[0] if specific_questions else "",
            "verification_records": verification_records,
            "second_feedback_on_different_date": bool(second_feedback_other_date),
            "is_repeat_reader": bool(is_repeat),
            "open_question": specific_questions[-1] if specific_questions else "",
            "last_feedback_summary": str(ordered[-1].get("summary") or ""),
            "last_event_date": max(dates),
            "signal_types": sorted({str(e["event_type"]) for e in ordered}),
            "verified_usage_count": verified_usage_count,
            "cross_work_usage_count": cross_work_usage_count,
        }
        profile.update(counts)
        profiles[person_key] = profile
    return profiles


def record_reader_event(
    store: PaceStore,
    *,
    account_id: str = "default",
    reader_id: str,
    channel: str,
    event_type: str,
    occurred_on: str,
    work_id: str = "",
    viewpoint_id: str = "",
    summary: str = "",
    evidence_ref: str = "",
    event_id: Optional[str] = None,
    cross_platform_confirmed: bool = False,
    canonical_person_key: str = "",
    asset_ref: str = "",
) -> Dict[str, Any]:
    """Record one reader interaction, deduplicating repeats and ignoring low signal.

    ``has_usage_record`` / usage metrics elsewhere count real usage signals
    (``second_use`` or ``verification``) rather than likes or generic praise.
    """
    rid = str(reader_id or "").strip()
    ch = str(channel or "").strip()
    date_str = str(occurred_on or "").strip()
    if not rid or not ch or not date_str:
        raise ValueError("reader_id, channel, and occurred_on (YYYY-MM-DD) are required")
    if event_type not in MEANINGFUL_EVENT_TYPES and event_type not in LOW_SIGNAL_EVENT_TYPES:
        raise ValueError("unsupported reader event_type: %r" % event_type)

    ledger = _load_ledger(store, account_id)
    norm_summary = re.sub(r"\s+", " ", (summary or "")).strip().lower()
    if event_id and str(event_id).strip():
        dedup_key = "eid:%s" % str(event_id).strip()
    else:
        dedup_key = canonical_sha256(
            [rid, event_type, date_str, work_id, evidence_ref, norm_summary]
        )
    seen_keys = {str(e.get("dedup_key")) for e in ledger["events"]} | {
        str(k) for k in ledger["ignored_event_keys"]
    }
    now = utc_now_iso()
    if dedup_key in seen_keys:
        ledger["deduplicated_events"] = int(ledger["deduplicated_events"]) + 1
        ledger["cross_work_usage_links"] = _compute_cross_work_usage_links(ledger["events"])
        ledger["updated_at"] = now
        store.save_artifact("memory", _aid(account_id), ledger)
        return ledger

    if event_type in LOW_SIGNAL_EVENT_TYPES:
        ledger["ignored_low_signal_events"] = int(ledger["ignored_low_signal_events"]) + 1
        ledger["ignored_event_keys"].append(dedup_key)
        ledger["cross_work_usage_links"] = _compute_cross_work_usage_links(ledger["events"])
        ledger["updated_at"] = now
        store.save_artifact("memory", _aid(account_id), ledger)
        return ledger

    confirmed = bool(cross_platform_confirmed and canonical_person_key.strip())
    if confirmed:
        person_key = str(canonical_person_key).strip()
    else:
        person_key = "%s:%s:%s" % (account_id, ch, rid)

    record = {
        "event_record_id": make_id("rev"),
        "event_id": event_id,
        "dedup_key": dedup_key,
        "reader_id": rid,
        "person_key": person_key,
        "channel": ch,
        "event_type": event_type,
        "occurred_on": date_str,
        "work_id": str(work_id or ""),
        "viewpoint_id": str(viewpoint_id or ""),
        "summary": str(summary or ""),
        "evidence_ref": str(evidence_ref or ""),
        "asset_ref": str(asset_ref or ""),
        "cross_platform_confirmed": confirmed,
        "recorded_at": now,
    }
    ledger["events"].append(record)
    ledger["readers"] = _rebuild_reader_profiles(ledger["events"])
    ledger["cross_work_usage_links"] = _compute_cross_work_usage_links(ledger["events"])
    ledger["updated_at"] = now
    store.save_artifact("memory", _aid(account_id), ledger)
    store.append_event(
        "brand.reader_event_recorded",
        {
            "account_id": account_id,
            "reader_id": rid,
            "channel": ch,
            "event_type": event_type,
            "occurred_on": date_str,
        },
    )
    return ledger


def _row_value(
    row: Mapping[str, Any],
    mapping: Optional[Mapping[str, str]],
    field: str,
    fallbacks: Sequence[str],
) -> Any:
    if mapping and field in mapping and mapping[field]:
        mapped_key = str(mapping[field])
        if not mapped_key.startswith("const:"):
            val = row.get(mapped_key)
            if val is not None and str(val).strip() != "":
                return val
    for key in fallbacks:
        val = row.get(key)
        if val is not None and str(val).strip() != "":
            return val
    return None


def import_reader_feedback_rows(
    store: PaceStore,
    *,
    account_id: str = "default",
    rows: Sequence[Mapping[str, Any]],
    source_ref: str,
    mapping: Optional[Mapping[str, str]] = None,
    default_channel: str = "",
    dry_run: bool = False,
) -> Dict[str, Any]:
    """Validate and import external feedback rows with anonymous IDs and dedup.

    Non-dry accounting is exact over ledger counter deltas: ``imported_events`` is
    the added ``events`` delta, ``duplicates_skipped`` is the ``deduplicated_events``
    delta, and ``low_signal_newly_counted`` is the ``ignored_low_signal_events``
    delta; these three sum to ``attempted_valid_rows``. In ``dry_run`` no store
    writes happen, ``imported_events`` is 0, and ``would_import`` holds the count
    of non-duplicate meaningful rows that would be added.
    """
    rows_list = list(rows or [])
    src = str(source_ref or "").strip()
    initial = _load_ledger(store, account_id)
    seen_keys = {str(e.get("dedup_key")) for e in initial["events"]} | {
        str(k) for k in initial["ignored_event_keys"]
    }
    sim_seen = set(seen_keys)

    ev_before = len(initial["events"])
    dedup_before = int(initial["deduplicated_events"] or 0)
    ignored_before = int(initial["ignored_low_signal_events"] or 0)

    skipped_reasons: List[Dict[str, Any]] = []
    skipped_invalid = 0
    attempted_valid_rows = 0
    would_import = 0
    dry_duplicates = 0
    low_signal_newly_counted = 0
    valid_parsed: List[Dict[str, Any]] = []

    mapping_used: Dict[str, str] = {}
    for field, fallbacks in _IMPORT_FALLBACKS.items():
        mapped = str(mapping[field]) if mapping and mapping.get(field) else ""
        mapping_used[field] = mapped or ("fallback:" + "|".join(fallbacks))

    def _skip(idx: int, reason: str) -> None:
        nonlocal skipped_invalid
        skipped_invalid += 1
        if len(skipped_reasons) < 50:
            skipped_reasons.append({"row_index": idx, "reason": reason})

    for idx, raw_row in enumerate(rows_list):
        if not isinstance(raw_row, Mapping):
            _skip(idx, "missing_reader_id")
            continue
        row: Mapping[str, Any] = raw_row
        ch_val = _row_value(row, mapping, "channel", _IMPORT_FALLBACKS["channel"])
        ch = str(ch_val or default_channel or "").strip()

        explicit_rid = _row_value(row, mapping, "reader_id", _IMPORT_FALLBACKS["reader_id"])
        if explicit_rid is not None:
            rid = str(explicit_rid).strip()
        else:
            nick_val = _row_value(row, None, "nickname", ("author_name", "nickname", "commenter"))
            nick = str(nick_val or "").strip()
            if nick:
                platform_scope = str(row.get("source_platform") or ch or default_channel or "unknown")
                digest = hashlib.sha256(("%s:%s" % (platform_scope, nick)).encode("utf-8")).hexdigest()
                rid = "anon_" + digest[:12]
            else:
                rid = ""
        if not rid:
            _skip(idx, "missing_reader_id")
            continue
        if not ch:
            _skip(idx, "missing_channel")
            continue

        date_val = _row_value(row, mapping, "occurred_on", _IMPORT_FALLBACKS["occurred_on"])
        m_date = re.search(r"\d{4}-\d{2}-\d{2}", str(date_val or ""))
        date_str = m_date.group(0) if m_date else ""
        if date_str:
            try:
                date.fromisoformat(date_str)
            except ValueError:
                date_str = ""
        if not date_str:
            _skip(idx, "invalid_date")
            continue

        et_mapped = str(mapping.get("event_type") or "") if mapping else ""
        if et_mapped.startswith("const:"):
            et = et_mapped[6:].strip()
        else:
            et_val = _row_value(row, mapping, "event_type", _IMPORT_FALLBACKS["event_type"])
            et = str(et_val or "").strip()
        if et not in MEANINGFUL_EVENT_TYPES and et not in LOW_SIGNAL_EVENT_TYPES:
            _skip(idx, "unknown_event_type")
            continue

        def _opt(field: str) -> str:
            val = _row_value(row, mapping, field, _IMPORT_FALLBACKS[field])
            return str(val).strip() if val is not None else ""

        work_id = _opt("work_id")
        viewpoint_id = _opt("viewpoint_id")
        summary = _opt("summary")
        evidence_ref = _opt("evidence_ref")
        asset_ref = _opt("asset_ref")

        raw_eid = _row_value(row, mapping, "event_id", _IMPORT_FALLBACKS["event_id"])
        if raw_eid is not None and str(raw_eid).strip():
            eid_hash = hashlib.sha256(("%s|%s" % (src, str(raw_eid).strip())).encode("utf-8")).hexdigest()
            event_id: Optional[str] = "imp_" + eid_hash[:20]
            dedup_key = "eid:%s" % event_id
        else:
            event_id = None
            norm_summary = re.sub(r"\s+", " ", summary).strip().lower()
            dedup_key = canonical_sha256([rid, et, date_str, work_id, evidence_ref, norm_summary])

        attempted_valid_rows += 1
        if dry_run:
            if dedup_key in sim_seen:
                dry_duplicates += 1
            else:
                sim_seen.add(dedup_key)
                if et in LOW_SIGNAL_EVENT_TYPES:
                    low_signal_newly_counted += 1
                else:
                    would_import += 1
        else:
            valid_parsed.append({
                "reader_id": rid,
                "channel": ch,
                "event_type": et,
                "occurred_on": date_str,
                "work_id": work_id,
                "viewpoint_id": viewpoint_id,
                "summary": summary,
                "evidence_ref": evidence_ref,
                "asset_ref": asset_ref,
                "event_id": event_id,
            })

    if dry_run:
        final = initial
        imported_events = 0
        duplicates_skipped = dry_duplicates
    else:
        final = initial
        for item in valid_parsed:
            final = record_reader_event(store, account_id=account_id, **item)
        imported_events = len(final["events"]) - ev_before
        duplicates_skipped = int(final["deduplicated_events"] or 0) - dedup_before
        low_signal_newly_counted = int(final["ignored_low_signal_events"] or 0) - ignored_before
        if imported_events > 0:
            store.append_event(
                "brand.reader_feedback_imported",
                {
                    "account_id": account_id,
                    "source_ref": src,
                    "input_rows": len(rows_list),
                    "imported_events": imported_events,
                    "skipped_invalid": skipped_invalid,
                },
            )

    return {
        "schema": SCHEMA_BRAND_READER_IMPORT,
        "account_id": account_id,
        "source_ref": src,
        "dry_run": bool(dry_run),
        "input_rows": len(rows_list),
        "attempted_valid_rows": attempted_valid_rows,
        "imported_events": imported_events,
        "would_import": would_import if dry_run else imported_events,
        "duplicates_skipped": duplicates_skipped,
        "low_signal_newly_counted": low_signal_newly_counted,
        "skipped_invalid": skipped_invalid,
        "skipped_reasons": skipped_reasons,
        "mapping_used": mapping_used,
        "ledger_events_count": len(final["events"]),
    }


def _sort_profiles(profiles: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    ordered = sorted(profiles, key=lambda p: str(p.get("reader_id") or ""))
    ordered.sort(key=lambda p: str(p.get("last_event_date") or ""), reverse=True)
    ordered.sort(key=lambda p: bool(p.get("is_repeat_reader")), reverse=True)
    return ordered


def list_reader_profiles(
    store: PaceStore,
    *,
    account_id: str = "default",
    viewpoint_id: Optional[str] = None,
    work_ids: Optional[Sequence[str]] = None,
) -> list:
    """Return reader profiles filtered by viewpoint/work (OR when both supplied)."""
    ledger = _load_ledger(store, account_id)
    profiles = list(ledger["readers"].values())
    work_set = set(work_ids) if work_ids is not None else None
    if viewpoint_id is not None or work_set is not None:
        filtered = []
        for p in profiles:
            match_vp = viewpoint_id is not None and viewpoint_id in p.get("viewpoint_ids", [])
            match_work = work_set is not None and bool(set(p.get("work_ids", [])) & work_set)
            if viewpoint_id is not None and work_set is not None:
                ok = match_vp or match_work
            elif viewpoint_id is not None:
                ok = match_vp
            else:
                ok = match_work
            if ok:
                filtered.append(p)
        profiles = filtered
    return _sort_profiles(profiles)


def list_relationship_candidates(
    store: PaceStore,
    *,
    account_id: str = "default",
    viewpoint_id: Optional[str] = None,
    limit: int = 5,
) -> list:
    """Rank readers worth a substantive follow-up using only recorded facts."""
    profiles = list(_load_ledger(store, account_id)["readers"].values())
    profiles.sort(key=lambda p: str(p.get("reader_id") or ""))
    profiles.sort(key=lambda p: str(p.get("last_event_date") or ""), reverse=True)
    profiles.sort(
        key=lambda p: (
            (p.get("verification_count", 0) + p.get("counterexample_count", 0) + p.get("specific_question_count", 0)) == 0
        )
    )
    profiles.sort(key=lambda p: not bool(p.get("is_repeat_reader")))
    if viewpoint_id:
        profiles.sort(key=lambda p: viewpoint_id not in p.get("viewpoint_ids", []))

    candidates: List[Dict[str, Any]] = []
    for p in profiles[: max(0, int(limit))]:
        open_question = str(p.get("open_question") or "")
        verification_count = int(p.get("verification_count") or 0)
        matched_viewpoint = bool(viewpoint_id and viewpoint_id in p.get("viewpoint_ids", []))
        reasons: List[str] = []
        if p.get("is_repeat_reader"):
            reasons.append("跨日期/跨作品持续反馈或带结果回来验证")
        if verification_count:
            reasons.append("提供过 %d 条核验记录" % verification_count)
        if p.get("counterexample_count", 0):
            reasons.append("提出过 %d 条具体反例" % p["counterexample_count"])
        if open_question:
            reasons.append("提出过可继续追问的具体问题")
        if not reasons:
            reasons.append("留下过可复盘的具体使用反馈")

        if open_question:
            suggested_ask = "关于你之前问的「%s」，能否给一个可核验的具体样本或反例，说说哪一步不成立？" % open_question
        elif verification_count > 0:
            suggested_ask = "上次你反馈过核验结果，能否拿这份清单对照新证据再跑一遍，列出哪一步结果不一致？"
        else:
            suggested_ask = "能否拿这份清单在真实任务里试一次，告诉我们卡在哪一步、哪条判断与事实不符？"

        candidates.append(
            {
                "reader_id": p["reader_id"],
                "channel": p["channel"],
                "is_repeat_reader": bool(p["is_repeat_reader"]),
                "open_question": open_question,
                "last_feedback_summary": str(p.get("last_feedback_summary") or ""),
                "signal_types": list(p.get("signal_types") or []),
                "interaction_dates": list(p.get("interaction_dates") or []),
                "why_candidate": "；".join(reasons),
                "suggested_ask": suggested_ask,
                "matched_viewpoint": matched_viewpoint,
            }
        )
    return candidates


def summarize_relationships(store: PaceStore, *, account_id: str = "default") -> Dict[str, Any]:
    """Aggregate reader counts and paraphrase/usage recall metrics over valid respondents.

    ``has_usage_record`` counts distinct readers with either a ``second_use`` event
    or a ``verification`` event; ``second_use_readers`` and ``verified_usage_readers``
    break those two signals out separately.
    """
    ledger = _load_ledger(store, account_id)
    profiles = list(ledger["readers"].values())
    links = ledger.get("cross_work_usage_links") or _compute_cross_work_usage_links(ledger["events"])
    recall_check = {
        "can_paraphrase": sum(1 for p in profiles if p.get("paraphrase_count", 0) > 0),
        "has_usage_record": sum(
            1 for p in profiles if p.get("second_use_count", 0) > 0 or p.get("verification_count", 0) > 0
        ),
        "second_use_readers": sum(1 for p in profiles if p.get("second_use_count", 0) > 0),
        "verified_usage_readers": sum(1 for p in profiles if p.get("verification_count", 0) > 0),
        "raised_counterexample": sum(1 for p in profiles if p.get("counterexample_count", 0) > 0),
        "initiated_collaboration": sum(1 for p in profiles if p.get("collaboration_count", 0) > 0),
        "valid_respondent_count": sum(1 for p in profiles if p.get("signal_types")),
        "sample_scope_note": "仅统计有效回应者样本，不代表全部读者；跨平台身份仅在本人确认后合并。",
    }
    return {
        "schema": SCHEMA_BRAND_RELATIONSHIP_SUMMARY,
        "account_id": account_id,
        "unique_readers": len(profiles),
        "repeat_readers": sum(1 for p in profiles if p.get("is_repeat_reader")),
        "specific_question_readers": sum(1 for p in profiles if p.get("specific_question_count", 0) > 0),
        "verification_count": sum(int(p.get("verification_count") or 0) for p in profiles),
        "second_use_count": sum(int(p.get("second_use_count") or 0) for p in profiles),
        "collaboration_count": sum(int(p.get("collaboration_count") or 0) for p in profiles),
        "counterexample_count": sum(int(p.get("counterexample_count") or 0) for p in profiles),
        "deduplicated_events": int(ledger.get("deduplicated_events") or 0),
        "ignored_low_signal_events": int(ledger.get("ignored_low_signal_events") or 0),
        "cross_work_usage_links": list(links),
        "cross_work_usage_count": len(links),
        "verified_usage_event_count": sum(int(p.get("verified_usage_count") or 0) for p in profiles),
        "recall_check": recall_check,
        "readers": _sort_profiles(profiles),
        "updated_at": utc_now_iso(),
    }
