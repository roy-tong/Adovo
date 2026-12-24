"""Strategy version records, source review state, supersession and retirement."""
from __future__ import annotations

from copy import deepcopy
from datetime import date, datetime, timedelta
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence

from ..schemas import make_id, utc_now_iso
from ..store import PaceStore
from ..verdicts import aggregate_checks
from .channel_catalog import get_playbook, list_playbooks, normalize_channel

DEFAULT_REVIEW_DAYS = 90


def _add_days(value: str, days: int) -> str:
    return (date.fromisoformat(value[:10]) + timedelta(days=days)).isoformat()


def base_strategy_record(channel: str, strategy_id: str) -> Dict[str, Any]:
    playbook = get_playbook(channel)
    for item in playbook["strategies"]:
        if item["strategy_id"] == strategy_id:
            record = deepcopy(item)
            record.update({
                "channel": playbook["channel"],
                "version": "1.0.0",
                "status": "active",
                "owner": "adovo-strategy-governance",
                "review_after": _add_days(playbook["reviewed_at"], DEFAULT_REVIEW_DAYS),
                "change_reason": "Initial source-linked atomic strategy",
                "supersedes": [],
                "superseded_by": None,
                "source_scope": [
                    next(s["scope"] for s in playbook["sources"] if s["id"] == ref)
                    for ref in record["source_refs"]
                    if next((s for s in playbook["sources"] if s["id"] == ref), {}).get("scope")
                ],
            })
            return record
    raise ValueError("unknown strategy_id %r for channel %s" % (strategy_id, channel))


def save_strategy_revision(
    store: PaceStore,
    *,
    channel: str,
    strategy_id: str,
    version: str,
    owner: str,
    change_reason: str,
    action_changes: Optional[Sequence[str]] = None,
    objective_changes: Optional[Sequence[str]] = None,
    review_after: Optional[str] = None,
) -> Dict[str, Any]:
    base = base_strategy_record(channel, strategy_id)
    for field, value in (("action_changes", action_changes), ("objective_changes", objective_changes)):
        if value is not None and not isinstance(value, (list, tuple)):
            raise ValueError("%s must be a sequence" % field)
    existing = list_strategy_versions(store, channel=channel, strategy_id=strategy_id)
    used_versions = {row["version"] for row in existing}
    if version in used_versions or (not existing and version == "1.0.0"):
        raise ValueError("duplicate strategy version %s" % version)
    revision = deepcopy(base)
    if action_changes is not None:
        revision["action"] = " ".join(str(a).strip() for a in action_changes if str(a).strip())
    if objective_changes is not None:
        revision["objectives"] = sorted({str(o).strip() for o in objective_changes if str(o).strip()})
    revision.update({
        "version": str(version).strip(),
        "status": "active",
        "owner": owner.strip(),
        "change_reason": change_reason.strip(),
        "review_after": review_after or base["review_after"],
        "supersedes": existing[-1]["version"] if existing else "1.0.0",
        "superseded_by": None,
        "created_at": utc_now_iso(),
        "sequence": len(existing) + 1,
    })
    if not revision["owner"] or not revision["change_reason"] or not revision["action"]:
        raise ValueError("owner, change_reason and non-empty action are required")
    artifact_id = make_id("strv")
    doc = {
        "schema": "adovo.strategy-version-record/1",
        "artifact_id": artifact_id,
        "revision": revision,
        "created_at": revision["created_at"],
    }
    store.save_artifact("exports", artifact_id, doc)
    store.append_event("strategy.revision_created", {"artifact_id": artifact_id, "strategy_id": strategy_id, "version": revision["version"]})
    return revision


def list_strategy_versions(store: PaceStore, *, channel: str, strategy_id: str) -> List[Dict[str, Any]]:
    normalized = normalize_channel(channel)
    records = []
    for row in reversed(store.list_artifacts("exports")):
        if row["artifact_id"].startswith("strv_"):
            doc = store.load_artifact("exports", row["artifact_id"])
            rev = doc.get("revision") or {}
            if rev.get("channel") == normalized and rev.get("strategy_id") == strategy_id:
                records.append(rev)
    return sorted(records, key=lambda r: (int(r.get("sequence") or 0), r["created_at"]))


def supersede_or_retire_strategy(
    store: PaceStore,
    *,
    channel: str,
    strategy_id: str,
    mode: str,
    reason: str,
    replacement_strategy_id: Optional[str] = None,
    version: str = "1.0.0-retired",
) -> Dict[str, Any]:
    normalized_mode = mode.strip().lower()
    if normalized_mode not in ("retire", "supersede"):
        raise ValueError("mode must be retire or supersede")
    if not reason.strip():
        raise ValueError("reason is required")
    target = base_strategy_record(channel, strategy_id)
    existing = list_strategy_versions(store, channel=target["channel"], strategy_id=strategy_id)
    current_version = existing[-1]["version"] if existing else "1.0.0"
    replacement = None
    if normalized_mode == "supersede":
        if not replacement_strategy_id:
            raise ValueError("supersede requires replacement_strategy_id")
        replacement = base_strategy_record(channel, replacement_strategy_id)
        if replacement["strategy_id"] == strategy_id:
            raise ValueError("replacement strategy must differ from retired strategy")
    target.update({
        "status": "retired" if normalized_mode == "retire" else "superseded",
        "superseded_by": replacement_strategy_id if replacement else None,
        "change_reason": reason.strip(),
        "version": version,
        "owner": "adovo-strategy-governance",
        "supersedes": current_version,
        "created_at": utc_now_iso(),
        "sequence": len(existing) + 1,
    })
    artifact_id = make_id("strv")
    store.save_artifact("exports", artifact_id, {
        "schema": "adovo.strategy-version-record/1",
        "artifact_id": artifact_id,
        "revision": target,
        "created_at": target["created_at"],
    })
    store.append_event("strategy.retired" if normalized_mode == "retire" else "strategy.superseded", {
        "strategy_id": strategy_id, "replacement_strategy_id": replacement_strategy_id, "reason": reason,
    })
    return target


def source_review_report(
    channel: str,
    *,
    fetcher: Callable[[str], tuple[int, str]],
    reviewed_at: Optional[str] = None,
) -> Dict[str, Any]:
    playbook = get_playbook(channel)
    results: List[Dict[str, Any]] = []
    for source in playbook["sources"]:
        try:
            status, body = fetcher(source["url"])
            ok = int(status) == 200 and bool(str(body or "").strip())
            error = "" if ok else "HTTP %s or empty body" % status
        except Exception as exc:  # source review reports failure without turning it into fact
            ok = False
            error = str(exc)
        results.append({
            "source_id": source["id"], "url": source["url"], "title": source["title"],
            "published_at": source.get("published_at", ""), "reviewed_at": reviewed_at or playbook["reviewed_at"],
            "review_after": _add_days(reviewed_at or playbook["reviewed_at"], DEFAULT_REVIEW_DAYS),
            "status": "PASS" if ok else "UNPROVEN", "error": error,
        })
    return {
        "schema": "adovo.source-review-report/1",
        "channel": playbook["channel"],
        "verdict": aggregate_checks(unchecked=sum(1 for r in results if r["status"] != "PASS")),
        "sources": results,
    }


def list_governed_strategies(
    *,
    channel: Optional[str] = None,
    objective: Optional[str] = None,
    as_of_date: Optional[str] = None,
    include_retired: bool = False,
    history: Optional[Sequence[Mapping[str, Any]]] = None,
    store: Optional[PaceStore] = None,
) -> List[Dict[str, Any]]:
    channels = [normalize_channel(channel)] if channel else [p["channel"] for p in list_playbooks()]
    current_day = (as_of_date or date.today().isoformat())[:10]
    history_by_id: Dict[str, Mapping[str, Any]] = {}
    for row in history or []:
        history_by_id[str(row.get("strategy_id") or "")] = row
    if store is not None:
        sequences: Dict[str, int] = {}
        for row in store.list_artifacts("exports"):
            if row["artifact_id"].startswith("strv_"):
                rev = store.load_artifact("exports", row["artifact_id"]).get("revision") or {}
                sid = str(rev.get("strategy_id") or "")
                seq = int(rev.get("sequence") or 0)
                if sid and seq >= sequences.get(sid, -1):
                    history_by_id[sid] = rev
                    sequences[sid] = seq
    output: List[Dict[str, Any]] = []
    for ch in channels:
        for item in get_playbook(ch)["strategies"]:
            base = base_strategy_record(ch, item["strategy_id"])
            record = dict(history_by_id.get(item["strategy_id"], base))
            expired = bool(record["review_after"] and record["review_after"] < current_day)
            if expired and record["status"] == "active":
                record["effective_status"] = "review_overdue"
            else:
                record["effective_status"] = record["status"]
            if record["effective_status"] not in ("active",) and not include_retired:
                continue
            if objective and objective not in record["objectives"]:
                continue
            output.append(record)
    return output
