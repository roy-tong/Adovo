"""External test-controller fixtures for Mandate approvals (never in production package).

Creates real ApprovalAuthority stores outside workspaces, enrolls their public
keys in a test trust store, submits pending requests, approves with the authority's
own approver token, and attaches receipts through production APIs only.
"""
from __future__ import annotations

import atexit
import os
import shutil
import tempfile
from pathlib import Path
from typing import Any, Dict, Optional

from adovo.pace.approval_authority import ApprovalAuthority
from adovo.pace.mandate import (
    attach_independent_approval,
    create_draft_mandate,
    submit_mandate_approval_request,
)

_SESSION_DIR = Path(tempfile.mkdtemp(prefix="adovo-test-authorities-"))
atexit.register(shutil.rmtree, str(_SESSION_DIR), True)
_DEFAULT_TRUST = _SESSION_DIR / "trust-store.json"
os.environ.setdefault("ADOVO_TRUST_STORE", str(_DEFAULT_TRUST))

_AUTHORITIES: Dict[Any, ApprovalAuthority] = {}


def active_trust_store() -> str:
    return os.environ.get("ADOVO_TRUST_STORE") or str(_DEFAULT_TRUST)


def authority_for(store: Any, *, realm: str = "production", approver_id: str = "owner") -> ApprovalAuthority:
    key = (str(store.root.resolve()), realm, approver_id)
    if key not in _AUTHORITIES:
        home = _SESSION_DIR / ("auth-%d" % len(_AUTHORITIES))
        auth = ApprovalAuthority(str(home), realm=realm)
        auth.enroll_in_trust_store(trust_store=active_trust_store(), label="test-authority")
        _AUTHORITIES[key] = auth
    return _AUTHORITIES[key]


def approve_mandate(
    store: Any,
    draft_or_id: Any = None,
    *,
    realm: str = "production",
    task_id: str = "",
    scope: Any = None,
    max_uses: int = 0,
    ttl_seconds: int = 3600,
    max_daily_budget_minor: Optional[int] = None,
    approver_id: str = "owner",
    with_parts: bool = False,
    **draft_overrides: Any,
) -> Any:
    if isinstance(draft_or_id, dict):
        mandate_id = draft_or_id["mandate_id"]
    elif isinstance(draft_or_id, str):
        mandate_id = draft_or_id
    else:
        spec: Dict[str, Any] = {
            "brand_name": "TestBrand",
            "storefront_platform": "shopify",
            "storefront_domain": "test.example.com",
            "currency": "USD",
            "channels": [{"channel": "meta", "account_id": "act_1"}],
            "daily_account_cap_minor": 60000,
            "arm_stop_loss_minor": 18000,
            "target_nc_cac_minor": 4500,
            "exclude_existing_customers_sha256": "buyer_excl_hash",
        }
        spec.update(draft_overrides)
        draft = create_draft_mandate(store, **spec)
        mandate_id = draft["mandate_id"]

    auth = authority_for(store, realm=realm, approver_id=approver_id)
    eff_task = task_id or ("task_" + store.root.name)
    req = submit_mandate_approval_request(
        store,
        mandate_id,
        authority_home=str(auth.home),
        task_id=eff_task,
        scope=scope,
        max_daily_budget_minor=max_daily_budget_minor,
        requested_by="external_test_controller",
    )
    approver_token = (auth.home / "bootstrap-approver-token").read_text(encoding="utf-8").strip()
    receipt = auth.approve(
        req["request_id"],
        approver_token=approver_token,
        ttl_seconds=ttl_seconds,
        max_uses=max_uses,
        scope=scope,
    )
    mandate = attach_independent_approval(store, mandate_id, receipt=receipt, trust_store=active_trust_store())
    if with_parts:
        return mandate, auth, receipt
    return mandate
