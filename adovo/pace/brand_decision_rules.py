"""Structured counterfactual decision signatures (topic / evidence / action diff).

Pure deterministic helpers shared by recommendation, weekly review and validation.
Free-text prose similarity is never used to decide whether a decision changed.
"""
from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional

SIGNATURE_FIELDS = ("viewpoint_id", "evidence_ids", "action_type", "target_reader_ids", "channel")


def _str_list(values: Any) -> List[str]:
    if values is None:
        return []
    if isinstance(values, str):
        values = [values]
    if not isinstance(values, (list, tuple, set)):
        return []
    return sorted({str(v).strip() for v in values if str(v).strip()})


def normalize_decision_signature(value: Optional[Mapping[str, Any]]) -> Optional[Dict[str, Any]]:
    """Normalize a structured decision dict; returns None when not structured."""
    if not isinstance(value, Mapping):
        return None
    viewpoint_id = str(value.get("viewpoint_id") or "").strip()
    action_type = str(value.get("action_type") or "").strip()
    if not viewpoint_id and not action_type:
        return None
    return {
        "viewpoint_id": viewpoint_id,
        "evidence_ids": _str_list(value.get("evidence_ids")),
        "action_type": action_type,
        "target_reader_ids": _str_list(value.get("target_reader_ids")),
        "channel": str(value.get("channel") or "").strip(),
    }


def compare_decision_signatures(
    before: Optional[Mapping[str, Any]],
    after: Optional[Mapping[str, Any]],
    *,
    missing_status: str = "PRIOR_PLAN_NOT_PROVIDED",
) -> Dict[str, Any]:
    """Compare structured topic/evidence/action decisions without reading prose."""
    b = normalize_decision_signature(before)
    a = normalize_decision_signature(after)
    if b is None or a is None:
        status = missing_status if b is None else "MISSING_AFTER_DECISION_SIGNATURE"
        if before is not None and b is None:
            status = "UNSTRUCTURED_PRIOR_PLAN"
        return {
            "comparable": False,
            "changed": None,
            "comparison_status": status,
            "changed_dimensions": [],
            "field_changes": {},
            "before": b,
            "after": a,
        }

    viewpoint_changed = b["viewpoint_id"] != a["viewpoint_id"]
    evidence_changed = set(b["evidence_ids"]) != set(a["evidence_ids"])
    action_type_changed = b["action_type"] != a["action_type"]
    target_reader_changed = set(b["target_reader_ids"]) != set(a["target_reader_ids"])
    channel_changed = bool(b["channel"] and a["channel"] and b["channel"] != a["channel"])
    action_changed = bool(action_type_changed or target_reader_changed or channel_changed)

    changed_dimensions: List[str] = []
    if viewpoint_changed:
        changed_dimensions.append("topic")
    if evidence_changed:
        changed_dimensions.append("evidence")
    if action_changed:
        changed_dimensions.append("action")

    return {
        "comparable": True,
        "changed": bool(changed_dimensions),
        "comparison_status": "COMPARED_STRUCTURED",
        "changed_dimensions": changed_dimensions,
        "field_changes": {
            "viewpoint_id": {"before": b["viewpoint_id"], "after": a["viewpoint_id"], "changed": viewpoint_changed},
            "evidence_ids": {
                "before": b["evidence_ids"],
                "after": a["evidence_ids"],
                "added": sorted(set(a["evidence_ids"]) - set(b["evidence_ids"])),
                "removed": sorted(set(b["evidence_ids"]) - set(a["evidence_ids"])),
                "changed": evidence_changed,
            },
            "action_type": {"before": b["action_type"], "after": a["action_type"], "changed": action_type_changed},
            "target_reader_ids": {"before": b["target_reader_ids"], "after": a["target_reader_ids"], "changed": target_reader_changed},
            "channel": {"before": b["channel"], "after": a["channel"], "changed": channel_changed},
        },
        "details": {
            "topic_changed": viewpoint_changed,
            "evidence_changed": evidence_changed,
            "action_changed": action_changed,
            "action_type_changed": action_type_changed,
            "target_reader_changed": target_reader_changed,
            "channel_changed": channel_changed,
        },
        "before": b,
        "after": a,
    }
