"""Mandate primitive (adovo.mandate/1): human-signed capital & storefront constitution."""
from __future__ import annotations

import hmac
import secrets
from datetime import datetime, timedelta, timezone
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
from .channel_catalog import normalize_channel

CONFIRMATION_PHRASE = "APPROVE_ADOVO_MANDATE"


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
    }
    doc["content_sha256"] = canonical_sha256({k: v for k, v in doc.items() if k != "signature"})
    store.save_artifact("mandates", mandate_id, doc)
    store.append_event("mandate.drafted", {"mandate_id": mandate_id, "content_sha256": doc["content_sha256"]})
    return doc


def issue_signoff_token(store: PaceStore, mandate_id: str, *, ttl_seconds: int = 900) -> Dict[str, Any]:
    """Issue a short-lived CLI confirmation token bound to exact mandate content hash."""
    mandate = store.load_artifact("mandates", mandate_id)
    expires = (datetime.now(timezone.utc) + timedelta(seconds=ttl_seconds)).replace(microsecond=0)
    nonce = secrets.token_hex(16)
    token_doc = {
        "schema": SCHEMA_MANDATE_TOKEN,
        "mandate_id": mandate_id,
        "content_sha256": mandate["content_sha256"],
        "nonce": nonce,
        "expires_at": expires.isoformat().replace("+00:00", "Z"),
    }
    store.save_artifact("mandates", "%s_token" % mandate_id, token_doc)
    return token_doc


def sign_mandate_cli_only(
    store: PaceStore,
    mandate_id: str,
    *,
    signed_by: str,
    token_nonce: str,
    confirmation_phrase: str,
    via_mcp: bool = False,
) -> Dict[str, Any]:
    """Sign a Mandate. Fails closed if called from MCP or without matching token."""
    if via_mcp:
        raise PermissionError("MCP agents are forbidden from signing a capital Mandate; run `adovo mandate sign` via CLI")
    if not signed_by or not signed_by.strip():
        raise ValueError("named human signer (--by) is required")
    if confirmation_phrase != CONFIRMATION_PHRASE:
        raise PermissionError("invalid confirmation phrase (expected %s)" % CONFIRMATION_PHRASE)

    mandate = store.load_artifact("mandates", mandate_id)
    token_doc = store.load_artifact("mandates", "%s_token" % mandate_id)
    if not hmac.compare_digest(str(token_doc.get("nonce") or ""), str(token_nonce or "")):
        raise PermissionError("mandate signoff token mismatch")
    if token_doc.get("content_sha256") != mandate.get("content_sha256"):
        raise PermissionError("mandate content changed after token issuance; reissue token")

    exp_str = str(token_doc["expires_at"]).replace("Z", "+00:00")
    if datetime.now(timezone.utc) > datetime.fromisoformat(exp_str):
        raise PermissionError("mandate signoff token expired")

    mandate["status"] = "HUMAN_SIGNED"
    mandate["signature"] = {
        "signed_by": signed_by.strip(),
        "signed_at": utc_now_iso(),
        "bound_content_sha256": mandate["content_sha256"],
    }
    store.save_artifact("mandates", mandate_id, mandate)
    store.update_state(active_mandate_id=mandate_id, lifecycle="audited")
    store.append_event(
        "mandate.signed",
        {"mandate_id": mandate_id, "signed_by": signed_by.strip(), "content_sha256": mandate["content_sha256"]},
        actor=signed_by.strip(),
    )
    return mandate


def require_active_signed_mandate(store: PaceStore, mandate_id: Optional[str] = None) -> Dict[str, Any]:
    state = store.read_state()
    target_id = mandate_id or state.get("active_mandate_id")
    if not target_id:
        raise PermissionError("no active Mandate; create and human-sign a Mandate first")
    mandate = store.load_artifact("mandates", str(target_id))
    if mandate.get("status") != "HUMAN_SIGNED" or not mandate.get("signature"):
        raise PermissionError("Mandate %s is not HUMAN_SIGNED" % target_id)
    unsigned = {k: v for k, v in mandate.items() if k not in ("signature", "content_sha256")}
    unsigned["status"] = "PENDING_HUMAN_SIGNOFF"
    if canonical_sha256(unsigned) != mandate.get("content_sha256"):
        raise PermissionError("Mandate %s failed tamper integrity check" % target_id)
    return mandate
