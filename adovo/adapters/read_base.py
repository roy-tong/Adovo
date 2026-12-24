"""Shared read-only HTTP transport, credential and report normalization helpers."""
from __future__ import annotations

from decimal import Decimal
import json
import urllib.parse
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence

from ..schemas import make_id, utc_now_iso

HttpTransport = Callable[[str, str, Dict[str, str], Optional[bytes], float], tuple[int, str]]
FORBIDDEN_READ_PATH_TOKENS = ("/create", "/update", "/delete", "/mutate", "status/update", "budget/update", "/pause", "/activate")
ALLOWED_WECHAT_DATACUBE_PATHS = (
    "datacube/getusersummary",
    "datacube/getusercumulate",
    "datacube/getuserread",
    "datacube/getuserreadhour",
    "datacube/getusershare",
    "datacube/getusersharehour",
    "datacube/getarticletotal",
    "datacube/getarticlesummary",
)


def _is_allowed_read_post(path: str) -> bool:
    clean = path.lstrip("/").lower()
    if path.endswith("/search") or path.endswith(":search") or "/report" in path or path.endswith("query"):
        return True
    return clean in ALLOWED_WECHAT_DATACUBE_PATHS


def decimal_to_minor(value: Any) -> int:
    raw = str(value or "0").replace(",", "").replace("¥", "").replace("$", "").strip()
    return int((Decimal(raw or "0") * Decimal(100)).quantize(Decimal("1")))


def require_value(value: Optional[str], env_name: str, label: str) -> str:
    import os
    resolved = (value or os.environ.get(env_name) or "").strip()
    if not resolved:
        raise PermissionError("missing %s credential: configure %s" % (label, env_name))
    return resolved


class ReadOnlyHttpClient:
    """HTTP client that refuses mutation-like paths before calling transport."""

    def __init__(self, *, base_url: str, transport: HttpTransport, headers: Mapping[str, str], timeout: float = 20.0) -> None:
        if not base_url.startswith("https://"):
            raise PermissionError("read connectors only allow https:// base URLs")
        self.base_url = base_url.rstrip("/")
        self.transport = transport
        self.headers = dict(headers)
        self.timeout = timeout

    def request(self, method: str, path: str, *, params: Optional[Mapping[str, Any]] = None, payload: Optional[Mapping[str, Any]] = None, headers: Optional[Mapping[str, str]] = None) -> Dict[str, Any]:
        upper = method.upper()
        if upper not in ("GET", "POST"):
            raise PermissionError("read connector allows only GET and explicit read-query POST")
        lowered = path.lower()
        if any(token in lowered for token in FORBIDDEN_READ_PATH_TOKENS):
            raise PermissionError("mutation-like path is forbidden for a read connector: %s" % path)
        if upper == "POST" and not _is_allowed_read_post(path):
            raise PermissionError("POST on a read connector is allowed only for report/search query endpoints: %s" % path)
        url = self.base_url + "/" + path.lstrip("/")
        if params:
            url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params, doseq=True)
        merged = {**self.headers, **(headers or {})}
        body = json.dumps(payload).encode("utf-8") if payload is not None else None
        if body is not None:
            merged["Content-Type"] = "application/json"
        status, text = self.transport(upper, url, merged, body, self.timeout)
        if status >= 400:
            raise RuntimeError("read connector HTTP %d: %s" % (status, text[:240]))
        try:
            parsed = json.loads(text) if text.strip() else {}
        except ValueError as exc:
            raise ValueError("read connector returned non-JSON response") from exc
        if not isinstance(parsed, dict):
            raise ValueError("read connector expected a JSON object")
        return parsed


def require_list(payload: Mapping[str, Any], paths: Sequence[tuple[str, ...]], label: str) -> List[Mapping[str, Any]]:
    for path in paths:
        node: Any = payload
        for key in path:
            if not isinstance(node, Mapping) or key not in node:
                node = None
                break
            node = node[key]
        if isinstance(node, list):
            return [r for r in node if isinstance(r, Mapping)]
    raise ValueError("field drift in %s: expected list at one of %s" % (label, paths))


def record_connector_smoke(store: Any, *, provider: str, mode: str, http_status: int, endpoint: str, response_sha256: str, notes: str = "") -> Dict[str, Any]:
    """Persist smoke evidence without promoting injected tests to live connectivity."""
    if mode not in ("injected_test", "live_read"):
        raise ValueError("smoke mode must be injected_test or live_read")
    if mode == "live_read" and (not (200 <= int(http_status) < 400) or len(response_sha256) != 64):
        raise ValueError("live_read smoke requires a successful HTTP status and 64-character response hash")
    doc = {
        "schema": "adovo.connector-smoke-evidence/1", "smoke_id": make_id("smk"),
        "provider": provider, "mode": mode, "http_status": int(http_status), "endpoint": endpoint,
        "response_sha256": response_sha256, "notes": notes,
        "connectivity_verified": mode == "live_read", "created_at": utc_now_iso(),
    }
    store.save_artifact("exports", doc["smoke_id"], doc)
    store.append_event("connector_smoke.recorded", {"provider": provider, "mode": mode, "connectivity_verified": doc["connectivity_verified"]})
    return doc
