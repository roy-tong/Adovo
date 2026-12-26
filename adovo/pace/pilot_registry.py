"""Pilot account/project registry: isolated identity, versioned state and plan supersession."""
from __future__ import annotations

from typing import Any, Dict, Optional

from ..schemas import SCHEMA_PILOT_STATE, make_id, utc_now_iso
from ..store import PaceStore

PILOT_STATE_ID = "current_pilot"
PILOT_INDEX_ID = "pilot_index"
BUDGET_REVISION_FIELDS = (
    "goal", "currency", "total_budget_minor", "daily_cap_minor",
    "duration_days", "target_unit_cost_minor",
)


def pilot_key(account_id: str, project_id: str) -> str:
    return "%s::%s" % (account_id or "default", project_id or "default")


def _load_index(store: PaceStore) -> Dict[str, Any]:
    try:
        return store.load_artifact("pilot", PILOT_INDEX_ID)
    except FileNotFoundError:
        return {"index_id": PILOT_INDEX_ID, "entries": {}}


def _save_index(store: PaceStore, index: Dict[str, Any]) -> None:
    store.save_artifact("pilot", PILOT_INDEX_ID, index)


def register_pilot(store: PaceStore, pilot: Dict[str, Any]) -> None:
    index = _load_index(store)
    key = pilot_key(str(pilot.get("account_id") or "default"), str(pilot.get("project_id") or "default"))
    index.setdefault("entries", {})[key] = pilot["pilot_id"]
    index["last_active_key"] = key
    index["updated_at"] = utc_now_iso()
    _save_index(store, index)


def load_or_init_project_pilot(
    store: PaceStore,
    *,
    account_id: Optional[str] = None,
    project_id: Optional[str] = None,
    step_titles: Dict[int, str],
) -> Dict[str, Any]:
    index = _load_index(store)
    if account_id is None and project_id is None:
        last_key = index.get("last_active_key")
        if last_key and last_key in index.get("entries", {}):
            try:
                return store.load_artifact("pilot", index["entries"][last_key])
            except FileNotFoundError:
                pass
    account_id = str(account_id or "default")
    project_id = str(project_id or "default")
    key = pilot_key(account_id, project_id)
    existing_id = index.get("entries", {}).get(key)
    if existing_id:
        try:
            return store.load_artifact("pilot", existing_id)
        except FileNotFoundError:
            pass

    legacy = None
    try:
        legacy = store.load_artifact("pilot", PILOT_STATE_ID)
    except FileNotFoundError:
        legacy = None

    if legacy is not None and account_id == "default" and project_id == "default":
        doc = dict(legacy)
        doc.setdefault("project_id", "default")
        doc.setdefault("plan_version", 1)
        store.save_artifact("pilot", doc["pilot_id"], doc)
        register_pilot(store, doc)
        return doc

    can_use_legacy_id = legacy is None and account_id == "default" and project_id == "default"
    now = utc_now_iso()
    doc = {
        "schema": SCHEMA_PILOT_STATE,
        "pilot_id": PILOT_STATE_ID if can_use_legacy_id else make_id("plt"),
        "account_id": account_id,
        "project_id": project_id,
        "plan_version": 1,
        "superseded_plan_ids": [],
        "object_type": "content_article",
        "channel": "wechat_mp",
        "current_step": 1,
        "steps": {
            "1": {"title": step_titles[1], "status": "PENDING", "verdict": "UNPROVEN", "check_id": None, "submission": None},
            "2": {"title": step_titles[2], "status": "LOCKED", "verdict": "UNPROVEN", "check_id": None, "submission": None},
            "3": {"title": step_titles[3], "status": "LOCKED", "verdict": "UNPROVEN", "check_id": None, "submission": None},
            "4": {"title": step_titles[4], "status": "LOCKED", "verdict": "UNPROVEN", "plan_id": None, "approved_by": None, "approved_at": None},
            "5": {"title": step_titles[5], "status": "LOCKED", "verdict": "UNPROVEN", "last_brief_id": None, "last_decision_id": None},
        },
        "created_at": now,
        "updated_at": now,
    }
    store.save_artifact("pilot", doc["pilot_id"], doc)
    register_pilot(store, doc)
    return doc


def save_project_pilot(store: PaceStore, pilot: Dict[str, Any]) -> Dict[str, Any]:
    pilot["updated_at"] = utc_now_iso()
    store.save_artifact("pilot", pilot["pilot_id"], pilot)
    register_pilot(store, pilot)
    return pilot


def supersede_plan_if_active(
    store: PaceStore,
    pilot: Dict[str, Any],
    *,
    reason: str,
    expected_plan_id: Optional[str] = None,
) -> Optional[str]:
    step4 = pilot["steps"]["4"]
    plan_id = expected_plan_id or step4.get("plan_id")
    if not plan_id:
        return None
    try:
        plan = store.load_artifact("pilot", plan_id)
    except FileNotFoundError:
        return None
    if plan.get("status") not in ("BOSS_APPROVED", "AWAITING_BOSS_APPROVAL") and not step4.get("approved_by"):
        return None
    now = utc_now_iso()
    plan.setdefault("prior_status", plan.get("status"))
    plan["status"] = "SUPERSEDED"
    plan["superseded_at"] = now
    plan["superseded_reason"] = reason
    store.save_artifact("pilot", plan_id, plan)
    ids = pilot.setdefault("superseded_plan_ids", [])
    if plan_id not in ids:
        ids.append(plan_id)
    pilot["plan_version"] = int(pilot.get("plan_version") or 1) + 1
    step4["previous_plan_id"] = plan_id
    step4["plan_id"] = None
    step4["status"] = "PENDING"
    step4["verdict"] = "UNPROVEN"
    step4["approved_by"] = None
    step4["approved_at"] = None
    pilot["steps"]["5"]["status"] = "LOCKED"
    pilot["steps"]["5"]["verdict"] = "UNPROVEN"
    steps_2_3_done = all(pilot["steps"][s]["verdict"] in ("PASS", "PASS_WITH_GAP") for s in ("2", "3"))
    pilot["current_step"] = 4 if steps_2_3_done else 2
    store.append_event("pilot.plan_superseded", {"plan_id": plan_id, "reason": reason, "plan_version": pilot["plan_version"]})
    return plan_id


def find_pilot(
    store: PaceStore,
    *,
    account_id: Optional[str] = None,
    project_id: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """Non-mutating lookup: explicit key if given, otherwise most recently active pilot."""
    index = _load_index(store)
    if account_id is not None or project_id is not None:
        pid = index.get("entries", {}).get(pilot_key(str(account_id or "default"), str(project_id or "default")))
    else:
        last_key = index.get("last_active_key")
        pid = index.get("entries", {}).get(last_key) if last_key else None
        if not pid:
            try:
                return store.load_artifact("pilot", PILOT_STATE_ID)
            except FileNotFoundError:
                return None
    if not pid:
        return None
    try:
        return store.load_artifact("pilot", pid)
    except FileNotFoundError:
        return None
