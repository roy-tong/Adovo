"""Live HTTPS API clients (Meta Graph v21, Google Ads REST, TikTok Business API, Shopify Admin, Stripe).

All clients use Python stdlib `urllib.request` only and fail closed when OAuth/API credentials
are missing — they never fabricate live platform writes. Every mutating method enforces
`status=PAUSED` on creation and supports deterministic transport injection for L1/L2 tests.
"""
from __future__ import annotations

import hashlib
import json
import os
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence

from ..pace.mutation_gateway import AdChannelTransportError

HttpTransport = Callable[[str, str, Dict[str, str], Optional[bytes], float], tuple[int, str]]


def default_https_transport(
    method: str,
    url: str,
    headers: Dict[str, str],
    body: Optional[bytes],
    timeout: float = 15.0,
) -> tuple[int, str]:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != "https":
        raise PermissionError("live API connectors only allow https:// endpoints (got %r)" % parsed.scheme)
    req = urllib.request.Request(url, data=body, headers=headers, method=method.upper())
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return int(resp.getcode() or 200), resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as err:
        raw = err.read().decode("utf-8", errors="replace") if hasattr(err, "read") else str(err)
        if int(err.code) >= 500 or int(err.code) == 429:
            raise AdChannelTransportError("HTTP %d from %s: %s" % (err.code, parsed.netloc, raw[:200])) from err
        return int(err.code), raw
    except urllib.error.URLError as exc:
        raise AdChannelTransportError("network error calling %s: %s" % (parsed.netloc, exc.reason)) from exc


def _require_credential(val: Optional[str], env_name: str, service: str) -> str:
    resolved = (val or os.environ.get(env_name) or "").strip()
    if not resolved:
        raise PermissionError("missing %s credential: configure %s before live calls" % (service, env_name))
    return resolved


def hash_customer_emails_sha256(emails: Sequence[str]) -> List[str]:
    """Normalize and SHA-256 hash existing buyers for Meta/Google customer-exclusion lists."""
    return sorted({hashlib.sha256(e.strip().lower().encode("utf-8")).hexdigest() for e in emails if e and e.strip()})


class MetaMarketingClient:
    """Meta Marketing API (Graph v21.0): read insights, sync buyer exclusion, PAUSED staging, readback, pause."""

    BASE_URL = "https://graph.facebook.com/v21.0"

    def __init__(
        self,
        *,
        ad_account_id: str,
        access_token: Optional[str] = None,
        transport: Optional[HttpTransport] = None,
    ) -> None:
        self.ad_account_id = ad_account_id if ad_account_id.startswith("act_") else ("act_%s" % ad_account_id)
        self.access_token = _require_credential(access_token, "ADOVO_META_ACCESS_TOKEN", "Meta Marketing API")
        self.transport = transport or default_https_transport

    def _call(self, method: str, path: str, payload: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        url = "%s/%s" % (self.BASE_URL, path.lstrip("/"))
        headers = {"Authorization": "Bearer %s" % self.access_token, "Content-Type": "application/json"}
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        status, text = self.transport(method, url, headers, data, 15.0)
        parsed = json.loads(text) if text.strip() else {}
        if status >= 400:
            raise RuntimeError("Meta API error %d: %s" % (status, parsed.get("error") or text[:200]))
        return parsed

    def fetch_insights(self, *, date_preset: str = "last_30d") -> List[Dict[str, Any]]:
        q = urllib.parse.urlencode(
            {
                "level": "ad",
                "date_preset": date_preset,
                "action_attribution_windows": json.dumps(["1d_view", "7d_click"]),
                "fields": "campaign_name,ad_name,spend,impressions,clicks,actions,action_values,optimization_goal",
            }
        )
        resp = self._call("GET", "%s/insights?%s" % (self.ad_account_id, q))
        return list(resp.get("data") or [])

    def sync_buyer_exclusion_audience(self, *, audience_id: str, customer_emails: Sequence[str]) -> Dict[str, Any]:
        hashed = hash_customer_emails_sha256(customer_emails)
        payload = {"payload": {"schema": ["EMAIL"], "data": [[h] for h in hashed]}}
        resp = self._call("POST", "%s/users" % audience_id, payload)
        return {"audience_id": audience_id, "uploaded_count": len(hashed), "remote": resp}

    def create_paused_adset(self, *, claim_key: str, spec: Mapping[str, Any]) -> Dict[str, Any]:
        payload = {
            "name": "%s__%s__%s" % (spec["campaign_name"], spec["arm_id"], claim_key[:10]),
            "status": "PAUSED",
            "daily_budget": int(spec["daily_budget_minor"]),
            "billing_event": "IMPRESSIONS",
            "optimization_goal": "OFFSITE_CONVERSIONS",
            "destination_url": spec["destination_url"],
            "excluded_customers_sha256": spec["excluded_customers_sha256"],
        }
        resp = self._call("POST", "%s/adsets" % self.ad_account_id, payload)
        return {"remote_id": str(resp["id"]), "status": "PAUSED", "raw": resp}

    def readback_adset(self, remote_id: str) -> Dict[str, Any]:
        resp = self._call(
            "GET",
            "%s?fields=id,name,status,daily_budget,learning_stage_info,destination_url,excluded_customers_sha256"
            % remote_id,
        )
        return {
            "remote_id": str(resp.get("id") or remote_id),
            "status": str(resp.get("status") or ""),
            "daily_budget_minor": int(resp.get("daily_budget") or 0),
            "in_learning_phase": str((resp.get("learning_stage_info") or {}).get("status") or "") == "LEARNING",
            "destination_url": str(resp.get("destination_url") or ""),
            "excluded_customers_sha256": str(resp.get("excluded_customers_sha256") or ""),
        }

    def find_by_claim_key(self, claim_key: str) -> Optional[Dict[str, Any]]:
        resp = self._call("GET", "%s/adsets?fields=id,name,status,daily_budget,destination_url,excluded_customers_sha256" % self.ad_account_id)
        marker = claim_key[:10]
        for item in resp.get("data") or []:
            if marker in str(item.get("name") or ""):
                return {
                    "remote_id": str(item["id"]),
                    "status": str(item.get("status") or ""),
                    "daily_budget_minor": int(item.get("daily_budget") or 0),
                    "destination_url": str(item.get("destination_url") or ""),
                    "excluded_customers_sha256": str(item.get("excluded_customers_sha256") or ""),
                }
        return None

    def update_budget(self, remote_id: str, new_daily_budget_minor: int) -> Dict[str, Any]:
        self._call("POST", remote_id, {"daily_budget": int(new_daily_budget_minor)})
        return self.readback_adset(remote_id)

    def pause_adset(self, remote_id: str, *, reason: str = "") -> Dict[str, Any]:
        self._call("POST", remote_id, {"status": "PAUSED"})
        rb = self.readback_adset(remote_id)
        rb["pause_reason"] = reason
        return rb


class GoogleAdsClient:
    """Google Ads REST API (v18): Search/PMax GAQL read, brand negative keywords, PAUSED staging, pause."""

    BASE_URL = "https://googleads.googleapis.com/v18"

    def __init__(
        self,
        *,
        customer_id: str,
        developer_token: Optional[str] = None,
        access_token: Optional[str] = None,
        transport: Optional[HttpTransport] = None,
    ) -> None:
        self.customer_id = customer_id.replace("-", "").strip()
        self.developer_token = _require_credential(developer_token, "ADOVO_GOOGLE_DEV_TOKEN", "Google Ads API")
        self.access_token = _require_credential(access_token, "ADOVO_GOOGLE_ACCESS_TOKEN", "Google Ads API")
        self.transport = transport or default_https_transport

    def _call(self, method: str, path: str, payload: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        url = "%s/customers/%s/%s" % (self.BASE_URL, self.customer_id, path.lstrip("/"))
        headers = {
            "Authorization": "Bearer %s" % self.access_token,
            "developer-token": self.developer_token,
            "Content-Type": "application/json",
        }
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        status, text = self.transport(method, url, headers, data, 15.0)
        parsed = json.loads(text) if text.strip() else {}
        if status >= 400:
            raise RuntimeError("Google Ads API error %d: %s" % (status, text[:200]))
        return parsed

    def query_search_terms(self, *, days: int = 30) -> List[Dict[str, Any]]:
        gaql = (
            "SELECT campaign.name, search_term_view.search_term, metrics.cost_micros, "
            "metrics.impressions, metrics.clicks, metrics.conversions, metrics.conversions_value "
            "FROM search_term_view WHERE segments.date DURING LAST_%d_DAYS" % int(days)
        )
        resp = self._call("POST", "googleAds:search", {"query": gaql})
        return list(resp.get("results") or [])

    def apply_brand_negative_keywords(self, *, campaign_id: str, brand_terms: Sequence[str]) -> Dict[str, Any]:
        ops = [
            {
                "create": {
                    "campaign": "customers/%s/campaigns/%s" % (self.customer_id, campaign_id),
                    "negative": True,
                    "keyword": {"text": term.strip(), "matchType": "EXACT"},
                }
            }
            for term in brand_terms
            if term and term.strip()
        ]
        return self._call("POST", "campaignCriteria:mutate", {"operations": ops})

    def create_paused_adset(self, *, claim_key: str, spec: Mapping[str, Any]) -> Dict[str, Any]:
        ops = [
            {
                "create": {
                    "name": "%s__%s__%s" % (spec["campaign_name"], spec["arm_id"], claim_key[:10]),
                    "status": "PAUSED",
                    "dailyBudgetMicros": int(spec["daily_budget_minor"]) * 10000,
                    "finalUrl": spec["destination_url"],
                }
            }
        ]
        resp = self._call("POST", "campaigns:mutate", {"operations": ops})
        results = resp.get("results") or [{}]
        return {"remote_id": str(results[0].get("resourceName") or "gads_staged"), "status": "PAUSED", "raw": resp}

    def pause_adset(self, remote_id: str, *, reason: str = "") -> Dict[str, Any]:
        ops = [{"update": {"resourceName": remote_id, "status": "PAUSED"}, "updateMask": "status"}]
        resp = self._call("POST", "campaigns:mutate", {"operations": ops})
        return {"remote_id": remote_id, "status": "PAUSED", "pause_reason": reason, "raw": resp}


class TikTokAdsClient:
    """TikTok Business API (v1.3): insights read, PAUSED adgroup staging, and pause circuit breaker."""

    BASE_URL = "https://business-api.tiktok.com/open_api/v1.3"

    def __init__(
        self,
        *,
        advertiser_id: str,
        access_token: Optional[str] = None,
        transport: Optional[HttpTransport] = None,
    ) -> None:
        self.advertiser_id = advertiser_id.strip()
        self.access_token = _require_credential(access_token, "ADOVO_TIKTOK_ACCESS_TOKEN", "TikTok Business API")
        self.transport = transport or default_https_transport

    def _call(self, method: str, path: str, payload: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        url = "%s/%s" % (self.BASE_URL, path.lstrip("/"))
        headers = {"Access-Token": self.access_token, "Content-Type": "application/json"}
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        status, text = self.transport(method, url, headers, data, 15.0)
        parsed = json.loads(text) if text.strip() else {}
        if status >= 400 or int(parsed.get("code") or 0) != 0:
            raise RuntimeError("TikTok API error: %s" % (parsed.get("message") or text[:200]))
        return parsed

    def create_paused_adset(self, *, claim_key: str, spec: Mapping[str, Any]) -> Dict[str, Any]:
        payload = {
            "advertiser_id": self.advertiser_id,
            "adgroup_name": "%s__%s__%s" % (spec["campaign_name"], spec["arm_id"], claim_key[:10]),
            "operation_status": "DISABLE",
            "budget": round(int(spec["daily_budget_minor"]) / 100.0, 2),
            "landing_page_url": spec["destination_url"],
        }
        resp = self._call("POST", "adgroup/create/", payload)
        return {"remote_id": str((resp.get("data") or {}).get("adgroup_id") or ""), "status": "PAUSED", "raw": resp}

    def pause_adset(self, remote_id: str, *, reason: str = "") -> Dict[str, Any]:
        payload = {"advertiser_id": self.advertiser_id, "adgroup_ids": [remote_id], "operation_status": "DISABLE"}
        resp = self._call("POST", "adgroup/status/update/", payload)
        return {"remote_id": remote_id, "status": "PAUSED", "pause_reason": reason, "raw": resp}


class ShopifyAdminClient:
    """Read-only Shopify Admin REST API client for orders, refunds, and variant inventory."""

    def __init__(
        self,
        *,
        shop_domain: str,
        access_token: Optional[str] = None,
        transport: Optional[HttpTransport] = None,
    ) -> None:
        self.shop_domain = shop_domain.strip().lower()
        self.access_token = _require_credential(access_token, "ADOVO_SHOPIFY_ACCESS_TOKEN", "Shopify Admin API")
        self.transport = transport or default_https_transport

    def fetch_orders(self, *, limit: int = 100, status: str = "any") -> List[Dict[str, Any]]:
        url = "https://%s/admin/api/2025-01/orders.json?status=%s&limit=%d" % (self.shop_domain, status, int(limit))
        headers = {"X-Shopify-Access-Token": self.access_token, "Accept": "application/json"}
        code, text = self.transport("GET", url, headers, None, 15.0)
        if code >= 400:
            raise RuntimeError("Shopify API error %d: %s" % (code, text[:200]))
        return list((json.loads(text) if text.strip() else {}).get("orders") or [])


class StripeClient:
    """Read-only Stripe API client for net settled balance transactions, refunds, and disputes."""

    def __init__(
        self,
        *,
        api_key: Optional[str] = None,
        transport: Optional[HttpTransport] = None,
    ) -> None:
        self.api_key = _require_credential(api_key, "ADOVO_STRIPE_API_KEY", "Stripe API")
        self.transport = transport or default_https_transport

    def fetch_disputes_and_refunds(self, *, limit: int = 100) -> Dict[str, Any]:
        headers = {"Authorization": "Bearer %s" % self.api_key}
        code_r, txt_r = self.transport("GET", "https://api.stripe.com/v1/refunds?limit=%d" % int(limit), headers, None, 15.0)
        code_d, txt_d = self.transport("GET", "https://api.stripe.com/v1/disputes?limit=%d" % int(limit), headers, None, 15.0)
        if code_r >= 400 or code_d >= 400:
            raise RuntimeError("Stripe API error (%d/%d)" % (code_r, code_d))
        return {
            "refunds": list((json.loads(txt_r) if txt_r.strip() else {}).get("data") or []),
            "disputes": list((json.loads(txt_d) if txt_d.strip() else {}).get("data") or []),
        }
