"""Channel report normalizer, loopback adapter and playbook-aware offline execution packs."""
from __future__ import annotations

import csv
import io
import json
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence

from ..file_lock import atomic_write_json
from ..money_parse import decimal_to_minor
from ..pace.channel_catalog import get_playbook, normalize_channel
from ..pace.mutation_gateway import AdChannelTransportError
from ..schemas import LIVE_API_CHANNELS, SCHEMA_OFFLINE_PACK, make_id, require_currency, utc_now_iso
from ..store import PaceStore


def parse_ad_channel_csv(csv_text: str, *, channel: str, currency: str = "USD") -> List[Dict[str, Any]]:
    """Normalize a supported channel's exported CSV report into canonical PACE rows."""
    ch = normalize_channel(channel)
    curr = require_currency(currency)
    cleaned = csv_text.lstrip("\ufeff").strip()
    reader = csv.DictReader(io.StringIO(cleaned))
    rows: List[Dict[str, Any]] = []
    for raw in reader:
        spend_minor = decimal_to_minor(raw.get("spend") or raw.get("Cost") or raw.get("Amount spent (USD)") or 0)
        rev_minor = decimal_to_minor(
            raw.get("claimed_revenue")
            or raw.get("Conv. value")
            or raw.get("Purchases conversion value")
            or 0
        )
        rows.append(
            {
                "channel": ch,
                "currency": str(raw.get("currency") or curr).upper(),
                "campaign_name": str(raw.get("campaign_name") or raw.get("Campaign") or ""),
                "arm_id": str(raw.get("arm_id") or raw.get("Ad name") or "unattributed"),
                "pain_node_id": str(raw.get("pain_node_id") or ""),
                "search_term": str(raw.get("search_term") or raw.get("Search term") or ""),
                "optimization_goal": str(raw.get("optimization_goal") or "PURCHASE"),
                "spend_minor": spend_minor,
                "impressions": int(float(raw.get("impressions") or raw.get("Impr.") or 0)),
                "clicks": int(float(raw.get("clicks") or raw.get("Clicks") or 0)),
                "click_conversions": int(float(raw.get("click_conversions") or raw.get("7d_click_purchases") or raw.get("Conversions") or 0)),
                "view_conversions": int(float(raw.get("view_conversions") or raw.get("1d_view_purchases") or 0)),
                "claimed_revenue_minor": rev_minor,
            }
        )
    return rows


class LoopbackAdPlatformAdapter:
    """Deterministic local ad-platform adapter with optional on-disk state for cross-process CLI workflows."""

    execution_mode = "simulation"
    transport_kind = "loopback_test"

    def __init__(
        self,
        *,
        simulate_timeout_once: bool = False,
        inject_status_drift: bool = False,
        state_file: Optional[str | Path] = None,
    ) -> None:
        self.state_file = Path(state_file).expanduser().resolve() if state_file else None
        self._by_remote_id: Dict[str, Dict[str, Any]] = {}
        self._claim_to_remote: Dict[str, str] = {}
        self.simulate_timeout_once = simulate_timeout_once
        self.inject_status_drift = inject_status_drift
        self._load()

    def _load(self) -> None:
        if self.state_file and self.state_file.is_file():
            data = json.loads(self.state_file.read_text(encoding="utf-8"))
            self._by_remote_id = dict(data.get("by_remote_id") or {})
            self._claim_to_remote = dict(data.get("claim_to_remote") or {})

    def _save(self) -> None:
        if self.state_file:
            atomic_write_json(
                self.state_file,
                {"by_remote_id": self._by_remote_id, "claim_to_remote": self._claim_to_remote},
            )

    def create_paused_adset(self, *, claim_key: str, spec: Mapping[str, Any]) -> Dict[str, Any]:
        self._load()
        remote_id = "rem_%s_%d" % (spec["channel"], len(self._by_remote_id) + 1)
        stored = {
            "remote_id": remote_id,
            "claim_key": claim_key,
            "channel": spec["channel"],
            "campaign_name": spec["campaign_name"],
            "arm_id": spec["arm_id"],
            "status": "ACTIVE" if self.inject_status_drift else "PAUSED",
            "daily_budget_minor": int(spec["daily_budget_minor"]),
            "currency": spec["currency"],
            "destination_url": spec["destination_url"],
            "excluded_customers_sha256": spec["excluded_customers_sha256"],
        }
        self._by_remote_id[remote_id] = stored
        self._claim_to_remote[claim_key] = remote_id
        self._save()
        if self.simulate_timeout_once:
            self.simulate_timeout_once = False
            raise AdChannelTransportError("simulated HTTP 504 gateway timeout after remote adset creation")
        return dict(stored)

    def readback_adset(self, remote_id: str) -> Dict[str, Any]:
        self._load()
        if remote_id not in self._by_remote_id:
            raise KeyError("remote adset %s not found" % remote_id)
        return dict(self._by_remote_id[remote_id])

    def find_by_claim_key(self, claim_key: str) -> Optional[Dict[str, Any]]:
        self._load()
        rem = self._claim_to_remote.get(claim_key)
        return dict(self._by_remote_id[rem]) if rem and rem in self._by_remote_id else None

    def update_budget(self, remote_id: str, new_daily_budget_minor: int) -> Dict[str, Any]:
        self._load()
        rec = self._by_remote_id[remote_id]
        rec["daily_budget_minor"] = int(new_daily_budget_minor)
        self._save()
        return dict(rec)

    def activate_adset(self, remote_id: str) -> Dict[str, Any]:
        self._load()
        rec = self._by_remote_id[remote_id]
        rec["status"] = "ACTIVE"
        self._save()
        return dict(rec)

    def pause_adset(self, remote_id: str, *, reason: str = "") -> Dict[str, Any]:
        self._load()
        rec = self._by_remote_id[remote_id]
        rec["status"] = "PAUSED"
        rec["pause_reason"] = reason
        self._save()
        return dict(rec)


def export_offline_execution_pack(
    store: PaceStore,
    *,
    plan_id: str,
    negative_keywords: Optional[Sequence[str]] = None,
) -> Dict[str, Any]:
    """Export a zero-API media-buyer bundle with channel-specific operating checks."""
    plan = store.load_artifact("plans", plan_id)
    if plan.get("status") != "READY":
        raise PermissionError("cannot export offline execution pack for non-READY plan %s" % plan_id)

    pack_id = make_id("pck")
    rows = []
    for arm in plan["arms"]:
        rows.append(
            {
                "channel": plan["channel"],
                "campaign_name": plan["campaign_name"],
                "adset_name": "%s__%s__%s" % (arm["pain_node_id"], arm["proof_mechanism"], arm["creative_format"]),
                "initial_status": "PAUSED",
                "daily_budget_minor": arm["daily_budget_minor"],
                "stop_loss_minor": arm["stop_loss_minor"],
                "currency": plan["currency"],
                "headline": arm["hook_headline"],
                "first_3s_script": arm["first_3s_script"],
                "primary_text": arm["primary_copy"],
                "destination_url": arm["tagged_url"],
                "utm_content": arm["utm_content"],
                "sku_id": arm["sku_id"],
                "strategy_ids": list(arm.get("strategy_ids") or []),
            }
        )

    playbook = get_playbook(plan["channel"])
    pack = {
        "schema": SCHEMA_OFFLINE_PACK,
        "pack_id": pack_id,
        "plan_id": plan_id,
        "plan_sha256": plan["plan_sha256"],
        "channel": plan["channel"],
        "buying_platform": playbook["buying_platform"],
        "execution_mode": "live_api_or_offline" if plan["channel"] in LIVE_API_CHANNELS else "offline_only",
        "platform_playbook": {
            "reviewed_at": playbook["reviewed_at"],
            "creative_checklist": list(playbook["creative_method"]),
            "measurement_checklist": list(playbook["measurement_method"]),
            "optimization_checklist": list(playbook["optimization_method"]),
            "sources": playbook["sources"],
        },
        "currency": plan["currency"],
        "google_brand_negative_keywords": list(negative_keywords or []),
        "rows": rows,
        "created_at": utc_now_iso(),
    }
    store.save_artifact("exports", pack_id, pack)
    store.append_event("offline_pack.exported", {"pack_id": pack_id, "plan_id": plan_id, "row_count": len(rows)})
    return pack
