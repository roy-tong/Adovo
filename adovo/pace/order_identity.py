"""Order business identity and order-independent snapshot merging.

Business settlement keys never include ad channel: two platforms claiming the same
merchant order cannot double-count cash or new customers. Same-channel duplicate
imports and cross-channel claims are tracked separately.
"""
from __future__ import annotations

import json
from typing import Any, Callable, Dict, List, Mapping, Sequence, Tuple


def explicit(raw: Mapping[str, Any], field: str) -> bool:
    return field in raw and raw.get(field) is not None


def revision_rank(raw: Mapping[str, Any]) -> Tuple[int, str]:
    for field in ("revision", "rev", "version"):
        if explicit(raw, field):
            return 2, str(raw[field])
    if explicit(raw, "updated_at"):
        return 1, str(raw["updated_at"])
    return 0, ""


def _rev_sort_value(rank: Tuple[int, str]) -> Tuple[int, Any]:
    kind, val = rank
    if kind == 2:
        try:
            return kind, (0, int(val))
        except ValueError:
            return kind, (1, val)
    return kind, (0, val)


def merge_business_records(
    raw_records: Sequence[Mapping[str, Any]],
    *,
    business_key_fn: Callable[[Mapping[str, Any]], Tuple[Any, ...]],
    explicit_numeric_fields: Sequence[str],
    defaults: Mapping[str, int],
    channel_fn: Callable[[Mapping[str, Any]], str],
) -> Dict[str, Any]:
    groups: Dict[Tuple[Any, ...], List[Mapping[str, Any]]] = {}
    for raw in raw_records:
        groups.setdefault(business_key_fn(raw), []).append(raw)

    merged: List[Dict[str, Any]] = []
    pending: List[Dict[str, Any]] = []
    same_channel_duplicates = 0
    superseded_snapshots = 0
    cross_channel_merges = 0

    for key in sorted(groups, key=lambda k: json.dumps(k, ensure_ascii=False, sort_keys=True)):
        items = groups[key]
        max_rev = max((_rev_sort_value(revision_rank(r)) for r in items), default=(0, (0, "")))
        current = [r for r in items if _rev_sort_value(revision_rank(r)) == max_rev]
        superseded_snapshots += len(items) - len(current)

        channel_set = {channel_fn(r) for r in items if channel_fn(r)}
        if len(channel_set) > 1:
            cross_channel_merges += len(items) - 1

        conflicts: Dict[str, List[Any]] = {}
        discrepancies: Dict[str, List[int]] = {}
        merged_fields: Dict[str, int] = {}
        for field in explicit_numeric_fields:
            default_val = int(defaults.get(field, 0))
            explicit_vals = {int(r[field]) for r in current if explicit(r, field)}
            all_vals = {int(r[field]) if explicit(r, field) else default_val for r in current}
            if len(explicit_vals) > 1:
                conflicts[field] = sorted(explicit_vals)
            elif len(explicit_vals) == 1:
                merged_fields[field] = next(iter(explicit_vals))
            else:
                merged_fields[field] = default_val
            if len(all_vals) > 1 and field not in conflicts:
                discrepancies[field] = sorted(all_vals)

        ch_counts: Dict[str, int] = {}
        for r in items:
            ch = channel_fn(r)
            ch_counts[ch] = ch_counts.get(ch, 0) + 1
        same_channel_duplicates += sum(max(0, n - 1) for n in ch_counts.values())

        strategy_ids = sorted({str(s) for r in current for s in (r.get("strategy_ids") or ([str(r["strategy_id"])] if r.get("strategy_id") else [])) if s})
        chosen = sorted(current, key=lambda r: (-sum(1 for f in explicit_numeric_fields if explicit(r, f)), json.dumps(dict(r), sort_keys=True, ensure_ascii=False)))[0]
        base = dict(chosen)
        base.update(merged_fields)
        base["strategy_ids"] = strategy_ids
        base["claimed_channels"] = sorted(channel_set)
        base["business_key"] = list(key)
        base["snapshot_conflict_fields"] = conflicts
        base["snapshot_discrepancies"] = discrepancies

        if conflicts:
            pending.append(base)
        else:
            merged.append(base)

    return {
        "merged": merged,
        "pending_reconciliation": pending,
        "same_channel_duplicates": same_channel_duplicates + superseded_snapshots,
        "superseded_snapshots": superseded_snapshots,
        "cross_channel_merges": cross_channel_merges,
    }
