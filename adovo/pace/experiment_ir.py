"""ExperimentPlan IR: channel-aware four-axis matrix and creative anti-collapse gate."""
from __future__ import annotations

import re
from copy import deepcopy
from typing import Any, Dict, List, Mapping, Optional, Sequence, Set

from ..schemas import (
    SCHEMA_EXPERIMENT_PLAN,
    SUPPORTED_CHANNELS,
    canonical_sha256,
    make_id,
    require_minor_int,
    utc_now_iso,
)
from ..store import PaceStore
from ..verdicts import aggregate_checks
from .channel_catalog import CHANNEL_PLAYBOOKS, OBJECTIVES, get_playbook, normalize_channel
from .mandate import require_active_signed_mandate

ALLOWED_PROOF_MECHANISMS = (
    "defect_comparison",
    "unboxing_ugc_demo",
    "founder_walkthrough",
    "cost_audit_calculator",
    "advertorial_review",
    "social_proof_case",
)

ALLOWED_FORMATS = tuple(sorted({
    fmt
    for playbook in CHANNEL_PLAYBOOKS.values()
    for fmt in playbook["creative_formats"]
}))

_ASCII_WORD_RE = re.compile(r"[a-z0-9]+")
_CJK_RE = re.compile(r"[\u4e00-\u9fff]")


def bilingual_shingle_set(text: str) -> Set[str]:
    """Deterministic English word + CJK character-bigram shingles (matches OVO literal novelty discipline)."""
    lowered = (text or "").lower()
    tokens: Set[str] = set(_ASCII_WORD_RE.findall(lowered))
    cjk_chars = _CJK_RE.findall(lowered)
    for idx in range(len(cjk_chars) - 1):
        tokens.add(cjk_chars[idx] + cjk_chars[idx + 1])
    if len(cjk_chars) == 1:
        tokens.add(cjk_chars[0])
    return tokens


def jaccard_similarity(text_a: str, text_b: str) -> float:
    set_a = bilingual_shingle_set(text_a)
    set_b = bilingual_shingle_set(text_b)
    if not set_a or not set_b:
        return 0.0
    return len(set_a & set_b) / float(len(set_a | set_b))


def compile_experiment_plan(
    store: PaceStore,
    *,
    mandate_id: Optional[str] = None,
    projection_id: str,
    channel: str,
    campaign_name: str,
    arms: Sequence[Mapping[str, Any]],
    control_nc_cac_minor: Optional[int] = None,
    similarity_ceiling: float = 0.55,
    objective: str = "sales",
) -> Dict[str, Any]:
    """Compile and lock a pre-registered 4-axis orthogonal creative experiment plan."""
    objective = (objective or "sales").strip().lower()
    if objective not in OBJECTIVES:
        raise ValueError("objective must be one of %s" % ", ".join(OBJECTIVES))
    mandate = require_active_signed_mandate(store, mandate_id)
    projection = store.load_artifact("projections", projection_id)
    if projection.get("status") != "ACTIVE":
        raise ValueError("AngleProjection %s is %s; re-project before planning" % (projection_id, projection.get("status")))

    ch = normalize_channel(channel)
    if ch not in SUPPORTED_CHANNELS:
        raise ValueError("unsupported channel %r" % channel)
    channel_playbook = get_playbook(ch)
    strategy_by_id = {s["strategy_id"]: s for s in channel_playbook["strategies"]}
    source_by_id = {s["id"]: s for s in channel_playbook["sources"]}
    allowed_chs = {c["channel"] for c in mandate["authorized_channels"]}
    if ch not in allowed_chs:
        raise PermissionError("channel %r is not authorized in Mandate %s" % (ch, mandate["mandate_id"]))
    if not arms:
        raise ValueError("at least one experiment arm is required")

    angle_by_pain = {a["pain_node_id"]: a for a in projection["angles"]}
    daily_cap = int(mandate["budget_guards"]["daily_account_cap_minor"])
    arm_stop_cap = int(mandate["budget_guards"]["arm_stop_loss_minor"])

    normalized_arms: List[Dict[str, Any]] = []
    findings: List[Dict[str, Any]] = []
    errors = 0
    warnings = 0
    total_daily_minor = 0

    for idx, raw in enumerate(arms, start=1):
        arm_id = str(raw.get("arm_id") or ("arm_%02d" % idx)).strip()
        pain_id = str(raw.get("pain_node_id") or "").strip()
        if pain_id not in angle_by_pain:
            raise ValueError("arm %s references unknown pain_node_id %r not in projection %s" % (arm_id, pain_id, projection_id))
        angle = angle_by_pain[pain_id]
        proof = str(raw.get("proof_mechanism") or "").strip()
        fmt = str(raw.get("creative_format") or "").strip()
        if proof not in ALLOWED_PROOF_MECHANISMS:
            raise ValueError(
                "arm %s invalid proof_mechanism %r (allowed: %s)" % (arm_id, proof, ", ".join(ALLOWED_PROOF_MECHANISMS))
            )
        if fmt not in ALLOWED_FORMATS:
            raise ValueError(
                "arm %s invalid creative_format %r (allowed: %s)" % (arm_id, fmt, ", ".join(ALLOWED_FORMATS))
            )
        if fmt not in channel_playbook["creative_formats"]:
            raise ValueError(
                "arm %s creative_format %r is not supported for %s (allowed: %s)"
                % (arm_id, fmt, ch, ", ".join(channel_playbook["creative_formats"]))
            )

        raw_strategy_ids = raw.get("strategy_ids") or []
        if isinstance(raw_strategy_ids, str):
            raw_strategy_ids = [raw_strategy_ids]
        strategy_ids = list(dict.fromkeys(str(s).strip() for s in raw_strategy_ids if str(s).strip()))
        unknown_strategies = sorted(set(strategy_ids) - set(strategy_by_id))
        if unknown_strategies:
            raise ValueError("arm %s references unknown %s strategy_ids: %s" % (arm_id, ch, ", ".join(unknown_strategies)))
        strategy_bindings = []
        for strategy_id in strategy_ids:
            if objective not in strategy_by_id[strategy_id]["objectives"]:
                raise ValueError("strategy %s does not apply to objective %s" % (strategy_id, objective))
            binding = deepcopy(strategy_by_id[strategy_id])
            binding["version"] = str(binding.get("version") or "1.0.0")
            binding["sources"] = [deepcopy(source_by_id[ref]) for ref in binding["source_refs"]]
            strategy_bindings.append(binding)

        daily_budget = require_minor_int(int(raw.get("daily_budget_minor") or 0), "arm.daily_budget_minor")
        stop_loss = require_minor_int(int(raw.get("stop_loss_minor") or arm_stop_cap), "arm.stop_loss_minor")
        if daily_budget <= 0 or stop_loss > arm_stop_cap:
            raise ValueError("arm %s budget/stop_loss violates Mandate limits" % arm_id)
        total_daily_minor += daily_budget

        utm_content = "adovo__%s__%s__%s" % (angle["chain_id"], pain_id, arm_id)
        landing_url = str(raw.get("landing_url") or raw.get("destination_url") or "").strip()
        sep = "&" if "?" in landing_url else "?"
        tagged_url = (
            "%s%sutm_source=%s&utm_medium=paid&utm_campaign=%s&utm_content=%s"
            % (landing_url, sep, ch, campaign_name.strip().replace(" ", "_"), utm_content)
        )
        if not angle["evidence_backed"]:
            warnings += 1
            findings.append(
                {
                    "id": "EXP-WARN-UNBACKED-PAIN-%s" % arm_id,
                    "severity": "warning",
                    "summary": "Arm %s tests an unverified hypothesis (%s); keep spend capped at discovery budget." % (arm_id, angle["evidence_grade"]),
                }
            )

        normalized_arms.append(
            {
                "arm_id": arm_id,
                "chain_id": angle["chain_id"],
                "pain_node_id": pain_id,
                "persona": str(raw.get("persona") or angle["target_persona"]).strip(),
                "proof_mechanism": proof,
                "creative_format": fmt,
                "strategy_ids": strategy_ids,
                "strategy_bindings": strategy_bindings,
                "hook_headline": str(raw.get("hook_headline") or raw.get("headline") or "").strip(),
                "first_3s_script": str(raw.get("first_3s_script") or "").strip(),
                "primary_copy": str(raw.get("primary_copy") or raw.get("primary_text") or "").strip(),
                "offer_price_minor": (
                    int(raw["offer_price_minor"])
                    if raw.get("offer_price_minor") is not None
                    else (int(raw["advertised_price_minor"]) if raw.get("advertised_price_minor") is not None else None)
                ),
                "sku_id": str(raw.get("sku_id") or "").strip(),
                "landing_url": landing_url,
                "tagged_url": tagged_url,
                "utm_content": utm_content,
                "daily_budget_minor": daily_budget,
                "stop_loss_minor": stop_loss,
                "vidovo_render_ref": str(raw.get("vidovo_render_ref") or ""),
                "creative_dna": dict(raw["creative_dna"]) if isinstance(raw.get("creative_dna"), Mapping) else None,
            }
        )

    if total_daily_minor > daily_cap:
        errors += 1
        findings.append(
            {
                "id": "EXP-ERR-DAILY-CAP-EXCEEDED",
                "severity": "error",
                "summary": "Total experiment daily budget (%d) exceeds Mandate daily_account_cap_minor (%d)." % (total_daily_minor, daily_cap),
            }
        )

    # Reject duplicate experiment concepts across every supported channel.
    for i in range(len(normalized_arms)):
        for j in range(i + 1, len(normalized_arms)):
            a1 = normalized_arms[i]
            a2 = normalized_arms[j]
            same_axes = (
                a1["pain_node_id"] == a2["pain_node_id"]
                and a1["proof_mechanism"] == a2["proof_mechanism"]
                and a1["creative_format"] == a2["creative_format"]
            )
            text_1 = "%s %s %s" % (a1["hook_headline"], a1["first_3s_script"], a1["primary_copy"])
            text_2 = "%s %s %s" % (a2["hook_headline"], a2["first_3s_script"], a2["primary_copy"])
            sim = jaccard_similarity(text_1, text_2)
            dna_collision = False
            if isinstance(a1.get("creative_dna"), Mapping) and isinstance(a2.get("creative_dna"), Mapping):
                shared_dna = [
                    k for k in ("audience_hook", "pain_angle", "narrative_type", "visual_format", "cta_pattern")
                    if str(a1["creative_dna"].get(k) or "").strip().lower()
                    and str(a1["creative_dna"].get(k) or "").strip().lower() == str(a2["creative_dna"].get(k) or "").strip().lower()
                ]
                dna_collision = len(shared_dna) >= 4
            if same_axes or sim > similarity_ceiling or dna_collision:
                errors += 1
                findings.append(
                    {
                        "id": "EXP-ERR-ANDROMEDA-COLLAPSE-%s-%s" % (a1["arm_id"], a2["arm_id"]),
                        "severity": "error",
                        "similarity": round(sim, 4),
                        "dna_collision": dna_collision,
                        "summary": "Arms %s and %s share identical axes, high text similarity (%.2f > %.2f), or conceptual DNA collision; platforms may collapse them."
                        % (a1["arm_id"], a2["arm_id"], sim, similarity_ceiling),
                    }
                )

    verdict = aggregate_checks(errors=errors, warnings=warnings)
    plan_id = make_id("exp")
    spec_core = {
        "mandate_id": mandate["mandate_id"],
        "projection_id": projection_id,
        "projection_source_sha256": projection["source_sha256"],
        "channel": ch,
        "buying_platform": channel_playbook["buying_platform"],
        "channel_playbook_reviewed_at": channel_playbook["reviewed_at"],
        "currency": mandate["currency"],
        "campaign_name": campaign_name.strip(),
        "objective": objective,
        "control_nc_cac_minor": control_nc_cac_minor,
        "primary_metric": mandate["targets"]["north_star_event"],
        "maturation_window_days": mandate["targets"]["maturation_window_days"],
        "arms": normalized_arms,
    }
    plan_sha256 = canonical_sha256(spec_core)
    doc = {
        "schema": SCHEMA_EXPERIMENT_PLAN,
        "plan_id": plan_id,
        "plan_version": 1,
        "plan_sha256": plan_sha256,
        "status": "READY" if errors == 0 else "REJECTED",
        "verdict": verdict,
        "total_daily_budget_minor": total_daily_minor,
        "findings": findings,
        "created_at": utc_now_iso(),
        **spec_core,
    }
    store.save_artifact("plans", plan_id, doc)
    if errors == 0:
        store.update_state(latest_plan_id=plan_id)
    store.append_event("experiment_plan.compiled", {"plan_id": plan_id, "plan_sha256": plan_sha256, "verdict": verdict})
    return doc
