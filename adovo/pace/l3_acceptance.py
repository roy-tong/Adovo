"""Dual-scenario L3 customer pilot protocol, evidence hashing and external sign-off gates."""
from __future__ import annotations

import hashlib
import hmac
import json
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence

from ..file_lock import atomic_write_json
from ..schemas import make_id, utc_now_iso
from ..store import PaceStore
from .mandate import require_active_signed_mandate

REQUIRED_EVIDENCE = ("mandate", "execution_receipt", "orders", "settlements", "anomaly_log", "customer_acceptance")


def _file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def create_l3_pilot_protocol(
    store: PaceStore,
    *,
    global_scenario: Mapping[str, Any],
    cn_scenario: Mapping[str, Any],
    mandate_id: str,
) -> Dict[str, Any]:
    mandate = require_active_signed_mandate(store, mandate_id)
    normalized = {}
    for key, spec in (("global_storefront", global_scenario), ("cn_business", cn_scenario)):
        missing = [field for field in ("customer_name", "objective", "control_definition", "success_rule", "stop_rule", "maturation_days", "currency") if spec.get(field) in (None, "")]
        if missing or str(spec.get("customer_name") or "").strip().upper() in ("TODO", "TBD", "PLACEHOLDER"):
            raise ValueError("%s has missing or placeholder protocol fields: %s" % (key, ", ".join(missing) or "customer_name"))
        normalized[key] = {**dict(spec), "channel": str(spec.get("channel") or "meta"), "market_scope": key}
    doc = {
        "schema": "adovo.l3-dual-pilot-protocol/1", "pilot_id": make_id("l3p"),
        "mandate_id": mandate["mandate_id"], "mandate_sha256": mandate["content_sha256"],
        "scenarios": normalized, "classification": "real_authorized_required",
        "required_evidence_types": list(REQUIRED_EVIDENCE), "status": "PROTOCOL_REGISTERED", "created_at": utc_now_iso(),
    }
    store.save_artifact("exports", doc["pilot_id"], doc)
    store.append_event("l3.protocol_registered", {"pilot_id": doc["pilot_id"]})
    return doc


def attach_l3_evidence(
    store: PaceStore,
    *,
    pilot_id: str,
    scenario_key: str,
    evidence_type: str,
    source_path: str,
    observed_at: Optional[str] = None,
    contains_personal_data: bool = True,
) -> Dict[str, Any]:
    protocol = store.load_artifact("exports", pilot_id)
    if scenario_key not in protocol["scenarios"]:
        raise ValueError("scenario_key must be global_storefront or cn_business")
    if evidence_type not in REQUIRED_EVIDENCE:
        raise ValueError("unsupported evidence_type %r" % evidence_type)
    path = Path(source_path).expanduser().resolve()
    if not path.is_file():
        raise FileNotFoundError(source_path)
    doc = {
        "schema": "adovo.l3-evidence-reference/1", "evidence_id": make_id("l3e"),
        "pilot_id": pilot_id, "scenario_key": scenario_key, "evidence_type": evidence_type,
        "source_path": str(path), "sha256": _file_hash(path), "observed_at": observed_at or utc_now_iso(),
        "contains_personal_data": bool(contains_personal_data), "raw_file_copied": False,
    }
    store.save_artifact("exports", doc["evidence_id"], doc)
    return doc


def issue_l3_review_token(store: PaceStore, *, pilot_id: str, via_mcp: bool = False, ttl_seconds: int = 900) -> Dict[str, Any]:
    if via_mcp:
        raise PermissionError("MCP is forbidden from issuing a real-world L3 review token; use the CLI")
    store.load_artifact("exports", pilot_id)
    expires = (datetime.now(timezone.utc) + timedelta(seconds=ttl_seconds)).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    doc = {"pilot_id": pilot_id, "nonce": secrets.token_hex(16), "expires_at": expires, "used": False}
    store.save_artifact("exports", "l3rt_%s" % pilot_id, doc)
    return doc


def evaluate_l3_pilot(
    store: PaceStore,
    *,
    pilot_id: str,
    as_of_date: Optional[str] = None,
    real_world_session: bool = False,
    token_nonce: str = "",
    confirmation_phrase: str = "",
    via_mcp: bool = False,
) -> Dict[str, Any]:
    protocol = store.load_artifact("exports", pilot_id)
    session_problems = []
    token_to_consume = None
    if real_world_session:
        if via_mcp:
            session_problems.append("real-world L3 review is forbidden via MCP")
        if confirmation_phrase != "VERIFY_REAL_EXTERNAL_L3":
            session_problems.append("confirmation phrase is missing or incorrect")
        try:
            token_doc = store.load_artifact("exports", "l3rt_%s" % pilot_id)
        except FileNotFoundError:
            token_doc = None
        if not token_doc or token_doc.get("used") or token_doc.get("pilot_id") != pilot_id:
            session_problems.append("one-time L3 review token is missing or already used")
        else:
            expiry = datetime.fromisoformat(token_doc["expires_at"].replace("Z", "+00:00"))
            if datetime.now(timezone.utc) > expiry:
                session_problems.append("one-time L3 review token is expired")
            elif not hmac.compare_digest(str(token_doc["nonce"]), str(token_nonce)):
                session_problems.append("one-time L3 review token does not match")
            else:
                token_to_consume = token_doc
    all_refs = [
        store.load_artifact("exports", row["artifact_id"])
        for row in store.list_artifacts("exports")
        if store.load_artifact("exports", row["artifact_id"]).get("schema") == "adovo.l3-evidence-reference/1"
    ]
    results: Dict[str, Any] = {}
    for scenario_key, scenario in protocol["scenarios"].items():
        refs = [r for r in all_refs if r["pilot_id"] == pilot_id and r["scenario_key"] == scenario_key]
        latest_by_type = {t: max((r for r in refs if r["evidence_type"] == t), key=lambda r: r["observed_at"]) for t in REQUIRED_EVIDENCE if any(r["evidence_type"] == t for r in refs)}
        problems = list(session_problems)
        present_types = {r["evidence_type"] for r in refs}
        for missing in sorted(set(REQUIRED_EVIDENCE) - present_types):
            problems.append("missing evidence: " + missing)
        start_values = [datetime.fromisoformat(r["observed_at"].replace("Z", "+00:00")) for r in refs]
        as_of = datetime.fromisoformat((as_of_date or utc_now_iso()).replace("Z", "+00:00"))
        if refs and (as_of - min(start_values)).total_seconds() < int(scenario["maturation_days"]) * 86400:
            problems.append("maturation period has not elapsed")
        customer_acceptance = None
        if "customer_acceptance" in latest_by_type:
            path = Path(latest_by_type["customer_acceptance"]["source_path"])
            if path.is_file():
                try:
                    customer_acceptance = json.loads(path.read_text(encoding="utf-8"))
                    if _file_hash(path) != latest_by_type["customer_acceptance"]["sha256"]:
                        problems.append("customer acceptance file changed after hashing")
                except ValueError:
                    problems.append("customer acceptance file is not valid JSON")
        if not real_world_session:
            problems.append("real-world customer review session is not enabled")
        if not customer_acceptance:
            problems.append("signed customer acceptance JSON is missing")
        else:
            if customer_acceptance.get("verdict") != "PASS" or not str(customer_acceptance.get("signed_by") or "").strip() or customer_acceptance.get("is_customer_authority") is not True:
                problems.append("named external customer authority has not accepted the pilot")
        has_real = customer_acceptance and customer_acceptance.get("evidence_classification") == "real_authorized"
        results[scenario_key] = {
            "verdict": "PASS" if not problems and has_real else "UNPROVEN",
            "problems": problems, "evidence_count": len(refs),
            "customer_acceptance_present": bool(customer_acceptance), "evidence_classification": (customer_acceptance or {}).get("evidence_classification", "unknown"),
            "referenced_evidence_types": sorted(present_types),
        }
    if token_to_consume is not None:
        token_to_consume["used"] = True
        token_to_consume["used_at"] = utc_now_iso()
        store.save_artifact("exports", "l3rt_%s" % pilot_id, token_to_consume)
    all_pass = all(r["verdict"] == "PASS" for r in results.values())
    doc = {
        "schema": "adovo.l3-dual-pilot-evaluation/1", "pilot_id": pilot_id,
        "status": "L3_ACCEPTED" if all_pass else "EXTERNAL_GATE_PENDING",
        "verdict": "PASS" if all_pass else "UNPROVEN",
        "scenarios": results, "evaluated_at": utc_now_iso(),
        "guardrail": "Synthetic fixtures and local tests can never produce L3_ACCEPTED.",
    }
    store.save_artifact("exports", make_id("l3e"), doc)
    return doc


def export_l3_protocol_bundle(store: PaceStore, *, pilot_id: str, out_dir: str, as_of_date: Optional[str] = None, real_world_session: bool = False, token_nonce: str = "", confirmation_phrase: str = "", via_mcp: bool = False) -> Dict[str, Any]:
    root = Path(out_dir).expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    protocol = store.load_artifact("exports", pilot_id)
    status = evaluate_l3_pilot(store, pilot_id=pilot_id, as_of_date=as_of_date, real_world_session=real_world_session, token_nonce=token_nonce, confirmation_phrase=confirmation_phrase, via_mcp=via_mcp)
    refs = [store.load_artifact("exports", row["artifact_id"]) for row in store.list_artifacts("exports") if store.load_artifact("exports", row["artifact_id"]).get("schema") == "adovo.l3-evidence-reference/1" and store.load_artifact("exports", row["artifact_id"]).get("pilot_id") == pilot_id]
    atomic_write_json(root / "l3-protocol.json", protocol)
    atomic_write_json(root / "l3-status.json", status)
    atomic_write_json(root / "evidence-references.json", {
        "schema": "adovo.l3-evidence-reference-index/1",
        "references": [{k: v for k, v in r.items() if k != "raw_file_copied"} for r in refs],
        "note": "Only references, hashes and timestamps are exported; raw customer files are never copied.",
    })
    return {"out_dir": str(root), "status": status["status"], "verdict": status["verdict"]}
