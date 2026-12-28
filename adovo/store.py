"""Local-first PACE workspace store: SQLite WAL state + hash-chained event ledger."""
from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path
from typing import Any, Dict, List, Optional

from .file_lock import atomic_write_json, exclusive_lock
from .schemas import (
    ADOVO_TO_CANONICAL_LIFECYCLE,
    SCHEMA_WORKSPACE_STATUS,
    canonical_sha256,
    utc_now_iso,
)

GENESIS_HASH = "0" * 64


def resolve_workspace_root(workspace: Optional[str | Path] = None) -> Path:
    if workspace:
        return Path(workspace).expanduser().resolve()
    env_home = os.environ.get("ADOVO_HOME")
    if env_home:
        return Path(env_home).expanduser().resolve()
    return (Path.cwd() / ".adovo").resolve()


class PaceStore:
    """Deterministic local workspace store for Adovo projects."""

    def __init__(self, workspace: Optional[str | Path] = None) -> None:
        self.root = resolve_workspace_root(workspace)
        self.lock_file = self.root / ".pace.lock"
        self.events_file = self.root / "events.jsonl"
        self.state_file = self.root / "workspace.json"
        self.db_file = self.root / "pace.sqlite3"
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
        if not self.state_file.is_file():
            self._write_initial_state()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_file), timeout=15.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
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
                """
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
            seq = 1
            prev_hash = GENESIS_HASH
            if self.events_file.is_file():
                lines = [ln for ln in self.events_file.read_text(encoding="utf-8").splitlines() if ln.strip()]
                if lines:
                    last = json.loads(lines[-1])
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
            with open(self.events_file, "a", encoding="utf-8") as handle:
                handle.write(json.dumps(body, sort_keys=True, ensure_ascii=False) + "\n")
                handle.flush()
                os.fsync(handle.fileno())
            return body

    def verify_event_chain(self) -> Dict[str, Any]:
        if not self.events_file.is_file():
            return {"valid": True, "count": 0, "errors": []}
        lines = [ln for ln in self.events_file.read_text(encoding="utf-8").splitlines() if ln.strip()]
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
        with self._connect() as conn:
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
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT artifact_id, sha256, rel_path, created_at FROM artifacts WHERE kind = ? ORDER BY created_at DESC",
                (subdir,),
            ).fetchall()
        return [dict(r) for r in rows]
