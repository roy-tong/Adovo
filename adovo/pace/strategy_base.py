"""Atomic strategy record constructor shared by CN and global libraries."""
from __future__ import annotations

from typing import Any, Dict, Sequence


def strategy(
    strategy_id: str,
    title: str,
    action: str,
    objectives: Sequence[str],
    pace_hook: str,
    source_refs: Sequence[str] = ("recent",),
    evidence_type: str = "practitioner_hypothesis",
) -> Dict[str, Any]:
    return {
        "strategy_id": strategy_id,
        "title": title,
        "action": action,
        "objectives": list(objectives),
        "pace_hook": pace_hook,
        "source_refs": list(source_refs),
        "evidence_type": evidence_type,
    }
