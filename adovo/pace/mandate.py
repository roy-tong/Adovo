"""Mandate primitive (adovo.mandate/1): independent authority approved capital constitution.

CLI / MCP / Web / SDK surfaces can draft Mandates and submit PENDING approval
requests only. A Mandate becomes usable for writes exclusively via a cryptographically
verifiable receipt issued by an independent approval authority and enrolled in the
external trust store. Local status strings or legacy local signatures never grant
write authority. Environment variables never relax verification.
"""
from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Mapping, Optional, Sequence

from ..schemas import (
    SCHEMA_MANDATE,
    SCHEMA_MANDATE_TOKEN,
    SUPPORTED_CHANNELS,
    SUPPORTED_STOREFRONTS,
    canonical_sha256,
    make_id,
    require_currency,
    require_minor_int,
    utc_now_iso,
)
from ..store import PaceStore
from .approval_authority import (
    MANDATE_PURPOSE,
    SCHEMA_APPROVAL_REQUEST,
    ApprovalAuthority,
    RemoteApprovalAuthorityClient,
    load_trust_store,
    resolve_trusted_authority,
    verify_receipt_signature,
)
from .channel_catalog import normalize_channel

CONFIRMATION_PHRASE = "APPROVE_ADOVO_MANDATE"  # legacy phrase constant kept for interface introspection only


def mandate_content_sha256(mandate: Mapping[str, Any]) -> str:
    unsigned = {k: v for k, v in mandate.items() if k not in ("signature", "approval", "content_sha256")}
    unsigned["status"] = "PENDING_HUMAN_SIGNOFF"
    return canonical_sha256(unsigned)


def create_draft_mandate(
    store: PaceStore,
    *,
    brand_name: str,
    storefront_platform: str,
    storefront_domain: str,
    currency: str,
    channels: Sequence[Mapping[str, str]],
    daily_account_cap_minor: int,
    arm_stop_loss_minor: int,
    target_nc_cac_minor: int,
    min_poas_x100: int = 130,
    max_scale_step_pct: int = 20,
    maturation_window_days: int = 14,
    default_cogs_bps: int = 3200,
    default_shipping_minor: int = 600,
    payment_fee_bps: int = 290,
    exclude_existing_customers_sha256: str = "",
    banned_claims: Optional[Sequence[str]] = None,
    north_star_event: str = "verified_new_customer_order",
) -> Dict[str, Any]:
    if not brand_name or not brand_name.strip():
        raise ValueError("brand_name is required")
    sf = storefront_platform.strip().lower()
    if sf not in SUPPORTED_STOREFRONTS:
        raise ValueError("unsupported storefront_platform %r" % storefront_platform)
    curr = require_currency(currency)
    daily_cap = require_minor_int(daily_account_cap_minor, "daily_account_cap_minor")
    stop_loss = require_minor_int(arm_stop_loss_minor, "arm_stop_loss_minor")
    target_cac = require_minor_int(target_nc_cac_minor, "target_nc_cac_minor")
    shipping_minor = require_minor_int(default_shipping_minor, "default_shipping_minor")
    if daily_cap <= 0 or stop_loss <= 0 or stop_loss > daily_cap:
        raise ValueError("0 < arm_stop_loss_minor <= daily_account_cap_minor is required")
    if not (5 <= int(max_scale_step_pct) <= 50):
        raise ValueError("max_scale_step_pct must stay between 5 and 50 to protect ad learning phase")
    if not (0 <= int(default_cogs_bps) <= 9500) or not (0 <= int(payment_fee_bps) <= 1500):
        raise ValueError("COGS and payment fee basis points out of valid range")

    normalized_channels = []
    for item in channels:
        ch = normalize_channel(str(item.get("channel") or ""))
        acct = str(item.get("account_id") or "").strip()
        if ch not in SUPPORTED_CHANNELS or not acct:
            raise ValueError("each channel requires valid channel (%s) and account_id" % "/".join(SUPPORTED_CHANNELS))
        normalized_channels.append({"channel": ch, "account_id": acct})
    if not normalized_channels:
        raise ValueError("at least one authorized ad channel is required")

    mandate_id = make_id("mnd")
    doc: Dict[str, Any] = {
        "schema": SCHEMA_MANDATE,
        "mandate_id": mandate_id,
        "status": "PENDING_HUMAN_SIGNOFF",
        "brand_name": brand_name.strip(),
        "storefront": {
            "platform": sf,
            "domain": storefront_domain.strip().lower(),
            "default_cogs_bps": int(default_cogs_bps),
            "default_shipping_minor": shipping_minor,
            "payment_fee_bps": int(payment_fee_bps),
        },
        "currency": curr,
        "authorized_channels": normalized_channels,
        "budget_guards": {
            "daily_account_cap_minor": daily_cap,
            "arm_stop_loss_minor": stop_loss,
            "max_scale_step_pct": int(max_scale_step_pct),
        },
        "targets": {
            "north_star_event": north_star_event.strip(),
            "target_nc_cac_minor": target_cac,
            "min_poas_x100": int(min_poas_x100),
            "maturation_window_days": int(maturation_window_days),
        },
        "exclude_existing_customers_sha256": exclude_existing_customers_sha256.strip(),
        "banned_claims": sorted({c.strip() for c in (banned_claims or []) if c and c.strip()}),
        "created_at": utc_now_iso(),
        "signature": None,
        "approval": None,
    }
    doc["content_sha256"] = mandate_content_sha256(doc)
    store.save_artifact("mandates", mandate_id, doc)
    store.append_event("mandate.drafted", {"mandate_id": mandate_id, "content_sha256": doc["content_sha256"]})
    return doc


def submit_mandate_approval_request(
    store: PaceStore,
    mandate_id: str,
    *,
    authority_home: Optional[str] = None,
    authority_url: str = "",
    task_id: str = "",
    scope: Optional[Sequence[str]] = None,
    plan_sha256: str = "",
    max_daily_budget_minor: Optional[int] = None,
    requested_by: str = "submitter",
    ttl_seconds: int = 900,
) -> Dict[str, Any]:
    """Submit a Mandate for independent approval (all agent surfaces share this)."""
    import os

    mandate = store.load_artifact("mandates", mandate_id)
    effective_task = (task_id or "").strip() or ("mandate:%s" % mandate_id)
    auth_home = (authority_home or os.environ.get("ADOVO_APPROVAL_AUTHORITY_HOME") or "").strip()
    auth_url = (authority_url or os.environ.get("ADOVO_APPROVAL_AUTHORITY_URL") or "").strip()
    request_kwargs = {
        "task_id": effective_task,
        "purpose": MANDATE_PURPOSE,
        "scope": scope,
        "plan_sha256": plan_sha256,
        "max_daily_budget_minor": max_daily_budget_minor,
        "requested_by": requested_by,
        "ttl_seconds": ttl_seconds,
    }
    if auth_url:
        authority = _remote_client_for_broker(auth_url)
        result = authority.submit_request(mandate, **request_kwargs)
    elif auth_home:
        auth = ApprovalAuthority(auth_home, create=False)
        result = auth.submit_request(mandate, **request_kwargs)
    else:
        now = datetime.now(timezone.utc)
        expires = (now + timedelta(seconds=max(1, int(ttl_seconds)))).replace(microsecond=0)
        result = {
            "schema": SCHEMA_APPROVAL_REQUEST,
            "request_id": make_id("req"),
            "status": "PENDING",
            "authority_id": None,
            "mandate_id": mandate_id,
            "content_sha256": mandate["content_sha256"],
            "task_id": effective_task,
            "expires_at": expires.isoformat().replace("+00:00", "Z"),
            "note": "No external approval authority configured for submission; local pending ticket only, not a signing token.",
        }
    store.save_artifact("mandates", "%s_request" % mandate_id, dict(result, mandate_id=mandate_id))
    store.append_event(
        "mandate.approval_requested",
        {"mandate_id": mandate_id, "request_id": result["request_id"], "authority_id": result.get("authority_id")},
    )
    return result


def issue_signoff_token(
    store: PaceStore,
    mandate_id: str,
    *,
    ttl_seconds: int = 900,
    authority_home: Optional[str] = None,
    task_id: str = "",
) -> Dict[str, Any]:
    """Compatibility name for the legacy token command: submits a request, NEVER issues a nonce."""
    result = submit_mandate_approval_request(
        store, mandate_id, authority_home=authority_home, task_id=task_id, ttl_seconds=ttl_seconds,
    )
    return {
        "schema": SCHEMA_MANDATE_TOKEN,
        "mandate_id": mandate_id,
        "content_sha256": result["content_sha256"],
        "request_id": result["request_id"],
        "status": "PENDING_INDEPENDENT_APPROVAL",
        "expires_at": result["expires_at"],
        "next_step": "Independent approver confirms at the approval authority; self-sign and unattended token signing are disabled.",
    }


def simulation_trust_store_file(store_root: Any) -> "Path":
    from pathlib import Path

    return Path(store_root) / "simulation-trust-store.json"


def _simulation_trust_path_for(store_root: Any, receipt: Mapping[str, Any]) -> Optional[str]:
    """Simulation trust store applies ONLY to non-production realm receipts on simulation paths."""
    if str(receipt.get("realm") or "") == "production":
        return None
    candidate = simulation_trust_store_file(store_root)
    return str(candidate) if candidate.is_file() else None


def _require_external_trust_store(path: Optional[str]) -> Path:
    candidate = Path(trust_store_path(path)).resolve()
    if candidate.is_symlink() or not candidate.is_file():
        raise PermissionError("production trust store must be an existing regular file")
    current_uid = os.geteuid()
    cursor = candidate
    while True:
        info = cursor.stat()
        if cursor == candidate:
            if info.st_uid == current_uid or (info.st_mode & 0o022):
                raise PermissionError("production trust store is owned or writable by the caller")
        elif info.st_uid == current_uid and (info.st_mode & 0o222):
            raise PermissionError("production trust store has a caller-writable parent directory")
        if cursor.parent == cursor:
            break
        cursor = cursor.parent
    return candidate


def trust_store_path(path: Optional[str] = None) -> Path:
    raw = path or os.environ.get("ADOVO_TRUST_STORE") or ""
    if raw:
        return Path(raw).expanduser().resolve()
    return Path("/etc/adovo/trusted-authorities.json")


def _remote_client_for_broker(broker_url: str) -> RemoteApprovalAuthorityClient:
    authority_id = ""
    trusted_path = _require_external_trust_store(None)
    doc = load_trust_store(str(trusted_path))
    for key, entry in (doc.get("authorities") or {}).items():
        if str(entry.get("broker_url") or "").rstrip("/") == broker_url.rstrip("/"):
            authority_id = key
            break
    if not authority_id:
        raise PermissionError("approval broker is not enrolled in the production trust store")
    entry = resolve_trusted_authority(
        authority_id, str((doc.get("authorities") or {})[authority_id].get("public_key_hex") or "")
    )
    return RemoteApprovalAuthorityClient(str(entry["broker_url"]), str(entry["public_key_hex"]))


def _trusted_authority_client(
    receipt: Mapping[str, Any],
    *,
    trust_store: Optional[str] = None,
    store_root: Any = None,
    allow_simulation_trust: bool = False,
) -> Any:
    authority_id = str(receipt.get("authority_id") or "")
    pub_hex = str(receipt.get("authority_public_key") or "")
    if not verify_receipt_signature(receipt, expected_public_key_hex=pub_hex or None):
        raise PermissionError("approval receipt signature invalid")
    production = str(receipt.get("realm") or "") == "production"
    ts = trust_store
    if production:
        _require_external_trust_store(ts)
    elif ts is None and allow_simulation_trust and store_root is not None:
        ts = _simulation_trust_path_for(store_root, receipt)
    entry = resolve_trusted_authority(authority_id, pub_hex, trust_store=ts)
    if production:
        if not entry.get("broker_url"):
            raise PermissionError("production Mandate verification requires an enrolled approval broker")
        return RemoteApprovalAuthorityClient(str(entry["broker_url"]), str(entry["public_key_hex"]))
    if entry.get("broker_url"):
        return RemoteApprovalAuthorityClient(str(entry["broker_url"]), str(entry["public_key_hex"]))
    client = ApprovalAuthority(str(entry["home"]), create=False)
    if client.public_key_hex != entry["public_key_hex"]:
        raise PermissionError("authority key changed on disk; re-enrollment required")
    return client


def attach_independent_approval(
    store: PaceStore,
    mandate_id: str,
    *,
    receipt: Mapping[str, Any],
    trust_store: Optional[str] = None,
) -> Dict[str, Any]:
    """Bind a verified independent authority receipt to a Mandate via atomic consumption."""
    mandate = store.load_artifact("mandates", mandate_id)
    if mandate.get("status") == "HUMAN_SIGNED" and mandate.get("approval"):
        existing_rid = (mandate["approval"] or {}).get("receipt_id")
        if existing_rid == receipt.get("receipt_id"):
            require_active_signed_mandate(store, mandate_id, trust_store=trust_store)
            return store.load_artifact("mandates", mandate_id)

    client = _trusted_authority_client(receipt, trust_store=trust_store, store_root=store.root, allow_simulation_trust=True)
    consumption = client.consume_for_signing(receipt, mandate_doc=mandate)

    updated = dict(mandate)
    updated["status"] = "HUMAN_SIGNED"
    updated["signature"] = {
        "signed_by": receipt["approver_id"],
        "signed_at": utc_now_iso(),
        "bound_content_sha256": updated["content_sha256"],
        "role": receipt["role"],
        "method": "independent_approval_authority",
    }
    updated["approval"] = {
        "receipt_id": receipt["receipt_id"],
        "authority_id": receipt["authority_id"],
        "request_id": receipt["request_id"],
        "task_id": receipt.get("task_id"),
        "realm": receipt.get("realm"),
        "expires_at": receipt.get("expires_at"),
        "consumed_at": consumption["consumed_at"],
        "receipt": dict(receipt),
    }
    store.save_artifact("mandates", mandate_id, updated)
    store.update_state(active_mandate_id=mandate_id, lifecycle="audited")
    store.append_event(
        "mandate.signed",
        {
            "mandate_id": mandate_id,
            "signed_by": receipt["approver_id"],
            "authority_id": receipt["authority_id"],
            "receipt_id": receipt["receipt_id"],
            "content_sha256": updated["content_sha256"],
        },
        actor=receipt["approver_id"],
    )
    return updated


def sign_mandate_cli_only(
    store: PaceStore,
    mandate_id: str,
    *,
    signed_by: str,
    token_nonce: str = "",
    confirmation_phrase: str = "",
    via_mcp: bool = False,
    approval_receipt: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    """Legacy local token self-sign is permanently disabled; only authority receipts attach."""
    if via_mcp:
        raise PermissionError("MCP agents are forbidden from signing a capital Mandate; submit a request for independent approval")
    if approval_receipt is not None:
        return attach_independent_approval(store, mandate_id, receipt=approval_receipt)
    raise PermissionError(
        "Unattended/local Mandate self-signing is disabled (TTY and confirmation phrase are not proof of human authority). "
        "Submit a pending request via `adovo mandate token` / `adovo mandate request` and attach a receipt issued by an "
        "independent approval authority enrolled in the trust store."
    )


def load_mandate_for_planning(store: PaceStore, mandate_id: Optional[str] = None) -> Dict[str, Any]:
    """Read-only/planning use: returns an untampered Mandate without requiring spend approval."""
    state = store.read_state()
    target_id = mandate_id or state.get("active_mandate_id")
    if not target_id:
        raise PermissionError("no active Mandate; draft a Mandate first (`adovo mandate draft`)")
    mandate = store.load_artifact("mandates", str(target_id))
    if mandate.get("content_sha256") != mandate_content_sha256(mandate):
        raise PermissionError("Mandate %s failed tamper integrity check" % target_id)
    return mandate


def require_active_signed_mandate(
    store: PaceStore,
    mandate_id: Optional[str] = None,
    *,
    action: Optional[str] = None,
    task_id: Optional[str] = None,
    plan_sha256: Optional[str] = None,
    channel: Optional[str] = None,
    account_id: Optional[str] = None,
    amount_minor: Optional[int] = None,
    idempotency_key: Optional[str] = None,
    consume_use: bool = False,
    trust_store: Optional[str] = None,
) -> Dict[str, Any]:
    """Production verifier: independent receipt + registry state re-checked on every call."""
    mandate = load_mandate_for_planning(store, mandate_id)
    if mandate.get("status") != "HUMAN_SIGNED":
        raise PermissionError("Mandate %s is not HUMAN_SIGNED via an independent approval authority" % mandate["mandate_id"])
    approval = mandate.get("approval") or {}
    receipt = approval.get("receipt")
    if not isinstance(receipt, Mapping) or not approval.get("receipt_id"):
        raise PermissionError(
            "Mandate %s lacks an independent approval receipt (legacy local signatures are suspended for new writes)"
            % mandate["mandate_id"]
        )
    if approval.get("receipt_id") != receipt.get("receipt_id"):
        raise PermissionError("Mandate approval record receipt_id mismatch")
    client = _trusted_authority_client(receipt, trust_store=trust_store)
    bound_task = task_id if task_id is not None else approval.get("task_id")
    client.verify_and_authorize_use(
        receipt,
        mandate,
        action=action,
        task_id=bound_task,
        plan_sha256=plan_sha256,
        channel=channel,
        account_id=account_id,
        amount_minor=amount_minor,
        currency=mandate.get("currency"),
        idempotency_key=idempotency_key,
        allow_test_realm=False,
        consume_use=consume_use,
    )
    return mandate


def authorize_mutation_mandate(
    store: PaceStore,
    *,
    adapter: Any = None,
    live_api: Optional[bool] = None,
    mandate_id: Optional[str] = None,
    action: str,
    task_id: Optional[str] = None,
    plan_sha256: Optional[str] = None,
    channel: Optional[str] = None,
    account_id: Optional[str] = None,
    amount_minor: Optional[int] = None,
    idempotency_key: Optional[str] = None,
    consume_use: bool = False,
) -> Dict[str, Any]:
    """Authorize a write: live API adapters require production receipts; simulation may use test-realm receipts."""
    is_live = (getattr(adapter, "execution_mode", "simulation") == "live_api") if live_api is None else bool(live_api)
    if is_live:
        return require_active_signed_mandate(
            store, mandate_id, action=action, task_id=task_id, plan_sha256=plan_sha256,
            channel=channel, account_id=account_id, amount_minor=amount_minor,
            idempotency_key=idempotency_key, consume_use=consume_use,
        )
    mandate = load_mandate_for_planning(store, mandate_id)
    approval = mandate.get("approval") or {}
    receipt = approval.get("receipt")
    if not isinstance(receipt, Mapping) or not approval.get("receipt_id"):
        raise PermissionError("simulation write requires an independent approval receipt; submit a Mandate approval request first")
    client = _trusted_authority_client(receipt, store_root=store.root, allow_simulation_trust=True)
    client.verify_and_authorize_use(
        receipt,
        mandate,
        action=action,
        task_id=task_id,
        plan_sha256=plan_sha256,
        channel=channel,
        account_id=account_id,
        amount_minor=amount_minor,
        currency=mandate.get("currency"),
        idempotency_key=idempotency_key,
        allow_test_realm=True,
        consume_use=consume_use,
    )
    return mandate


def mandate_has_verified_receipt(store: PaceStore, mandate: Mapping[str, Any]) -> bool:
    """Read-only verification for reporting/proof: receipt signature and trust anchor check."""
    approval = mandate.get("approval") or {}
    receipt = approval.get("receipt")
    if not isinstance(receipt, Mapping):
        return False
    try:
        client = _trusted_authority_client(receipt, store_root=store.root, allow_simulation_trust=True)
        client._static_verify(receipt, mandate, allow_test_realm=True)
        return True
    except (PermissionError, KeyError, ValueError, OSError):
        return False


def load_trust_store_summary() -> Dict[str, Any]:
    doc = load_trust_store()
    return {"authority_count": len(doc.get("authorities") or {}), "authorities": sorted(doc.get("authorities") or {})}
