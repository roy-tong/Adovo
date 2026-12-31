"""Local-first PACE workspace store.

Two physically separated SQLite databases plus the append-only JSONL mirror:
- ``pace.sqlite3`` (transaction ledger DB): ``mutation_claims`` (``claim_key``
  primary key), ledger/transaction ``artifacts`` index, and the append-only
  ``ledger_events`` table protected by SQLite ``BEFORE UPDATE`` / ``BEFORE DELETE``
  ``RAISE(ABORT)`` triggers. Opened in WAL mode with ``synchronous=FULL``; write
  transactions run through ``BEGIN IMMEDIATE``.
- ``pace_cache.sqlite3`` (disposable cache / relationship-memory DB):
  ``order_snapshots`` and cache/memory ``artifacts`` index (``memory``,
  ``scrape_cache``, ``cache`` kinds). ``synchronous=NORMAL``; can be deleted and
  rebuilt without touching claims, decisions or the hash-chained event ledger.

``events.jsonl`` and ``ledger_events`` mirror each other with crash recovery that
only fills missing tail records and fails closed on conflicting hashes.
"""
from __future__ import annotations

import contextlib
import json
import os
import sqlite3
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

from .file_lock import atomic_write_json, exclusive_lock
from .schemas import (
    ADOVO_TO_CANONICAL_LIFECYCLE,
    SCHEMA_WORKSPACE_STATUS,
    canonical_sha256,
    utc_now_iso,
)

GENESIS_HASH = "0" * 64
CACHE_ARTIFACT_KINDS = frozenset({"memory", "scrape_cache", "cache"})


def resolve_workspace_root(workspace: Optional[str | Path] = None) -> Path:
    if workspace:
        return Path(workspace).expanduser().resolve()
    env_home = os.environ.get("ADOVO_HOME")
    if env_home:
        return Path(env_home).expanduser().resolve()
    return (Path.cwd() / ".adovo").resolve()


def _row_event_hash(row: Dict[str, Any]) -> str:
    return str(row.get("hash") or "")


class PaceStore:
    """Deterministic local workspace store for Adovo projects."""

    def __init__(self, workspace: Optional[str | Path] = None) -> None:
        self.root = resolve_workspace_root(workspace)
        self.lock_file = self.root / ".pace.lock"
        self.events_file = self.root / "events.jsonl"
        self.state_file = self.root / "workspace.json"
        self.db_file = self.root / "pace.sqlite3"
        self.cache_db_file = self.root / "pace_cache.sqlite3"
        for subdir in (
            "mandates",
            "audits",
            "projections",
            "plans",
            "matches",
            "mutations",
            "ledgers",
            "exports",
            "pilot",
            "memory",
            "decisions",
            "briefs",
        ):
            (self.root / subdir).mkdir(parents=True, exist_ok=True)
        self._init_db()
        self._init_cache_db()
        if not self.state_file.is_file():
            self._write_initial_state()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_file), timeout=15.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA synchronous=FULL")
        conn.execute("PRAGMA busy_timeout=15000")
        return conn

    def _connect_cache(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.cache_db_file), timeout=15.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA busy_timeout=15000")
        return conn

    def _conn_for_kind(self, kind: str) -> sqlite3.Connection:
        return self._connect_cache() if kind in CACHE_ARTIFACT_KINDS else self._connect()

    @contextlib.contextmanager
    def immediate_transaction(self, *, cache: bool = False) -> Iterator[sqlite3.Connection]:
        conn = self._connect_cache() if cache else self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _read_event_lines(self) -> List[Dict[str, Any]]:
        if not self.events_file.is_file():
            return []
        lines = [ln for ln in self.events_file.read_text(encoding="utf-8").splitlines() if ln.strip()]
        return [json.loads(ln) for ln in lines]

    def _reconcile_ledgers_locked(self, conn: sqlite3.Connection) -> List[Dict[str, Any]]:
        records = self._read_event_lines()
        db_rows = conn.execute("SELECT seq, hash, body_json FROM ledger_events ORDER BY seq").fetchall()
        shared = min(len(records), len(db_rows))
        for idx in range(shared):
            row = db_rows[idx]
            body = json.loads(str(row["body_json"]))
            if int(row["seq"]) != idx + 1 or str(row["hash"]) != str(body.get("hash")) or str(row["hash"]) != str(records[idx].get("hash")):
                raise RuntimeError("append-only ledger mirror divergence at seq %d" % (idx + 1))
        if len(records) < len(db_rows):
            with open(self.events_file, "a", encoding="utf-8") as handle:
                for idx in range(len(records), len(db_rows)):
                    handle.write(str(db_rows[idx]["body_json"]) + "\n")
                handle.flush()
                os.fsync(handle.fileno())
            records = self._read_event_lines()
        elif len(db_rows) < len(records):
            for rec in records[len(db_rows):]:
                conn.execute(
                    "INSERT INTO ledger_events(seq, event_type, actor, prev_hash, hash, body_json, recorded_at) VALUES (?,?,?,?,?,?,?)",
                    (
                        int(rec["seq"]), str(rec["event_type"]), str(rec.get("actor") or "system"),
                        str(rec["prev_hash"]), str(rec["hash"]),
                        json.dumps(rec, sort_keys=True, ensure_ascii=False), str(rec.get("timestamp") or ""),
                    ),
                )
        return records

    def _init_db(self) -> None:
        with self.immediate_transaction() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS mutation_claims (
                    claim_key TEXT PRIMARY KEY,
                    mutation_id TEXT NOT NULL,
                    plan_id TEXT NOT NULL,
                    plan_sha256 TEXT NOT NULL,
                    arm_id TEXT NOT NULL,
                    channel TEXT NOT NULL,
                    state TEXT NOT NULL,
                    remote_id TEXT,
                    daily_budget_minor INTEGER NOT NULL,
                    currency TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS artifacts (
                    kind TEXT NOT NULL,
                    artifact_id TEXT NOT NULL,
                    sha256 TEXT NOT NULL,
                    rel_path TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    PRIMARY KEY (kind, artifact_id)
                );
                CREATE TABLE IF NOT EXISTS ledger_events (
                    seq INTEGER PRIMARY KEY,
                    event_type TEXT NOT NULL,
                    actor TEXT NOT NULL,
                    prev_hash TEXT NOT NULL UNIQUE,
                    hash TEXT NOT NULL UNIQUE,
                    body_json TEXT NOT NULL,
                    recorded_at TEXT NOT NULL
                );
                CREATE TRIGGER IF NOT EXISTS ledger_events_no_update
                BEFORE UPDATE ON ledger_events
                BEGIN
                    SELECT RAISE(ABORT, 'ledger_events is append-only');
                END;
                CREATE TRIGGER IF NOT EXISTS ledger_events_no_delete
                BEFORE DELETE ON ledger_events
                BEGIN
                    SELECT RAISE(ABORT, 'ledger_events is append-only');
                END;
                """
            )
            self._reconcile_ledgers_locked(conn)

    def _init_cache_db(self) -> None:
        with self.immediate_transaction(cache=True) as cconn:
            cconn.executescript(
                """
                CREATE TABLE IF NOT EXISTS artifacts (
                    kind TEXT NOT NULL,
                    artifact_id TEXT NOT NULL,
                    sha256 TEXT NOT NULL,
                    rel_path TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    PRIMARY KEY (kind, artifact_id)
                );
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
                );
                """
            )
            mem_dir = self.root / "memory"
            if mem_dir.is_dir():
                for fpath in sorted(mem_dir.glob("*.json")):
                    try:
                        payload = json.loads(fpath.read_text(encoding="utf-8"))
                    except (OSError, json.JSONDecodeError):
                        continue
                    rel_path = "memory/%s" % fpath.name
                    digest = canonical_sha256(payload)
                    cconn.execute(
                        "INSERT OR REPLACE INTO artifacts(kind, artifact_id, sha256, rel_path, created_at) VALUES (?,?,?,?,?)",
                        ("memory", fpath.stem, digest, rel_path, utc_now_iso()),
                    )

        # One-time legacy index migration: if memory rows existed in pace.sqlite3, mirror any missing into cache DB.
        lconn = self._connect()
        try:
            legacy = lconn.execute("SELECT artifact_id, sha256, rel_path, created_at FROM artifacts WHERE kind = 'memory'").fetchall()
        finally:
            lconn.close()
        if legacy:
            with self.immediate_transaction(cache=True) as cconn:
                for row in legacy:
                    cconn.execute(
                        "INSERT OR IGNORE INTO artifacts(kind, artifact_id, sha256, rel_path, created_at) VALUES ('memory',?,?,?,?)",
                        (row["artifact_id"], row["sha256"], row["rel_path"], row["created_at"]),
                    )

    def _write_initial_state(self) -> None:
        initial = {
            "schema": SCHEMA_WORKSPACE_STATUS,
            "lifecycle": "awaiting_mandate",
            "canonical_lifecycle": ADOVO_TO_CANONICAL_LIFECYCLE["awaiting_mandate"],
            "active_mandate_id": None,
            "latest_audit_id": None,
            "latest_projection_id": None,
            "latest_plan_id": None,
            "latest_ledger_id": None,
            "updated_at": utc_now_iso(),
        }
        atomic_write_json(self.state_file, initial)

    def read_state(self) -> Dict[str, Any]:
        return json.loads(self.state_file.read_text(encoding="utf-8"))

    def update_state(self, **updates: Any) -> Dict[str, Any]:
        with exclusive_lock(self.lock_file):
            state = self.read_state()
            for key, value in updates.items():
                state[key] = value
            lifecycle = str(state.get("lifecycle") or "draft")
            if lifecycle not in ADOVO_TO_CANONICAL_LIFECYCLE:
                raise ValueError("unknown Adovo lifecycle %r" % lifecycle)
            state["canonical_lifecycle"] = ADOVO_TO_CANONICAL_LIFECYCLE[lifecycle]
            state["updated_at"] = utc_now_iso()
            atomic_write_json(self.state_file, state)
            return state

    def append_event(self, event_type: str, payload: Dict[str, Any], *, actor: str = "system") -> Dict[str, Any]:
        with exclusive_lock(self.lock_file):
            with self.immediate_transaction() as conn:
                records = self._reconcile_ledgers_locked(conn)
                seq = 1
                prev_hash = GENESIS_HASH
                if records:
                    last = records[-1]
                    seq = int(last["seq"]) + 1
                    prev_hash = str(last["hash"])
                body = {
                    "seq": seq,
                    "timestamp": utc_now_iso(),
                    "event_type": event_type,
                    "actor": actor,
                    "payload": payload,
                    "prev_hash": prev_hash,
                }
                body["hash"] = canonical_sha256(body)
                conn.execute(
                    "INSERT INTO ledger_events(seq, event_type, actor, prev_hash, hash, body_json, recorded_at) VALUES (?,?,?,?,?,?,?)",
                    (
                        seq, str(event_type), str(actor), prev_hash, str(body["hash"]),
                        json.dumps(body, sort_keys=True, ensure_ascii=False), str(body["timestamp"]),
                    ),
                )
                with open(self.events_file, "a", encoding="utf-8") as handle:
                    handle.write(json.dumps(body, sort_keys=True, ensure_ascii=False) + "\n")
                    handle.flush()
                    os.fsync(handle.fileno())
            return body

    def verify_event_chain(self) -> Dict[str, Any]:
        if self.events_file.is_file():
            lines = [ln for ln in self.events_file.read_text(encoding="utf-8").splitlines() if ln.strip()]
        else:
            lines = []
        errors: List[str] = []
        expected_prev = GENESIS_HASH
        for idx, raw in enumerate(lines, start=1):
            rec = json.loads(raw)
            if rec.get("seq") != idx:
                errors.append("seq mismatch at line %d: got %r" % (idx, rec.get("seq")))
            if rec.get("prev_hash") != expected_prev:
                errors.append("prev_hash broken at seq %d" % idx)
            recorded_hash = rec.get("hash")
            unsigned = {k: v for k, v in rec.items() if k != "hash"}
            actual_hash = canonical_sha256(unsigned)
            if recorded_hash != actual_hash:
                errors.append("hash tamper detected at seq %d" % idx)
            expected_prev = str(recorded_hash)

        conn = self._connect()
        try:
            db_rows = conn.execute("SELECT seq, prev_hash, hash, body_json FROM ledger_events ORDER BY seq").fetchall()
        finally:
            conn.close()
        if len(db_rows) != len(lines):
            errors.append("sqlite ledger_events count mismatch: %d vs jsonl %d" % (len(db_rows), len(lines)))
        for idx, row in enumerate(db_rows):
            try:
                body = json.loads(str(row["body_json"]))
            except ValueError:
                errors.append("sqlite ledger_events body_json invalid at seq %d" % (idx + 1))
                continue
            expected_body_hash = canonical_sha256({k: v for k, v in body.items() if k != "hash"})
            if str(body.get("hash")) != str(row["hash"]) or str(row["hash"]) != expected_body_hash:
                errors.append("sqlite ledger_events hash mismatch at seq %d" % (idx + 1))
            if idx < len(lines):
                json_rec = json.loads(lines[idx])
                if str(json_rec.get("hash")) != str(row["hash"]):
                    errors.append("sqlite/jsonl hash mismatch at seq %d" % (idx + 1))

        withdrawn_ledgers = set()
        for artifact in self.list_artifacts("decisions"):
            decision = self.load_artifact("decisions", artifact["artifact_id"])
            if decision.get("decision") == "WITHDRAW_RECOMMENDATIONS" and decision.get("status") == "ACTIVE":
                withdrawn_ledgers.add(str(decision.get("ledger_id") or ""))
        ledgers = {}
        for artifact in self.list_artifacts("ledgers"):
            ledger = self.load_artifact("ledgers", artifact["artifact_id"])
            ledgers[ledger["ledger_id"]] = ledger
        for ledger in ledgers.values():
            parent_id = str(ledger.get("supersedes_ledger_id") or "")
            if parent_id and parent_id in ledgers and ledgers[parent_id].get("superseded_by_ledger_id") != ledger["ledger_id"]:
                errors.append("incomplete ledger transition at %s" % ledger["ledger_id"])
        for artifact in self.list_artifacts("exports"):
            feedback = self.load_artifact("exports", artifact["artifact_id"])
            if feedback.get("schema") != "adovo.diagnostic-feedback/1" or feedback.get("status") != "ACTIVE":
                continue
            ledger_id = str(feedback.get("ledger_id") or "")
            ledger = ledgers.get(ledger_id) or {}
            if ledger_id in withdrawn_ledgers or ledger.get("status") == "SUPERSEDED" or ledger.get("superseded_by_ledger_id"):
                errors.append("active recommendation on withdrawn ledger %s" % ledger_id)
        return {"valid": len(errors) == 0, "count": len(lines), "errors": errors}

    def save_artifact(self, subdir: str, artifact_id: str, payload: Dict[str, Any]) -> Path:
        rel_path = "%s/%s.json" % (subdir, artifact_id)
        target = self.root / rel_path
        digest = canonical_sha256(payload)
        atomic_write_json(target, payload)
        with self.immediate_transaction(cache=subdir in CACHE_ARTIFACT_KINDS) as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO artifacts(kind, artifact_id, sha256, rel_path, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (subdir, artifact_id, digest, rel_path, utc_now_iso()),
            )
        return target

    def load_artifact(self, subdir: str, artifact_id: str) -> Dict[str, Any]:
        target = self.root / subdir / ("%s.json" % artifact_id)
        if not target.is_file():
            raise FileNotFoundError("artifact %s/%s not found" % (subdir, artifact_id))
        return json.loads(target.read_text(encoding="utf-8"))

    def list_artifacts(self, subdir: str) -> List[Dict[str, Any]]:
        conn = self._conn_for_kind(subdir)
        try:
            rows = conn.execute(
                "SELECT artifact_id, sha256, rel_path, created_at FROM artifacts WHERE kind = ? ORDER BY created_at DESC",
                (subdir,),
            ).fetchall()
        finally:
            conn.close()
        return [dict(r) for r in rows]
