"""OVO Family canonical two-layer verdict vocabulary for Adovo."""
from __future__ import annotations

from typing import Iterable, Mapping

CANONICAL_VERDICTS = (
    "PASS",
    "PASS_WITH_GAP",
    "FAIL",
    "BLOCKED",
    "UNPROVEN",
    "EXPIRED",
    "NOT_APPLICABLE",
)

CHECK_VERDICTS = (
    "PASS",
    "FAIL",
    "UNCHECKED",
    "INDETERMINATE",
    "EXPIRED",
)

CHECK_TO_CANONICAL: Mapping[str, str] = {
    "PASS": "PASS",
    "FAIL": "FAIL",
    "UNCHECKED": "UNPROVEN",
    "INDETERMINATE": "UNPROVEN",
    "EXPIRED": "EXPIRED",
}


def aggregate_checks(
    *,
    errors: int = 0,
    blocked: int = 0,
    expired: int = 0,
    unchecked: int = 0,
    warnings: int = 0,
) -> str:
    """Aggregate findings into one canonical family verdict without inventing new words."""
    if blocked > 0:
        return "BLOCKED"
    if errors > 0:
        return "FAIL"
    if expired > 0:
        return "EXPIRED"
    if unchecked > 0:
        return "UNPROVEN"
    if warnings > 0:
        return "PASS_WITH_GAP"
    return "PASS"


def aggregate_from_items(items: Iterable[Mapping[str, object]]) -> str:
    """Aggregate a sequence of finding dicts carrying ``severity`` or ``verdict``."""
    errors = blocked = expired = unchecked = warnings = 0
    for item in items:
        verdict = str(item.get("verdict") or "")
        severity = str(item.get("severity") or "")
        if verdict == "BLOCKED" or severity == "blocker":
            blocked += 1
        elif verdict == "FAIL" or severity == "error":
            errors += 1
        elif verdict == "EXPIRED":
            expired += 1
        elif verdict in ("UNCHECKED", "INDETERMINATE", "UNPROVEN") or severity == "unchecked":
            unchecked += 1
        elif verdict == "PASS_WITH_GAP" or severity == "warning":
            warnings += 1
    return aggregate_checks(
        errors=errors,
        blocked=blocked,
        expired=expired,
        unchecked=unchecked,
        warnings=warnings,
    )


def is_passing(verdict: str) -> bool:
    return verdict in ("PASS", "PASS_WITH_GAP")
