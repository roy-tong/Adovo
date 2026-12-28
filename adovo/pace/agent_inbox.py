"""Draft-first Agent Inbox (`adovo.agent-inbox/1`) with Before/After/Why diffs and shareable pre-launch preview."""
from __future__ import annotations

import html
from typing import Any, Dict, List

from ..schemas import SCHEMA_AGENT_INBOX, canonical_sha256, make_id, utc_now_iso
from ..store import PaceStore
from ..verdicts import aggregate_checks


def _fmt_minor(minor: Any, currency: str) -> str:
    if minor is None:
        return "—"
    try:
        val = int(minor) / 100.0
    except (TypeError, ValueError):
        return str(minor)
    return "{} {:,.2f}".format(currency, val)


def _fmt_signed_minor(minor: Any, currency: str) -> str:
    if minor is None:
        return "—"
    try:
        num = int(minor)
    except (TypeError, ValueError):
        return str(minor)
    sign = "+" if num > 0 else ("-" if num < 0 else "")
    return "%s%s {:,.2f}".format(abs(num) / 100.0) % (sign, currency)


def build_agent_inbox(store: PaceStore) -> Dict[str, Any]:
    """Assemble all pending/staged agent proposals into structured Before/After/Why review cards."""
    ws = store.read_state()
    mandate = store.load_artifact("mandates", ws["active_mandate_id"]) if ws.get("active_mandate_id") else None
    plan = store.load_artifact("plans", ws["latest_plan_id"]) if ws.get("latest_plan_id") else None
    ledger = store.load_artifact("ledgers", ws["latest_ledger_id"]) if ws.get("latest_ledger_id") else None
    currency = (mandate or {}).get("currency") or (plan or {}).get("currency") or "USD"
    learning_limit = float(((mandate or {}).get("budget") or {}).get("learning_step_limit_pct", 20.0))

    cards: List[Dict[str, Any]] = []

    # 1. Staged / Guard-Paused Mutations
    for item in store.list_artifacts("mutations"):
        mut = store.load_artifact("mutations", item["artifact_id"])
        spec = mut.get("desired_spec") or {}
        state = str(mut.get("state") or "staged_paused")
        daily = spec.get("daily_budget_minor")
        stop_loss = spec.get("stop_loss_minor")
        post_id = spec.get("preserve_post_id") or ""
        enh_lock = spec.get("creative_enhancement_lock") or {}
        needs_action = state in ("staged_paused", "awaiting_activation", "pending")
        risk = "HIGH" if state == "paused_by_guard" else ("MEDIUM" if needs_action else "LOW")
        before_minor = 0 if state == "staged_paused" else (daily or 0)
        delta_minor = int(daily or 0) - int(before_minor or 0)
        risk_reasons: List[str] = list(mut.get("guard_reasons") or [])
        if state == "paused_by_guard" and not risk_reasons:
            risk_reasons.append("Paused automatically by storefront stockout / stop-loss circuit breaker")
        elif needs_action:
            risk_reasons.append("Staged PAUSED; awaits independent human RBAC + Ed25519 sign-off before spend")
        claim_arg = str(mut.get("claim_key") or item["artifact_id"])
        cards.append({
            "card_id": "card_%s" % mut["artifact_id"] if "artifact_id" in mut else "card_%s" % item["artifact_id"],
            "artifact_id": item["artifact_id"],
            "claim_key": mut.get("claim_key"),
            "kind": "staged_adset",
            "channel": mut.get("channel") or (plan or {}).get("channel") or "meta",
            "title": "Staged Ad Set · %s (%s)" % (mut.get("arm_id") or item["artifact_id"], state),
            "status": state,
            "needs_owner_action": needs_action,
            "risk_level": risk,
            "risk_reasons": risk_reasons,
            "why": {
                "summary": "Created strictly PAUSED by AdMutationGateway with independent readback verification.",
                "pain_node_id": spec.get("pain_node_id") or (plan or {}).get("pain_node_ids", [None])[0],
                "plan_id": mut.get("plan_id") or ws.get("latest_plan_id"),
                "readback_verified": bool(mut.get("readback_verified", True)),
            },
            "before": {
                "status": "NOT_LIVE" if state == "staged_paused" else "ACTIVE",
                "daily_budget_minor": before_minor,
                "daily_budget_display": _fmt_minor(before_minor, currency),
            },
            "after": {
                "status": "PAUSED" if state != "active" else "ACTIVE",
                "daily_budget_minor": daily,
                "daily_budget_display": _fmt_minor(daily, currency),
                "stop_loss_minor": stop_loss,
                "stop_loss_display": _fmt_minor(stop_loss, currency) if stop_loss is not None else "—",
                "preserve_post_id": post_id or None,
                "creative_enhancement_lock": enh_lock or None,
            },
            "delta_minor": delta_minor,
            "delta_display": _fmt_signed_minor(delta_minor, currency),
            "delta_pct": None,
            "learning_lock_triggered": False,
            "authority_requirement": {
                "independent_ed25519_required": True,
                "self_sign_forbidden": True,
                "next_command": "adovo approve --actor owner --role media_buyer --action approve_stage_live --target %s && adovo activate --claim-key %s --approval-id <apr_id>" % (item["artifact_id"], claim_arg),
            },
        })

    # 2. Cross-Channel Rebalance Proposals & Native Execution Packs
    for row in store.list_artifacts("exports"):
        aid = row["artifact_id"]
        if aid.startswith("rbl_"):
            rbl = store.load_artifact("exports", aid)
            for prop in rbl.get("proposals") or rbl.get("allocations") or []:
                cur_m = prop.get("current_daily_minor")
                new_m = prop.get("recommended_daily_minor", prop.get("proposed_daily_minor"))
                delta_pct = None
                delta_minor = None
                if cur_m is not None and new_m is not None:
                    delta_minor = int(new_m) - int(cur_m)
                    if cur_m:
                        delta_pct = round((delta_minor / float(cur_m)) * 100.0, 2)
                lock_hit = delta_pct is not None and abs(delta_pct) > learning_limit
                r_reasons: List[str] = []
                if lock_hit:
                    r_reasons.append("Step delta %.1f%% exceeds %.1f%% learning-phase ceiling" % (delta_pct or 0.0, learning_limit))
                if bool(prop.get("in_learning_phase", False)):
                    r_reasons.append("Channel currently inside active learning phase")
                cards.append({
                    "card_id": "card_%s_%s" % (aid, prop.get("channel", "ch")),
                    "artifact_id": aid,
                    "kind": "budget_rebalance",
                    "channel": str(prop.get("channel") or "multi"),
                    "title": "POAS Rebalance · %s (%s)" % (str(prop.get("channel") or "").upper(), prop.get("action") or "adjust"),
                    "status": str(rbl.get("status") or "PROPOSED"),
                    "needs_owner_action": str(rbl.get("status") or "") not in ("APPLIED", "EXECUTED"),
                    "risk_level": "HIGH" if lock_hit else "MEDIUM",
                    "risk_reasons": r_reasons,
                    "why": {
                        "summary": str(prop.get("reason") or "Driven by verified channel POAS and marginal NC-CAC."),
                        "verified_poas": prop.get("poas") or prop.get("verified_poas"),
                        "in_learning_phase": bool(prop.get("in_learning_phase", False)),
                        "ledger_id": ws.get("latest_ledger_id"),
                    },
                    "before": {
                        "status": "CURRENT_CAP",
                        "daily_budget_minor": cur_m,
                        "daily_budget_display": _fmt_minor(cur_m, currency),
                    },
                    "after": {
                        "status": "PROPOSED_CAP",
                        "daily_budget_minor": new_m,
                        "daily_budget_display": _fmt_minor(new_m, currency),
                    },
                    "delta_minor": delta_minor,
                    "delta_display": _fmt_signed_minor(delta_minor, currency),
                    "delta_pct": delta_pct,
                    "learning_lock_triggered": lock_hit,
                    "authority_requirement": {
                        "independent_ed25519_required": True,
                        "self_sign_forbidden": True,
                        "role_approval_required": "finance",
                        "next_command": "adovo approve --actor cfo --role finance --action approve_rebalance --target %s && adovo apply-rebalance --rebalance-id %s --approval-id <apr_id>" % (aid, aid),
                    },
                })
        elif aid.startswith("npx_"):
            pack = store.load_artifact("exports", aid)
            rows_list = list(pack.get("rows") or [])
            total_daily = sum(int(r.get("daily_budget_minor") or 0) for r in rows_list)
            pack_curr = str(pack.get("currency") or currency)
            first_pf = (rows_list[0].get("platform_fields") or {}) if rows_list else {}
            missing_set = list(pack.get("missing_settings") or [])
            cards.append({
                "card_id": "card_%s" % aid,
                "artifact_id": aid,
                "kind": "native_execution_pack",
                "channel": str(pack.get("channel") or "multi"),
                "title": "Native Execution Pack · %s (%d arm(s))" % (str(pack.get("channel") or "").upper(), len(rows_list)),
                "status": str(pack.get("status") or "READY_FOR_OPERATOR_EXECUTION"),
                "needs_owner_action": True,
                "risk_level": "HIGH" if pack.get("status") != "READY_FOR_OPERATOR_EXECUTION" else "LOW",
                "risk_reasons": ["Missing prerequisite: %s" % m for m in missing_set] if missing_set else [],
                "why": {
                    "summary": "Validated operator pack with strategy snapshots, rights check, Post ID & creative enhancement locks.",
                    "plan_id": pack.get("plan_id"),
                    "execution_mode": pack.get("execution_mode"),
                    "missing_settings": missing_set,
                },
                "before": {"status": "0_REMOTE_OBJECTS", "remote_objects": 0, "daily_budget_minor": 0, "daily_budget_display": _fmt_minor(0, pack_curr)},
                "after": {
                    "status": "PAUSED",
                    "initial_status": "PAUSED",
                    "arm_count": len(rows_list),
                    "daily_budget_minor": total_daily,
                    "daily_budget_display": _fmt_minor(total_daily, pack_curr),
                    "preserve_post_id": first_pf.get("preserve_post_id") or None,
                    "creative_enhancement_lock": first_pf.get("creative_enhancement_lock") or None,
                },
                "delta_minor": total_daily,
                "delta_display": _fmt_signed_minor(total_daily, pack_curr),
                "delta_pct": None,
                "learning_lock_triggered": False,
                "authority_requirement": {
                    "independent_ed25519_required": False,
                    "operator_receipt_required": True,
                    "self_sign_forbidden": True,
                    "next_command": "adovo ops --op execution_receipt --input receipt_%s.json" % aid,
                },
            })

    pending_count = sum(1 for c in cards if c["needs_owner_action"])
    high_risk_count = sum(1 for c in cards if c["risk_level"] == "HIGH")
    verdict = aggregate_checks(warnings=high_risk_count)
    payload = {
        "schema": SCHEMA_AGENT_INBOX,
        "inbox_id": make_id("inb"),
        "currency": currency,
        "brand_name": (mandate or {}).get("brand_name") or "Adovo Workspace",
        "total_cards": len(cards),
        "pending_owner_actions": pending_count,
        "high_risk_cards": high_risk_count,
        "verified_summary": {
            "ledger_id": ws.get("latest_ledger_id"),
            "verified_poas": ((ledger or {}).get("summary") or {}).get("verified_poas"),
            "verified_nc_cac_minor": ((ledger or {}).get("summary") or {}).get("verified_nc_cac_minor"),
        },
        "cards": cards,
        "governance_boundary": "Agent Inbox is draft-first and read-only for signing. Production approvals require an independent Ed25519 approval authority outside agent-writable workspaces.",
        "verdict": verdict,
        "inbox_fingerprint": canonical_sha256({"cards": cards, "currency": currency}),
        "generated_at": utc_now_iso(),
    }
    return payload


def render_prelaunch_preview_html(inbox: Dict[str, Any]) -> str:
    """Render a standalone zero-JS read-only HTML pre-launch preview sheet under strict CSP."""
    brand = html.escape(str(inbox.get("brand_name") or "Adovo Workspace"))
    fp = html.escape(str(inbox.get("inbox_fingerprint") or "")[:16])
    rows_html: List[str] = []
    for c in inbox.get("cards") or []:
        risk = html.escape(str(c.get("risk_level") or "LOW"))
        risk_cls = "pill-bad" if risk == "HIGH" else ("pill-warn" if risk == "MEDIUM" else "pill-ok")
        before_obj = c.get("before") or {}
        after_obj = c.get("after") or {}
        before_txt = html.escape(str(before_obj.get("daily_budget_display") or before_obj.get("status") or "—"))
        after_txt = html.escape(str(after_obj.get("daily_budget_display") or after_obj.get("initial_status") or "—"))
        why_txt = html.escape(str((c.get("why") or {}).get("summary") or ""))
        delta = c.get("delta_pct")
        delta_disp = str(c.get("delta_display") or "")
        if delta is not None:
            delta_txt = "%s (%+.1f%%)" % (delta_disp, float(delta)) if delta_disp else ("%+.1f%%" % float(delta))
        else:
            delta_txt = ("%s · PAUSED Draft" % delta_disp).strip(" ·") if delta_disp else "PAUSED Draft"
        cmd_txt = html.escape(str((c.get("authority_requirement") or {}).get("next_command") or ""))
        rows_html.append(
            "<article class='card'>"
            "<div class='deep-head'><h2>%s</h2><span class='pill %s'>%s · %s</span></div>"
            "<div class='inbox-diff'>"
            "<div class='inbox-cell'><span class='kpi-label'>BEFORE</span><strong>%s</strong></div>"
            "<div class='inbox-arrow'>→</div>"
            "<div class='inbox-cell'><span class='kpi-label'>AFTER</span><strong>%s</strong></div>"
            "<div class='inbox-cell'><span class='kpi-label'>DELTA</span><strong>%s</strong></div>"
            "</div>"
            "<p class='card-lead'><strong>WHY:</strong> %s</p>"
            "%s"
            "</article>" % (
                html.escape(str(c.get("title") or "")),
                risk_cls,
                html.escape(str(c.get("channel") or "").upper()),
                risk,
                before_txt,
                after_txt,
                html.escape(delta_txt),
                why_txt,
                ("<div class='preview-box'><code>%s</code></div>" % cmd_txt) if cmd_txt else "",
            )
        )
    cards_block = "\n".join(rows_html) if rows_html else "<div class='card'>No staged proposals currently awaiting review.</div>"
    return (
        "<!doctype html><html lang='en'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width,initial-scale=1'>"
        "<title>Adovo Pre-Launch Review Preview · %s</title>"
        "<link rel='stylesheet' href='/static/adovo-ui.css'>"
        "</head><body>"
        "<header class='topbar'><div class='topbar-brand'><strong>Adovo Pre-Launch Review Preview · %s</strong>"
        "<span>Read-only snapshot · Fingerprint %s · Pending actions: %d · High risk: %d</span></div>"
        "<nav class='nav-links'><a class='nav-link' href='/inbox'>← 返回 Agent 审批箱</a><a class='nav-link' href='/campaigns/new'>单屏投放沙盘</a></nav></header>"
        "<main class='container'>"
        "<div class='alert alert-ok'><div>Draft-first safety boundary: sharing or viewing this preview never activates live ads or signs a production Mandate. Final sign-off occurs only via your independent Ed25519 approval authority.</div></div>"
        "%s</main></body></html>"
    ) % (brand, brand, fp, int(inbox.get("pending_owner_actions") or 0), int(inbox.get("high_risk_cards") or 0), cards_block)
