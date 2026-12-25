"""Strict Creative DNA anti-collapse diversity gate (F-CLI-02)."""
from __future__ import annotations

from typing import Any, Dict, List, Mapping, Sequence, Tuple

from ..verdicts import aggregate_from_items

DNA_AXES = ("audience_hook", "pain_angle", "narrative_type", "visual_format", "cta_pattern")


class CreativeDnaInputError(ValueError):
    """Structured input error for malformed creative DNA batches (never a vacuous PASS)."""

    def __init__(self, message: str, report: Dict[str, Any]):
        super().__init__(message)
        self.report = report


def _validate_dna_rows(creatives: Any) -> List[Tuple[int, Mapping[str, Any], Mapping[str, Any]]]:
    rejected: List[Dict[str, Any]] = []
    valid_rows: List[Tuple[int, Mapping[str, Any], Mapping[str, Any]]] = []
    if not isinstance(creatives, (list, tuple)):
        raise CreativeDnaInputError(
            "creatives must be a list of creative objects",
            {
                "error": "invalid_diversity_input",
                "verdict": "FAIL",
                "input_count": 0,
                "valid_count": 0,
                "checked_count": 0,
                "rejected_count": 0,
                "rejected_indices": [],
                "rejected": [{"index": -1, "reasons": ["creatives must be an array"]}],
                "message": "creatives must be an array, got %s" % type(creatives).__name__,
            },
        )
    for index, row in enumerate(creatives):
        reasons: List[str] = []
        cid = ""
        if not isinstance(row, Mapping):
            reasons.append("item must be an object")
        else:
            cid = str(row.get("creative_id") or row.get("arm_id") or "")
            if "creative_dna" not in row or not isinstance(row.get("creative_dna"), Mapping):
                reasons.append("missing or non-object creative_dna")
            else:
                dna = row["creative_dna"]
                for axis in DNA_AXES:
                    if axis not in dna:
                        reasons.append("missing axis %s" % axis)
                    else:
                        val = dna.get(axis)
                        if not isinstance(val, str) or not val.strip() or len(val.strip()) > 120:
                            reasons.append("invalid value for axis %s (non-empty string <= 120 chars required)" % axis)
        if reasons:
            rejected.append({"index": index, "creative_id": cid or None, "reasons": reasons})
        else:
            valid_rows.append((index, row, row["creative_dna"]))

    if rejected:
        report = {
            "error": "invalid_diversity_input",
            "verdict": "FAIL",
            "input_count": len(creatives),
            "valid_count": len(valid_rows),
            "checked_count": len(valid_rows),
            "rejected_count": len(rejected),
            "rejected_indices": [r["index"] for r in rejected],
            "rejected": rejected,
            "message": "malformed creative DNA rows: wrong keys, missing axes or invalid values are input errors",
        }
        raise CreativeDnaInputError(report["message"], report)
    return valid_rows


def check_creative_dna_diversity(creatives: Sequence[Mapping[str, Any]], *, max_shared_axes: int = 3) -> Dict[str, Any]:
    """Conceptual anti-collapse gate: catch clones sharing >= 4/5 DNA axes.

    Strict input validation: malformed rows raise CreativeDnaInputError (input
    error). Fewer than 2 valid samples returns UNCHECKED (never vacuous PASS).
    Two or more valid non-colliding samples return PASS; >=4 shared axes FAIL.
    """
    if not isinstance(max_shared_axes, int) or not (0 <= max_shared_axes < len(DNA_AXES)):
        raise CreativeDnaInputError(
            "max_shared_axes must be an integer between 0 and 4",
            {"error": "invalid_diversity_input", "verdict": "FAIL", "max_shared_axes": max_shared_axes},
        )
    valid_rows = _validate_dna_rows(creatives)
    valid_count = len(valid_rows)
    if valid_count < 2:
        return {
            "checked_count": valid_count,
            "input_count": len(creatives),
            "valid_count": valid_count,
            "rejected_count": 0,
            "rejected_indices": [],
            "rejected": [],
            "collision_count": 0,
            "collisions": [],
            "max_shared_axes": max_shared_axes,
            "evidence_sufficient": False,
            "passed": False,
            "verdict": "UNCHECKED",
            "reason": "fewer than 2 comparable creative DNA samples; evidence insufficient to judge diversity",
        }

    collisions: List[Dict[str, Any]] = []
    for i in range(valid_count):
        for j in range(i + 1, valid_count):
            _, a, da = valid_rows[i]
            _, b, db = valid_rows[j]
            shared = [ax for ax in DNA_AXES if da[ax].strip().lower() == db[ax].strip().lower()]
            if len(shared) > max_shared_axes:
                collisions.append({
                    "id_a": str(a.get("creative_id") or a.get("arm_id") or ("item_%d" % (i + 1))),
                    "id_b": str(b.get("creative_id") or b.get("arm_id") or ("item_%d" % (j + 1))),
                    "shared_axes_count": len(shared),
                    "shared_axes": shared,
                    "severity": "error",
                    "verdict": "FAIL",
                    "summary": "概念级同质碰撞（%d/5 个 DNA 维度相同：%s），即使换词也可能被平台检索层折叠。" % (len(shared), ", ".join(shared)),
                    "suggestion": "至少改变 2 个核心维度（如更换视觉形态、钩子类型或证明机制）再同时测试。",
                })
    verdict = aggregate_from_items(collisions)
    return {
        "checked_count": valid_count,
        "input_count": len(creatives),
        "valid_count": valid_count,
        "rejected_count": 0,
        "rejected_indices": [],
        "rejected": [],
        "collision_count": len(collisions),
        "collisions": collisions,
        "max_shared_axes": max_shared_axes,
        "evidence_sufficient": True,
        "passed": verdict == "PASS",
        "verdict": verdict,
        "reason": "sufficient comparable samples" if not collisions else "conceptual collision detected",
    }
