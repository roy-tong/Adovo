"""Creative rights, disclosure, usage-cost records and pre-execution gates."""
from __future__ import annotations

from datetime import date
from typing import Any, Dict, List, Mapping, Optional, Sequence

from ..schemas import assert_same_currency, canonical_sha256, make_id, require_minor_int, utc_now_iso
from ..store import PaceStore
from ..verdicts import aggregate_checks
from .channel_catalog import normalize_channel

FORBIDDEN_SECRET_FIELDS = ("access_token", "authorization_code", "cookie", "session_cookie", "password")
VALID_RIGHT_TYPES = ("spark_ads", "music_license", "creator_collaboration", "up_creator", "account_authorization", "organic_brand_owned")


def register_creative_rights(
    store: PaceStore,
    *,
    content_id: str,
    channel: str,
    right_type: str,
    owner: str,
    starts_on: str,
    expires_on: str,
    evidence_sha256: str,
    evidence_ref: str = "",
    permitted_channels: Optional[Sequence[str]] = None,
    ai_label_required: bool = False,
    ai_label_provided: bool = False,
    ad_disclosure: bool = True,
    fee_minor: int = 0,
    currency: str = "USD",
) -> Dict[str, Any]:
    if right_type not in VALID_RIGHT_TYPES:
        raise ValueError("unsupported right_type %r" % right_type)
    if len(evidence_sha256.strip()) != 64:
        raise ValueError("evidence_sha256 must be a 64-character hash")
    start = date.fromisoformat(starts_on)
    end = date.fromisoformat(expires_on)
    if end < start:
        raise ValueError("expires_on cannot be before starts_on")
    cost = require_minor_int(fee_minor, "fee_minor")
    from ..schemas import require_currency
    curr = require_currency(currency)
    rights_id = make_id("crt")
    doc = {
        "schema": "adovo.creative-rights-record/1",
        "rights_id": rights_id, "content_id": content_id.strip(),
        "channel": normalize_channel(channel), "right_type": right_type,
        "owner": owner.strip(), "starts_on": starts_on, "expires_on": expires_on,
        "permitted_channels": sorted({normalize_channel(c) for c in (permitted_channels or [channel])}),
        "ai_label_required": bool(ai_label_required), "ai_label_provided": bool(ai_label_provided),
        "ad_disclosure": bool(ad_disclosure), "fee_minor": cost, "currency": curr,
        "evidence_sha256": evidence_sha256, "evidence_ref": evidence_ref,
        "created_at": utc_now_iso(),
    }
    store.save_artifact("exports", rights_id, doc)
    store.append_event("creative_rights.registered", {"rights_id": rights_id, "content_id": content_id, "right_type": right_type})
    return doc


def assert_no_embedded_secrets(payload: Mapping[str, Any]) -> None:
    def walk(value: Any) -> None:
        if isinstance(value, Mapping):
            for key, child in value.items():
                if str(key).lower() in FORBIDDEN_SECRET_FIELDS:
                    raise ValueError("secret field %s is forbidden; store evidence_sha256 and evidence_ref instead" % key)
                walk(child)
        elif isinstance(value, (list, tuple)):
            for child in value:
                walk(child)
    walk(payload)


def evaluate_creative_rights(
    records: Sequence[Mapping[str, Any]],
    *,
    channel: str,
    content_id: str,
    on_date: Optional[str] = None,
    required_right_types: Sequence[str] = (),
    require_ai_label: bool = False,
    require_ad_disclosure: bool = True,
) -> Dict[str, Any]:
    normalized_channel = normalize_channel(channel)
    day = on_date or date.today().isoformat()
    matching = [
        r for r in records
        if str(r.get("content_id")) == content_id and normalized_channel in (r.get("permitted_channels") or [r.get("channel")])
    ]
    findings: List[Dict[str, str]] = []
    matched_types = {str(r["right_type"]) for r in matching if r["starts_on"] <= day <= r["expires_on"]}
    for right_type in required_right_types:
        candidates = [r for r in matching if r["right_type"] == right_type]
        active = [r for r in candidates if r["starts_on"] <= day <= r["expires_on"]]
        if not active:
            verdict = "EXPIRED" if any(r["expires_on"] < day for r in candidates) else "BLOCKED"
            findings.append({"code": "RIGHTS_" + right_type, "verdict": verdict, "reason": "no active authorization for " + right_type})
    ai_records = [r for r in matching if r["starts_on"] <= day <= r["expires_on"]]
    if require_ai_label:
        for record in ai_records or [{}]:
            if record.get("ai_label_required", True) and not record.get("ai_label_provided", False):
                findings.append({"code": "AI_LABEL_MISSING", "verdict": "BLOCKED", "reason": "AI-generated media lacks required disclosure label"})
    if require_ad_disclosure and ai_records:
        if not any(r.get("ad_disclosure", False) for r in ai_records):
            findings.append({"code": "AD_DISCLOSURE_MISSING", "verdict": "BLOCKED", "reason": "commercial content lacks ad disclosure"})

    verdict = aggregate_from_verdicts(findings)
    return {
        "schema": "adovo.creative-rights-gate-result/1",
        "channel": normalized_channel, "content_id": content_id, "checked_on": day,
        "verdict": verdict, "findings": findings,
        "active_right_types": sorted(matched_types),
        "creator_and_rights_fee_minor": sum(int(r.get("fee_minor") or 0) for r in ai_records),
        "currency": assert_same_currency([str(r.get("currency") or "USD") for r in ai_records], "creative_rights_fees") if ai_records else None,
    }


def aggregate_from_verdicts(findings: Sequence[Mapping[str, str]]) -> str:
    if any(f["verdict"] == "BLOCKED" for f in findings):
        return "BLOCKED"
    if any(f["verdict"] == "EXPIRED" for f in findings):
        return "EXPIRED"
    return "PASS"


def record_creative_fees(
    store: PaceStore,
    *,
    content_id: str,
    fees: Sequence[Mapping[str, Any]],
) -> Dict[str, Any]:
    assert_no_embedded_secrets(fees)
    total = 0
    rows = []
    for fee in fees:
        cost = require_minor_int(int(fee.get("fee_minor") or 0), "fee_minor")
        rows.append({"kind": str(fee.get("kind") or "creator_fee"), "fee_minor": cost, "reference": str(fee.get("reference") or "")})
        total += cost
    doc = {
        "schema": "adovo.creative-full-cost/1", "content_id": content_id,
        "fees": rows, "total_fee_minor": total, "currency": fee_currency(fees),
    }
    artifact_id = make_id("cfe")
    doc["fee_record_id"] = artifact_id
    store.save_artifact("exports", artifact_id, doc)
    return doc


def fee_currency(fees: Sequence[Mapping[str, Any]]) -> str:
    return assert_same_currency([str(f.get("currency") or "USD") for f in fees], "creative_fees") if fees else "USD"
