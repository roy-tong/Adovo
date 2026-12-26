"""Multi-Market & Multi-Currency Storefront Consolidation (adovo.fx-consolidation/1).

Preserves Verovo/Adovo strict currency isolation: native sub-storefront ledgers stay
in their own currencies; consolidated reporting requires an explicit locked FX table.
"""
from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional, Sequence

from ..schemas import (
    SCHEMA_FX_CONSOLIDATION,
    canonical_sha256,
    make_id,
    require_currency,
    require_minor_int,
    utc_now_iso,
)
from ..store import PaceStore
from .rbac_approval import require_role_approval


def consolidate_multi_market_storefronts(
    store: PaceStore,
    *,
    reporting_currency: str,
    fx_rates_to_reporting: Mapping[str, float],
    fx_effective_date: str,
    markets: Sequence[Mapping[str, Any]],
    approval_id: Optional[str] = None,
    require_approval: bool = False,
) -> Dict[str, Any]:
    """Consolidate US/EU/UK/CA/AU independent storefronts under an explicit locked FX table."""
    verified_approval = None
    if require_approval or (approval_id is not None and str(approval_id).strip()):
        verified_approval = require_role_approval(
            store,
            approval_id=str(approval_id or ""),
            expected_action="approve_fx_table",
        )
    rep_curr = require_currency(reporting_currency)
    normalized_fx: Dict[str, float] = {rep_curr: 1.0}
    for k, v in fx_rates_to_reporting.items():
        code = require_currency(k)
        rate = float(v)
        if rate <= 0:
            raise ValueError("FX rate for %s must be > 0" % code)
        normalized_fx[code] = rate

    market_rows: List[Dict[str, Any]] = []
    tot_spend = 0
    tot_net_rev = 0
    tot_profit = 0
    tot_new_cust = 0

    for m in markets:
        market_code = str(m.get("market") or "").strip().upper()
        native_curr = require_currency(m.get("currency"))
        if native_curr not in normalized_fx:
            raise ValueError("missing locked FX rate from %s to %s; raw cross-currency addition refused" % (native_curr, rep_curr))
        rate = normalized_fx[native_curr]

        spend_n = require_minor_int(int(m.get("ad_spend_minor") or 0), "ad_spend_minor")
        rev_n = require_minor_int(int(m.get("net_revenue_minor") or 0), "net_revenue_minor")
        profit_n = require_minor_int(int(m.get("gross_profit_minor") or 0), "gross_profit_minor", allow_negative=True)
        new_cust = int(m.get("verified_new_customers") or 0)

        spend_r = int(round(spend_n * rate))
        rev_r = int(round(rev_n * rate))
        profit_r = int(round(profit_n * rate))

        tot_spend += spend_r
        tot_net_rev += rev_r
        tot_profit += profit_r
        tot_new_cust += new_cust

        market_rows.append(
            {
                "market": market_code,
                "storefront_domain": str(m.get("storefront_domain") or ""),
                "native_currency": native_curr,
                "fx_rate_applied": rate,
                "native": {
                    "ad_spend_minor": spend_n,
                    "net_revenue_minor": rev_n,
                    "gross_profit_minor": profit_n,
                    "verified_new_customers": new_cust,
                    "verified_poas": round(profit_n / float(spend_n), 3) if spend_n > 0 else None,
                    "mer": round(rev_n / float(spend_n), 3) if spend_n > 0 else None,
                },
                "reporting": {
                    "currency": rep_curr,
                    "ad_spend_minor": spend_r,
                    "net_revenue_minor": rev_r,
                    "gross_profit_minor": profit_r,
                },
            }
        )

    consolidation_id = make_id("fxc")
    fx_sha = canonical_sha256({"reporting_currency": rep_curr, "effective_date": fx_effective_date, "rates": normalized_fx})
    doc = {
        "schema": SCHEMA_FX_CONSOLIDATION,
        "consolidation_id": consolidation_id,
        "reporting_currency": rep_curr,
        "fx_effective_date": fx_effective_date,
        "fx_table_sha256": fx_sha,
        "fx_rates_to_reporting": normalized_fx,
        "markets": sorted(market_rows, key=lambda x: x["market"]),
        "consolidated": {
            "total_ad_spend_minor": tot_spend,
            "total_net_revenue_minor": tot_net_rev,
            "total_gross_profit_minor": tot_profit,
            "total_verified_new_customers": tot_new_cust,
            "consolidated_nc_cac_minor": int(round(tot_spend / float(tot_new_cust))) if tot_new_cust > 0 else None,
            "consolidated_poas": round(tot_profit / float(tot_spend), 3) if tot_spend > 0 else None,
            "consolidated_mer": round(tot_net_rev / float(tot_spend), 3) if tot_spend > 0 else None,
        },
        "approval_status": "APPROVED" if verified_approval else "UNAPPROVED_DRAFT",
        "approval_id": verified_approval["approval_id"] if verified_approval else None,
        "created_at": utc_now_iso(),
    }
    store.save_artifact("exports", consolidation_id, doc)
    store.append_event("multi_market.consolidated", {"consolidation_id": consolidation_id, "markets": len(market_rows)})
    return doc


def review_fx_consolidation_ir(doc: Mapping[str, Any], *, backend: Optional[str] = None,
                               binary: Optional[str] = None) -> Dict[str, Any]:
    from .rust_ir import call_ir
    return call_ir("review_fx_consolidation_ir", (doc,), {}, _review_fx_consolidation_ir_python,
                   backend=backend, binary=binary)


def _review_fx_consolidation_ir_python(doc: Mapping[str, Any]) -> Dict[str, Any]:
    """Pure JSON IR review of a locked-FX consolidation document; no I/O."""
    errors: List[str] = []
    if not isinstance(doc, Mapping):
        return {"verdict": "FAIL", "errors": ["doc_not_object"]}
    if doc.get("schema") != SCHEMA_FX_CONSOLIDATION:
        errors.append("schema_mismatch")
    try:
        rep = require_currency(doc.get("reporting_currency"))
    except ValueError:
        rep = ""
        errors.append("invalid_reporting_currency")
    date = doc.get("fx_effective_date")
    if not isinstance(date, str) or not date.strip():
        errors.append("missing_fx_effective_date")
    rates = doc.get("fx_rates_to_reporting")
    if not isinstance(rates, Mapping) or not rates:
        errors.append("fx_rates_missing")
        rates = {}
    else:
        for code, rate in rates.items():
            try:
                require_currency(code)
            except ValueError:
                errors.append("invalid_fx_currency_%s" % code)
            if isinstance(rate, bool) or not isinstance(rate, (int, float)) or rate <= 0:
                errors.append("non_positive_fx_rate_%s" % code)
        if rep and rep in rates and rates[rep] != 1.0:
            errors.append("reporting_currency_rate_not_one")
    expected_sha = canonical_sha256({"reporting_currency": doc.get("reporting_currency"), "effective_date": date, "rates": doc.get("fx_rates_to_reporting")})
    if doc.get("fx_table_sha256") != expected_sha:
        errors.append("fx_table_sha256_mismatch")
    markets = doc.get("markets")
    if not isinstance(markets, list):
        errors.append("markets_not_list")
        markets = []
    for idx, row in enumerate(markets):
        if not isinstance(row, Mapping):
            errors.append("market_%d_not_object" % idx)
            continue
        native_curr = row.get("native_currency")
        if native_curr not in rates:
            errors.append("market_%d_missing_fx_rate" % idx)
            continue
        native = row.get("native") or {}
        reporting = row.get("reporting") or {}
        if not isinstance(native, Mapping) or not isinstance(reporting, Mapping):
            errors.append("market_%d_totals_not_object" % idx)
            continue
        for key in ("ad_spend_minor", "net_revenue_minor"):
            val = native.get(key)
            if isinstance(val, bool) or not isinstance(val, int) or val < 0:
                errors.append("market_%d_invalid_native_%s" % (idx, key))
        if native.get("currency", native_curr) != native_curr or reporting.get("currency") != rep:
            errors.append("market_%d_currency_label_mismatch" % idx)
        for nkey, rkey in (("ad_spend_minor", "ad_spend_minor"), ("net_revenue_minor", "net_revenue_minor"), ("gross_profit_minor", "gross_profit_minor")):
            nval = native.get(nkey)
            rval = reporting.get(rkey)
            if isinstance(nval, int) and not isinstance(nval, bool) and isinstance(rval, int) and not isinstance(rval, bool):
                rate = rates.get(native_curr)
                if isinstance(rate, (int, float)) and not isinstance(rate, bool) and rate > 0 and int(round(nval * rate)) != rval:
                    errors.append("market_%d_reporting_%s_conversion_mismatch" % (idx, rkey))
    return {"verdict": "PASS" if not errors else "FAIL", "errors": sorted(set(errors))}
