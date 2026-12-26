"""Independent Mandate approval authority and verification client (F-AUTH-02).

Separation of duties:
- Submitter (agent CLI/MCP/Web/SDK) may ONLY create PENDING approval requests.
- Approver holds an authority-side credential token (never stored in workspace)
  and calls ApprovalAuthority.approve / revoke on the protected authority store.
- Authority signs receipts with an Ed25519 key kept only in its own home (0600).
- Executor trusts only public keys enrolled in the external trust store, checks
  receipt signature + registry state (revocation, consumption binding, expiry,
  use count, daily budget balance) on every execution, never local status strings.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence

from ..file_lock import atomic_write_json, exclusive_lock
from ..schemas import canonical_json_bytes, make_id, utc_now_iso
from .ed25519 import generate_seed, public_key_from_seed, sign as ed_sign, verify as ed_verify

SCHEMA_APPROVAL_REQUEST = "adovo.mandate-approval-request/1"
SCHEMA_APPROVAL_RECEIPT = "adovo.mandate-approval-receipt/1"
SCHEMA_APPROVAL_TRUST = "adovo.approval-trust-store/1"

DEFAULT_ACTIONS = ("stage_paused", "activate_stage", "adjust_budget", "apply_rebalance")
MANDATE_PURPOSE = "mandate_activation"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _parse_iso(value: Any) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("timestamp must be a non-empty ISO-8601 string")
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def receipt_signing_bytes(receipt: Mapping[str, Any]) -> bytes:
    return canonical_json_bytes({k: v for k, v in receipt.items() if k != "signature_hex"})


def verify_receipt_signature(receipt: Mapping[str, Any], expected_public_key_hex: Optional[str] = None) -> bool:
    try:
        pub_hex = str(receipt.get("authority_public_key") or "")
        if expected_public_key_hex and pub_hex != expected_public_key_hex:
            return False
        pub = bytes.fromhex(pub_hex)
        sig = bytes.fromhex(str(receipt.get("signature_hex") or ""))
        return ed_verify(pub, receipt_signing_bytes(receipt), sig)
    except (ValueError, TypeError):
        return False


def trust_store_path(path: Optional[str] = None) -> Path:
    raw = path or os.environ.get("ADOVO_TRUST_STORE") or ""
    if raw:
        return Path(raw).expanduser().resolve()
    return Path("/etc/adovo/trusted-authorities.json").resolve()


def load_trust_store(path: Optional[str] = None) -> Dict[str, Any]:
    target = trust_store_path(path)
    if not target.is_file():
        return {"schema": SCHEMA_APPROVAL_TRUST, "authorities": {}}
    try:
        doc = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise PermissionError("trusted authority store unreadable: %s" % exc) from exc
    if not isinstance(doc, dict) or not isinstance(doc.get("authorities"), dict):
        raise PermissionError("trusted authority store has invalid structure")
    return doc


def enroll_authority_in_trust_store(
    authority_home: str,
    *,
    trust_store: Optional[str] = None,
    label: str = "",
    broker_url: str = "",
) -> Dict[str, Any]:
    """Operator-side enrollment of a public authority key into the trust store."""
    home = Path(authority_home).expanduser().resolve()
    pub_hex = (home / "public_key.hex").read_text(encoding="utf-8").strip()
    authority_id = "auth_" + pub_hex[:16]
    target = trust_store_path(trust_store)
    entry: Dict[str, Any] = {
        "public_key_hex": pub_hex,
        "label": label or authority_id,
        "enrolled_at": utc_now_iso(),
    }
    if broker_url:
        entry["broker_url"] = broker_url.rstrip("/")
    else:
        entry["home"] = str(home)
    with exclusive_lock(target.parent / (".%s.lock" % target.name)):
        doc = load_trust_store(str(target))
        doc["authorities"][authority_id] = entry
        atomic_write_json(target, doc)
    return {"trust_store": str(target), "authority_id": authority_id, "public_key_hex": pub_hex}


def resolve_trusted_authority(
    authority_id: str,
    public_key_hex: str,
    *,
    trust_store: Optional[str] = None,
) -> Dict[str, Any]:
    doc = load_trust_store(trust_store)
    entry = (doc.get("authorities") or {}).get(str(authority_id or ""))
    if not isinstance(entry, dict):
        raise PermissionError("approval authority %r is not enrolled in the trusted authority store" % authority_id)
    if str(entry.get("public_key_hex") or "") != str(public_key_hex or ""):
        raise PermissionError("approval authority public key does not match enrolled trust anchor")
    out = dict(entry)
    broker_url = str(entry.get("broker_url") or "").strip()
    if broker_url:
        if not broker_url.startswith(("http://127.0.0.1:", "http://localhost:", "https://")):
            raise PermissionError("approval broker URL must use HTTPS or loopback HTTP")
        out["broker_url"] = broker_url.rstrip("/")
        return out
    home = Path(str(entry.get("home") or "")).expanduser()
    if not home.is_dir():
        raise PermissionError("trusted approval authority home is unavailable")
    pub_file = home / "public_key.hex"
    if not pub_file.is_file() or pub_file.read_text(encoding="utf-8").strip() != entry["public_key_hex"]:
        raise PermissionError("trusted approval authority key file mismatch")
    out["home"] = str(home.resolve())
    return out


class ApprovalAuthority:
    """Protected authority store (runs on human controller side or independent host)."""

    def __init__(self, home: str, *, realm: str = "production", create: bool = True):
        self.home = Path(home).expanduser().resolve()
        if realm not in ("production", "synthetic_test"):
            raise ValueError("realm must be 'production' or 'synthetic_test'")
        self.realm = realm
        self.seed_file = self.home / "ed25519.key"
        self.public_file = self.home / "public_key.hex"
        self.registry_file = self.home / "registry.json"
        self.approvers_file = self.home / "approvers.json"
        self.lock_file = self.home / ".authority.lock"

        if create:
            self.home.mkdir(parents=True, exist_ok=True)
            try:
                os.chmod(str(self.home), 0o700)
            except OSError:
                pass
            if not self.seed_file.is_file():
                self.seed_file.write_bytes(generate_seed())
                try:
                    os.chmod(str(self.seed_file), 0o600)
                except OSError:
                    pass
            seed = self.seed_file.read_bytes()
            pub_hex = public_key_from_seed(seed).hex()
            if self.public_file.is_file() and self.public_file.read_text(encoding="utf-8").strip() != pub_hex:
                raise RuntimeError("authority public key file does not match signing key")
            self.public_file.write_text(pub_hex + "\n", encoding="utf-8")
            if not self.registry_file.is_file():
                atomic_write_json(self.registry_file, {
                    "schema": SCHEMA_APPROVAL_REQUEST, "realm": self.realm, "requests": {}, "receipts": {},
                })
            if not self.approvers_file.is_file():
                atomic_write_json(self.approvers_file, {"approvers": []})
            approvers = self._read_json(self.approvers_file, {"approvers": []}).get("approvers") or []
            if not approvers:
                cred = self.add_approver(approver_id="authority_owner", role="owner")
                token_file = self.home / "bootstrap-approver-token"
                token_file.write_text(cred["token"] + "\n", encoding="utf-8")
                try:
                    os.chmod(str(token_file), 0o600)
                except OSError:
                    pass
        else:
            if not self.public_file.is_file() or not self.registry_file.is_file():
                raise PermissionError("authority home %s is not initialized" % self.home)

        self.public_key_hex = self.public_file.read_text(encoding="utf-8").strip()
        self.authority_id = "auth_" + self.public_key_hex[:16]
        if not create:
            reg_realm = self._read_json(self.registry_file, {}).get("realm")
            if reg_realm in ("production", "synthetic_test"):
                self.realm = str(reg_realm)

    @staticmethod
    def _read_json(path: Path, default: Dict[str, Any]) -> Dict[str, Any]:
        if not path.is_file():
            return dict(default)
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise RuntimeError("corrupt authority state file: %s" % path.name)
        return data

    def _load_registry_locked(self) -> Dict[str, Any]:
        reg = self._read_json(self.registry_file, {})
        reg.setdefault("requests", {})
        reg.setdefault("receipts", {})
        return reg

    def _require_seed(self) -> bytes:
        if not self.seed_file.is_file():
            raise PermissionError("authority signing key unavailable on this host")
        return self.seed_file.read_bytes()

    def add_approver(self, *, approver_id: str, role: str, token: Optional[str] = None) -> Dict[str, Any]:
        from .rbac_approval import ROLE_PERMISSIONS

        if role not in ROLE_PERMISSIONS or "sign_mandate" not in ROLE_PERMISSIONS[role]:
            raise PermissionError("role %r is not authorized to approve capital mandates" % role)
        if not approver_id or not approver_id.strip():
            raise ValueError("approver_id is required")
        raw_token = token or secrets.token_urlsafe(24)
        with exclusive_lock(self.lock_file):
            doc = self._read_json(self.approvers_file, {"approvers": []})
            rows = [r for r in doc.get("approvers", []) if r.get("approver_id") != approver_id.strip()]
            rows.append({
                "approver_id": approver_id.strip(),
                "role": role,
                "token_sha256": _sha256_text(raw_token),
                "created_at": utc_now_iso(),
            })
            doc["approvers"] = rows
            atomic_write_json(self.approvers_file, doc)
        return {"approver_id": approver_id.strip(), "role": role, "token": raw_token}

    def _verify_approver_token(self, token: str) -> Dict[str, Any]:
        if not token or not str(token).strip():
            raise PermissionError("approver credential token is required (never the request submitter token)")
        doc = self._read_json(self.approvers_file, {"approvers": []})
        given = _sha256_text(str(token).strip())
        for row in doc.get("approvers", []):
            if hmac.compare_digest(str(row.get("token_sha256") or ""), given):
                from .rbac_approval import ROLE_PERMISSIONS

                if "sign_mandate" not in ROLE_PERMISSIONS.get(row.get("role"), frozenset()):
                    raise PermissionError("approver role is not permitted to sign mandates")
                return {"approver_id": row["approver_id"], "role": row["role"]}
        raise PermissionError("invalid approver credential token")

    def submit_request(
        self,
        mandate: Mapping[str, Any],
        *,
        task_id: str,
        purpose: str = MANDATE_PURPOSE,
        scope: Optional[Sequence[str]] = None,
        plan_sha256: str = "",
        max_daily_budget_minor: Optional[int] = None,
        requested_by: str = "agent_submitter",
        ttl_seconds: int = 900,
    ) -> Dict[str, Any]:
        """Submit a PENDING request (no signing power or secret is returned)."""
        if purpose != MANDATE_PURPOSE:
            raise ValueError("approval purpose must be %s" % MANDATE_PURPOSE)
        if not str(task_id or "").strip():
            raise ValueError("task_id is required for mandate approval binding")
        if int(ttl_seconds) <= 0:
            raise ValueError("request ttl_seconds must be positive")
        content_sha = str(mandate.get("content_sha256") or "")
        mandate_id = str(mandate.get("mandate_id") or "")
        if not content_sha or not mandate_id:
            raise ValueError("mandate must carry mandate_id and content_sha256")
        requested_actions = list(scope or DEFAULT_ACTIONS)
        invalid_actions = sorted(set(requested_actions) - set(DEFAULT_ACTIONS))
        if invalid_actions:
            raise ValueError("unsupported scope actions: %s" % ", ".join(invalid_actions))

        daily_cap = int((mandate.get("budget_guards") or {}).get("daily_account_cap_minor") or 0)
        budget_cap = daily_cap if max_daily_budget_minor is None else int(max_daily_budget_minor)
        if budget_cap <= 0 or budget_cap > daily_cap:
            raise ValueError("approval budget cap must be positive and within Mandate daily_account_cap_minor")

        now = _now()
        request_id = make_id("req")
        req = {
            "schema": SCHEMA_APPROVAL_REQUEST,
            "request_id": request_id,
            "request_nonce_sha256": _sha256_text(secrets.token_hex(24)),
            "status": "PENDING",
            "authority_id": self.authority_id,
            "realm": self.realm,
            "mandate_id": mandate_id,
            "content_sha256": content_sha,
            "brand_name": mandate.get("brand_name"),
            "currency": mandate.get("currency"),
            "channels": list(mandate.get("authorized_channels") or []),
            "daily_account_cap_minor": daily_cap,
            "max_daily_budget_minor": budget_cap,
            "task_id": str(task_id).strip(),
            "purpose": purpose,
            "allowed_actions": requested_actions,
            "plan_sha256": str(plan_sha256 or "").strip(),
            "requested_by": str(requested_by or "agent_submitter"),
            "created_at": _iso(now),
            "expires_at": _iso(now + timedelta(seconds=int(ttl_seconds))),
            "receipt_id": None,
        }
        with exclusive_lock(self.lock_file):
            reg = self._load_registry_locked()
            reg["requests"][request_id] = req
            atomic_write_json(self.registry_file, reg)
        return {
            "schema": SCHEMA_APPROVAL_REQUEST,
            "request_id": request_id,
            "status": "PENDING",
            "authority_id": self.authority_id,
            "content_sha256": content_sha,
            "task_id": req["task_id"],
            "expires_at": req["expires_at"],
            "realm": self.realm,
            "note": "Pending request submitted. Independent approver must confirm at the authority endpoint; self-sign is disabled.",
        }

    def approve(
        self,
        request_id: str,
        *,
        approver_token: str,
        ttl_seconds: int = 3600,
        max_uses: int = 0,
        scope: Optional[Sequence[str]] = None,
    ) -> Dict[str, Any]:
        """Approver-side confirmation producing an Ed25519-signed receipt (idempotent)."""
        approver = self._verify_approver_token(approver_token)
        if int(ttl_seconds) <= 0:
            raise ValueError("approval ttl_seconds must be positive")
        if int(max_uses) < 0:
            raise ValueError("max_uses cannot be negative")
        with exclusive_lock(self.lock_file):
            reg = self._load_registry_locked()
            req = reg["requests"].get(str(request_id or ""))
            if not req:
                raise PermissionError("approval request %r not found at authority" % request_id)
            if req.get("status") in ("APPROVED", "CONSUMED") and req.get("receipt_id"):
                return dict(reg["receipts"][req["receipt_id"]]["receipt"])
            if req.get("status") != "PENDING":
                raise PermissionError("approval request is in state %r" % req.get("status"))
            if _now() > _parse_iso(req["expires_at"]):
                raise PermissionError("approval request expired; submit a fresh request")

            actions = list(scope) if scope is not None else list(req["allowed_actions"])
            if not actions or sorted(set(actions) - set(req["allowed_actions"])):
                raise PermissionError("approved scope must be a non-empty subset of requested allowed_actions")
            now = _now()
            body = {
                "schema": SCHEMA_APPROVAL_RECEIPT,
                "receipt_id": make_id("arc"),
                "request_id": req["request_id"],
                "request_binding_sha256": _sha256_text(req["request_id"] + ":" + req["request_nonce_sha256"]),
                "authority_id": self.authority_id,
                "authority_public_key": self.public_key_hex,
                "realm": self.realm,
                "execution_mode": "production" if self.realm == "production" else "simulation",
                "approver_id": approver["approver_id"],
                "role": approver["role"],
                "mandate_id": req["mandate_id"],
                "brand_name": req["brand_name"],
                "content_sha256": req["content_sha256"],
                "currency": req["currency"],
                "channels": req["channels"],
                "max_daily_budget_minor": int(req["max_daily_budget_minor"]),
                "allowed_actions": actions,
                "task_id": req["task_id"],
                "purpose": req["purpose"],
                "plan_sha256": req["plan_sha256"],
                "issued_at": _iso(now),
                "expires_at": _iso(now + timedelta(seconds=int(ttl_seconds))),
                "max_uses": int(max_uses),
                "nonce": secrets.token_hex(16),
            }
            receipt = dict(body, signature_hex=ed_sign(self._require_seed(), canonical_json_bytes(body)).hex())
            reg["receipts"][receipt["receipt_id"]] = {
                "status": "ACTIVE",
                "use_count": 0,
                "consumed_mandate_id": None,
                "daily_committed": {},
                "idempotency": {},
                "revoked_at": None,
                "receipt": receipt,
            }
            req["status"] = "APPROVED"
            req["receipt_id"] = receipt["receipt_id"]
            req["approver_id"] = approver["approver_id"]
            req["approved_at"] = _iso(now)
            atomic_write_json(self.registry_file, reg)
            return receipt

    def reject(self, request_id: str, *, approver_token: str, reason: str = "") -> Dict[str, Any]:
        approver = self._verify_approver_token(approver_token)
        with exclusive_lock(self.lock_file):
            reg = self._load_registry_locked()
            req = reg["requests"].get(str(request_id or ""))
            if not req:
                raise PermissionError("approval request %r not found at authority" % request_id)
            if req.get("status") in ("APPROVED", "CONSUMED"):
                raise PermissionError("approved request cannot be rejected; revoke its receipt instead")
            req["status"] = "REJECTED"
            req["rejected_at"] = utc_now_iso()
            req["rejected_by"] = approver["approver_id"]
            req["rejection_reason"] = str(reason or "")
            atomic_write_json(self.registry_file, reg)
        return {"request_id": request_id, "status": "REJECTED", "reason": str(reason or "")}

    def revoke(self, receipt_id: str, *, approver_token: str, reason: str = "") -> Dict[str, Any]:
        approver = self._verify_approver_token(approver_token)
        with exclusive_lock(self.lock_file):
            reg = self._load_registry_locked()
            entry = reg["receipts"].get(str(receipt_id or ""))
            if not entry:
                raise PermissionError("receipt %r not found at authority" % receipt_id)
            entry["status"] = "REVOKED"
            entry["revoked_at"] = utc_now_iso()
            entry["revoked_by"] = approver["approver_id"]
            entry["revocation_reason"] = str(reason or "")
            atomic_write_json(self.registry_file, reg)
        return {"receipt_id": receipt_id, "status": "REVOKED", "revoked_at": entry["revoked_at"]}

    def list_requests(self, *, status: Optional[str] = None) -> List[Dict[str, Any]]:
        reg = self._read_json(self.registry_file, {"requests": {}})
        rows = list((reg.get("requests") or {}).values())
        if status:
            rows = [r for r in rows if r.get("status") == status]
        return sorted(rows, key=lambda r: str(r.get("created_at") or ""))

    def consume_for_signing(self, receipt: Mapping[str, Any], *, mandate_doc: Mapping[str, Any]) -> Dict[str, Any]:
        """Atomically bind an approved one-time request to a specific Mandate."""
        self._static_verify(receipt, mandate_doc, allow_test_realm=(self.realm != "production"))
        with exclusive_lock(self.lock_file):
            reg = self._load_registry_locked()
            rid = receipt["receipt_id"]
            entry = reg["receipts"].get(rid)
            if not entry:
                raise PermissionError("receipt is not registered at authority (forged or wrong authority)")
            if entry.get("status") != "ACTIVE":
                raise PermissionError("receipt is not ACTIVE (revoked or invalidated)")
            existing_m = entry.get("consumed_mandate_id")
            if existing_m is not None and existing_m != mandate_doc.get("mandate_id"):
                raise PermissionError("approval receipt was already consumed for a different Mandate")
            req = reg["requests"].get(receipt.get("request_id"), {})
            if req.get("status") not in ("APPROVED", "CONSUMED") or req.get("receipt_id") != rid:
                raise PermissionError("underlying approval request is not in an approved state")
            consumed_at = entry.get("consumed_at") or utc_now_iso()
            entry["consumed_mandate_id"] = mandate_doc.get("mandate_id")
            entry["consumed_at"] = consumed_at
            req["status"] = "CONSUMED"
            req["consumed_mandate_id"] = mandate_doc.get("mandate_id")
            atomic_write_json(self.registry_file, reg)
        return {"receipt_id": rid, "consumed_at": consumed_at, "consumed_mandate_id": mandate_doc.get("mandate_id")}

    def _static_verify(
        self,
        receipt: Mapping[str, Any],
        mandate_doc: Mapping[str, Any],
        *,
        allow_test_realm: bool = False,
    ) -> None:
        from .mandate import mandate_content_sha256

        if not isinstance(receipt, Mapping) or receipt.get("schema") != SCHEMA_APPROVAL_RECEIPT:
            raise PermissionError("invalid approval receipt schema")
        if receipt.get("authority_id") != self.authority_id:
            raise PermissionError("receipt authority_id mismatch")
        if not verify_receipt_signature(receipt, expected_public_key_hex=self.public_key_hex):
            raise PermissionError("receipt Ed25519 signature verification failed")
        if not allow_test_realm and (receipt.get("realm") != "production" or receipt.get("execution_mode") != "production"):
            raise PermissionError("production verifier rejects test-realm or simulation-only receipts")
        if receipt.get("purpose") != MANDATE_PURPOSE:
            raise PermissionError("receipt purpose mismatch")
        content_sha = str(mandate_doc.get("content_sha256") or "")
        if not content_sha or mandate_content_sha256(mandate_doc) != content_sha:
            raise PermissionError("Mandate failed tamper integrity check")
        if receipt.get("content_sha256") != content_sha:
            raise PermissionError("receipt content_sha256 does not match Mandate content digest")
        if receipt.get("mandate_id") != mandate_doc.get("mandate_id"):
            raise PermissionError("receipt mandate_id mismatch")
        if _now() > _parse_iso(receipt.get("expires_at")):
            raise PermissionError("approval receipt has expired")

    def verify_and_authorize_use(
        self,
        receipt: Mapping[str, Any],
        mandate_doc: Mapping[str, Any],
        *,
        action: Optional[str] = None,
        task_id: Optional[str] = None,
        plan_sha256: Optional[str] = None,
        channel: Optional[str] = None,
        account_id: Optional[str] = None,
        amount_minor: Optional[int] = None,
        currency: Optional[str] = None,
        idempotency_key: Optional[str] = None,
        allow_test_realm: bool = False,
        consume_use: bool = False,
    ) -> Dict[str, Any]:
        """Re-verify integrity, registry status, scope, expiry, revocation and balance."""
        self._static_verify(receipt, mandate_doc, allow_test_realm=allow_test_realm)
        with exclusive_lock(self.lock_file):
            reg = self._load_registry_locked()
            rid = receipt["receipt_id"]
            entry = reg["receipts"].get(rid)
            if not entry:
                raise PermissionError("receipt is missing from authority registry")
            if entry.get("status") != "ACTIVE":
                raise PermissionError("receipt has been revoked or is not ACTIVE at authority")
            if entry.get("consumed_mandate_id") != mandate_doc.get("mandate_id"):
                raise PermissionError("receipt is not bound to this Mandate in authority registry")

            if task_id and receipt.get("task_id") != task_id:
                raise PermissionError("receipt task_id binding mismatch (%r != %r)" % (receipt.get("task_id"), task_id))
            if plan_sha256 and receipt.get("plan_sha256") and receipt.get("plan_sha256") != plan_sha256:
                raise PermissionError("receipt plan_sha256 binding mismatch")

            ik = str(idempotency_key or "").strip()
            if ik and ik in (entry.get("idempotency") or {}):
                return {
                    "ok": True,
                    "replayed": True,
                    "receipt_id": rid,
                    "approver_id": receipt.get("approver_id"),
                    "realm": receipt.get("realm"),
                    "note": "idempotent replay: prior authorization returned, no new use or budget consumed",
                }

            if action is not None:
                if action not in (receipt.get("allowed_actions") or []):
                    raise PermissionError("action %r is outside approved receipt scope" % action)
                if channel:
                    from .channel_catalog import normalize_channel

                    ch_norm = normalize_channel(channel)
                    allowed_channels = receipt.get("channels") or []
                    match = [
                        c for c in allowed_channels
                        if c.get("channel") == ch_norm and (not account_id or c.get("account_id") == account_id)
                    ]
                    if not match:
                        raise PermissionError("channel/account %s/%s is outside approved Mandate channels" % (ch_norm, account_id or "*"))
                    if account_id and match[0].get("account_id") != account_id:
                        raise PermissionError("account_id %r is not authorized on channel %s" % (account_id, ch_norm))
                if currency and str(currency).upper() != str(receipt.get("currency") or "").upper():
                    raise PermissionError("currency %r mismatches receipt currency" % currency)

                uses = int(entry.get("use_count") or 0)
                max_uses = int(receipt.get("max_uses") or 0)
                if max_uses > 0 and uses >= max_uses:
                    raise PermissionError("receipt single-use/action use limit exhausted (%d/%d)" % (uses, max_uses))

                if amount_minor is not None:
                    if isinstance(amount_minor, bool) or not isinstance(amount_minor, int) or amount_minor < 0:
                        raise ValueError("amount_minor must be a non-negative integer in minor units")
                    cap = min(int(receipt["max_daily_budget_minor"]), int(mandate_doc["budget_guards"]["daily_account_cap_minor"]))
                    today = _now().date().isoformat()
                    used_today = int((entry.get("daily_committed") or {}).get(today, 0))
                    if used_today + amount_minor > cap:
                        raise PermissionError(
                            "daily budget balance insufficient: committed %d + requested %d exceeds approved cap %d"
                            % (used_today, amount_minor, cap)
                        )

                if consume_use:
                    today = _now().date().isoformat()
                    entry["use_count"] = int(entry.get("use_count") or 0) + 1
                    if amount_minor is not None:
                        daily = dict(entry.get("daily_committed") or {})
                        daily[today] = int(daily.get(today, 0)) + amount_minor
                        entry["daily_committed"] = daily
                    if ik:
                        idem = dict(entry.get("idempotency") or {})
                        idem[ik] = utc_now_iso()
                        entry["idempotency"] = idem
                    atomic_write_json(self.registry_file, reg)

            return {
                "ok": True,
                "replayed": False,
                "receipt_id": rid,
                "approver_id": receipt.get("approver_id"),
                "authority_id": self.authority_id,
                "realm": receipt.get("realm"),
                "scope": list(receipt.get("allowed_actions") or []),
            }

    def enroll_in_trust_store(
        self, *, trust_store: Optional[str] = None, label: str = "", broker_url: str = ""
    ) -> Dict[str, Any]:
        return enroll_authority_in_trust_store(
            str(self.home), trust_store=trust_store, label=label or self.authority_id, broker_url=broker_url
        )


def _broker_signature_body(request: Mapping[str, Any], result: Mapping[str, Any]) -> bytes:
    return canonical_json_bytes({"request": dict(request), "result": dict(result)})


class RemoteApprovalAuthorityClient:
    """Untrusted caller proxy for an authority broker; responses are signed by the enrolled key."""

    def __init__(self, broker_url: str, public_key_hex: str):
        self.broker_url = broker_url.rstrip("/")
        self.public_key_hex = public_key_hex

    def _call(self, operation: str, payload: Mapping[str, Any]) -> Dict[str, Any]:
        request = {"op": operation, "payload": dict(payload)}
        raw = json.dumps(request, ensure_ascii=False).encode("utf-8")
        http_request = urllib.request.Request(
            self.broker_url + "/rpc", data=raw, headers={"Content-Type": "application/json"}, method="POST"
        )
        try:
            with urllib.request.urlopen(http_request, timeout=30) as response:
                envelope = json.loads(response.read().decode("utf-8"))
        except (urllib.error.URLError, OSError, ValueError) as exc:
            raise PermissionError("approval broker unavailable") from exc
        result = envelope.get("result")
        from .ed25519 import verify as ed_verify
        signature_hex = str(envelope.get("signature_hex") or "")
        try:
            valid = isinstance(result, dict) and ed_verify(
                bytes.fromhex(self.public_key_hex),
                _broker_signature_body(request, result),
                bytes.fromhex(signature_hex),
            )
        except (ValueError, TypeError):
            valid = False
        if not valid:
            raise PermissionError("approval broker response signature invalid")
        return dict(result)

    def _static_verify(self, receipt: Mapping[str, Any], mandate_doc: Mapping[str, Any], *, allow_test_realm: bool = False) -> None:
        self._call("static_verify", {
            "receipt": dict(receipt), "mandate_doc": dict(mandate_doc), "allow_test_realm": allow_test_realm
        })

    def consume_for_signing(self, receipt: Mapping[str, Any], *, mandate_doc: Mapping[str, Any]) -> Dict[str, Any]:
        return self._call("consume_for_signing", {"receipt": dict(receipt), "mandate_doc": dict(mandate_doc)})

    def verify_and_authorize_use(self, receipt: Mapping[str, Any], mandate_doc: Mapping[str, Any], **kwargs: Any) -> Dict[str, Any]:
        return self._call("verify_and_authorize_use", {
            "receipt": dict(receipt), "mandate_doc": dict(mandate_doc), "kwargs": kwargs
        })

    def submit_request(self, mandate: Mapping[str, Any], **kwargs: Any) -> Dict[str, Any]:
        return self._call("submit_request", {"mandate": dict(mandate), "kwargs": kwargs})


def make_authority_broker_server(authority: ApprovalAuthority, host: str = "127.0.0.1", port: int = 0) -> ThreadingHTTPServer:
    """Create a broker exposing request/verify operations only; approval is never network-exposed."""
    from .ed25519 import sign as ed_sign

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            if self.path != "/rpc":
                self.send_response(404)
                self.end_headers()
                return
            try:
                size = int(self.headers.get("Content-Length") or "0")
                if size <= 0 or size > 2 * 1024 * 1024:
                    raise ValueError("invalid request size")
                request = json.loads(self.rfile.read(size).decode("utf-8"))
                payload = request.get("payload") or {}
                operation = request.get("op")
                if operation == "static_verify":
                    authority._static_verify(
                        payload["receipt"], payload["mandate_doc"],
                        allow_test_realm=bool(payload.get("allow_test_realm", False)),
                    )
                    result: Dict[str, Any] = {"ok": True}
                elif operation == "consume_for_signing":
                    result = authority.consume_for_signing(payload["receipt"], mandate_doc=payload["mandate_doc"])
                elif operation == "verify_and_authorize_use":
                    result = authority.verify_and_authorize_use(
                        payload["receipt"], payload["mandate_doc"], **(payload.get("kwargs") or {})
                    )
                elif operation == "submit_request":
                    result = authority.submit_request(payload["mandate"], **(payload.get("kwargs") or {}))
                else:
                    raise PermissionError("unsupported broker operation")
                body = _broker_signature_body(request, result)
                envelope = {"result": result, "signature_hex": ed_sign(authority._require_seed(), body).hex()}
                status = 200
            except Exception as exc:
                envelope = {"error": type(exc).__name__, "message": str(exc)[:300]}
                status = 403
            encoded = json.dumps(envelope, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(encoded)))
            self.end_headers()
            self.wfile.write(encoded)

        def log_message(self, format: str, *args: Any) -> None:
            return

    return ThreadingHTTPServer((host, port), Handler)
