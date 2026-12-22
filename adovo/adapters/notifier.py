"""Circuit-breaker webhook notifier (adovo.alert-receipt/1) for Feishu/Lark, Slack & local outbox."""
from __future__ import annotations

import json
import urllib.request
from typing import Any, Callable, Dict, Mapping, Optional

from ..schemas import SCHEMA_ALERT_RECEIPT, make_id, utc_now_iso
from ..store import PaceStore


def format_alert_payload(platform: str, resolution: Mapping[str, Any]) -> Dict[str, Any]:
    """Build Feishu/Lark or Slack message payload from an ovo.problem-resolution/1 guard event."""
    title = "[Adovo 熔断停投] 广告组 %s 已自动暂停" % resolution.get("arm_id")
    body = "远端ID: %s | 触发原因: %s | 动作: %s" % (
        resolution.get("remote_id"),
        ", ".join(resolution.get("reasons") or []),
        resolution.get("action_taken"),
    )
    plat = platform.strip().lower()
    if plat in ("feishu", "lark"):
        return {"msg_type": "text", "content": {"text": "%s\n%s" % (title, body)}}
    if plat == "slack":
        return {"text": "*%s*\n%s" % (title, body)}
    return {"title": title, "body": body, "resolution": dict(resolution)}


def dispatch_guard_alert(
    store: PaceStore,
    *,
    resolution: Mapping[str, Any],
    platform: str = "outbox",
    webhook_url: Optional[str] = None,
    sender: Optional[Callable[[str, bytes], int]] = None,
) -> Dict[str, Any]:
    """Record alert in local outbox and optionally push to an authorized Feishu/Lark or Slack webhook."""
    payload = format_alert_payload(platform, resolution)
    delivery_status = "QUEUED_LOCAL_OUTBOX"
    http_code = None

    if webhook_url:
        if not webhook_url.startswith("https://"):
            raise PermissionError("alert webhook_url must use https://")
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        if sender is not None:
            http_code = int(sender(webhook_url, raw))
        else:
            req = urllib.request.Request(
                webhook_url, data=raw, headers={"Content-Type": "application/json"}, method="POST"
            )
            with urllib.request.urlopen(req, timeout=8.0) as resp:
                http_code = int(resp.getcode() or 200)
        delivery_status = "DELIVERED" if (http_code and 200 <= http_code < 300) else "FAILED"

    alert_id = make_id("alt")
    receipt = {
        "schema": SCHEMA_ALERT_RECEIPT,
        "alert_id": alert_id,
        "platform": platform,
        "delivery_status": delivery_status,
        "http_status": http_code,
        "payload": payload,
        "created_at": utc_now_iso(),
    }
    store.save_artifact("exports", alert_id, receipt)
    store.append_event("guard.alert_dispatched", {"alert_id": alert_id, "status": delivery_status, "platform": platform})
    return receipt
