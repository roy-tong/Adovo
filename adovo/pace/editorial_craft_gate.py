"""Deterministic editorial copy, inline SVG chart & cover proportion preflight gate.

Layer 1 helper for `creative_intelligence` and `wechat_mp` (stdlib-only, zero fake 0-100 scoring).
Catches concrete reader-facing craft defects deterministically:
- Inline academic citation brackets ([1], <sup>1</sup>)
- Trailing academic reference/bibliography blocks in reader copy
- Verbose parenthetical explanations in source/WeChat attribution credits
- Academic/compliance disclaimer parentheses inside prose
- Non-financial `算账` metaphor clichés and contrived AI-flavored phrasing
- Mechanical `留个问题：` CTA tails
- Jarring boxed callout/summary cards (`✦ 金句高亮`) and mechanical caption suffixes
- Inline `<svg>` PPT-style text walls (>130 visible chars / >16 text nodes / embedded disclaimers)
- WeChat 2.35:1 cover SVG left-whitespace imbalance (artwork pushed to >=42% width) or tiny clutter text
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

_FENCED_CODE_RE = re.compile(r"```.*?```", re.DOTALL)
_INLINE_CODE_RE = re.compile(r"`[^`\n]+`")
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_SVG_BLOCK_RE = re.compile(r"<svg\b([^>]*)>(.*?)</svg>", re.IGNORECASE | re.DOTALL)
_SVG_TEXT_RE = re.compile(r"<text\b([^>]*)>(.*?)</text>", re.IGNORECASE | re.DOTALL)
_ATTR_NUM_RE_CACHE: Dict[str, re.Pattern[str]] = {}

_INLINE_CITE_RE = re.compile(r"(?:\[(\d{1,2})\](?!\()|<sup[^>]*>\s*\[?\d{1,2}\]?\s*</sup>)", re.IGNORECASE)

_TRAILING_REF_RE = re.compile(
    r"(?:参考来源与数据说明|参考资料与数据出处|参考来源与延伸阅读|数据来源与统计口径说明|参考文献"
    r"|(?:^|\n)\s*(?:#{1,3}\s*)?参考(?:来源|资料)\s*[：:]?\s*(?:\n|$))",
    re.MULTILINE,
)

_VERBOSE_CREDIT_RE = re.compile(
    r"[（(](?:[^（）()\n]{0,120}(?:均受其启发|受其启发与引用|均出自该文|均引自该文|原话与心愿均出自|观点均受其启发)"
    r"|本文(?:开篇|中段|结尾|关于)[^（）()\n]{2,120}(?:启发|引用|出自))[^（）()\n]*[）)]"
)

_DISCLAIMER_PAREN_RE = re.compile(
    r"[（(](?:(?:仅用于|仅为|注\s*[：:]\s*(?:这是为了|以上|本图|此图)|说明\s*[：:]\s*以上)[^（）()\n]{2,110}"
    r"(?:说明|示意|拆解|假设|不代表|非企业|非实测|实测数据|实测报表|仅供参考)"
    r"|(?:当然[，,]?\s*)?(?:相关性研究|单一案例|以上数据|上述数据)[^（）()\n]{2,90}"
    r"(?:不能简单|不代表|并非单向因果|仅供参考))[^（）()\n]*[）)]"
)

_LEDGER_AND_AI_CLICHE_RE = re.compile(
    r"(?:本来就是两本账|算错了一笔账|算清这笔账|算明白这笔账|这笔(?:隐形)?账"
    r"|(?:时间|教育|人生|青春|信任|组织|认知)账"
    r"|便宜得像自来水|犯不着|犯嘀咕|老想起|啃硬骨头|硬骨头|喂给大模型|喂给\s*AI)"
)

_MECHANICAL_CTA_RE = re.compile(r"(?:^|\n)\s*(?:最后)?留个(?:小)?问题\s*[：:]", re.MULTILINE)

_JARRING_CALLOUT_RE = re.compile(
    r"(?:✦\s*金句高亮|金句高亮\s*[·•：:]|管理落地速查|生存三律\s*[·•：:]"
    r"|[（(](?:定制水彩插画|定制编辑部版画|定制插画|定制水彩配图|编辑室静物|编辑室空间摄影)[）)])"
)

_SVG_DISCLAIMER_RE = re.compile(r"(?:仅用于说明|非实测|不代表具体|假设算例|仅供示意)")


def _strip_code_and_svg(text: str) -> str:
    cleaned = _FENCED_CODE_RE.sub(" ", text or "")
    cleaned = _SVG_BLOCK_RE.sub(" ", cleaned)
    cleaned = _INLINE_CODE_RE.sub(" ", cleaned)
    return cleaned


def _plain_text_for_prose_scan(body: str, html_body: Optional[str]) -> str:
    raw = body or ""
    if html_body:
        stripped_html = _HTML_TAG_RE.sub("\n", _SVG_BLOCK_RE.sub(" ", html_body))
        if raw.strip():
            return "%s\n%s" % (_strip_code_and_svg(raw), stripped_html)
        return stripped_html
    return _strip_code_and_svg(raw)


def _extract_attr_float(attrs: str, name: str) -> Optional[float]:
    pat = _ATTR_NUM_RE_CACHE.get(name)
    if pat is None:
        pat = re.compile(r'\b%s\s*=\s*["\']\s*([0-9]+(?:\.[0-9]+)?)' % re.escape(name), re.IGNORECASE)
        _ATTR_NUM_RE_CACHE[name] = pat
    m = pat.search(attrs or "")
    return float(m.group(1)) if m else None


def _extract_svg_dimensions(svg_attrs: str) -> tuple[Optional[float], Optional[float]]:
    vb = re.search(r'\bviewBox\s*=\s*["\']([^"\']+)["\']', svg_attrs or "", re.IGNORECASE)
    if vb:
        parts = re.split(r"[\s,]+", vb.group(1).strip())
        if len(parts) == 4:
            try:
                return float(parts[2]), float(parts[3])
            except ValueError:
                pass
    return _extract_attr_float(svg_attrs, "width"), _extract_attr_float(svg_attrs, "height")


def _scan_inline_svgs(source_html: str) -> List[Dict[str, Any]]:
    findings: List[Dict[str, Any]] = []
    if not source_html or "<svg" not in source_html.lower():
        return findings
    for idx, match in enumerate(_SVG_BLOCK_RE.finditer(source_html), start=1):
        svg_attrs, inner = match.group(1), match.group(2)
        w, h = _extract_svg_dimensions(svg_attrs)
        # Skip 2.35:1 cover SVGs if embedded in combined HTML; covers are checked separately.
        if w and h and abs(w - 900.0) <= 5.0 and abs(h - 383.0) <= 5.0:
            continue
        text_nodes = _SVG_TEXT_RE.findall(inner)
        if not text_nodes:
            continue
        texts = [_HTML_TAG_RE.sub("", body_part).strip() for _, body_part in text_nodes]
        joined = "".join(re.sub(r"\s+", "", t) for t in texts)
        char_count = len(joined)
        node_count = len(text_nodes)
        has_disclaimer = bool(_SVG_DISCLAIMER_RE.search(" ".join(texts)))
        if char_count > 130 or node_count > 16 or has_disclaimer:
            reasons: List[str] = []
            if char_count > 130:
                reasons.append("总字数 %d 字（>130）" % char_count)
            if node_count > 16:
                reasons.append("文字节点 %d 个（>16）" % node_count)
            if has_disclaimer:
                reasons.append("含底部免责/示意小字")
            findings.append({
                "id": "HP-SVG-PPT-DENSE",
                "severity": "warning",
                "verdict": "PASS_WITH_GAP",
                "excerpt": "inline_svg#%d (%s)" % (idx, "、".join(reasons)),
                "summary": "正文第 %d 张内嵌 SVG 过密像 PPT 总结页（%s）" % (idx, "、".join(reasons)),
                "suggestion": "精简为极简暖纸底数据/对比图（单图 <=80 字、大号字、单焦点对比/象限/2-3 步链路、零免责小字）。",
            })
    return findings


def _scan_cover_svg(cover_svg: str) -> List[Dict[str, Any]]:
    findings: List[Dict[str, Any]] = []
    if not cover_svg or "<svg" not in cover_svg.lower():
        return findings
    m = _SVG_BLOCK_RE.search(cover_svg)
    if not m:
        return findings
    svg_attrs, inner = m.group(1), m.group(2)
    svg_w, _ = _extract_svg_dimensions(svg_attrs)
    svg_w = svg_w or 900.0

    # Locate artwork start x from <clipPath>...<rect x=...> or <image x=...>
    art_xs: List[float] = []
    for clip_m in re.finditer(r"<clipPath\b[^>]*>(.*?)</clipPath>", inner, re.IGNORECASE | re.DOTALL):
        for rect_m in re.finditer(r"<rect\b([^>]*)>", clip_m.group(1), re.IGNORECASE):
            rx = _extract_attr_float(rect_m.group(1), "x")
            rw = _extract_attr_float(rect_m.group(1), "width")
            if rx is not None and rw is not None and rw >= svg_w * 0.30:
                art_xs.append(rx)
    if not art_xs:
        for img_m in re.finditer(r"<image\b([^>]*)>", inner, re.IGNORECASE):
            ix = _extract_attr_float(img_m.group(1), "x")
            if ix is not None:
                art_xs.append(ix)

    if art_xs:
        art_start = min(art_xs)
        left_ratio = art_start / float(svg_w)
        if left_ratio >= 0.42:
            findings.append({
                "id": "HP-COVER-PROPORTION",
                "severity": "warning",
                "verdict": "PASS_WITH_GAP",
                "excerpt": "art_x=%.0f / width=%.0f (%.0f%% left)" % (art_start, svg_w, left_ratio * 100.0),
                "summary": "封面左侧留白占比过高（画面起点 %.0f%%），易导致左侧空洞、右侧配图被挤压" % (left_ratio * 100.0),
                "suggestion": "建议调整为约 37/63 黄金比例（900x383 封面右侧画面起点约 x=312、宽约 588，左侧两行 48-54px 大号宋体 + 柔和过渡），并确保原图本身无多余左留白。",
            })

    text_nodes = _SVG_TEXT_RE.findall(inner)
    tiny_texts: List[str] = []
    for t_attrs, t_body in text_nodes:
        fs = _extract_attr_float(t_attrs, "font-size")
        clean_t = _HTML_TAG_RE.sub("", t_body).strip()
        if clean_t and fs is not None and fs < 22.0:
            tiny_texts.append(clean_t[:18])
    if len(text_nodes) > 4 or tiny_texts:
        detail = "含小号杂字（%s）" % "、".join(tiny_texts[:2]) if tiny_texts else "文字行过多（%d 行）" % len(text_nodes)
        findings.append({
            "id": "HP-COVER-CLUTTER",
            "severity": "warning",
            "verdict": "PASS_WITH_GAP",
            "excerpt": detail,
            "summary": "封面文字元素冗余（%s），削弱 0.5 秒第一眼辨识度" % detail,
            "suggestion": "封面仅保留 1 句自解释主金句（建议 2 行大号宋体 48-54px，<=12 字），删去眉标、副标、作者署名与小号标注。",
        })
    return findings


def scan_editorial_craft_preflight(
    *,
    title: str = "",
    body: str = "",
    platform: str = "wechat_official",
    html_body: Optional[str] = None,
    cover_svg: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Run deterministic reader-copy cleanliness, inline SVG density & cover proportion checks."""
    del platform  # Reserved for future platform-specific overrides; current checks apply across reader copy.
    findings: List[Dict[str, Any]] = []
    prose = _plain_text_for_prose_scan(body, html_body)
    combined_title_prose = "%s\n%s" % (title or "", prose)

    # 1. Inline academic citation brackets ([1], <sup>1</sup>)
    cite_source = "%s\n%s" % (body or "", html_body or "")
    cite_source = _FENCED_CODE_RE.sub(" ", _SVG_BLOCK_RE.sub(" ", cite_source))
    m_cite = _INLINE_CITE_RE.search(cite_source)
    if m_cite:
        findings.append({
            "id": "HP-CITE-INLINE",
            "severity": "warning",
            "verdict": "PASS_WITH_GAP",
            "excerpt": m_cite.group(0),
            "summary": "读者正文残留学术脚注角标「%s」，打断自然阅读流" % m_cite.group(0),
            "suggestion": "删除正文中的 [1]/[2] 角标，将完整核验出处留在编辑侧证据账本，正文用自然叙述交代事实来源。",
        })

    # 2. Trailing academic bibliography / reference section
    m_ref = _TRAILING_REF_RE.search(prose)
    if m_ref:
        findings.append({
            "id": "HP-TRAILING-REF",
            "severity": "warning",
            "verdict": "PASS_WITH_GAP",
            "excerpt": m_ref.group(0).strip(),
            "summary": "读者正文附带学术化参考资料/数据说明区块「%s」" % m_ref.group(0).strip(),
            "suggestion": "读者端正文不挂长串参考资料与数据出处表（移至编辑侧证据账本）；若借鉴了特定公众号观点，仅留极简「公众号名：《篇名》」列表。",
        })

    # 3. Verbose parenthetical credit explanation
    m_credit = _VERBOSE_CREDIT_RE.search(prose)
    if m_credit:
        findings.append({
            "id": "HP-VERBOSE-CREDIT",
            "severity": "warning",
            "verdict": "PASS_WITH_GAP",
            "excerpt": m_credit.group(0)[:48],
            "summary": "来源致谢附带冗长括号说明「%s」" % m_credit.group(0)[:36],
            "suggestion": "借鉴其他公众号观点时，只列「公众号名：《篇名》」即可，删除括号内解释哪段受其启发/引用的赘述。",
        })

    # 4. Academic / compliance disclaimer parentheses inside prose
    m_disc = _DISCLAIMER_PAREN_RE.search(prose)
    if m_disc:
        findings.append({
            "id": "HP-DISCLAIMER-PAREN",
            "severity": "warning",
            "verdict": "PASS_WITH_GAP",
            "excerpt": m_disc.group(0)[:48],
            "summary": "正文夹带学术/免责括号补丁「%s」，破坏口语质感" % m_disc.group(0)[:36],
            "suggestion": "删除括号免责补丁；估算示例用自然口语带过，详细口径留存编辑侧账本。",
        })

    # 5. Overused ledger metaphors & contrived AI clichés
    m_cliche = _LEDGER_AND_AI_CLICHE_RE.search(combined_title_prose)
    if m_cliche:
        findings.append({
            "id": "HP-LEDGER-CLICHE",
            "severity": "warning",
            "verdict": "PASS_WITH_GAP",
            "excerpt": m_cliche.group(0),
            "summary": "正文命中套话/AI味高频表达「%s」" % m_cliche.group(0),
            "suggestion": "删除「两本账/算账/便宜得像自来水/犯不着/硬骨头」等套话，改用直白具体的事实与动作描述。",
        })

    # 6. Mechanical CTA tail
    m_cta = _MECHANICAL_CTA_RE.search(prose)
    if m_cta:
        findings.append({
            "id": "HP-MECHANICAL-CTA",
            "severity": "warning",
            "verdict": "PASS_WITH_GAP",
            "excerpt": m_cta.group(0).strip(),
            "summary": "文末使用机械模板收尾「%s」" % m_cta.group(0).strip(),
            "suggestion": "删去「留个问题：」机械尾巴，让文章落在有力的原创收束句上或顺着正文自然引导讨论。",
        })

    # 7. Jarring boxed quote/summary cards & mechanical caption suffixes
    raw_callout_target = "%s\n%s" % (prose, _HTML_TAG_RE.sub(" ", html_body or ""))
    m_callout = _JARRING_CALLOUT_RE.search(raw_callout_target)
    if m_callout:
        findings.append({
            "id": "HP-JARRING-CALLOUT",
            "severity": "warning",
            "verdict": "PASS_WITH_GAP",
            "excerpt": m_callout.group(0),
            "summary": "正文包含割裂阅读流的总结卡/金句框或机械图注尾缀「%s」" % m_callout.group(0),
            "suggestion": "重点原句用自然行内高亮承接而非抽离金句框；图注一句话写清画面即可，去掉「（定制水彩插画）」等机械尾缀。",
        })

    # 8. Inline SVG PPT-style density check
    svg_source = html_body if html_body is not None else (body if "<svg" in (body or "").lower() else "")
    findings.extend(_scan_inline_svgs(svg_source))

    # 9. Cover SVG 37/63 proportion & clutter check
    if cover_svg:
        findings.extend(_scan_cover_svg(cover_svg))

    return findings
