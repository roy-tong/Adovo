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
