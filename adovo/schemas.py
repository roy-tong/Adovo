"""Schema URI constants, money integer invariants, and canonical hashing."""
from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Dict, Sequence

# Product-local schema URIs (must match ovo-lab/contracts/family-schemas.json 1:1)
SCHEMA_MANDATE = "adovo.mandate/1"
SCHEMA_MANDATE_TOKEN = "adovo.mandate-token/1"
SCHEMA_SIGNAL_AUDIT = "adovo.signal-audit/1"
SCHEMA_LIVE_PROBE = "adovo.live-probe/1"
SCHEMA_ANGLE_PROJECTION = "adovo.angle-projection/1"
SCHEMA_EXPERIMENT_PLAN = "adovo.experiment-plan/1"
SCHEMA_MESSAGE_MATCH = "adovo.message-match/1"
SCHEMA_MUTATION_RECEIPT = "adovo.mutation-receipt/1"
SCHEMA_OFFLINE_PACK = "adovo.offline-pack/1"
SCHEMA_STOREFRONT_ORDER = "adovo.storefront-order/1"
SCHEMA_ATTRIBUTION_LEDGER = "adovo.attribution-ledger/1"
SCHEMA_MEDIA_SPEND = "adovo.media-spend/1"
SCHEMA_DIAGNOSTIC_FEEDBACK = "adovo.diagnostic-feedback/1"
SCHEMA_RECOMMENDATION_WITHDRAWAL = "adovo.recommendation-withdrawal/1"
SCHEMA_PERIOD_DECISION = "adovo.period-decision/1"
SCHEMA_WORKSPACE_STATUS = "adovo.workspace-status/1"
SCHEMA_FATIGUE_REPORT = "adovo.fatigue-report/1"
SCHEMA_VIDEO_BRIEF = "adovo.video-brief/1"
SCHEMA_ALERT_RECEIPT = "adovo.alert-receipt/1"
SCHEMA_REBALANCE_PLAN = "adovo.rebalance-plan/1"
SCHEMA_FX_CONSOLIDATION = "adovo.fx-consolidation/1"
SCHEMA_LANDER_BRIEF = "adovo.lander-brief/1"
SCHEMA_ORGANIC_SEED = "adovo.organic-seed/1"
SCHEMA_MARGIN_GUARD = "adovo.margin-guard/1"
SCHEMA_GEO_LIFT = "adovo.geo-lift/1"
SCHEMA_ROLE_APPROVAL = "adovo.role-approval/1"

# v2.0 80-point AI Media Buyer & Boss 5-Step Walkthrough schema URIs
SCHEMA_ACCOUNT_MEMORY = "adovo.account-memory/1"
SCHEMA_BOSS_OVERRIDE = "adovo.boss-override/1"
SCHEMA_PILOT_STATE = "adovo.pilot-state/1"
SCHEMA_PILOT_CHECK = "adovo.pilot-check/1"
SCHEMA_PILOT_PLAN = "adovo.pilot-plan/1"
SCHEMA_WECHAT_OPERATOR_CARD = "adovo.wechat-operator-card/1"
SCHEMA_DECISION_RECORD = "adovo.decision-record/1"
SCHEMA_DAILY_BRIEF = "adovo.daily-brief/1"
SCHEMA_CREATIVE_BRIEF = "adovo.creative-brief/1"
SCHEMA_BUYER_EXAM = "adovo.buyer-exam/1"
SCHEMA_CREATIVE_REVIEW = "adovo.creative-review/1"
SCHEMA_CREATIVE_DNA_LEDGER = "adovo.creative-dna-ledger/1"
SCHEMA_FUNNEL_CREATIVE_DIAG = "adovo.funnel-creative-diagnosis/1"
SCHEMA_CREATIVE_PLAYBOOK = "adovo.creative-playbook/1"

# v2.2 REA-distilled pacing, readiness audit, outreach composer, draft-first Agent Inbox & POAS profit bidding signals
SCHEMA_PACING_PLAN = "adovo.pacing-plan/1"
SCHEMA_READINESS_AUDIT = "adovo.readiness-audit/1"
SCHEMA_OUTREACH_DRAFT = "adovo.outreach-draft/1"
SCHEMA_AGENT_INBOX = "adovo.agent-inbox/1"
SCHEMA_PROFIT_SIGNAL_EXPORT = "adovo.profit-signal-export/1"

# Family-level schema URIs emitted by family_bridge & proof_exporter
FAMILY_SCHEMA_TASK_STATE = "ovo.task-state/1"
FAMILY_SCHEMA_TASK_RESULT = "ovo.task-result/1"
FAMILY_SCHEMA_EXECUTION_USAGE = "ovo.execution-usage/1"
FAMILY_SCHEMA_CAPABILITY_USAGE = "ovo.capability-usage/1"
SCHEMA_GUARD_PAUSE = "adovo.guard-pause/1"
FAMILY_SCHEMA_PROOF = "ovo.proof/1"
FAMILY_SCHEMA_PROOF_CHECKS = "ovo.proof-checks/1"
FAMILY_SCHEMA_REPLAY_MANIFEST = "ovo.replay-manifest/1"

SUPPORTED_CHANNELS = (
    "wechat_official",
    "xiaohongshu",
    "douyin",
    "wechat_channels",
    "bilibili",
    "meta",
    "instagram",
    "google",
    "youtube",
    "tiktok",
    "x",
)
LIVE_API_CHANNELS = ("meta", "google", "tiktok")
SUPPORTED_OBJECT_TYPES = ("content_article", "account_growth", "lead_gen", "ecommerce_sku")
WECHAT_GOALS = ("G1_READ", "G2_FOLLOWER", "G3_LEAD", "G4_SALE")
SUPPORTED_STOREFRONTS = ("shopify", "shopline", "shoplazza", "woocommerce", "custom")
SUPPORTED_CURRENCIES = ("USD", "EUR", "GBP", "CAD", "AUD", "JPY", "HKD", "CNY", "SGD")

ADOVO_TO_CANONICAL_LIFECYCLE: Dict[str, str] = {
    "draft": "created",
    "awaiting_mandate": "awaiting_authorization",
    "audited": "ready",
    "experimenting": "running",
    "match_blocked": "needs_input",
    "reconciliation_blocked": "needs_input",
    "awaiting_stage_signoff": "needs_review",
    "guard_paused": "paused",
    "maturing": "partial",
    "reconciled": "delivered",
    "aborted": "cancelled",
    "faulted": "failed",
}


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def make_id(prefix: str) -> str:
    return "%s_%s" % (prefix, uuid.uuid4().hex[:12])


def canonical_json_bytes(payload: Any) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def canonical_sha256(payload: Any) -> str:
    return hashlib.sha256(canonical_json_bytes(payload)).hexdigest()


def require_minor_int(value: Any, field_name: str, *, allow_negative: bool = False) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError("%s must be an integer in minor currency units (got %r)" % (field_name, value))
    if not allow_negative and value < 0:
        raise ValueError("%s cannot be negative (got %d)" % (field_name, value))
    return value


def require_currency(code: Any) -> str:
    if not isinstance(code, str) or not code.strip():
        raise ValueError("currency must be a non-empty ISO currency code")
    normalized = code.strip().upper()
    if normalized not in SUPPORTED_CURRENCIES:
        raise ValueError("unsupported currency %r (allowed: %s)" % (normalized, ", ".join(SUPPORTED_CURRENCIES)))
    return normalized


def assert_same_currency(currencies: Sequence[str], context: str = "ledger") -> str:
    unique = sorted({require_currency(c) for c in currencies if c})
    if not unique:
        raise ValueError("%s has no currency declared" % context)
    if len(unique) > 1:
        raise ValueError("cross-currency aggregation refused in %s: %s" % (context, ", ".join(unique)))
    return unique[0]


def currency_minor_unit(currency: str) -> int:
    return 0 if require_currency(currency) == "JPY" else 2


def minor_to_major(value_minor: int, currency: str) -> Any:
    require_minor_int(value_minor, "value_minor", allow_negative=True)
    exponent = currency_minor_unit(currency)
    major = Decimal(value_minor) / (Decimal(10) ** exponent)
    if exponent == 0:
        return int(major)
    value = float(major)
    if Decimal(str(value)) != major:
        raise ValueError("amount cannot be represented exactly for platform export")
    return value


def format_major(value_minor: int, currency: str) -> str:
    require_minor_int(value_minor, "value_minor", allow_negative=True)
    exponent = currency_minor_unit(currency)
    major = Decimal(value_minor) / (Decimal(10) ** exponent)
    return ("%.*f" % (exponent, major))
