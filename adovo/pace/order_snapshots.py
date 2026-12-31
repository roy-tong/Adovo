"""Cross-session cumulative order snapshots and interval window deltas (SQLite-backed)."""
from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Mapping, Optional, Sequence

from ..schemas import require_currency, require_minor_int, utc_now_iso
from ..store import PaceStore

SNAPSHOT_FIELDS = ("spend_minor", "reads", "shares", "follows")


def _snapshot_connect(store: PaceStore):
    return getattr(store, "_connect_cache", store._connect)()


def _ensure_table(store: PaceStore) -> None:
    conn = _snapshot_connect(store)
    try:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS order_snapshots (
                project_key TEXT NOT NULL,
                article_id TEXT NOT NULL,
                order_id TEXT NOT NULL,
                observed_at TEXT NOT NULL,
                observed_epoch INTEGER NOT NULL,
                revision INTEGER NOT NULL,
                currency TEXT NOT NULL,
                spend_minor INTEGER NOT NULL,
                reads INTEGER NOT NULL,
                shares INTEGER NOT NULL,
                follows INTEGER NOT NULL,
                source_ref TEXT NOT NULL DEFAULT '',
                ingested_at TEXT NOT NULL,
                PRIMARY KEY (project_key, order_id, observed_epoch, revision)
            )
            """
        )
        conn.commit()
    finally:
        conn.close()


def _parse_instant(value: str) -> tuple[str, int]:
    raw = str(value or "").strip()
    if not raw:
        raise ValueError("observed_at/observed_at_iso is required")
    dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        raise ValueError("observed_at must include timezone offset (e.g. +08:00 or Z)")
    epoch = int(dt.timestamp())
    canonical = dt.isoformat(timespec="seconds")
    return canonical, epoch


def ingest_order_snapshots(
    store: PaceStore,
    *,
    project_key: str,
    snapshots: Sequence[Mapping[str, Any]],
    currency: str = "CNY",
) -> Dict[str, Any]:
    """Insert cumulative order snapshots idempotently across sessions and connections.

    Same key (project, order, time, revision) with identical values is ignored; with different
    values raises ValueError. Order reassignment to another article raises ValueError.
    """
    _ensure_table(store)
    if not str(project_key or "").strip():
        raise ValueError("project_key is required")
    default_curr = require_currency(currency)
    prepared: List[tuple] = []
    for item in snapshots:
        scope = str(item.get("project_key") or project_key)
        if scope != project_key:
            raise ValueError("snapshot project_key does not match requested project_key")
        article_id = str(item.get("article_id") or "").strip()
        order_id = str(item.get("order_id") or item.get("oid") or "").strip()
        if not article_id or not order_id:
            raise ValueError("each snapshot requires article_id and order_id")
        observed_at, epoch = _parse_instant(str(item.get("observed_at") or item.get("time") or item.get("stamp") or ""))
        rev = require_minor_int(int(item.get("revision", item.get("rev", 0))), "revision")
        curr = require_currency(str(item.get("currency") or default_curr))
        vals = []
        for field in SNAPSHOT_FIELDS:
            v = require_minor_int(int(item.get(field) if item.get(field) is not None else 0), field)
            vals.append(v)
        source_ref = str(item.get("source_ref") or "")
        prepared.append((project_key, article_id, order_id, observed_at, epoch, rev, curr, *vals, source_ref))

    inserted = 0
    ignored_duplicates = 0
    conn = _snapshot_connect(store)
    try:
        conn.execute("BEGIN IMMEDIATE")
        for row in prepared:
            scope, article_id, order_id, observed_at, epoch, rev, curr = row[:7]
            values = row[7:11]
            source_ref = row[11]
            cur_row = conn.execute(
                "SELECT currency FROM order_snapshots WHERE project_key=? AND order_id=? LIMIT 1",
                (scope, order_id),
            ).fetchone()
            if cur_row and str(cur_row[0]) != curr:
                raise ValueError("currency mismatch for order %s (%s vs %s)" % (order_id, cur_row[0], curr))
            moved = conn.execute(
                "SELECT article_id FROM order_snapshots WHERE project_key=? AND order_id=? AND article_id<>? LIMIT 1",
                (scope, order_id, article_id),
            ).fetchone()
            if moved:
                raise ValueError("order %s already belongs to another article %s" % (order_id, moved[0]))
            old = conn.execute(
                "SELECT article_id, currency, spend_minor, reads, shares, follows FROM order_snapshots WHERE project_key=? AND order_id=? AND observed_epoch=? AND revision=?",
                (scope, order_id, epoch, rev),
            ).fetchone()
            if old:
                old_tuple = (str(old[0]), str(old[1]), int(old[2]), int(old[3]), int(old[4]), int(old[5]))
                new_tuple = (article_id, curr, values[0], values[1], values[2], values[3])
                if old_tuple != new_tuple:
                    raise ValueError("conflicting snapshot for order %s at revision %s" % (order_id, rev))
                ignored_duplicates += 1
                continue
            conn.execute(
                "INSERT INTO order_snapshots VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (scope, article_id, order_id, observed_at, epoch, rev, curr, values[0], values[1], values[2], values[3], source_ref, utc_now_iso()),
            )
            inserted += 1
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    store.append_event("order_snapshots.ingested", {"project_key": project_key, "inserted": inserted, "duplicates": ignored_duplicates})
    return {"inserted": inserted, "ignored_duplicates": ignored_duplicates, "currency": default_curr}


def compute_order_window(
    store: PaceStore,
    *,
    project_key: str,
    article_id: str,
    expected_order_ids: Sequence[str],
    start: str,
    end: str,
    strict: bool = False,
) -> Dict[str, Any]:
    """Compute interval deltas between cumulative snapshots without double counting re-imports.

    When incomplete or conflicting, returns structured missing/conflict lists and keeps delta None
    (never silently zero) unless strict=True, which raises ValueError.
    """
    _ensure_table(store)
    expected = sorted({str(x) for x in expected_order_ids if str(x).strip()})
    if not expected:
        raise ValueError("expected_order_ids must be non-empty")
    _, start_epoch = _parse_instant(start)
    _, end_epoch = _parse_instant(end)
    if end_epoch <= start_epoch:
        raise ValueError("end must be after start")

    conn = _snapshot_connect(store)
    try:
        rows = conn.execute(
            "SELECT order_id, article_id, observed_epoch, observed_at, revision, currency, spend_minor, reads, shares, follows "
            "FROM order_snapshots WHERE project_key=? AND observed_epoch>=? AND observed_epoch<=? ORDER BY order_id, observed_epoch, revision",
            (project_key, start_epoch, end_epoch),
        ).fetchall()
    finally:
        conn.close()

    series: Dict[str, Dict[int, tuple]] = {}
    currencies = set()
    for r in rows:
        oid = str(r[0])
        currencies.add(str(r[5]))
        if str(r[1]) != article_id:
            continue
        series.setdefault(oid, {})[int(r[2])] = (r[3], int(r[6]), int(r[7]), int(r[8]), int(r[9]))

    present_ids = set(series.keys())
    missing_order_ids = [o for o in expected if o not in present_ids]
    extra_order_ids = sorted(o for o in (present_ids - set(expected)))
    currency = next(iter(currencies)) if len(currencies) == 1 else None
    if len(currencies) > 1:
        raise ValueError("mixed currencies in order window")

    missing_endpoints: List[str] = []  # orders partially present but missing exact start/end snapshot
    counter_reset_order_ids: List[str] = []
    orders_delta: Dict[str, Dict[str, int]] = {}
    cumulative: Dict[str, int] = {f: 0 for f in SNAPSHOT_FIELDS}
    delta_total: Dict[str, int] = {f: 0 for f in SNAPSHOT_FIELDS}
    per_order_detail: Dict[str, Any] = {}

    for oid in expected:
        by_time = series.get(oid, {})
        if oid in missing_order_ids:
            continue
        if start_epoch not in by_time or end_epoch not in by_time:
            missing_endpoints.append(oid)
            continue
        ordered_points = [by_time[t] for t in sorted(by_time.keys())]
        counters = [p[1:] for p in ordered_points]
        if any(x > y for a, b in zip(counters, counters[1:]) for x, y in zip(a, b)):
            counter_reset_order_ids.append(oid)
            continue
        first_vals = by_time[start_epoch][1:]
        last_vals = by_time[end_epoch][1:]
        diffs = dict(zip(SNAPSHOT_FIELDS, [y - x for x, y in zip(first_vals, last_vals)]))
        orders_delta[oid] = diffs
        per_order_detail[oid] = {
            "start_observed_at": by_time[start_epoch][0], "end_observed_at": by_time[end_epoch][0],
            "delta": diffs, "start_cumulative": dict(zip(SNAPSHOT_FIELDS, first_vals)), "end_cumulative": dict(zip(SNAPSHOT_FIELDS, last_vals)),
        }
        for i, f in enumerate(SNAPSHOT_FIELDS):
            delta_total[f] += diffs[f]
            cumulative[f] += last_vals[i]

    incomplete = bool(missing_order_ids or missing_endpoints or counter_reset_order_ids or len(currencies) > 1)
    if strict and (missing_order_ids or missing_endpoints or counter_reset_order_ids):
        raise ValueError("incomplete or non-monotonic order window: missing=%s endpoints=%s resets=%s" % (missing_order_ids, missing_endpoints, counter_reset_order_ids))

    if not incomplete:
        out_orders: Optional[Dict[str, Any]] = orders_delta
        out_delta: Optional[Dict[str, int]] = delta_total
    else:
        out_orders = orders_delta or None
        out_delta = None

    questions: List[str] = []
    if missing_order_ids:
        questions.append("请补订单 %s 的累计截图或区间读数。" % "、".join(missing_order_ids))
    if missing_endpoints:
        questions.append("订单 %s 缺少窗口起点或终点快照。" % "、".join(missing_endpoints))
    if counter_reset_order_ids:
        questions.append("订单 %s 计数回落，疑似更正或统计口径变化，请核对平台修订号。" % "、".join(counter_reset_order_ids))
    # Extra concurrent orders on the same article are reported in unexpected_order_ids as context, not as missing-order nagging.

    return {
        "schema": "adovo.deduplicated-conversions/1",
        "record_kind": "order_window_delta",
        "project_key": project_key,
        "article_id": article_id,
        "currency": currency,
        "window": {"start": start, "end": end},
        "complete": not incomplete,
        "verdict": "UNPROVEN" if incomplete else "PASS",
        "execution": "READ_ONLY",
        "orders": out_orders if out_orders is not None else {},
        "order_details": per_order_detail,
        "delta": out_delta,
        "cumulative": cumulative if not incomplete else None,
        "causal_increment": None,
        "missing_order_ids": missing_order_ids,
        "missing_endpoint_order_ids": missing_endpoints,
        "counter_reset_order_ids": counter_reset_order_ids,
        "unexpected_order_ids": extra_order_ids,
        "follow_up_questions": questions,
        "computed_at": utc_now_iso(),
    }
