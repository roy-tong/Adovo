"""MessageMatchCheck (adovo.message-match/1): storefront stockout, price, promise & compliance gate."""
from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence
from urllib.parse import parse_qs, urlparse

from ..money_parse import decimal_to_minor
from ..schemas import SCHEMA_MESSAGE_MATCH, make_id, utc_now_iso
from ..store import PaceStore
from ..verdicts import aggregate_from_items
from .experiment_ir import bilingual_shingle_set
from .mandate import load_mandate_for_planning

# High-risk ad platform policy triggers (Meta Personal Attributes / guaranteed cures / deceptive scarcity)
POLICY_VIOLATION_PATTERNS = (
    (re.compile(r"\b(?:are you suffering from|do you suffer from|cure your)\b", re.I), "personal_attribute_or_medical_claim"),
    (re.compile(r"\b(?:100%\s+guaranteed|instant\s+miracle|zero\s+risk\s+profit)\b", re.I), "unverifiable_absolute_guarantee"),
    (re.compile(r"(?:根治|包治|100%有效|绝对无风险|稳赚不赔)"), "banned_absolute_claim_zh"),
)

_JSONLD_RE = re.compile(r'<script[^>]*type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', re.I | re.S)
_H1_RE = re.compile(r"<h1[^>]*>(.*?)</h1>", re.I | re.S)
_TAG_STRIP_RE = re.compile(r"<[^>]+>")
_NUM_CLAIM_RE = re.compile(r"\b\d+(?:\.\d+)?%|\b\d+(?:\.\d+)?x\b", re.I)


def _strip_tags(html: str) -> str:
    return _TAG_STRIP_RE.sub(" ", html or "").strip()


def _parse_storefront_product_facts(html: str) -> Dict[str, Any]:
    """Extract SKU availability, price_minor, currency, and H1 hero text from storefront HTML / JSON-LD."""
    h1_matches = [_strip_tags(m) for m in _H1_RE.findall(html or "")]
    facts: Dict[str, Any] = {
        "h1_texts": [t for t in h1_matches if t],
        "in_stock": None,
        "price_minor": None,
        "currency": None,
        "sku_availability": {},
    }
    lower_html = (html or "").lower()
    if 'data-availability="out-of-stock"' in lower_html or '"available":false' in lower_html:
        facts["in_stock"] = False

    for block in _JSONLD_RE.findall(html or ""):
        try:
            parsed = json.loads(block.strip())
        except ValueError:
            continue
        items = parsed if isinstance(parsed, list) else [parsed]
        for item in items:
            if not isinstance(item, dict):
                continue
            offers = item.get("offers")
            offer_list = offers if isinstance(offers, list) else ([offers] if isinstance(offers, dict) else [])
            for off in offer_list:
                if not isinstance(off, dict):
                    continue
                avail = str(off.get("availability") or "")
                sku = str(off.get("sku") or item.get("sku") or "").strip()
                is_avail = ("instock" in avail.lower()) and ("outofstock" not in avail.lower())
                if sku:
                    facts["sku_availability"][sku] = is_avail
                if facts["in_stock"] is None:
                    facts["in_stock"] = is_avail
                elif not is_avail and not sku:
                    facts["in_stock"] = False
                if off.get("price") is not None and facts["price_minor"] is None:
                    try:
                        facts["price_minor"] = decimal_to_minor(str(off["price"]))
                    except ValueError:
                        pass
                if off.get("priceCurrency") and facts["currency"] is None:
                    facts["currency"] = str(off["priceCurrency"]).strip().upper()
    return facts


def check_experiment_message_match(
    store: PaceStore,
    *,
    plan_id: str,
    page_snapshots: Mapping[str, Mapping[str, Any]],
    mandate_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Deterministically verify ad arms against independent storefront PDP/Lander snapshots."""
    mandate = load_mandate_for_planning(store, mandate_id)
    plan = store.load_artifact("plans", plan_id)
    projection = store.load_artifact("projections", plan["projection_id"])
    angle_by_pain = {a["pain_node_id"]: a for a in projection["angles"]}
    banned_phrases = [b.lower() for b in mandate.get("banned_claims", [])]

    arm_reports: List[Dict[str, Any]] = []
    all_findings: List[Dict[str, Any]] = []

    for arm in plan["arms"]:
        arm_id = arm["arm_id"]
        angle = angle_by_pain[arm["pain_node_id"]]
        snap = page_snapshots.get(arm_id) or page_snapshots.get(arm["landing_url"]) or {}
        http_status = int(snap.get("http_status") or 0)
        html = str(snap.get("html") or "")
        final_url = str(snap.get("final_url") or arm["tagged_url"])
        arm_findings: List[Dict[str, Any]] = []

        # 1. HTTP availability & UTM survival
        if http_status != 200 or not html.strip():
            arm_findings.append(
                {
                    "id": "MM-HTTP-%s" % arm_id,
                    "severity": "blocker",
                    "verdict": "BLOCKED",
                    "summary": "Landing page returned HTTP %d or empty HTML." % http_status,
                }
            )
        parsed_q = parse_qs(urlparse(final_url).query)
        if parsed_q.get("utm_content", [""])[0] != arm["utm_content"]:
            arm_findings.append(
                {
                    "id": "MM-UTM-LOST-%s" % arm_id,
                    "severity": "blocker",
                    "verdict": "BLOCKED",
                    "summary": "Landing page final URL dropped or altered canonical utm_content.",
                }
            )

        # 2. Storefront SKU Stockout & Offer Price Match
        facts = _parse_storefront_product_facts(html)
        sku_id = arm.get("sku_id") or ""
        sku_in_stock = facts["sku_availability"].get(sku_id, facts["in_stock"]) if sku_id else facts["in_stock"]
        if sku_in_stock is False:
            arm_findings.append(
                {
                    "id": "MM-STOCKOUT-%s" % arm_id,
                    "severity": "blocker",
                    "verdict": "BLOCKED",
                    "sku_id": sku_id,
                    "summary": "Advertised storefront SKU (%s) is OutOfStock; staging blocked to prevent dead spend." % (sku_id or "default"),
                }
            )

        if arm.get("offer_price_minor") is not None and facts["price_minor"] is not None:
            if int(arm["offer_price_minor"]) != int(facts["price_minor"]):
                arm_findings.append(
                    {
                        "id": "MM-PRICE-MISMATCH-%s" % arm_id,
                        "severity": "error",
                        "verdict": "FAIL",
                        "ad_price_minor": arm["offer_price_minor"],
                        "page_price_minor": facts["price_minor"],
                        "summary": "Ad offer price (%d) does not match storefront PDP price (%d)." % (arm["offer_price_minor"], facts["price_minor"]),
                    }
                )

        # 3. Ad Policy Compliance & Evidence-Backed Numeric Claims
        combined_ad_text = "%s %s %s" % (arm["hook_headline"], arm["first_3s_script"], arm["primary_copy"])
        for regex, rule_code in POLICY_VIOLATION_PATTERNS:
            if regex.search(combined_ad_text):
                arm_findings.append(
                    {
                        "id": "MM-POLICY-%s-%s" % (arm_id, rule_code),
                        "severity": "blocker",
                        "verdict": "BLOCKED",
                        "summary": "Ad copy triggered platform ban rule (%s)." % rule_code,
                    }
                )
        for phrase in banned_phrases:
            if phrase and phrase in combined_ad_text.lower():
                arm_findings.append(
                    {
                        "id": "MM-MANDATE-BAN-%s" % arm_id,
                        "severity": "blocker",
                        "verdict": "BLOCKED",
                        "summary": "Ad copy contains Mandate-banned claim %r." % phrase,
                    }
                )

        backed_corpus = " ".join(angle.get("backed_claims") or []) + " " + angle.get("pain_statement", "")
        for num_claim in _NUM_CLAIM_RE.findall(combined_ad_text):
            if num_claim.lower() not in backed_corpus.lower():
                arm_findings.append(
                    {
                        "id": "MM-UNPROVEN-NUMBER-%s-%s" % (arm_id, num_claim),
                        "severity": "blocker",
                        "verdict": "BLOCKED",
                        "summary": "Numeric claim %r in ad copy is not backed by Askovo evidence pool." % num_claim,
                    }
                )

        # 4. First-Screen Hero Promise Alignment
        hero_text = " ".join(facts["h1_texts"]) or _strip_tags(html)[:400]
        pain_tokens = bilingual_shingle_set("%s %s" % (angle["pain_statement"], angle["desired_outcome"]))
        hero_tokens = bilingual_shingle_set(hero_text)
        overlap = len(pain_tokens & hero_tokens)
        if html.strip() and pain_tokens and overlap == 0:
            arm_findings.append(
                {
                    "id": "MM-HERO-DISCONNECT-%s" % arm_id,
                    "severity": "error",
                    "verdict": "FAIL",
                    "summary": "Storefront H1/Hero copy fails to address the pain/outcome promised by arm %s." % arm_id,
                    "remediation_brief": "Rewrite PDP/Lander H1 to directly answer pain_node_id=%s (%s)." % (arm["pain_node_id"], angle["desired_outcome"]),
                }
            )

        arm_verdict = aggregate_from_items(arm_findings)
        arm_reports.append(
            {
                "arm_id": arm_id,
                "pain_node_id": arm["pain_node_id"],
                "verdict": arm_verdict,
                "storefront_facts": facts,
                "findings": arm_findings,
            }
        )
        all_findings.extend(arm_findings)

    overall_verdict = aggregate_from_items(all_findings)
    match_id = make_id("mm")
    report = {
        "schema": SCHEMA_MESSAGE_MATCH,
        "match_id": match_id,
        "plan_id": plan_id,
        "plan_sha256": plan["plan_sha256"],
        "verdict": overall_verdict,
        "arms": arm_reports,
        "created_at": utc_now_iso(),
    }
    store.save_artifact("matches", match_id, report)
    if overall_verdict in ("FAIL", "BLOCKED"):
        store.update_state(lifecycle="match_blocked")
    store.append_event("message_match.checked", {"match_id": match_id, "plan_id": plan_id, "verdict": overall_verdict})
    return report
