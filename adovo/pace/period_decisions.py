"""Persistent period-level withdrawal decisions and idempotent decision lookup."""
from __future__ import annotations

import json
from typing import Any, Dict, Optional

from ..schemas import SCHEMA_PERIOD_DECISION, canonical_sha256, utc_now_iso
from ..store import PaceStore


def ensure_event(store: PaceStore, event_type: str, payload: Dict[str, Any]) -> None:
    if store.events_file.is_file():
        for raw in store.events_file.read_text(encoding="utf-8").splitlines():
            if not raw.strip():
                continue
            event = json.loads(raw)
            if event.get("event_type") != event_type:
                continue
            event_payload = event.get("payload") or {}
            if all(event_payload.get(key) == value for key, value in payload.items()):
                return
    store.append_event(event_type, payload)


def _decision_id(ledger_id: str, change_id: str) -> str:
    return "pdc_" + canonical_sha256({"ledger_id": ledger_id, "change_id": change_id})[:20]


def record_withdrawal_decision(
    store: PaceStore,
    *,
    ledger_id: str,
    change_id: str,
    reason: str,
    impact: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    decision_id = _decision_id(ledger_id, change_id)
    try:
        existing = store.load_artifact("decisions", decision_id)
        ensure_event(store, "family.period_decision_recorded", {"decision_id": decision_id, "ledger_id": ledger_id, "change_id": change_id})
        return existing
    except FileNotFoundError:
        pass
    ledger = store.load_artifact("ledgers", ledger_id)
    impact = impact or {}
    source = impact.get("source") if isinstance(impact.get("source"), dict) else {}
    document = {
        "schema": SCHEMA_PERIOD_DECISION,
        "decision_id": decision_id,
        "decision": "WITHDRAW_RECOMMENDATIONS",
        "status": "ACTIVE",
        "period_id": str(ledger.get("period_id") or ""),
        "account_id": str(ledger.get("account_id") or ""),
        "currency": str(ledger.get("currency") or ""),
        "minor_unit": int(ledger.get("minor_unit") or (0 if ledger.get("currency") == "JPY" else 2)),
        "ledger_id": ledger_id,
        "ledger_revision": int(ledger.get("revision") or 1),
        "change_id": change_id,
        "reason": reason,
        "source_schema": str(impact.get("schema") or "adovo.attribution-ledger/1"),
        "source_digest": str(source.get("current_digest") or source.get("previous_digest") or ""),
        "created_at": utc_now_iso(),
    }
    store.save_artifact("decisions", decision_id, document)
    ensure_event(store, "family.period_decision_recorded", {"decision_id": decision_id, "ledger_id": ledger_id, "change_id": change_id})
    return document


def active_withdrawal_decision(store: PaceStore, ledger_id: str) -> Optional[Dict[str, Any]]:
    for artifact in store.list_artifacts("decisions"):
        document = store.load_artifact("decisions", artifact["artifact_id"])
        if (
            document.get("schema") == SCHEMA_PERIOD_DECISION
            and document.get("ledger_id") == ledger_id
            and document.get("decision") == "WITHDRAW_RECOMMENDATIONS"
            and document.get("status") == "ACTIVE"
        ):
            return document
    return None
