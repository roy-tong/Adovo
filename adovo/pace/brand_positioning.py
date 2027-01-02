"""Personal-brand positioning proposals and explicit author confirmation."""
from __future__ import annotations

import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence

from ..file_lock import atomic_write_json, exclusive_lock
from ..schemas import canonical_json_bytes, canonical_sha256, make_id, utc_now_iso
from ..store import PaceStore
from .ed25519 import (
    generate_seed,
    public_key_from_seed,
    sign as ed_sign,
    verify as ed_verify,
)

SCHEMA_BRAND_POSITIONING = "adovo.brand-positioning/1"
SCHEMA_BRAND_AUTHOR_CONFIRMATION = "adovo.brand-author-confirmation/1"

_GUARDRAILS = [
    "never_infer_bio_or_belief_from_viral_posts",
    "author_claim_separate_from_market_demand",
    "author_confirmation_required_before_long_term_use",
]


def _aid(prefix: str, account_id: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_.-]", "_", str(account_id or "default"))
    return "%s_%s" % (prefix, cleaned)


def _load_active(store: PaceStore, account_id: str) -> Optional[Dict[str, Any]]:
    try:
        return store.load_artifact("memory", _aid("brand_positioning", account_id))
    except FileNotFoundError:
        return None


def _normalize_decisions(decisions: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    if not decisions or not isinstance(decisions, Sequence) or isinstance(decisions, (str, bytes)):
        raise ValueError("positioning requires non-empty real decisions")
    normalized: List[Dict[str, Any]] = []
    for item in decisions:
        if not isinstance(item, Mapping):
            raise ValueError("each decision must be a mapping")
        decision_id = str(item.get("decision_id") or "").strip()
        judgment = str(item.get("judgment") or item.get("summary") or "").strip()
        if not decision_id or not judgment:
            raise ValueError("each decision requires decision_id and judgment or summary")
        row = dict(item)
        row["decision_id"] = decision_id
        row["judgment"] = judgment
        normalized.append(row)
    return normalized


def _normalize_themes(
    themes: Sequence[Mapping[str, Any]],
    valid_decision_ids: Sequence[str],
) -> List[Dict[str, Any]]:
    if not themes or not isinstance(themes, Sequence) or isinstance(themes, (str, bytes)):
        raise ValueError("positioning requires non-empty themes")
    known_ids = set(valid_decision_ids)
    default_ids = list(dict.fromkeys(valid_decision_ids))
    result: List[Dict[str, Any]] = []
    for idx, raw in enumerate(themes, start=1):
        if not isinstance(raw, Mapping):
            raise ValueError("each theme must be a mapping")
        name = str(raw.get("name") or raw.get("theme_name") or "").strip()
        if not name:
            raise ValueError("theme requires a non-empty name")
        statements_raw = raw.get("viewpoint_statements")
        if statements_raw is None:
            statements_raw = raw.get("claims", [])
        if not isinstance(statements_raw, Sequence) or isinstance(statements_raw, (str, bytes)):
            raise ValueError("viewpoint_statements must be a list of strings")
        statements = [str(s).strip() for s in statements_raw if str(s).strip()]
        source_ids = raw.get("source_decision_ids")
        if source_ids:
            if not isinstance(source_ids, Sequence) or isinstance(source_ids, (str, bytes)):
                raise ValueError("source_decision_ids must be a list")
            cleaned_ids = [str(d).strip() for d in source_ids if str(d).strip()]
            unknown = [d for d in cleaned_ids if d not in known_ids]
            if unknown:
                raise ValueError("unknown source_decision_ids: %s" % ", ".join(unknown))
            bound_ids = list(dict.fromkeys(cleaned_ids)) or default_ids
        else:
            bound_ids = list(default_ids)
        theme: Dict[str, Any] = dict(raw)
        theme["theme_id"] = str(raw.get("theme_id") or "theme_%02d" % idx)
        theme["name"] = name
        theme["viewpoint_statements"] = statements
        theme["source_decision_ids"] = bound_ids
        if "influences" in raw:
            theme["influences"] = raw["influences"]
        if "change_mind_conditions" in raw:
            theme["change_mind_conditions"] = raw["change_mind_conditions"]
        result.append(theme)
    return result


def _persist(
    store: PaceStore,
    account_id: str,
    doc: Dict[str, Any],
    event_type: str,
    event_extra: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    position_id = re.sub(r"[^A-Za-z0-9_.-]", "_", str(doc["positioning_id"]))
    store.save_artifact("decisions", position_id, doc)
    memory_doc = dict(doc)
    memory_doc["artifact_key"] = _aid("brand_positioning", account_id)
    store.save_artifact("memory", memory_doc["artifact_key"], memory_doc)
    payload = {
        "account_id": account_id,
        "positioning_id": doc["positioning_id"],
        "version": doc["version"],
    }
    if event_extra:
        payload.update(event_extra)
    store.append_event(event_type, payload)
    return memory_doc


def generate_author_keypair() -> Dict[str, str]:
    seed = generate_seed()
    return {
        "private_seed_hex": seed.hex(),
        "public_key_hex": public_key_from_seed(seed).hex(),
    }


def enroll_author_key_in_registry(
    author_id: str,
    public_key_hex: str,
    *,
    author_keys_path: str,
) -> Dict[str, Any]:
    """Enroll an author public key; refuses silent replacement of an existing key."""
    aid = str(author_id or "").strip()
    pk_hex = str(public_key_hex or "").strip().lower()
    if not aid:
        raise ValueError("author_id must be non-empty")
    if len(pk_hex) != 64:
        raise ValueError("public_key_hex must be 64 hex characters (32 bytes)")
    try:
        raw_pk = bytes.fromhex(pk_hex)
    except ValueError:
        raise ValueError("public_key_hex is not valid hex")
    if len(raw_pk) != 32 or raw_pk.hex() != pk_hex:
        raise ValueError("public_key_hex must be 32 bytes of canonical hex")
    if not author_keys_path or not str(author_keys_path).strip():
        raise ValueError("author_keys_path is required")

    path = Path(author_keys_path)
    lock_path = Path(str(path) + ".lock")
    with exclusive_lock(lock_path):
        registry: Dict[str, Any] = {"schema_version": 1, "authors": {}}
        if path.is_file():
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(loaded, dict) or not isinstance(loaded.get("authors"), dict):
                raise ValueError("existing author key registry is malformed")
            registry = loaded
            registry.setdefault("schema_version", 1)
        authors = registry["authors"]
        existing = authors.get(aid)
        if isinstance(existing, Mapping):
            existing_pk = str(existing.get("public_key_hex") or "").lower()
            if existing_pk != pk_hex:
                raise PermissionError(
                    "author_id %s already enrolled with a different public key; offline edit required" % aid
                )
            entry = dict(existing)
            entry["status"] = "active"
        else:
            entry = {
                "public_key_hex": pk_hex,
                "status": "active",
                "label": "",
                "enrolled_at": utc_now_iso(),
            }
        authors[aid] = entry
        registry["authors"] = authors
        atomic_write_json(path, registry)
    return entry


def positioning_confirmation_payload(doc: Mapping[str, Any]) -> Dict[str, Any]:
    decision_ids = sorted(
        str(d.get("decision_id")).strip()
        for d in (doc.get("decision_evidence") or [])
        if isinstance(d, Mapping) and str(d.get("decision_id") or "").strip()
    )
    return {
        "confirmation_kind": "adovo_brand_positioning_v1",
        "positioning_id": doc["positioning_id"],
        "account_id": doc["account_id"],
        "core_line": doc.get("core_line") or "",
        "audience": doc.get("audience") or "",
        "themes": doc.get("themes") or [],
        "products": doc.get("products") or [],
        "decision_ids": decision_ids,
    }


def positioning_content_hash(doc: Mapping[str, Any]) -> str:
    return canonical_sha256(positioning_confirmation_payload(doc))


def positioning_signing_message(author_id: str, content_hash: str, doc: Mapping[str, Any]) -> bytes:
    return canonical_json_bytes({
        "kind": "adovo_brand_positioning_author_signoff",
        "author_id": author_id,
        "content_hash": content_hash,
        "positioning_id": doc["positioning_id"],
        "account_id": doc["account_id"],
    })


def sign_positioning_confirmation(
    doc: Mapping[str, Any],
    *,
    author_id: str,
    private_seed_hex: str,
    expires_at: Optional[str] = None,
) -> Dict[str, Any]:
    """Sign positioning content with an external seed without persisting the seed."""
    aid = str(author_id or "").strip()
    if not aid:
        raise ValueError("author_id is required for signing")
    try:
        seed = bytes.fromhex(str(private_seed_hex or ""))
    except ValueError:
        raise ValueError("private_seed_hex must be 64 hex characters")
    if len(seed) != 32:
        raise ValueError("private_seed_hex must decode to 32 bytes")
    pub_hex = public_key_from_seed(seed).hex()
    content_hash = positioning_content_hash(doc)
    message = positioning_signing_message(aid, content_hash, doc)
    signature_hex = ed_sign(seed, message).hex()
    return {
        "schema": SCHEMA_BRAND_AUTHOR_CONFIRMATION,
        "author_id": aid,
        "public_key_hex": pub_hex,
        "positioning_id": doc["positioning_id"],
        "account_id": doc["account_id"],
        "content_hash": content_hash,
        "signature_hex": signature_hex,
        "signed_at": utc_now_iso(),
        "expires_at": expires_at,
    }


def _parse_iso_datetime(value: str) -> datetime:
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def verify_positioning_confirmation(
    doc: Mapping[str, Any],
    receipt: Optional[Mapping[str, Any]],
    *,
    author_keys_path: str = "",
    expected_author_id: str = "",
) -> Dict[str, Any]:
    """Verify an Ed25519 confirmation receipt against content and external key registry."""
    keys_path = str(author_keys_path or os.environ.get("ADOVO_BRAND_AUTHOR_KEYS", "") or "").strip()
    if not keys_path or not os.path.isfile(keys_path):
        raise PermissionError("author key registry unavailable: missing registry file path")
    try:
        registry = json.loads(Path(keys_path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise PermissionError("author key registry unavailable: unreadable or invalid JSON")
    if not isinstance(registry, dict) or not isinstance(registry.get("authors"), dict):
        raise PermissionError("author key registry unavailable: malformed registry structure")

    if not isinstance(receipt, Mapping) or receipt.get("schema") != SCHEMA_BRAND_AUTHOR_CONFIRMATION:
        raise PermissionError("positioning confirmation receipt missing or wrong schema")

    author_id = str(receipt.get("author_id") or "")
    if expected_author_id and expected_author_id != author_id:
        raise PermissionError("receipt author_id does not match confirmed_by")

    entry = registry["authors"].get(author_id)
    if not isinstance(entry, Mapping):
        raise PermissionError("author key not enrolled in registry")
    if entry.get("status", "active") != "active":
        raise PermissionError("author key is not active in registry")

    pub_hex = str(receipt.get("public_key_hex") or "")
    if not pub_hex or pub_hex != str(entry.get("public_key_hex") or ""):
        raise PermissionError("receipt public key does not match enrolled author key")

    if receipt.get("account_id") != doc.get("account_id") or receipt.get("positioning_id") != doc.get("positioning_id"):
        raise PermissionError("receipt account_id or positioning_id mismatch")

    content_hash = positioning_content_hash(doc)
    if receipt.get("content_hash") != content_hash:
        raise PermissionError("positioning content hash mismatch with signed receipt")

    expires_at = receipt.get("expires_at")
    if expires_at:
        try:
            exp_dt = _parse_iso_datetime(str(expires_at))
        except (ValueError, TypeError):
            raise PermissionError("confirmation receipt has invalid expires_at")
        if datetime.now(timezone.utc) > exp_dt:
            raise PermissionError("confirmation receipt expired")

    try:
        pub_bytes = bytes.fromhex(pub_hex)
        sig_hex = str(receipt.get("signature_hex") or "")
        sig_bytes = bytes.fromhex(sig_hex)
    except (ValueError, TypeError):
        raise PermissionError("receipt public_key_hex or signature_hex is not valid hex")
    message = positioning_signing_message(author_id, content_hash, doc)
    if not ed_verify(pub_bytes, message, sig_bytes):
        raise PermissionError("positioning confirmation signature verification failed")

    return {
        "verified": True,
        "author_id": author_id,
        "public_key_hex": pub_hex,
        "content_hash": content_hash,
        "signed_at": receipt.get("signed_at"),
        "expires_at": receipt.get("expires_at"),
    }


def propose_brand_positioning(
    store: PaceStore,
    *,
    account_id: str = "default",
    core_line: str = "",
    audience: str = "",
    themes: Sequence[Mapping[str, Any]],
    decisions: Sequence[Mapping[str, Any]],
    products: Sequence[str] = (),
    source_ref: str = "",
    inferred_from_popular_posts: bool = False,
    alignment_ref: str = "",
) -> Dict[str, Any]:
    """Draft an unconfirmed positioning backed only by supplied author decisions."""
    if inferred_from_popular_posts:
        raise ValueError("positioning cannot be inferred from popular posts; supply real decisions")
    normalized_decisions = _normalize_decisions(decisions)
    decision_ids = [d["decision_id"] for d in normalized_decisions]
    normalized_themes = _normalize_themes(themes, decision_ids)
    active = _load_active(store, account_id)
    version = int(active.get("version", 0)) + 1 if active else 1
    now = utc_now_iso()
    doc: Dict[str, Any] = {
        "schema": SCHEMA_BRAND_POSITIONING,
        "positioning_id": make_id("pos"),
        "account_id": account_id,
        "version": version,
        "status": "PROPOSED_UNCONFIRMED",
        "author_confirmation_required": True,
        "confirmed_at": None,
        "confirmed_by": None,
        "core_line": str(core_line or "").strip(),
        "audience": str(audience or "").strip(),
        "themes": normalized_themes,
        "products": [str(p) for p in products],
        "decision_evidence": normalized_decisions,
        "guardrails": list(_GUARDRAILS),
        "source_ref": source_ref,
        "alignment_ref": str(alignment_ref or ""),
        "created_at": now,
        "updated_at": now,
    }
    return _persist(store, account_id, doc, "brand.positioning_proposed")


def confirm_brand_positioning(
    store: PaceStore,
    *,
    account_id: str = "default",
    positioning_id: Optional[str] = None,
    confirmed_by: str = "",
    edits: Optional[Mapping[str, Any]] = None,
    confirmation_receipt: Optional[Mapping[str, Any]] = None,
    author_keys_path: str = "",
) -> Dict[str, Any]:
    """Confirm a positioning proposal only with a verified Ed25519 author receipt."""
    if positioning_id:
        safe_id = re.sub(r"[^A-Za-z0-9_.-]", "_", str(positioning_id))
        try:
            doc = store.load_artifact("decisions", safe_id)
        except FileNotFoundError:
            raise ValueError("positioning proposal not found: %s" % positioning_id)
    else:
        doc = _load_active(store, account_id)
        if doc is None:
            raise ValueError("no positioning proposal to confirm")

    candidate = dict(doc)
    if edits:
        decision_ids = [str(d.get("decision_id")) for d in candidate.get("decision_evidence", []) if d.get("decision_id")]
        for key in ("core_line", "audience"):
            if key in edits:
                candidate[key] = str(edits[key] or "").strip()
        if "products" in edits:
            candidate["products"] = [str(p) for p in edits["products"]]
        if "themes" in edits:
            candidate["themes"] = _normalize_themes(edits["themes"], decision_ids)
    candidate["version"] = int(candidate.get("version", 1)) + 1
    candidate["updated_at"] = utc_now_iso()

    resolved_keys_path = author_keys_path or os.environ.get("ADOVO_BRAND_AUTHOR_KEYS", "")
    verified = verify_positioning_confirmation(
        candidate,
        confirmation_receipt,
        author_keys_path=resolved_keys_path,
        expected_author_id=confirmed_by or "",
    )

    now = utc_now_iso()
    candidate["status"] = "CONFIRMED"
    candidate["author_confirmation_required"] = False
    candidate["confirmed_at"] = now
    candidate["confirmed_by"] = verified["author_id"]
    candidate["confirmation_receipt"] = dict(confirmation_receipt or {})
    candidate["author_key_fingerprint"] = verified["public_key_hex"][:16]
    return _persist(
        store,
        account_id,
        candidate,
        "brand.positioning_confirmed",
        event_extra={
            "author_id": verified["author_id"],
            "key_fingerprint": verified["public_key_hex"][:16],
        },
    )


def get_brand_positioning(
    store: PaceStore,
    *,
    account_id: str = "default",
) -> Optional[Dict[str, Any]]:
    """Return active positioning document or None when none exists."""
    return _load_active(store, account_id)
