"""Core viewpoint ledger, evidence deduplication, and continuity checks."""
from __future__ import annotations

import hashlib
import re
from typing import Any, Dict, List, Optional, Sequence

from ..schemas import make_id, utc_now_iso
from ..store import PaceStore
from ..verdicts import CANONICAL_VERDICTS, aggregate_checks

SCHEMA_BRAND_VIEWPOINT_LEDGER = "adovo.brand-viewpoint-ledger/1"
SCHEMA_BRAND_CONTINUITY_CHECK = "adovo.brand-continuity-check/1"

_VALID_STATUSES = (None, "active", "paused", "archived")
_KIND_ALIASES = {"example": "case", "data": "dataset"}
_ALLOWED_KINDS = {"case", "dataset", "boundary", "counterexample", "tool"}
_MAX_ACTIVE_VIEWPOINTS = 10


def _aid(account_id: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_.-]", "_", str(account_id or "default"))
    return "brand_viewpoints_%s" % cleaned


def _norm_text(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip().lower()


def _summary_hash(summary: str) -> str:
    return hashlib.sha256(re.sub(r"\s+", " ", summary).strip().encode("utf-8")).hexdigest()


def _save_ledger(store: PaceStore, ledger: Dict[str, Any]) -> None:
    ledger["updated_at"] = utc_now_iso()
    store.save_artifact("memory", _aid(ledger.get("account_id", "default")), ledger)


def load_viewpoint_ledger(store: PaceStore, account_id: str = "default") -> Dict[str, Any]:
    """Load the viewpoint ledger or return an empty in-memory ledger."""
    try:
        ledger = store.load_artifact("memory", _aid(account_id))
        ledger.setdefault("viewpoints", {})
        return ledger
    except FileNotFoundError:
        now = utc_now_iso()
        return {
            "schema": SCHEMA_BRAND_VIEWPOINT_LEDGER,
            "account_id": account_id,
            "viewpoints": {},
            "created_at": now,
            "updated_at": now,
        }


def list_core_viewpoints(
    store: PaceStore,
    *,
    account_id: str = "default",
    include_archived: bool = False,
) -> list:
    """Return viewpoint entries sorted deterministically by creation time and id."""
    ledger = load_viewpoint_ledger(store, account_id)
    items = list(ledger["viewpoints"].values())
    if not include_archived:
        items = [v for v in items if v.get("status") != "archived"]
    return sorted(items, key=lambda v: (str(v.get("created_at") or ""), str(v.get("viewpoint_id") or "")))


def upsert_core_viewpoint(
    store: PaceStore,
    *,
    account_id: str = "default",
    statement: str,
    theme: str = "",
    viewpoint_id: Optional[str] = None,
    product_links: Sequence[str] = (),
    status: Optional[str] = None,
    source_positioning_id: Optional[str] = None,
    bi_id: Optional[str] = None,
    viewpoint_role: str = "core",
) -> Dict[str, Any]:
    """Create or update a core viewpoint, enforcing the 10-active-viewpoint cap."""
    if status not in _VALID_STATUSES:
        raise ValueError("invalid viewpoint status: %r" % status)
    if viewpoint_role not in ("core", "bi_theme", "cross_method"):
        raise ValueError("invalid viewpoint_role: %r" % viewpoint_role)
    clean_statement = (statement or "").strip()
    if not clean_statement:
        raise ValueError("viewpoint statement must be non-empty")
    norm_statement = _norm_text(clean_statement)
    ledger = load_viewpoint_ledger(store, account_id)
    viewpoints = ledger["viewpoints"]

    existing_id: Optional[str] = None
    if viewpoint_id and viewpoint_id in viewpoints:
        existing_id = viewpoint_id
    else:
        candidates = sorted(
            viewpoints.values(),
            key=lambda v: (v.get("status") == "archived", str(v.get("created_at") or ""), str(v.get("viewpoint_id") or "")),
        )
        for cand in candidates:
            if _norm_text(cand.get("statement", "")) == norm_statement:
                existing_id = cand["viewpoint_id"]
                break

    now = utc_now_iso()
    if existing_id is not None:
        vp = viewpoints[existing_id]
        vp["statement"] = clean_statement
        if theme:
            vp["theme"] = theme
        if product_links:
            vp["product_links"] = list(product_links)
        if status is not None:
            vp["status"] = status
        if source_positioning_id is not None:
            vp["source_positioning_id"] = source_positioning_id
        if bi_id is not None:
            vp["bi_id"] = bi_id or None
        vp["viewpoint_role"] = viewpoint_role
        vp["updated_at"] = now
        target_id = existing_id
    else:
        new_status = status or "active"
        active_count = sum(1 for v in viewpoints.values() if v.get("status") == "active")
        if new_status == "active" and active_count >= _MAX_ACTIVE_VIEWPOINTS:
            raise ValueError("active core viewpoints capped at 10; archive one first")
        target_id = viewpoint_id or make_id("vpw")
        viewpoints[target_id] = {
            "viewpoint_id": target_id,
            "statement": clean_statement,
            "theme": theme,
            "bi_id": bi_id or None,
            "viewpoint_role": viewpoint_role,
            "product_links": list(product_links),
            "status": new_status,
            "evidence": [],
            "used_evidence_ids": [],
            "source_positioning_id": source_positioning_id,
            "created_at": now,
            "updated_at": now,
        }

    _save_ledger(store, ledger)
    store.append_event(
        "brand.viewpoint_upserted",
        {"account_id": account_id, "viewpoint_id": target_id, "status": viewpoints[target_id]["status"]},
    )
    return ledger


def add_viewpoint_evidence(
    store: PaceStore,
    *,
    account_id: str = "default",
    viewpoint_id: str,
    kind: str,
    summary: str,
    source_ref: str = "",
    canonical_case_id: Optional[str] = None,
    content_hash: Optional[str] = None,
    verified: bool = False,
    evidence_id: Optional[str] = None,
    channel: str = "",
    already_published: bool = False,
) -> Dict[str, Any]:
    """Attach evidence to a viewpoint, deduplicating by hash, id, or canonical case."""
    ledger = load_viewpoint_ledger(store, account_id)
    vp = ledger["viewpoints"].get(viewpoint_id)
    if vp is None:
        raise ValueError("unknown viewpoint_id: %s" % viewpoint_id)
    clean_summary = (summary or "").strip()
    if not clean_summary:
        raise ValueError("evidence summary must be non-empty")
    raw_kind = (kind or "").strip().lower()
    norm_kind = _KIND_ALIASES.get(raw_kind, raw_kind)
    if norm_kind not in _ALLOWED_KINDS:
        raise ValueError("unsupported evidence kind: %r" % kind)
    ch = content_hash or _summary_hash(clean_summary)

    matched: Optional[Dict[str, Any]] = None
    for item in vp["evidence"]:
        if item.get("content_hash") == ch:
            matched = item
            break
        if evidence_id and item.get("evidence_id") == evidence_id:
            matched = item
            break
        if canonical_case_id and item.get("canonical_case_id") == canonical_case_id and item.get("kind") == norm_kind:
            matched = item
            break

    now = utc_now_iso()
    if matched is not None:
        matched["summary"] = clean_summary
        if source_ref:
            matched["source_ref"] = source_ref
        matched["verified"] = bool(matched.get("verified") or verified)
        matched["already_published"] = bool(matched.get("already_published") or already_published)
        if channel:
            matched["channel"] = channel
    else:
        vp["evidence"].append(
            {
                "evidence_id": evidence_id or make_id("evd"),
                "kind": norm_kind,
                "summary": clean_summary,
                "source_ref": source_ref,
                "canonical_case_id": canonical_case_id,
                "content_hash": ch,
                "verified": bool(verified),
                "channel": channel,
                "already_published": bool(already_published),
                "recorded_at": now,
            }
        )
    vp["updated_at"] = now
    _save_ledger(store, ledger)
    return ledger


def check_viewpoint_continuity(
    store: PaceStore,
    *,
    account_id: str = "default",
    viewpoint_id: str,
    candidate_evidence_ids: Sequence[str] = (),
    candidate_summary: str = "",
    draft_text: str = "",
    claim_statement: str = "",
    canonical_case_id: Optional[str] = None,
    channel: str = "",
) -> Dict[str, Any]:
    """Classify whether a draft continues a viewpoint with genuinely new evidence.

    Semantics:
    - ``candidate_evidence_ids``: proposed evidence ids; ids already recorded on the
      viewpoint are treated as already-known evidence, so only ids absent from the
      ledger count as ``unseen_evidence_ids``.
    - ``candidate_summary``: summary of new support (case, counterexample, boundary,
      or tool); counts as new evidence only when its normalized summary hash is not
      already in the viewpoint's evidence hashes.
    - ``draft_text`` and ``channel`` are accepted for caller context and cross-platform
      adaptation labeling; they do not by themselves prove new evidence.
    """
    ledger = load_viewpoint_ledger(store, account_id)
    vp = ledger["viewpoints"].get(viewpoint_id)
    if vp is None:
        raise ValueError("unknown viewpoint_id: %s" % viewpoint_id)

    evidence = vp.get("evidence", [])
    known_evidence_ids = {e.get("evidence_id") for e in evidence}
    known_hashes = {e.get("content_hash") for e in evidence}
    known_canonical_cases = {e.get("canonical_case_id") for e in evidence if e.get("canonical_case_id")}

    unseen_evidence_ids = [eid for eid in candidate_evidence_ids if eid not in known_evidence_ids]
    clean_summary = (candidate_summary or "").strip()
    summary_is_new = bool(clean_summary) and _summary_hash(clean_summary) not in known_hashes
    has_new_evidence = bool(unseen_evidence_ids) or summary_is_new

    vp_norm = _norm_text(vp.get("statement", ""))
    claim_norm = _norm_text(claim_statement)
    if not claim_norm or claim_norm == vp_norm:
        recognizable_claim = True
    else:
        shorter, longer = (claim_norm, vp_norm) if len(claim_norm) <= len(vp_norm) else (vp_norm, claim_norm)
        recognizable_claim = len(shorter) > 8 and shorter in longer

    if has_new_evidence and recognizable_claim:
        continuation_type = "NEW_EVIDENCE_CONTINUATION"
        verdict = aggregate_checks()
        is_new_independent_case = True
        new_reason_to_read = True
        reason = "核心观点保持一致，且补充了观点账本中尚未收录的新证据或新案例，构成有新增理由的延续。"
    elif not recognizable_claim:
        continuation_type = "REWRITE_ONLY"
        verdict = aggregate_checks(warnings=1)
        is_new_independent_case = False
        new_reason_to_read = has_new_evidence
        reason = "候选主张偏离原核心观点，读者无法识别为同一判断的延续；需先对齐核心主张或另立新观点。"
    elif canonical_case_id and canonical_case_id in known_canonical_cases:
        continuation_type = "CROSS_PLATFORM_ADAPTATION"
        verdict = aggregate_checks(warnings=1)
        is_new_independent_case = False
        new_reason_to_read = False
        reason = "同一 canonical 案例素材跨平台改写：各渠道表现可分别记录，但独立案例只计一次，不重复算新证据。"
    else:
        continuation_type = "REWRITE_ONLY"
        verdict = aggregate_checks(warnings=1)
        is_new_independent_case = False
        new_reason_to_read = False
        reason = "核心主张未变且未提供账本外的新证据，仅调整措辞或结构属于重写，不计为新的独立案例。"

    if verdict not in CANONICAL_VERDICTS:
        raise ValueError("non-canonical verdict produced: %s" % verdict)
    return {
        "schema": SCHEMA_BRAND_CONTINUITY_CHECK,
        "check_id": make_id("bct"),
        "account_id": account_id,
        "viewpoint_id": viewpoint_id,
        "viewpoint_statement": vp.get("statement", ""),
        "recognizable_claim": recognizable_claim,
        "has_new_evidence": has_new_evidence,
        "new_reason_to_read": new_reason_to_read,
        "continuation_type": continuation_type,
        "is_new_independent_case": is_new_independent_case,
        "verdict": verdict,
        "reason": reason,
        "checked_at": utc_now_iso(),
    }
