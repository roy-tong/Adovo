"""AngleProjection (adovo.angle-projection/1): read-only projection over Askovo 7-node spine."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Dict, List

from ..schemas import SCHEMA_ANGLE_PROJECTION, make_id, utc_now_iso
from ..store import PaceStore
from ..verdicts import aggregate_checks

EVIDENCE_READY_GRADES = ("E1", "E2", "E3", "E4+", "E5")


def _hash_file_bytes(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _extract_chains(reasoning_doc: Dict[str, Any]) -> List[Dict[str, Any]]:
    raw_chains = reasoning_doc.get("chains")
    if isinstance(raw_chains, list):
        return raw_chains
    if isinstance(raw_chains, dict):
        out = []
        for cid, body in raw_chains.items():
            if isinstance(body, dict):
                merged = dict(body)
                merged.setdefault("chain_id", cid)
                out.append(merged)
        return out
    return []


def _resolve_node(chain: Dict[str, Any], key: str) -> Dict[str, Any]:
    """Support both real Askovo v2.0 nested `chain['nodes'][key]` and flat `chain[key]`."""
    nodes = chain.get("nodes")
    if isinstance(nodes, dict) and isinstance(nodes.get(key), dict):
        return nodes[key]
    val = chain.get(key)
    return val if isinstance(val, dict) else {}


def _infer_evidence_grade(pain: Dict[str, Any], chain: Dict[str, Any], evidence_ids: List[str]) -> str:
    explicit = pain.get("evidence_grade") or chain.get("evidence_grade")
    if explicit:
        return str(explicit)
    if evidence_ids:
        pain_status = str(pain.get("status") or "").lower()
        return "E2" if pain_status == "validated" else "E1"
    return "E0"


def project_from_askovo_reasoning(
    store: PaceStore,
    reasoning_json_path: str | Path,
    *,
    study_id: str = "askovo-study",
) -> Dict[str, Any]:
    """Project scene/user/pain/need angles read-only from Askovo product-reasoning.json."""
    src_path = Path(reasoning_json_path).expanduser().resolve()
    if not src_path.is_file():
        raise FileNotFoundError("Askovo reasoning file not found: %s" % src_path)
    source_sha256 = _hash_file_bytes(src_path)
    doc = json.loads(src_path.read_text(encoding="utf-8"))
    chains = _extract_chains(doc)
    if not chains:
        raise ValueError("Askovo product-reasoning.json contains no chains")

    angles: List[Dict[str, Any]] = []
    warnings = 0
    for idx, chain in enumerate(chains, start=1):
        chain_id = str(chain.get("chain_id") or chain.get("id") or ("PR%02d" % idx))
        chain_status = str(chain.get("status") or "needs-validation")
        if chain_status in ("invalidated", "rejected", "hypothesis_invalidated"):
            continue
        scene = _resolve_node(chain, "scene")
        user = _resolve_node(chain, "user")
        pain = _resolve_node(chain, "pain")
        need = _resolve_node(chain, "need")
        feature = _resolve_node(chain, "feature")
        pain_id = str(pain.get("id") or ("%s_pain" % chain_id))
        evidence_ids = list(pain.get("evidence_ids") or need.get("evidence_ids") or chain.get("evidence_ids") or [])
        evidence_grade = _infer_evidence_grade(pain, chain, evidence_ids)
        backed = bool(evidence_ids) and evidence_grade in EVIDENCE_READY_GRADES
        if not backed:
            warnings += 1

        backed_claims = list(
            need.get("backed_claims")
            or chain.get("backed_claims")
            or feature.get("acceptance_conditions")
            or []
        )
        angles.append(
            {
                "angle_id": "%s__%s" % (chain_id, pain_id),
                "chain_id": chain_id,
                "pain_node_id": pain_id,
                "scene_trigger": str(scene.get("trigger") or scene.get("statement") or ""),
                "target_persona": str(user.get("role") or user.get("statement") or ""),
                "pain_statement": str(pain.get("statement") or pain.get("friction_cost") or ""),
                "current_substitute": str(pain.get("current_substitute") or ""),
                "desired_outcome": str(need.get("desired_outcome") or need.get("statement") or ""),
                "backed_claims": backed_claims,
                "evidence_ids": evidence_ids,
                "evidence_grade": evidence_grade,
                "evidence_backed": backed,
                "chain_status": chain_status,
            }
        )

    if not angles:
        raise ValueError("no active non-invalidated chains available to project")

    projection_id = make_id("ang")
    verdict = aggregate_checks(warnings=warnings)
    projection = {
        "schema": SCHEMA_ANGLE_PROJECTION,
        "projection_id": projection_id,
        "study_id": study_id,
        "source_file_name": src_path.name,
        "source_sha256": source_sha256,
        "status": "ACTIVE",
        "verdict": verdict,
        "angles": angles,
        "created_at": utc_now_iso(),
    }
    store.save_artifact("projections", projection_id, projection)
    store.update_state(latest_projection_id=projection_id)
    store.append_event(
        "angle_projection.created",
        {"projection_id": projection_id, "source_sha256": source_sha256, "angle_count": len(angles)},
    )
    return projection


def sync_upstream_invalidation(
    store: PaceStore,
    projection_id: str,
    reasoning_json_path: str | Path,
) -> Dict[str, Any]:
    """Check if upstream Askovo reasoning changed and propagate STALE_UPSTREAM to unlaunched plans."""
    projection = store.load_artifact("projections", projection_id)
    src_path = Path(reasoning_json_path).expanduser().resolve()
    new_sha = _hash_file_bytes(src_path)
    if new_sha == projection["source_sha256"]:
        return {"changed": False, "invalidated_pain_ids": [], "impacted_plans": []}

    doc = json.loads(src_path.read_text(encoding="utf-8"))
    live_pains: Dict[str, str] = {}
    for idx, chain in enumerate(_extract_chains(doc), start=1):
        chain_id = str(chain.get("chain_id") or chain.get("id") or ("PR%02d" % idx))
        c_status = str(chain.get("status") or "needs-validation")
        pain = _resolve_node(chain, "pain")
        pain_id = str(pain.get("id") or ("%s_pain" % chain_id))
        p_stmt = str(pain.get("statement") or pain.get("friction_cost") or "")
        if c_status not in ("invalidated", "rejected", "hypothesis_invalidated"):
            live_pains[pain_id] = p_stmt

    invalidated_pains: List[str] = []
    for angle in projection["angles"]:
        pid = angle["pain_node_id"]
        if pid not in live_pains or live_pains[pid] != angle["pain_statement"]:
            invalidated_pains.append(pid)

    impacted_plans: List[str] = []
    if invalidated_pains:
        projection["status"] = "STALE_UPSTREAM"
        projection["invalidated_pain_ids"] = invalidated_pains
        store.save_artifact("projections", projection_id, projection)
        for meta in store.list_artifacts("plans"):
            plan = store.load_artifact("plans", meta["artifact_id"])
            if plan.get("projection_id") != projection_id:
                continue
            plan_pains = {arm["pain_node_id"] for arm in plan.get("arms", [])}
            if plan_pains & set(invalidated_pains) and plan.get("status") in ("PLANNED", "READY"):
                plan["status"] = "STALE_UPSTREAM"
                store.save_artifact("plans", plan["plan_id"], plan)
                impacted_plans.append(plan["plan_id"])

    store.append_event(
        "angle_projection.synced",
        {
            "projection_id": projection_id,
            "old_sha256": projection["source_sha256"],
            "new_sha256": new_sha,
            "invalidated_pain_ids": invalidated_pains,
            "impacted_plans": impacted_plans,
        },
    )
    return {
        "changed": True,
        "invalidated_pain_ids": invalidated_pains,
        "impacted_plans": impacted_plans,
    }
