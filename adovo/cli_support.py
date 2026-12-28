"""CLI parser extensions, independent approval endpoints and structured error output (F-CLI-01/F-AUTH-02)."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

from .pace.approval_authority import (
    ApprovalAuthority, enroll_authority_in_trust_store, make_authority_broker_server, trust_store_path,
)
from .pace.creative_intelligence import CreativeDnaInputError
from .pace.mandate import (
    attach_independent_approval,
    create_draft_mandate,
    issue_signoff_token,
    load_mandate_for_planning,
    mandate_has_verified_receipt,
    sign_mandate_cli_only,
    submit_mandate_approval_request,
)
from .pace.proof_exporter import ProofExportError
from .pace.agent_inbox import build_agent_inbox, render_prelaunch_preview_html
from .pace.outreach_composer import OUTREACH_TEMPLATES, compose_audit_outreach, list_outreach_templates
from .pace.pacing import PACING_SHAPES, build_pacing_plan
from .pace.profit_signals import LOSS_POLICIES, export_profit_bidding_signals
from .pace.readiness_audit import AUDIT_PRESETS, list_readiness_presets, run_async_deep_review, run_readiness_audit
from .skill_assets import install_skill, skill_status

PLG_COMMANDS = ("checkup", "pacing", "inbox", "export-profit-signals")

EXIT_OK = 0
EXIT_BUSINESS_REJECTED = 1
EXIT_INVALID_ARGUMENT = 2
EXIT_INTERNAL_ERROR = 3


class CliUsageError(ValueError):
    """Argument parser error mapped to exit code 2 and a single JSON object."""


class AdovoArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        raise CliUsageError(message)


def register_mandate_parsers(sub: argparse._SubParsersAction) -> None:
    p_mandate = sub.add_parser("mandate", help="Draft Mandate or submit/track independent human approval requests")
    m_sub = p_mandate.add_subparsers(dest="mandate_op", required=True)
    m_sub.add_parser("draft").add_argument("--spec", required=True)
    m_tok = m_sub.add_parser("token")
    m_tok.add_argument("--mandate-id", required=True)
    m_tok.add_argument("--authority-home", default="")
    m_tok.add_argument("--task-id", default="")
    m_req = m_sub.add_parser("request")
    m_req.add_argument("--mandate-id", required=True)
    m_req.add_argument("--authority-home", default="")
    m_req.add_argument("--authority-url", default="")
    m_req.add_argument("--task-id", default="")
    m_req.add_argument("--scope", default="", help="Comma-separated allowed action scope")
    m_req.add_argument("--plan-sha256", default="")
    m_sign = m_sub.add_parser("sign", help="Attach an authority-issued receipt via --receipt-file; local self-sign is disabled")
    m_sign.add_argument("--mandate-id", required=True)
    m_sign.add_argument("--by", default="")
    m_sign.add_argument("--token", default="")
    m_sign.add_argument("--confirm", default="")
    m_sign.add_argument("--receipt-file", default="")
    m_att = m_sub.add_parser("attach")
    m_att.add_argument("--mandate-id", required=True)
    m_att.add_argument("--receipt-file", required=True)
    m_st = m_sub.add_parser("status")
    m_st.add_argument("--mandate-id", default="")


def register_support_parsers(sub: argparse._SubParsersAction) -> None:
    p_auth = sub.add_parser("approval-authority", help="Operator-side independent approval endpoint (requires authority credential)")
    a_sub = p_auth.add_subparsers(dest="authority_op", required=True)
    a_init = a_sub.add_parser("init")
    a_init.add_argument("--home", required=True)
    a_init.add_argument("--realm", choices=("production", "synthetic_test"), default="production")
    a_init.add_argument("--enroll", action="store_true", help="Also enroll public key in user trust store")
    a_enr = a_sub.add_parser("enroll")
    a_enr.add_argument("--home", required=True)
    a_enr.add_argument("--trust-store", default="")
    a_enr.add_argument("--broker-url", default="")
    a_srv = a_sub.add_parser("serve", help="Serve request/verify operations; approval remains local to the authority owner")
    a_srv.add_argument("--home", required=True)
    a_srv.add_argument("--host", default="127.0.0.1")
    a_srv.add_argument("--port", type=int, default=0)
    a_ls = a_sub.add_parser("list")
    a_ls.add_argument("--home", required=True)
    a_ls.add_argument("--status", default="")

    for op_name in ("approve", "reject"):
        p_op = a_sub.add_parser(op_name)
        p_op.add_argument("--home", required=True)
        p_op.add_argument("--request-id", required=True)
        p_op.add_argument("--approver-token", default="")
        p_op.add_argument("--token-file", default="")
        p_op.add_argument("--reason", default="")
        if op_name == "approve":
            p_op.add_argument("--ttl-seconds", type=int, default=3600)
            p_op.add_argument("--max-uses", type=int, default=0)
            p_op.add_argument("--scope", default="")
    a_rev = a_sub.add_parser("revoke")
    a_rev.add_argument("--home", required=True)
    a_rev.add_argument("--receipt-id", required=True)
    a_rev.add_argument("--approver-token", default="")
    a_rev.add_argument("--token-file", default="")
    a_rev.add_argument("--reason", default="")

    p_skill = sub.add_parser("skill", help="Locate or explicitly install the bundled Adovo Skill (never auto-writes host config)")
    sk_sub = p_skill.add_subparsers(dest="skill_op", required=True)
    sk_sub.add_parser("path")
    sk_inst = sk_sub.add_parser("install")
    sk_inst.add_argument("--target", required=True)


def register_plg_parsers(sub: argparse._SubParsersAction) -> None:
    p_chk = sub.add_parser("checkup", help="Zero-login 8-check readiness audit (5 presets or live URL) + optional Audit-First outreach draft")
    p_chk.add_argument("--preset", choices=tuple(AUDIT_PRESETS), default="")
    p_chk.add_argument("--url", default="")
    p_chk.add_argument("--channel", default="meta")
    p_chk.add_argument("--currency", default="USD")
    p_chk.add_argument("--list-presets", action="store_true")
    p_chk.add_argument("--outreach", choices=("", *tuple(OUTREACH_TEMPLATES)), default="")
    p_chk.add_argument("--prospect", default="品牌增长负责人")
    p_chk.add_argument("--deep-review", action="store_true")

    p_pac = sub.add_parser("pacing", help="Exact-integer Hamilton 1-90 day budget pacing schedule with anti-fragmentation rollover")
    p_pac.add_argument("--budget-minor", type=int, required=True)
    p_pac.add_argument("--currency", default="USD")
    p_pac.add_argument("--days", type=int, default=14)
    p_pac.add_argument("--shape", choices=PACING_SHAPES, default="ramp")
    p_pac.add_argument("--primary-channel", default="meta")
    p_pac.add_argument("--secondary-channel", default="")
    p_pac.add_argument("--secondary-share-pct", type=float, default=0.0)
    p_pac.add_argument("--target-cac-minor", type=int, default=None)
    p_pac.add_argument("--readiness-score", type=int, default=None)

    p_inb = sub.add_parser("inbox", help="Assemble Draft-First Agent Inbox (Before/After/Delta/Why cards) and optional read-only preview HTML")
    p_inb.add_argument("--preview-out", default="", help="Write standalone strict-CSP read-only HTML preview sheet")

    p_prf = sub.add_parser("export-profit-signals", help="Export matured per-order verified gross profit for Meta CAPI & Google Offline Profit Bidding")
    p_prf.add_argument("--orders", required=True, help="JSON file containing storefront_orders array (or object with storefront_orders)")
    p_prf.add_argument("--as-of", default="")
    p_prf.add_argument("--loss-policy", choices=LOSS_POLICIES, default="clamp_zero")
    p_prf.add_argument("--conversion-name", default="Adovo_Verified_Gross_Profit")
    p_prf.add_argument("--csv-out", default="", help="Optional path to write Google Ads Offline Profit CSV")


def _emit(payload: Dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
    sys.stdout.flush()


def _read_json_file(path_str: str) -> Dict[str, Any]:
    return json.loads(Path(path_str).expanduser().read_text(encoding="utf-8"))


def _approver_token_from_args(args: argparse.Namespace) -> str:
    token = str(getattr(args, "approver_token", "") or "").strip()
    if token:
        return token
    token_file = str(getattr(args, "token_file", "") or "").strip()
    if token_file:
        return Path(token_file).expanduser().read_text(encoding="utf-8").strip()
    raise PermissionError("independent approver credential required: pass --approver-token or --token-file from protected authority storage")


def handle_approval_authority_cli(args: argparse.Namespace) -> int:
    op = args.authority_op
    if op == "init":
        auth = ApprovalAuthority(args.home, realm=args.realm)
        out: Dict[str, Any] = {
            "authority_id": auth.authority_id,
            "home": str(auth.home),
            "public_key_hex": auth.public_key_hex,
            "realm": auth.realm,
            "bootstrap_token_file": str(auth.home / "bootstrap-approver-token"),
            "note": "Keep authority home and approver tokens outside agent-writable workspaces. Token raw value is never printed by default.",
        }
        if args.enroll:
            out["trust_store_enrollment"] = auth.enroll_in_trust_store()
        _emit(out)
        return EXIT_OK
    if op == "enroll":
        out = enroll_authority_in_trust_store(
            args.home, trust_store=args.trust_store or None, broker_url=args.broker_url
        )
        _emit(out)
        return EXIT_OK
    if op == "serve":
        auth = ApprovalAuthority(args.home, create=False)
        server = make_authority_broker_server(auth, args.host, args.port)
        _emit({
            "broker_url": "http://%s:%d" % server.server_address[:2],
            "authority_id": auth.authority_id,
            "public_key_hex": auth.public_key_hex,
        })
        try:
            server.serve_forever()
        finally:
            server.server_close()
        return EXIT_OK
    auth = ApprovalAuthority(args.home, create=False)
    if op == "list":
        _emit({"requests": auth.list_requests(status=args.status or None)})
        return EXIT_OK
    if op == "approve":
        scope = [s.strip() for s in args.scope.split(",") if s.strip()] or None
        receipt = auth.approve(
            args.request_id,
            approver_token=_approver_token_from_args(args),
            ttl_seconds=args.ttl_seconds,
            max_uses=args.max_uses,
            scope=scope,
        )
        _emit(receipt)
        return EXIT_OK
    if op == "reject":
        _emit(auth.reject(args.request_id, approver_token=_approver_token_from_args(args), reason=args.reason))
        return EXIT_OK
    if op == "revoke":
        _emit(auth.revoke(args.receipt_id, approver_token=_approver_token_from_args(args), reason=args.reason))
        return EXIT_OK
    raise CliUsageError("unsupported approval-authority operation %r" % op)


def handle_mandate_cli(store: Any, args: argparse.Namespace) -> int:
    op = args.mandate_op
    if op == "draft":
        _emit(create_draft_mandate(store, **_read_json_file(args.spec)))
    elif op in ("token", "request"):
        scope = None
        if getattr(args, "scope", ""):
            scope = [s.strip() for s in args.scope.split(",") if s.strip()]
        if op == "token":
            _emit(issue_signoff_token(
                store, args.mandate_id, authority_home=args.authority_home or None, task_id=args.task_id,
            ))
        else:
            _emit(submit_mandate_approval_request(
                store,
                args.mandate_id,
                authority_home=args.authority_home or None,
                authority_url=args.authority_url,
                task_id=args.task_id,
                scope=scope,
                plan_sha256=getattr(args, "plan_sha256", ""),
            ))
    elif op == "sign":
        receipt = _read_json_file(args.receipt_file) if args.receipt_file else None
        _emit(sign_mandate_cli_only(
            store,
            args.mandate_id,
            signed_by=args.by,
            token_nonce=args.token,
            confirmation_phrase=args.confirm,
            approval_receipt=receipt,
        ))
    elif op == "attach":
        receipt = _read_json_file(args.receipt_file)
        _emit(attach_independent_approval(store, args.mandate_id, receipt=receipt))
    elif op == "status":
        ws = store.read_state()
        mid = args.mandate_id or ws.get("active_mandate_id")
        if not mid:
            _emit({"active_mandate_id": None, "status": "NO_MANDATE"})
        else:
            m = store.load_artifact("mandates", mid)
            _emit({
                "mandate_id": m["mandate_id"],
                "status": m["status"],
                "content_sha256": m["content_sha256"],
                "approval": {k: v for k, v in (m.get("approval") or {}).items() if k != "receipt"},
                "receipt_verified": mandate_has_verified_receipt(store, m),
            })
    else:
        raise CliUsageError("unsupported mandate operation %r" % op)
    return EXIT_OK


def handle_skill_cli(args: argparse.Namespace) -> int:
    if args.skill_op == "path":
        _emit(skill_status())
        return EXIT_OK
    if args.skill_op == "install":
        _emit(install_skill(args.target))
        return EXIT_OK
    raise CliUsageError("unsupported skill operation %r" % args.skill_op)


def handle_plg_cli(store: Any, args: argparse.Namespace) -> int:
    if args.cmd == "checkup":
        if args.list_presets:
            _emit({"presets": list_readiness_presets(), "outreach_templates": list_outreach_templates()})
            return EXIT_OK
        preset = args.preset or ("" if args.url else "shopify-dtc-bleed")
        rep = run_readiness_audit(
            store,
            preset_id=preset or None,
            url=args.url or None,
            channel=args.channel,
            currency=args.currency,
        )
        if args.deep_review:
            rep["deep_review"] = run_async_deep_review(rep)
        if args.outreach:
            rep["outreach_draft"] = compose_audit_outreach(rep, template_id=args.outreach, prospect_name=args.prospect)
        _emit(rep)
        return EXIT_OK if rep["verdict"] in ("PASS", "PASS_WITH_GAP") else EXIT_BUSINESS_REJECTED
    if args.cmd == "pacing":
        sec = (
            [{"channel": args.secondary_channel, "share_pct": args.secondary_share_pct}]
            if args.secondary_channel and args.secondary_share_pct > 0
            else None
        )
        plan = build_pacing_plan(
            total_budget_minor=args.budget_minor,
            currency=args.currency,
            days=args.days,
            shape=args.shape,
            primary_channel=args.primary_channel,
            secondary_channels=sec,
            target_nc_cac_minor=args.target_cac_minor,
            readiness_score=args.readiness_score,
        )
        _emit(plan)
        return EXIT_OK if plan["verdict"] in ("PASS", "PASS_WITH_GAP") else EXIT_BUSINESS_REJECTED
    if args.cmd == "inbox":
        inb = build_agent_inbox(store)
        if args.preview_out:
            out_path = Path(args.preview_out).expanduser().resolve()
            out_path.write_text(render_prelaunch_preview_html(inb), encoding="utf-8")
            inb["preview_written"] = str(out_path)
        _emit(inb)
        return EXIT_OK
    if args.cmd == "export-profit-signals":
        raw = _read_json_file(args.orders)
        orders = raw.get("storefront_orders", []) if isinstance(raw, dict) else raw
        doc = export_profit_bidding_signals(
            store,
            storefront_orders=orders,
            as_of_date=args.as_of or None,
            loss_order_policy=args.loss_policy,
            conversion_name=args.conversion_name,
        )
        if args.csv_out:
            csv_path = Path(args.csv_out).expanduser().resolve()
            csv_path.write_text(doc["google_offline_csv"], encoding="utf-8")
            doc["csv_written"] = str(csv_path)
        _emit(doc)
        return EXIT_OK
    raise CliUsageError("unsupported command %r" % args.cmd)


def emit_cli_error(exc: Exception) -> int:
    """Map failures to stable error codes, field, retryable and next_step (no traceback on stdout)."""
    field: Optional[str] = None
    retryable = False
    extra: Dict[str, Any] = {}
    next_step = "Inspect fields and retry with valid inputs; use --help for command syntax."

    if isinstance(exc, ProofExportError):
        payload = exc.to_dict()
        payload.update({"kind": "invalid_input", "field": None, "retryable": False,
                        "next_step": "Provide non-empty ledger events and an independently approved active Mandate before exporting a formal proof.",
                        "exit_code": EXIT_INVALID_ARGUMENT if exc.code == "PROOF_EXPORT_MISSING_INPUT" else EXIT_BUSINESS_REJECTED})
        _emit(payload)
        return int(payload["exit_code"])
    if isinstance(exc, CreativeDnaInputError):
        extra = dict(exc.report)
        code = "INVALID_CREATIVE_DNA_INPUT"
        kind = "invalid_input"
        rc = EXIT_INVALID_ARGUMENT
        message = exc.report.get("message", str(exc))
        next_step = "Provide a 'creatives' list where every item has all 5 creative_dna axes, and at least 2 comparable samples."
    elif isinstance(exc, CliUsageError):
        code = "CLI_USAGE_ERROR"
        kind = "invalid_argument"
        rc = EXIT_INVALID_ARGUMENT
        message = str(exc)
        next_step = "Run adovo --help or the subcommand --help to check flags and required parameters."
    elif isinstance(exc, PermissionError):
        code = "AUTHORIZATION_REFUSED"
        kind = "business_rejected"
        rc = EXIT_BUSINESS_REJECTED
        message = str(exc)
        next_step = "Complete independent Mandate approval at the protected approval endpoint, or check mandate scope, budget, expiry, revocation and RBAC role."
    elif isinstance(exc, KeyError):
        code = "MISSING_OR_UNKNOWN_FIELD"
        kind = "invalid_input"
        rc = EXIT_INVALID_ARGUMENT
        field = str(exc.args[0]) if exc.args else None
        message = "missing required field or unknown artifact reference: %r" % field
        next_step = "Supply the named field or an existing artifact ID in this workspace."
    elif isinstance(exc, FileNotFoundError):
        code = "FILE_OR_ARTIFACT_NOT_FOUND"
        kind = "invalid_input"
        rc = EXIT_INVALID_ARGUMENT
        field = str(exc.filename) if exc.filename else None
        message = "file or artifact not found: %s" % (str(exc.filename) if exc.filename else str(exc))
        next_step = "Pass an existing input file path or an artifact ID present in the target workspace."
    elif isinstance(exc, (ValueError, TypeError, json.JSONDecodeError)):
        code = "INVALID_INPUT_VALUE"
        kind = "invalid_input"
        rc = EXIT_INVALID_ARGUMENT
        message = str(exc)
    else:
        code = "INTERNAL_ERROR"
        kind = "internal_error"
        rc = EXIT_INTERNAL_ERROR
        message = "internal command failure (%s)" % type(exc).__name__
        ref = hashlib.sha256(repr(exc).encode("utf-8", errors="replace")).hexdigest()[:16]
        extra = {"diagnostic_ref": ref}
        next_step = "Re-run with ADOVO_DEBUG=1 on stderr for diagnostic trace or inspect logs using diagnostic_ref."
        if os.environ.get("ADOVO_DEBUG") == "1":
            import traceback

            traceback.print_exc(file=sys.stderr)

    payload = {
        "ok": False,
        "code": code,
        "error": code,
        "kind": kind,
        "field": field,
        "message": message,
        "retryable": retryable,
        "next_step": next_step,
        "exit_code": rc,
    }
    payload.update(extra)
    _emit(payload)
    return rc
