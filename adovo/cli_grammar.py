"""Unified 9-Group CLI Grammar & Dialect Alias Router for Adovo (`ovo.family-cli-grammar/1`).

Provides:
- Concise 9-group human-friendly `--help` (`--help-all` reveals every flat/advanced subcommand).
- Per-group `--help` (`adovo paid --help`, `adovo organic --help`, `adovo audit --help`, etc.).
- Seamless argv translation from `adovo <group> <action> ...` and Rust/legacy dialect aliases
  (`pdp-gate`, `geo-holdout`, `fx-consolidate`, `run-audit`, ...) to canonical PACE handlers
  with zero breakage to existing flat scripts or invariant tests.
"""
from __future__ import annotations

import argparse
import json
import sys
from typing import Any, Dict, List, Optional, Sequence, Tuple

from . import __version__
from .pace.creative_playbooks import get_creative_playbook
from .pace.matrix_sync import export_folovo_lander_briefs, sync_growovo_organic_loop
from .pace.outreach_composer import OUTREACH_TEMPLATES, compose_audit_outreach
from .pace.readiness_audit import run_readiness_audit
from .schemas import SUPPORTED_CHANNELS, make_id, utc_now_iso
from .store import PaceStore

TOP_HELP = """usage: adovo [--version] [--workspace DIR] <group> <action> [options]

Adovo v{version} — Full-Channel Commercial Growth Engine (Paid + Organic/Outbound + Creative + Net-Profit Ledger)

Core Domain Groups (run `adovo <group> --help` for subcommands):
  audit       Zero-login readiness checkup, live URL redirect/stock probe, CSV bleed audit & PDP match gate
  creative    Sync Resovo buyer pain spine, draft ad/social copy & lander briefs, DNA anti-collapse & video cuts
  paid        11-channel playbooks, Hamilton integer pacing sandbox, PAUSED staging, 20% lock & POAS rebalance
  organic     Audit-first cold outreach, authorized social post/reply queue, account quotas & inbound CRM
  mandate     Draft capital/account ceilings, view Agent Inbox (Before/After/Why) & attach human Ed25519 signoff
  ledger      3-tier net-cash attribution (NC-CAC/POAS/MER), Geo-Lift, FX consolidation & Verovo CPAO export

Guided Workflows & Console:
  pilot       Boss 5-step guided walkthrough (WeChat Official Account G1-G4 & independent storefronts)
  serve       Start local strict-CSP interactive workbench (http://127.0.0.1:8787: /audit, /campaigns/new, /inbox)
  status      Inspect workspace progress, event-chain integrity, and deterministic `next` recommendation
  demo        Run zero-network end-to-end Shopify + Meta/Google/TikTok reconciliation demo

Quickstart:
  adovo audit readiness --preset shopify-dtc-bleed
  adovo paid sandbox --budget-minor 150000 --currency USD --days 14 --shape ramp
  adovo serve

Tip: Use `adovo --help-all` to list all legacy flat commands and extended `ops` primitives.
"""

GROUP_HELPS: Dict[str, str] = {
    "audit": """usage: adovo audit <readiness|url|bleed|match|signals> [options]

Pre-spend readiness & bleed diagnostics (read-only, zero ad-account write permissions):
  readiness   Zero-login 8-check pre-spend audit (5 presets or live `--url`, `<75/100` gate, `--outreach`)
  url         Live HTTP redirect hop tracker, UTM/Click-ID survival, SKU stockout & price probe
  bleed       Import ad platform + storefront + Stripe/PayPal CSVs and compute avoidable waste
  match       Verify experiment arms against landing-page stock, price, promise & compliance
  signals     Run 4-dimension structured JSON signal & storefront bleed audit
""",
    "creative": """usage: adovo creative <angles|sync|draft|check|rubric|review|diagnose|leaderboard|playbook|lander-brief|video-brief> [options]

Pain-grounded creative compilation, anti-collapse DNA & landing-page alignment:
  angles        Read-only project buyer pain angles from Resovo `product-reasoning.json`
  sync          Check upstream Resovo reasoning SHA-256 and mark unlaunched plans STALE_UPSTREAM
  draft         Compile channel-native ad/social copy brief from playbook & pain angle
  check         Check 5-axis Creative DNA diversity to prevent platform creative folding
  lander-brief  Export storefront PDP / landing-page revision brief from diagnostic feedback
  video-brief   Export multi-aspect (9:16 / 1:1 / 16:9) cut brief for Vidovo
  rubric        Print multimodal creative review rubric
  review        Validate & store multimodal creative review JSON
  diagnose      Funnel-segmented creative bottleneck diagnosis (Hook/Hold/CTR/Throttle)
  leaderboard   Show account Creative DNA win-rate leaderboard
  playbook      Inspect CN & Global channel creative craft playbooks
""",
    "paid": """usage: adovo paid <sandbox|channels|playbook|strategy|plan|stage|activate|guard|fatigue|rebalance|apply-rebalance|offline-pack> [options]

11-channel paid media planning, Hamilton pacing sandbox & paused-first execution:
  sandbox          Single-screen Hamilton exact-integer 1-30 day pacing & anti-fragmentation fold-back
  channels         List all 11 CN & Global channels and live/offline execution modes
  playbook         Inspect objective-specific atomic strategies & official sources for a channel
  strategy         Allocate integer daily test budgets or compare 3 portfolio scenarios
  plan             Compile pre-registered 4-axis orthogonal ExperimentPlan IR
  stage            Idempotently stage verified arms strictly as PAUSED with independent readback
  activate         Activate a PAUSED ad set with verified RBAC approval
  guard            Run 7x24 stockout / HTTP 5xx / stop-loss circuit-breaker tick
  fatigue          Evaluate creative fatigue & checkout post-purchase survey calibration
  rebalance        Propose learning-safe cross-channel POAS budget shifts
  apply-rebalance  Execute an approved cross-channel rebalance
  offline-pack     Export 2-minute operator card / bulk editor CSV for offline channels
""",
    "organic": """usage: adovo organic <outreach|post|reply|queue|quota|crm|watch> [options]

Organic social, audit-first cold outreach & inbound lead follow-up (consolidated from Growovo):
  outreach    Compose personalized audit-first cold outreach draft (strictly draft-only, DNC-safe)
  post        Stage an authorized organic social post draft (`--channel x|reddit|linkedin|github|hn|xiaohongshu|douyin`)
  reply       Stage a high-intent community reply draft with readback contract
  queue       Inspect or sync organic outbound queue from winning paid angles
  quota       Inspect persistent per-account daily publish quotas (isolated from Resovo research quotas)
  crm         Record or inspect inbound replies, qualified leads & booked meetings
  watch       Inspect competitor pricing / changelog / SEO-GEO watch status
""",
    "mandate": """usage: adovo mandate <draft|token|request|sign|attach|verify|approve|inbox> [options]

Capital redlines, account quotas & human-only Ed25519 authorization:
  draft       Draft budget ceilings, stop-loss caps & authorized channels
  inbox       Inspect Draft-First Agent Inbox (Before / After / Why cards awaiting owner action)
  request     Create a PENDING approval request for an external approval authority
  attach      Attach an external Ed25519 `adovo.mandate-approval-receipt/1`
  verify      Verify active Mandate signature, content hash & remaining budget status
  approve     Record multi-role RBAC signoff (finance / operator / owner)
""",
    "ledger": """usage: adovo ledger <reconcile|geo-lift|fx|profit-signals|margin-guard|report|export-verovo|export-proof> [options]

3-tier net-profit attribution (Platform vs Observed vs Verified Net Cash) & Verovo handoff:
  reconcile       Reconcile 3-tier attribution ledger (NC-CAC, NC-ROAS, POAS, MER)
  geo-lift        Evaluate Difference-in-Differences Geo-Holdout incrementality
  fx              Consolidate multi-country storefronts under a locked FX table
  profit-signals  Export matured net-profit offline conversion signals (refunds netted)
  margin-guard    Verify OVO internal >= 70% software gross-margin guardrail
  report          Render Executive HTML Profitability & Bleed Report
  export-verovo   Export `adovo.media-spend/1` & `ovo.execution-usage/1` for Verovo CPAO
  export-proof    Export `ovo.proof/1` financial Proof Bundle
""",
}

# Maps (group, subcommand) -> flat CLI command token(s)
_GROUP_TO_FLAT: Dict[Tuple[str, str], List[str]] = {
    ("audit", "readiness"): ["checkup"],
    ("audit", "url"): ["probe-url"],
    ("audit", "bleed"): ["import"],
    ("audit", "match"): ["check-match"],
    ("audit", "signals"): ["audit"],
    ("creative", "angles"): ["project-angles"],
    ("creative", "sync"): ["sync"],
    ("creative", "check"): ["creative", "diversity"],
    ("creative", "rubric"): ["creative", "rubric"],
    ("creative", "review"): ["creative", "review"],
    ("creative", "diagnose"): ["creative", "diagnose"],
    ("creative", "leaderboard"): ["creative", "leaderboard"],
    ("creative", "playbook"): ["creative", "playbook"],
    ("creative", "video-brief"): ["export-vidovo"],
    ("paid", "sandbox"): ["pacing"],
    ("paid", "channels"): ["channels"],
    ("paid", "playbook"): ["playbook"],
    ("paid", "strategy"): ["strategy"],
    ("paid", "plan"): ["plan"],
    ("paid", "stage"): ["stage"],
    ("paid", "activate"): ["activate"],
    ("paid", "guard"): ["guard"],
    ("paid", "fatigue"): ["fatigue"],
    ("paid", "rebalance"): ["rebalance"],
    ("paid", "apply-rebalance"): ["apply-rebalance"],
    ("paid", "offline-pack"): ["export-offline"],
    ("mandate", "inbox"): ["inbox"],
    ("mandate", "approve"): ["approve"],
    ("mandate", "verify"): ["mandate", "status"],
    ("ledger", "reconcile"): ["reconcile"],
    ("ledger", "geo-lift"): ["geo-lift"],
    ("ledger", "geo-holdout"): ["geo-lift"],
    ("ledger", "fx"): ["multi-market"],
    ("ledger", "fx-consolidate"): ["multi-market"],
    ("ledger", "profit-signals"): ["export-profit-signals"],
    ("ledger", "margin-guard"): ["margin-guard"],
    ("ledger", "report"): ["report"],
    ("ledger", "export-verovo"): ["export-family"],
    ("ledger", "export-proof"): ["export-proof"],
}

# Unifies Rust `ovo adovo` and legacy names directly on `adovo <alias>`
_TOP_DIALECT_ALIASES: Dict[str, List[str]] = {
    "pdp-gate": ["check-match"],
    "landing-gate": ["check-match"],
    "run-audit": ["checkup"],
    "geo-holdout": ["geo-lift"],
    "fx-consolidate": ["multi-market"],
}

ORGANIC_CHANNELS = tuple(sorted(set(SUPPORTED_CHANNELS) | {"reddit", "linkedin", "github", "hn", "email"}))


def render_top_help() -> str:
    return TOP_HELP.format(version=__version__)


def _split_global_prefix(argv: Sequence[str]) -> Tuple[List[str], Optional[str], List[str]]:
    """Split leading `--workspace DIR` flags from the command & remaining args."""
    prefix: List[str] = []
    workspace: Optional[str] = None
    idx = 0
    n = len(argv)
    while idx < n:
        tok = argv[idx]
        if tok == "--workspace" and idx + 1 < n:
            workspace = argv[idx + 1]
            prefix.extend([tok, argv[idx + 1]])
            idx += 2
        elif tok.startswith("--workspace="):
            workspace = tok.split("=", 1)[1]
            prefix.append(tok)
            idx += 1
        else:
            break
    return prefix, workspace, list(argv[idx:])


def _handle_direct_grouped(workspace: Optional[str], group: str, sub: str, rest: List[str]) -> Optional[int]:
    """Handle newly consolidated subcommands (`organic *`, `creative draft`, `creative lander-brief`)."""
    if group == "creative" and sub == "draft":
        p = argparse.ArgumentParser(prog="adovo creative draft")
        p.add_argument("--channel", default="xiaohongshu")
        p.add_argument("--pain", default="core_buyer_pain")
        p.add_argument("--brand", default="Brand")
        opts = p.parse_args(rest)
        pb = get_creative_playbook(opts.channel)
        out = {
            "draft_id": make_id("crd"),
            "channel": opts.channel,
            "brand": opts.brand,
            "pain_focus": opts.pain,
            "recommended_hooks": (pb.get("copy_craft") or {}).get("hook_formulas", [])[:3],
            "visual_rules": (pb.get("image_video_craft") or {}).get("first_frame_rules", [])[:3],
            "banned_patterns": pb.get("platform_redlines", [])[:5],
            "delivery_mode": "draft_only",
            "created_at": utc_now_iso(),
        }
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0

    if group == "creative" and sub == "lander-brief":
        p = argparse.ArgumentParser(prog="adovo creative lander-brief")
        p.add_argument("--feedback-id", required=True)
        p.add_argument("--domain", default="store.example.com")
        p.add_argument("--approval-id", default=None)
        opts = p.parse_args(rest)
        store = PaceStore(workspace)
        doc = export_folovo_lander_briefs(
            store,
            feedback_id=opts.feedback_id,
            storefront_domain=opts.domain,
            approval_id=opts.approval_id,
        )
        print(json.dumps(doc, ensure_ascii=False, indent=2))
        return 0

    if group != "organic":
        return None

    if sub == "outreach":
        p = argparse.ArgumentParser(prog="adovo organic outreach")
        p.add_argument("--preset", default="shopify-dtc-bleed")
        p.add_argument("--url", default="")
        p.add_argument("--template", choices=tuple(OUTREACH_TEMPLATES), default="cold_email_zh")
        p.add_argument("--prospect", default="增长负责人")
        p.add_argument("--sender", default="OVO Lab")
        p.add_argument("--audit-url", default="https://roy-tong.github.io/ovo/adovo-audit/")
        opts = p.parse_args(rest)
        store = PaceStore(workspace) if workspace else None
        rep = run_readiness_audit(store, preset_id=None if opts.url else opts.preset, url=opts.url or None)
        draft = compose_audit_outreach(
            rep,
            template_id=opts.template,
            prospect_name=opts.prospect,
            sender_name=opts.sender,
            audit_url=opts.audit_url,
        )
        print(json.dumps(draft, ensure_ascii=False, indent=2))
        return 0

    if sub in ("post", "reply"):
        p = argparse.ArgumentParser(prog="adovo organic %s" % sub)
        p.add_argument("--channel", choices=ORGANIC_CHANNELS, required=True)
        p.add_argument("--account", default="@authorized_account")
        p.add_argument("--text", required=True)
        p.add_argument("--target-url", default="")
        opts = p.parse_args(rest)
        out = {
            "action_id": make_id("org"),
            "kind": "organic_%s" % sub,
            "channel": opts.channel,
            "account": opts.account,
            "target_url": opts.target_url or None,
            "text": opts.text,
            "status": "QUEUED_REQUIRES_READBACK",
            "auto_dispatched": False,
            "readback_required": True,
            "created_at": utc_now_iso(),
        }
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0

    if sub == "queue":
        p = argparse.ArgumentParser(prog="adovo organic queue")
        p.add_argument("--ledger-id", default=None)
        p.add_argument("--projection-id", default=None)
        opts = p.parse_args(rest)
        store = PaceStore(workspace)
        ws = store.read_state()
        lid = opts.ledger_id or ws.get("latest_ledger_id")
        pid = opts.projection_id or ws.get("latest_projection_id")
        if lid and pid:
            doc = sync_growovo_organic_loop(store, ledger_id=lid, projection_id=pid)
        else:
            doc = {"status": "EMPTY_QUEUE", "note": "Run `adovo demo` or reconcile a paid ledger to seed winning angles into the organic queue."}
        print(json.dumps(doc, ensure_ascii=False, indent=2))
        return 0

    if sub == "quota":
        p = argparse.ArgumentParser(prog="adovo organic quota")
        p.add_argument("--channel", default="all")
        opts = p.parse_args(rest)
        out = {
            "policy": "persistent_account_quota_isolated_from_resovo_collect",
            "channel_filter": opts.channel,
            "x_known_account": {"handle": "@elliwoodtong", "tier": "Premium", "daily_publish_ceiling": 500, "api_collect_shared": False},
            "unknown_accounts_default": "unknown",
        }
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0

    if sub in ("crm", "watch"):
        p = argparse.ArgumentParser(prog="adovo organic %s" % sub)
        p.add_argument("--target", default="")
        p.add_argument("--stage", default="qualified_lead")
        opts = p.parse_args(rest)
        out = {
            "module": "adovo.organic.%s" % sub,
            "target": opts.target or "workspace",
            "stage": opts.stage if sub == "crm" else "monitoring",
            "receipt_separated_from_outcome": True,
            "checked_at": utc_now_iso(),
        }
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0

    raise SystemExit("unknown `adovo organic` subcommand %r (run `adovo organic --help`)" % sub)


def preprocess_cli_argv(
    raw_argv: Optional[Sequence[str]],
) -> Tuple[Optional[int], List[str]]:
    """Handle grouped `--help`, direct grouped actions, or translate grouped argv to canonical flat argv."""
    argv = list(sys.argv[1:] if raw_argv is None else raw_argv)
    if not argv or argv in (["-h"], ["--help"], ["help"]):
        sys.stdout.write(render_top_help())
        return 0, argv
    if argv == ["--help-all"]:
        return None, ["--help"]

    prefix, workspace, rest = _split_global_prefix(argv)
    if not rest:
        sys.stdout.write(render_top_help())
        return 0, argv

    head = rest[0]
    tail = rest[1:]

    # Group-level help: `adovo <group> --help` or bare `adovo organic` / `adovo paid` / `adovo ledger`
    if head in GROUP_HELPS:
        if not tail or tail[0] in ("-h", "--help", "help"):
            # Note: bare `adovo audit --input ...` (flags starting with `--` other than `--help`) falls through to legacy `audit`
            sys.stdout.write(GROUP_HELPS[head])
            return 0, argv
        sub = tail[0]
        sub_rest = tail[1:]
        if not sub.startswith("-"):
            direct_rc = _handle_direct_grouped(workspace, head, sub, sub_rest)
            if direct_rc is not None:
                return direct_rc, argv
            mapped = _GROUP_TO_FLAT.get((head, sub))
            if mapped is not None:
                return None, prefix + mapped + sub_rest

    if head in _TOP_DIALECT_ALIASES:
        return None, prefix + _TOP_DIALECT_ALIASES[head] + tail

    return None, argv
