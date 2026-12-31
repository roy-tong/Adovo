"""Live Storefront URL & Redirect Probe (adovo.live-probe/1): real HTTP hop tracking, SKU stock & price extraction."""
from __future__ import annotations

import html as html_lib
import json
import re
import time
import urllib.error
import urllib.request
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, urljoin, urlparse

from ..money_parse import decimal_to_minor

from ..pace.message_match import _parse_storefront_product_facts
from ..schemas import SCHEMA_LIVE_PROBE, make_id, utc_now_iso
from ..verdicts import aggregate_from_items

TRACKING_KEYS = ("utm_source", "utm_medium", "utm_campaign", "utm_content", "fbclid", "gclid", "ttclid", "twclid", "gdt_vid", "qz_gdt", "clickid")
_TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.I | re.S)
_TAG_RE = re.compile(r"<[^>]+>")
_WOO_VAR_RE = re.compile(r'data-product_variations=(["\'])(.*?)\1', re.I | re.S)
_SHOPLINE_VAR_RE = re.compile(r'"sku"\s*:\s*"([^"]+)"[^{}]{0,240}?"(?:available|in_stock|stock)"\s*:\s*(true|false|\d+)', re.I)


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[override]
        return None


def _default_http_fetch(url: str, timeout: float = 8.0) -> Tuple[int, Dict[str, str], str, float]:
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise ValueError("only http/https URLs are permitted (got %r)" % parsed.scheme)
    opener = urllib.request.build_opener(_NoRedirectHandler())
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (compatible; AdovoStorefrontProbe/1.0; +https://roy-tong.github.io/ovo/)",
            "Accept": "text/html,application/json;q=0.9,*/*;q=0.8",
        },
    )
    t0 = time.perf_counter()
    try:
        with opener.open(req, timeout=timeout) as resp:
            status = int(resp.getcode() or 200)
            headers = {k.lower(): v for k, v in resp.headers.items()}
            raw = resp.read(524288)
            body = raw.decode("utf-8", errors="replace")
            return status, headers, body, round((time.perf_counter() - t0) * 1000.0, 1)
    except urllib.error.HTTPError as err:
        headers = {k.lower(): v for k, v in (err.headers.items() if err.headers else [])}
        raw = err.read(65536) if hasattr(err, "read") else b""
        body = raw.decode("utf-8", errors="replace")
        return int(err.code), headers, body, round((time.perf_counter() - t0) * 1000.0, 1)


def _detect_storefront_platform(html: str, headers: Dict[str, str]) -> str:
    low = (html or "").lower()
    if "cdn.shopify.com" in low or "shopify.theme" in low or "x-shopid" in headers:
        return "shopify"
    if "shopline" in low or "myshopline" in low:
        return "shopline"
    if "shoplazza" in low or "cdn.shoplazza.com" in low:
        return "shoplazza"
    if "woocommerce" in low or "wp-content/plugins/woocommerce" in low:
        return "woocommerce"
    return "custom"


def _try_fetch_shopify_variants(
    final_url: str,
    fetcher: Callable[[str, float], Tuple[int, Dict[str, str], str, float]],
    timeout: float,
) -> List[Dict[str, Any]]:
    parsed = urlparse(final_url)
    if "/products/" not in parsed.path:
        return []
    clean_path = parsed.path.rstrip("/")
    if not clean_path.endswith(".json"):
        json_url = "%s://%s%s.json" % (parsed.scheme, parsed.netloc, clean_path)
    else:
        json_url = "%s://%s%s" % (parsed.scheme, parsed.netloc, clean_path)
    try:
        status, _hdrs, body, _ms = fetcher(json_url, timeout)
        if status != 200:
            return []
        payload = json.loads(body)
        prod = payload.get("product") if isinstance(payload, dict) else None
        if not isinstance(prod, dict):
            return []
        variants: List[Dict[str, Any]] = []
        for var in prod.get("variants") or []:
            if not isinstance(var, dict):
                continue
            price_str = str(var.get("price") or "0").replace(",", "")
            try:
                price_minor = decimal_to_minor(price_str)
            except ValueError:
                price_minor = None
            inv_qty = var.get("inventory_quantity")
            available = var.get("available")
            if available is None and inv_qty is not None:
                available = int(inv_qty) > 0
            variants.append(
                {
                    "sku": str(var.get("sku") or var.get("id") or ""),
                    "title": str(var.get("title") or ""),
                    "price_minor": price_minor,
                    "available": available,
                    "inventory_quantity": inv_qty,
                }
            )
        return variants
    except Exception:
        return []


def _extract_embedded_variants(html: str, platform: str) -> List[Dict[str, Any]]:
    """Extract SKU availability & prices from WooCommerce, Shopline, or Shoplazza inline JSON blobs."""
    variants: List[Dict[str, Any]] = []
    if not html:
        return variants
    if platform == "woocommerce":
        m = _WOO_VAR_RE.search(html)
        if m:
            try:
                raw_list = json.loads(html_lib.unescape(m.group(2)))
                for item in raw_list if isinstance(raw_list, list) else []:
                    if not isinstance(item, dict):
                        continue
                    price = item.get("display_price")
                    variants.append(
                        {
                            "sku": str(item.get("sku") or item.get("variation_id") or ""),
                            "title": str(item.get("variation_description") or ""),
                            "price_minor": decimal_to_minor(price) if price is not None else None,
                            "available": bool(item.get("is_in_stock", True)),
                            "inventory_quantity": item.get("max_qty"),
                        }
                    )
            except Exception:
                pass
    if not variants and platform in ("shopline", "shoplazza", "custom"):
        seen = set()
        for sku, raw_avail in _SHOPLINE_VAR_RE.findall(html):
            if sku in seen:
                continue
            seen.add(sku)
            avail = raw_avail.lower() == "true" if raw_avail.lower() in ("true", "false") else (int(raw_avail) > 0)
            variants.append({"sku": sku, "title": "", "price_minor": None, "available": avail, "inventory_quantity": None})
    return variants


def probe_storefront_url(
    url: str,
    *,
    max_hops: int = 6,
    timeout: float = 8.0,
    fetcher: Optional[Callable[[str, float], Tuple[int, Dict[str, str], str, float]]] = None,
    store: Any = None,
) -> Dict[str, Any]:
    """Trace live HTTP redirects, verify UTM/Click-ID survival, extract SKU stock/price & optionally persist to PaceStore."""
    fn = fetcher or _default_http_fetch
    entry_url = url.strip()
    entry_params = parse_qs(urlparse(entry_url).query)
    present_entry_keys = [k for k in TRACKING_KEYS if k in entry_params]

    current_url = entry_url
    hops: List[Dict[str, Any]] = []
    final_status = 0
    final_headers: Dict[str, str] = {}
    final_html = ""
    total_latency_ms = 0.0
    error_message = ""

    for _ in range(max_hops):
        try:
            status, headers, body, latency_ms = fn(current_url, timeout)
        except Exception as exc:
            error_message = str(exc)
            break
        total_latency_ms += latency_ms
        hops.append({"url": current_url, "status": status, "latency_ms": latency_ms})
        final_status = status
        final_headers = headers
        final_html = body
        if status in (301, 302, 303, 307, 308) and headers.get("location"):
            current_url = urljoin(current_url, headers["location"])
            continue
        break

    final_params = parse_qs(urlparse(current_url).query)
    dropped_params = [k for k in present_entry_keys if k not in final_params]
    platform = _detect_storefront_platform(final_html, final_headers)
    facts = _parse_storefront_product_facts(final_html)
    variants = (
        _try_fetch_shopify_variants(current_url, fn, timeout)
        if platform == "shopify" and final_status == 200
        else _extract_embedded_variants(final_html, platform)
    )
    for var in variants:
        if var["sku"] and var["available"] is not None:
            facts["sku_availability"][var["sku"]] = bool(var["available"])

    title_match = _TITLE_RE.search(final_html or "")
    page_title = _TAG_RE.sub(" ", title_match.group(1)).strip() if title_match else ""

    findings: List[Dict[str, Any]] = []
    if error_message or final_status == 0:
        findings.append(
            {"id": "PROBE-NETWORK-ERR", "severity": "blocker", "verdict": "BLOCKED", "summary": "Could not reach storefront URL: %s" % (error_message or "unknown")}
        )
    elif final_status >= 400:
        findings.append(
            {"id": "PROBE-HTTP-ERR", "severity": "blocker", "verdict": "BLOCKED", "summary": "Storefront returned HTTP %d." % final_status}
        )
    if dropped_params:
        findings.append(
            {
                "id": "PROBE-PARAM-STRIPPED",
                "severity": "error",
                "verdict": "FAIL",
                "dropped_params": dropped_params,
                "summary": "Redirect chain stripped tracking parameters: %s" % ", ".join(dropped_params),
            }
        )
    out_of_stock_skus = [sku for sku, ok in facts["sku_availability"].items() if ok is False]
    if facts["in_stock"] is False or out_of_stock_skus:
        findings.append(
            {
                "id": "PROBE-SKU-OUT-OF-STOCK",
                "severity": "blocker",
                "verdict": "BLOCKED",
                "out_of_stock_skus": out_of_stock_skus,
                "summary": "Storefront product or variants are OutOfStock (%s)." % (", ".join(out_of_stock_skus) or "primary"),
            }
        )
    if total_latency_ms > 2500.0:
        findings.append(
            {
                "id": "PROBE-SLOW-TTFB",
                "severity": "warning",
                "verdict": "PASS_WITH_GAP",
                "latency_ms": round(total_latency_ms, 1),
                "summary": "Landing page response time %.0fms exceeds 2500ms mobile paid-traffic threshold." % total_latency_ms,
            }
        )

    verdict = aggregate_from_items(findings)
    result = {
        "schema": SCHEMA_LIVE_PROBE,
        "probe_id": make_id("prb"),
        "entry_url": entry_url,
        "final_url": current_url,
        "http_status": final_status,
        "storefront_platform": platform,
        "page_title": page_title,
        "total_latency_ms": round(total_latency_ms, 1),
        "hop_count": len(hops),
        "hops": hops,
        "entry_tracking_params": present_entry_keys,
        "dropped_tracking_params": dropped_params,
        "storefront_facts": facts,
        "shopify_variants": variants,
        "findings": findings,
        "verdict": verdict,
        "html_snapshot": final_html[:120000],
        "probed_at": utc_now_iso(),
    }
    if store is not None:
        persisted = {k: v for k, v in result.items() if k != "html_snapshot"}
        store.save_artifact("audits", result["probe_id"], persisted)
        store.append_event(
            "storefront.probed",
            {
                "probe_id": result["probe_id"],
                "final_url": current_url,
                "platform": platform,
                "http_status": final_status,
                "verdict": verdict,
                "dropped_count": len(dropped_params),
            },
        )
    return result
