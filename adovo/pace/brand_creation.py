"""Multi-angle 3-draft creation briefs and deterministic draft selection."""
from __future__ import annotations

import hashlib
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from ..schemas import make_id, utc_now_iso
from ..store import PaceStore
from ..verdicts import aggregate_from_items
from .brand_viewpoints import load_viewpoint_ledger
from .creative_playbooks import suggest_platform_rewrites

SCHEMA_BRAND_ANGLE_BRIEF = "adovo.brand-angle-brief/1"
SCHEMA_BRAND_DRAFT_SET = "adovo.brand-draft-set/1"

DRAFT_ANGLES = ("personal_experience", "contrarian", "question", "tutorial")
ANGLE_ALIASES = {
    "experience": "personal_experience",
    "problem": "question",
}
ANGLE_LABELS_ZH = {
    "personal_experience": "亲历",
    "contrarian": "反常识",
    "question": "问题",
    "tutorial": "教程",
}
DEFAULT_ANGLE_TYPES = ("personal_experience", "contrarian", "tutorial")
COMPARISON_DIMENSIONS = {
    "specificity": 0.25,
    "novelty": 0.25,
    "clarity": 0.25,
    "evidence": 0.25,
}
FORBIDDEN_RULES = [
    "never_copy_reference_author_numbers_or_biography",
    "never_fabricate_first_person_experience_for_non_experience_angles",
    "mark_unverified_placeholders_until_source_checked",
    "publish_at_most_one_draft_from_set",
]
SELECTION_RULE = "宿主拟三稿后提交 submit_three_drafts；Adovo 核验证据引用、角度差异与开头去重，只择优一稿发布，其余留作备选"


def _safe_id(value: Any) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]", "_", str(value))


def _normalize_angle(value: Any) -> str:
    raw = str(value or "").strip()
    mapped = ANGLE_ALIASES.get(raw, raw)
    return mapped if mapped in DRAFT_ANGLES else ""


def _normalize_brief_angles(angle_types: Sequence[str]) -> Tuple[str, ...]:
    normalized = [_normalize_angle(a) for a in angle_types]
    if len(normalized) != 3 or len(set(normalized)) != 3 or any(not a for a in normalized):
        raise ValueError("angle_types must be exactly 3 distinct angles from %r (got %r)" % (DRAFT_ANGLES, list(angle_types)))
    return tuple(normalized)


def _opening_guidance(angle: str, statement: str, reader_question: str) -> str:
    q = reader_question or "目标读者在具体决策中遇到的卡点"
    stmt_short = statement[:120]
    guides = {
        "personal_experience": (
            "用一次真实决策或实测现场切入「%s」，交代当时约束、动作和可核验结果，并回应「%s」；"
            "非亲历材料不得伪装成第一人称经历。" % (stmt_short, q)
        ),
        "contrarian": (
            "先给出一个与常见直觉相反的判断，再说明它如何回应「%s」，用具体边界和证据支撑「%s」，"
            "不靠夸张口号或空洞形容词。" % (q, stmt_short)
        ),
        "question": (
            "直接抛出读者真实问题「%s」的具体场景与约束，把「%s」拆成可检验的判断条件，避免泛泛提问。" % (q, stmt_short)
        ),
        "tutorial": (
            "围绕「%s」给出可照做的最小操作步骤（输入、检查项、验收标准），说明「%s」在步骤中如何落地，"
            "步骤必须绑定真实证据或明确标注待核验。" % (stmt_short, q)
        ),
    }
    return guides[angle]


def _required_new_element(angle: str) -> str:
    reqs = {
        "personal_experience": "至少一个可核验的真实案例细节（时间/约束/动作/结果）及对应 evidence_ref；未核验处显式标注占位",
        "contrarian": "一条具体反例或失效边界（说明何时不成立），并引用 evidence_id 支撑核心论据",
        "question": "一个来自真实读者的具体提问或困惑场景，以及回答问题所需的实测/证据编号",
        "tutorial": "一套带验收标准的具体步骤或检查清单，每一步注明对应证据或待核验项",
    }
    return reqs[angle]


def _platform_opening_rule(target_platform: str, topic: str) -> str:
    try:
        result = suggest_platform_rewrites(target_platform, topic=topic[:22] or "个人决策复盘")
        rule = result.get("opening_rule")
        return str(rule) if rule else ""
    except Exception:
        return ""


def build_three_draft_brief(
    store: PaceStore,
    *,
    account_id: str = "default",
    viewpoint_id: str,
    target_platform: str,
    angle_types: Sequence[str] = DEFAULT_ANGLE_TYPES,
    reader_question: str = "",
    reference_structures: Sequence[Mapping[str, Any]] = (),
) -> Dict[str, Any]:
    ledger = load_viewpoint_ledger(store, account_id=account_id)
    vp = (ledger.get("viewpoints") or {}).get(viewpoint_id)
    if not vp:
        raise ValueError("viewpoint %r not found in viewpoint ledger for account %r" % (viewpoint_id, account_id))
    angles = _normalize_brief_angles(angle_types)
    evidence = list(vp.get("evidence") or [])
    verified_ids = [str(e["evidence_id"]) for e in evidence if e.get("verified") and e.get("evidence_id")]
    all_ids = [str(e["evidence_id"]) for e in evidence if e.get("evidence_id")]
    allowed_ids = verified_ids if verified_ids else all_ids
    preference_note = (
        "优先使用 verified=True 的已核验证据；allowed_evidence_ids 仅列已核验证据"
        if verified_ids
        else "当前观点暂无 verified=True 证据，allowed_evidence_ids 暂列全部证据；优先核验后再写，未核验处必须标占位"
    )
    statement = str(vp.get("statement") or "")
    angle_slots = []
    for angle in angles:
        angle_slots.append({
            "angle_type": angle,
            "label_zh": ANGLE_LABELS_ZH[angle],
            "opening_guidance": _opening_guidance(angle, statement, reader_question),
            "allowed_evidence_ids": list(allowed_ids),
            "preferred_evidence_ids": list(verified_ids),
            "evidence_preference_note": preference_note,
            "required_new_element": _required_new_element(angle),
        })
    allowed_structures: List[str] = []
    for item in list(reference_structures)[:5]:
        if not isinstance(item, Mapping):
            continue
        pattern = item.get("structure_pattern") or item.get("structure") or item.get("hook_mechanism")
        if pattern and str(pattern).strip() and str(pattern).strip() not in allowed_structures:
            allowed_structures.append(str(pattern).strip())
    doc = {
        "schema": SCHEMA_BRAND_ANGLE_BRIEF,
        "brief_id": make_id("btb"),
        "account_id": account_id,
        "viewpoint_id": viewpoint_id,
        "viewpoint_statement": statement,
        "theme": vp.get("theme") or "",
        "target_platform": target_platform,
        "reader_question": reader_question,
        "angle_slots": angle_slots,
        "available_evidence": [
            {
                "evidence_id": e.get("evidence_id"),
                "kind": e.get("kind"),
                "summary": e.get("summary"),
                "source_ref": e.get("source_ref"),
                "verified": bool(e.get("verified")),
            }
            for e in evidence
        ],
        "comparison_dimensions": dict(COMPARISON_DIMENSIONS),
        "allowed_structures": allowed_structures,
        "forbidden_rules": list(FORBIDDEN_RULES),
        "platform_opening_rule": _platform_opening_rule(target_platform, statement),
        "selection_rule": SELECTION_RULE,
        "created_at": utc_now_iso(),
    }
    store.save_artifact("briefs", _safe_id(doc["brief_id"]), doc)
    return doc


def _validate_scores(raw: Any, index: int) -> Dict[str, float]:
    if not isinstance(raw, Mapping):
        raise ValueError("draft %d missing scores mapping" % index)
    out: Dict[str, float] = {}
    for dim in COMPARISON_DIMENSIONS:
        val = raw.get(dim)
        if isinstance(val, bool) or not isinstance(val, (int, float)) or not (1 <= float(val) <= 5):
            raise ValueError("draft %d score %s must be numeric in 1..5 (got %r)" % (index, dim, val))
        out[dim] = float(val)
    return out


def _normalize_opening(text: str) -> str:
    lowered = text.lower()
    return re.sub(r"[\s\W_]+", "", lowered, flags=re.UNICODE)


def _char_ngrams(text: str, n: int = 3) -> set:
    if len(text) < n:
        return {text} if text else set()
    return {text[i:i + n] for i in range(len(text) - n + 1)}


def _opening_similarity(a: str, b: str) -> float:
    ga = _char_ngrams(_normalize_opening(a))
    gb = _char_ngrams(_normalize_opening(b))
    if not ga and not gb:
        return 1.0
    if not ga or not gb:
        return 0.0
    return len(ga & gb) / len(ga | gb)


def _finding(ftype: str, severity: str, verdict: str, summary: str, **extra: Any) -> Dict[str, Any]:
    item = {
        "type": ftype,
        "code": ftype,
        "severity": severity,
        "verdict": verdict,
        "summary": summary,
    }
    item.update(extra)
    return item


REVIEW_DIMENSIONS = ("specificity", "novelty", "clarity", "evidence")
NEAR_DUPLICATE_THRESHOLD = 0.75


def submit_three_drafts(
    store: PaceStore,
    *,
    account_id: str = "default",
    viewpoint_id: str,
    drafts: Sequence[Mapping[str, Any]],
    brief_id: Optional[str] = None,
    target_platform: str = "",
    allow_external_evidence_refs: bool = False,
    blind_seed: str = "",
) -> Dict[str, Any]:
    """Record 3 drafts and their integrity checks; host self-scores never select a winner."""
    if len(drafts) != 3:
        raise ValueError("submit_three_drafts requires exactly 3 drafts (got %d)" % len(drafts))
    ledger = load_viewpoint_ledger(store, account_id=account_id)
    vp = (ledger.get("viewpoints") or {}).get(viewpoint_id)
    if not vp:
        raise ValueError("viewpoint %r not found in viewpoint ledger for account %r" % (viewpoint_id, account_id))
    evidence = list(vp.get("evidence") or [])
    valid_ids = {str(e["evidence_id"]) for e in evidence if e.get("evidence_id")}
    for e in evidence:
        if e.get("canonical_case_id"):
            valid_ids.add(str(e["canonical_case_id"]))
    if vp.get("canonical_case_id"):
        valid_ids.add(str(vp["canonical_case_id"]))

    findings: List[Dict[str, Any]] = []
    prepared: List[Dict[str, Any]] = []
    for i, raw in enumerate(drafts):
        scores = _validate_scores(raw.get("scores"), i)
        body = str(raw.get("body") or raw.get("text") or "")
        opening = str(raw.get("opening") or "").strip()
        if not opening:
            lines = [ln.strip() for ln in body.splitlines() if ln.strip()]
            opening = lines[0] if lines else ""
        if not opening:
            raise ValueError("draft %d must have non-empty opening or body/text first line" % i)
        if not body:
            body = opening
        angle = _normalize_angle(raw.get("angle_type"))
        label = str(raw.get("draft_id") or ("%s_%d" % (angle or "draft", i + 1)))
        if not angle:
            findings.append(_finding(
                "angle_type_missing_or_unknown", "warning", "PASS_WITH_GAP",
                "草稿 %s 的 angle_type 缺失或不在允许集合内" % label, draft_index=i,
            ))
        refs = []
        for r in (raw.get("evidence_refs") or []):
            s = str(r)
            if s not in refs:
                refs.append(s)
        unknown_refs = [] if allow_external_evidence_refs else [r for r in refs if r not in valid_ids]
        adjusted = dict(scores)
        eligible = True
        if unknown_refs:
            eligible = False
            findings.append(_finding(
                "evidence_ref_unknown", "error", "FAIL",
                "草稿 %s 引用了观点证据账本中不存在的证据编号：%s" % (label, ", ".join(unknown_refs)),
                draft_index=i, unknown_refs=unknown_refs,
            ))
        if not refs and adjusted["evidence"] > 2.0:
            adjusted["evidence"] = 2.0
            findings.append(_finding(
                "score_overclaim_evidence_without_refs", "warning", "PASS_WITH_GAP",
                "草稿 %s 无 evidence_refs 但自评证据分 %.1f，自评参考证据分封顶为 2.0" % (label, scores["evidence"]),
                draft_index=i,
            ))
        if angle == "personal_experience" and not refs:
            findings.append(_finding(
                "personal_experience_without_case_ref", "warning", "PASS_WITH_GAP",
                "草稿 %s 为亲历角度但未提供真实案例/证据引用，需补案例引用或显式标注未核占位" % label,
                draft_index=i,
            ))
        self_score_100 = round(sum(adjusted.values()) / 4.0 * 20, 2)
        prepared.append({
            "draft_id": str(raw.get("draft_id") or make_id("drf")),
            "angle_type": angle,
            "opening": opening,
            "body": body,
            "evidence_refs": refs,
            "scores": dict(scores),
            "self_reported_scores": dict(scores),
            "self_adjusted_scores": dict(adjusted),
            "effective_scores": dict(adjusted),
            "self_score_100": self_score_100,
            "eligible_for_selection": eligible,
            "evidence_integrity_status": "OK" if eligible else "FAIL_UNKNOWN_REFS",
            "near_duplicate_flagged": False,
            "publish_role": "awaiting_blind_review" if eligible else "rejected_evidence_unverified",
        })

    non_empty_angles = {d["angle_type"] for d in prepared if d["angle_type"]}
    if len(non_empty_angles) < 3:
        findings.append(_finding(
            "angle_diversity_insufficient", "warning", "PASS_WITH_GAP",
            "三稿非空角度去重后仅 %d 个（要求 3 个不同角度）" % len(non_empty_angles),
        ))

    near_pairs: List[Dict[str, Any]] = []
    pair_set = set()
    for i in range(3):
        for j in range(i + 1, 3):
            sim = _opening_similarity(prepared[i]["opening"], prepared[j]["opening"])
            if sim >= NEAR_DUPLICATE_THRESHOLD:
                near_pairs.append({"index_a": i, "index_b": j, "similarity": round(sim, 4)})
                pair_set.add((i, j))
    clique = pair_set == {(0, 1), (0, 2), (1, 2)}
    if clique:
        findings.append(_finding(
            "all_openings_near_duplicate", "error", "FAIL",
            "三稿开头两两 3-gram Jaccard 相似度均 >= 0.75，属于同一开头的重复改写，禁止择优发布",
        ))
    else:
        for pair in near_pairs:
            a, b = pair["index_a"], pair["index_b"]
            prepared[a]["near_duplicate_flagged"] = True
            prepared[b]["near_duplicate_flagged"] = True
            findings.append(_finding(
                "near_duplicate_opening", "warning", "PASS_WITH_GAP",
                "草稿 %d 与草稿 %d 开头相似度 %.4f（>= 0.75）" % (a, b, pair["similarity"]),
            ))

    has_eligible = any(d["eligible_for_selection"] for d in prepared)
    integrity_blocked = (not has_eligible) or clique
    self_pool = prepared if not integrity_blocked else []
    self_pool = [d for d in self_pool if d["eligible_for_selection"]]
    leader = max(self_pool, key=lambda d: d["self_score_100"]) if self_pool else None
    selection_status = "BLOCKED_INTEGRITY" if integrity_blocked else "AWAITING_BLIND_REVIEW"
    agg = aggregate_from_items(findings)
    verdict = agg if agg in ("FAIL", "BLOCKED") else "PASS_WITH_GAP"
    rationale = (
        "三稿存在完整性阻断（未核验证据引用或开头全部近似重复），禁止自动择优，需修正证据或重写开头。"
        if integrity_blocked else
        "已完成证据引用与开头重复核验；宿主自评分仅作参考，正式选定稿须待独立盲评后确定。"
    )
    doc = {
        "schema": SCHEMA_BRAND_DRAFT_SET,
        "draft_set_id": make_id("bds"),
        "brief_id": brief_id,
        "account_id": account_id,
        "viewpoint_id": viewpoint_id,
        "platform": target_platform,
        "drafts": prepared,
        "selected_draft_id": None,
        "selection_status": selection_status,
        "self_score_leader_id": leader["draft_id"] if leader else None,
        "self_score_leader_note": "自评最高分仅供参考，不是选定稿；正式 selected_draft_id 需独立盲评",
        "self_score_is_decision": False,
        "near_duplicate_pairs": near_pairs,
        "all_openings_blocked": clique,
        "integrity_blocked": integrity_blocked,
        "comparison_dimensions": dict(COMPARISON_DIMENSIONS),
        "verdict": verdict,
        "findings": list(findings),
        "submit_findings": list(findings),
        "selection_rationale": rationale,
        "blind_packet": None,
        "blind_mapping": {},
        "blind_reviews": [],
        "blind_aggregate": None,
        "selection_basis": "independent_blind_review_required",
        "auto_publish": False,
        "delivery_mode": "draft_only",
        "created_at": utc_now_iso(),
    }
    store.save_artifact("decisions", _safe_id(doc["draft_set_id"]), doc)
    return doc


def _load_draft_set(store: PaceStore, draft_set_id: str) -> Dict[str, Any]:
    try:
        return store.load_artifact("decisions", _safe_id(draft_set_id))
    except FileNotFoundError:
        raise ValueError("unknown draft_set_id") from None


def build_blind_review_packet(store: PaceStore, *, draft_set_id: str, blind_seed: str = "") -> Dict[str, Any]:
    """Assign deterministic blind IDs and store the mapping, returning only a clean reviewer packet."""
    draft_set = _load_draft_set(store, draft_set_id)
    seed = blind_seed or draft_set_id
    ordered = sorted(
        draft_set.get("drafts") or [],
        key=lambda d: (
            hashlib.sha256(("%s|%s" % (seed, d["draft_id"])).encode("utf-8")).hexdigest(),
            str(d["draft_id"]),
        ),
    )
    items = []
    mapping: Dict[str, str] = {}
    for idx, draft in enumerate(ordered, start=1):
        blind_id = "P-%02d" % idx
        mapping[blind_id] = draft["draft_id"]
        items.append({"blind_id": blind_id, "opening": draft["opening"], "body": draft["body"]})
    items.sort(key=lambda it: it["blind_id"])
    packet_id = "bp_" + hashlib.sha256(("%s|%s" % (draft_set_id, blind_seed)).encode("utf-8")).hexdigest()[:16]

    prev_packet = draft_set.get("blind_packet") or {}
    prev_pid = prev_packet.get("packet_id")
    draft_set["blind_packet"] = {"packet_id": packet_id, "blind_seed": blind_seed, "created_at": utc_now_iso()}
    draft_set["blind_mapping"] = mapping
    if prev_pid != packet_id:
        draft_set["blind_reviews"] = []
        draft_set["blind_aggregate"] = None
        draft_set.pop("inter_reviewer_agreement", None)
        draft_set["independent_review_complete"] = False
        for d in draft_set.get("drafts") or []:
            for k in ("blind_mean_scores", "blind_score_100", "blind_rank"):
                d.pop(k, None)
            d["publish_role"] = "awaiting_blind_review" if d.get("eligible_for_selection") else "rejected_evidence_unverified"
        if draft_set.get("selection_status") == "BLIND_REVIEWED_SELECTED":
            draft_set["selected_draft_id"] = None
            draft_set["selection_status"] = "AWAITING_BLIND_REVIEW" if not draft_set.get("integrity_blocked") else "BLOCKED_INTEGRITY"
            draft_set["selection_basis"] = "independent_blind_review_required"
            draft_set["selection_rationale"] = "盲评包已重建且顺序改变，旧盲评与选定结果作废，需重新独立盲评。"
            findings = list(draft_set.get("submit_findings") or [])
            draft_set["findings"] = findings
            agg = aggregate_from_items(findings)
            draft_set["verdict"] = agg if agg in ("FAIL", "BLOCKED") else "PASS_WITH_GAP"
    store.save_artifact("decisions", _safe_id(draft_set_id), draft_set)
    example_score: Dict[str, Any] = {dim: "1-5" for dim in REVIEW_DIMENSIONS}
    example_score["quotes"] = {dim: "..." for dim in REVIEW_DIMENSIONS}
    return {
        "packet_type": "blind_draft_review_packet",
        "packet_id": packet_id,
        "draft_set_id": draft_set_id,
        "items": items,
        "dimensions": list(REVIEW_DIMENSIONS),
        "score_scale": "integer 1..5 for each dimension",
        "reviewer_instructions": "逐稿独立评分，每维给出 scores 与 quotes（quotes 必须逐字摘自该稿 opening 或 body 原文）。不知道角度标签、不知道作者自评分，禁止猜测哪篇是目标稿。",
        "response_format": {
            "reviewer_id": "string",
            "reviewer_role": "independent_blind",
            "scores": {items[0]["blind_id"]: example_score} if items else {},
        },
    }


def _norm_quote(text: Any) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()


def _latest_per_reviewer(entries: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    latest: Dict[str, Dict[str, Any]] = {}
    for entry in entries:
        rid = str(entry.get("reviewer_id") or "")
        cur = latest.get(rid)
        rank = (int(entry.get("revision") or 0), str(entry.get("recorded_at") or ""))
        if cur is None or rank > (int(cur.get("revision") or 0), str(cur.get("recorded_at") or "")):
            latest[rid] = dict(entry)
    return [latest[k] for k in sorted(latest)]


def _blind_rationale(winner: Dict[str, Any], runner: Optional[Dict[str, Any]], n_ind: int) -> str:
    def _fmt(d: Dict[str, Any]) -> str:
        ws = d["blind_mean_scores"]
        return (
            "「%s」盲评百分制 %.2f 分（具体度 %.2f、新颖度 %.2f、清晰度 %.2f、证据分 %.2f）"
            % (d["draft_id"], d["blind_score_100"], ws["specificity"], ws["novelty"], ws["clarity"], ws["evidence"])
        )
    text = "基于 %d 名独立盲评评审的均值，选定 %s" % (n_ind, _fmt(winner))
    if runner:
        text += "；次优备选为 %s，留作 alternate_hold 不同期发布" % _fmt(runner)
    else:
        text += "；无其他具备有效证据资格的备选稿"
    return text + "。"


def submit_blind_draft_review(
    store: PaceStore,
    *,
    draft_set_id: str,
    review: Mapping[str, Any],
    min_independent_reviewers: int = 1,
) -> Dict[str, Any]:
    """Submit a blind review, verify verbatim quotes, and select only on independent blind means."""
    draft_set = _load_draft_set(store, draft_set_id)
    mapping = draft_set.get("blind_mapping") or {}
    if not mapping:
        raise ValueError("build blind review packet first")
    if isinstance(min_independent_reviewers, bool) or not isinstance(min_independent_reviewers, int) or min_independent_reviewers < 1:
        raise ValueError("min_independent_reviewers must be an integer >= 1")
    if not isinstance(review, Mapping):
        raise ValueError("review must be a mapping")
    reviewer_id = str(review.get("reviewer_id") or "").strip()
    if not reviewer_id:
        raise ValueError("reviewer_id must be a non-empty string")
    reviewer_role = review.get("reviewer_role")
    if reviewer_role not in ("independent_blind", "author_self", "host_self"):
        raise ValueError("invalid reviewer_role: %r" % (reviewer_role,))
    packet_id = (draft_set.get("blind_packet") or {}).get("packet_id")
    if review.get("packet_id") is not None and review.get("packet_id") != packet_id:
        raise ValueError("review packet_id does not match current blind packet")

    scores_in = review.get("scores") or review.get("blind_scores")
    if not isinstance(scores_in, Mapping):
        raise ValueError("review scores must be a mapping keyed by blind_id")
    blind_ids = set(mapping.keys())
    if set(scores_in.keys()) != blind_ids:
        raise ValueError("review scores must cover exactly the blind_ids %r" % sorted(blind_ids))
    by_draft_id = {d["draft_id"]: d for d in draft_set.get("drafts") or []}

    norm_scores: Dict[str, Dict[str, float]] = {}
    norm_quotes: Dict[str, Dict[str, str]] = {}
    for blind_id in sorted(blind_ids):
        draft = by_draft_id.get(mapping[blind_id])
        if draft is None:
            raise ValueError("blind_mapping references unknown draft_id for %s" % blind_id)
        haystack = _norm_quote("%s\n%s" % (draft.get("opening") or "", draft.get("body") or ""))
        entry = scores_in.get(blind_id)
        if not isinstance(entry, Mapping):
            raise ValueError("scores entry for %s must be a mapping" % blind_id)
        quotes_in = entry.get("quotes") or {}
        if not isinstance(quotes_in, Mapping):
            raise ValueError("quotes for %s must be a mapping" % blind_id)
        norm_scores[blind_id] = {}
        norm_quotes[blind_id] = {}
        for dim in REVIEW_DIMENSIONS:
            val = entry.get(dim)
            if isinstance(val, bool) or not isinstance(val, (int, float)) or not (1 <= float(val) <= 5):
                raise ValueError("blind score %s.%s must be numeric in 1..5 (got %r)" % (blind_id, dim, val))
            quote = quotes_in.get(dim)
            norm_q = _norm_quote(quote)
            if not isinstance(quote, str) or len(norm_q) < 4 or norm_q not in haystack:
                raise ValueError("evidence quote not found in draft text for %s.%s" % (blind_id, dim))
            norm_scores[blind_id][dim] = float(val)
            norm_quotes[blind_id][dim] = quote

    review_key = str(review.get("review_id") or ("%s:round_%s" % (reviewer_id, review.get("round", 1))))
    reviews_list = [dict(r) for r in (draft_set.get("blind_reviews") or [])]
    existing_idx = next((i for i, r in enumerate(reviews_list) if r.get("review_key") == review_key), None)
    record_status = "created"
    if existing_idx is not None:
        prev = reviews_list[existing_idx]
        same_payload = (
            prev.get("reviewer_id") == reviewer_id
            and prev.get("reviewer_role") == reviewer_role
            and prev.get("scores") == norm_scores
            and prev.get("quotes") == norm_quotes
        )
        if same_payload:
            record_status = "duplicate_ignored"
        else:
            record_status = "replaced_revision"
            reviews_list[existing_idx] = {
                "review_key": review_key,
                "reviewer_id": reviewer_id,
                "reviewer_role": reviewer_role,
                "scores": norm_scores,
                "quotes": norm_quotes,
                "revision": int(prev.get("revision") or 1) + 1,
                "recorded_at": prev.get("recorded_at") or utc_now_iso(),
            }
    if record_status == "created":
        reviews_list.append({
            "review_key": review_key,
            "reviewer_id": reviewer_id,
            "reviewer_role": reviewer_role,
            "scores": norm_scores,
            "quotes": norm_quotes,
            "revision": 1,
            "recorded_at": utc_now_iso(),
        })
    draft_set["blind_reviews"] = reviews_list

    latest = _latest_per_reviewer(reviews_list)
    ind_latest = [r for r in latest if r.get("reviewer_role") == "independent_blind"]
    self_latest = [r for r in latest if r.get("reviewer_role") != "independent_blind"]
    n_ind = len(ind_latest)
    n_self = len(self_latest)

    integrity_blocked = bool(draft_set.get("integrity_blocked")) or not any(
        d.get("eligible_for_selection") for d in draft_set.get("drafts") or []
    )
    complete = n_ind >= min_independent_reviewers and not integrity_blocked

    blind_drafts: Dict[str, Any] = {}
    top_pick_counts: Dict[str, int] = {}
    reviewer_top_picks: List[Dict[str, str]] = []
    if n_ind > 0:
        did_to_bid = {did: bid for bid, did in mapping.items()}
        for draft in draft_set.get("drafts") or []:
            did = draft["draft_id"]
            bid = did_to_bid.get(did, "")
            means = {
                dim: sum(r["scores"][bid][dim] for r in ind_latest if bid in r["scores"]) / n_ind
                for dim in REVIEW_DIMENSIONS
            }
            mean4 = sum(means.values()) / 4.0
            blind_drafts[did] = {
                "blind_mean_scores": {dim: round(v, 4) for dim, v in means.items()},
                "blind_score_100": round(mean4 * 20, 2),
            }
        for r in sorted(ind_latest, key=lambda x: str(x["reviewer_id"])):
            best_bid = min(
                blind_ids,
                key=lambda b: (
                    -sum(r["scores"][b][dim] for dim in REVIEW_DIMENSIONS),
                    -r["scores"][b]["evidence"],
                    b,
                ),
            )
            did = mapping[best_bid]
            top_pick_counts[did] = top_pick_counts.get(did, 0) + 1
            reviewer_top_picks.append({"reviewer_id": str(r["reviewer_id"]), "draft_id": did})
    agreement = {
        "top_pick_counts": top_pick_counts,
        "reviewer_top_picks": reviewer_top_picks,
        "top_pick_unanimous": len(top_pick_counts) == 1,
    }
    draft_set["blind_aggregate"] = {
        "independent_reviewer_count": n_ind,
        "self_review_count": n_self,
        "min_independent_reviewers": min_independent_reviewers,
        "independent_review_complete": complete,
        "drafts": blind_drafts,
        "inter_reviewer_agreement": agreement,
    }
    draft_set["independent_reviewer_count"] = n_ind
    draft_set["inter_reviewer_agreement"] = agreement
    draft_set["auto_publish"] = False

    if complete:
        inv_mapping = {did: bid for bid, did in mapping.items()}
        drafts_by_id = {d["draft_id"]: d for d in draft_set["drafts"]}
        eligible_ids = [d["draft_id"] for d in draft_set["drafts"] if d.get("eligible_for_selection")]
        ineligible_ids = [d["draft_id"] for d in draft_set["drafts"] if not d.get("eligible_for_selection")]
        ranked_eligible = sorted(
            eligible_ids,
            key=lambda did: (
                -blind_drafts[did]["blind_score_100"],
                -blind_drafts[did]["blind_mean_scores"]["evidence"],
                -blind_drafts[did]["blind_mean_scores"]["specificity"],
                inv_mapping.get(did, ""),
            ),
        )
        ranked_ineligible = sorted(
            ineligible_ids,
            key=lambda did: (-blind_drafts[did]["blind_score_100"], inv_mapping.get(did, "")),
        )
        winner_id = ranked_eligible[0]
        runner_id = ranked_eligible[1] if len(ranked_eligible) > 1 else None
        draft_set["selected_draft_id"] = winner_id
        draft_set["selection_status"] = "BLIND_REVIEWED_SELECTED"
        draft_set["selection_basis"] = "independent_blind_mean_scores"
        draft_set["independent_review_complete"] = True
        ordered_ids = ranked_eligible + ranked_ineligible
        for rank, did in enumerate(ordered_ids, start=1):
            d = drafts_by_id[did]
            d["blind_mean_scores"] = blind_drafts[did]["blind_mean_scores"]
            d["blind_score_100"] = blind_drafts[did]["blind_score_100"]
            d["blind_rank"] = rank
            if did == winner_id:
                d["publish_role"] = "selected_draft"
            elif d.get("eligible_for_selection"):
                d["publish_role"] = "alternate_hold"
            else:
                d["publish_role"] = "rejected_evidence_unverified"
        current_findings = list(draft_set.get("submit_findings") or [])
        if not agreement["top_pick_unanimous"]:
            current_findings.append(_finding(
                "reviewers_disagree_on_top_pick", "warning", "PASS_WITH_GAP",
                "独立评审对首选稿未达成一致，已按平均盲评分择优并保留分歧记录",
            ))
        draft_set["findings"] = current_findings
        draft_set["verdict"] = aggregate_from_items(current_findings)
        draft_set["selection_rationale"] = _blind_rationale(
            drafts_by_id[winner_id], drafts_by_id[runner_id] if runner_id else None, n_ind,
        )
    else:
        if not draft_set.get("independent_review_complete"):
            draft_set["selected_draft_id"] = None
            for d in draft_set.get("drafts") or []:
                d["publish_role"] = "awaiting_blind_review" if d.get("eligible_for_selection") else "rejected_evidence_unverified"
        draft_set["selection_status"] = (
            "BLOCKED_INTEGRITY" if integrity_blocked
            else ("AWAITING_BLIND_REVIEW" if n_ind == 0 else "AWAITING_MORE_INDEPENDENT_REVIEWERS")
        )
        draft_set["independent_review_complete"] = False
        draft_set["selection_basis"] = "independent_blind_review_required"
        submit_findings = list(draft_set.get("submit_findings") or [])
        draft_set["findings"] = submit_findings
        has_err = any(f.get("severity") == "error" or f.get("verdict") == "FAIL" for f in submit_findings)
        draft_set["verdict"] = "FAIL" if has_err else "PASS_WITH_GAP"

    store.save_artifact("decisions", _safe_id(draft_set_id), draft_set)
    out = dict(draft_set)
    out["record_status"] = record_status
    return out
