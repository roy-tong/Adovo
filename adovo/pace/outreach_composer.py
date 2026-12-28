"""Audit-First Cold Outreach Template Composer (`adovo.outreach-draft/1`).

Implements the PLG flywheel:
  Pre-run free deterministic audit -> personalize cold outreach with real `bad` findings
  -> drive prospect to interactive `/audit` report -> convert into controlled campaign sandbox.

Strictly draft-only (`auto_send: False`, `delivery_mode: "draft_only"`): respects OVO's
authorized-outbound & anti-spam discipline; never dispatches unsolicited mail automatically.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Mapping, Optional

from ..schemas import SCHEMA_OUTREACH_DRAFT, make_id, utc_now_iso

OUTREACH_TEMPLATES: Dict[str, Dict[str, str]] = {
    "cold_email_zh": {
        "template_id": "cold_email_zh",
        "label": "中文体检前置冷邮件（品牌负责人 / 投放主管）",
        "channel": "email",
        "subject": "帮 {{brand}} 顺手跑了份 30 秒投放前体检（{{score}}/100，{{review_subject}}）",
        "body": (
            "{{prospect}} 你好，\n\n"
            "看你们正在推 {{brand}}，顺手用开源工具 Adovo 对着陆页做了一次只读预体检（无需账号权限），"
            "当前投放就绪度是 {{score}}/100（预估可止损浪费区间 {{waste_band}}）。\n\n"
            "{{review_heading}}\n"
            "{{findings_bullets}}\n\n"
            "首要修复建议：{{top_fix}}\n\n"
            "完整交互体检单和按天整数预算沙盘放在这里，免登录直接看：\n"
            "{{audit_url}}\n\n"
            "如果你们这周准备开测新渠道，回个消息我可以按你们真实的订单/退款口径免费帮跑一轮 7 天止血对账。\n\n"
            "— {{sender}}"
        ),
    },
    "cold_email_en": {
        "template_id": "cold_email_en",
        "label": "English Audit-First Cold Email (Founder / Growth Lead)",
        "channel": "email",
        "subject": "Quick pre-spend audit for {{brand}} ({{score}}/100 — {{bad_count}} blockers found)",
        "body": (
            "Hi {{prospect}},\n\n"
            "I ran a quick read-only pre-spend check on {{brand}} before writing—no login or ad-account access needed. "
            "It scored {{score}}/100 (estimated avoidable waste band: {{waste_band}}).\n\n"
            "Top flagged issues:\n"
            "{{findings_bullets}}\n\n"
            "Fastest fix before scaling spend: {{top_fix}}\n\n"
            "You can inspect the exact deterministic checks and test a zero-float daily pacing plan here (no signup):\n"
            "{{audit_url}}\n\n"
            "Happy to send over a 7-day net-cash reconciliation sample if helpful. If not relevant, just ignore this note.\n\n"
            "Best,\n{{sender}}"
        ),
    },
    "x_dm_en": {
        "template_id": "x_dm_en",
        "label": "X / Twitter Short Audit DM (OSS / DevTool Maintainer)",
        "channel": "x_dm",
        "subject": "X DM — {{brand}} ({{score}}/100)",
        "body": (
            "Hey {{prospect}} — love what you're building with {{brand}}. "
            "Ran a 30s read-only pre-launch ad check on your landing page: {{score}}/100 "
            "({{bad_count}} red flag: {{top_issue}}). "
            "Fix: {{top_fix}}. Full no-login report + pacing sandbox: {{audit_url}}"
        ),
    },
    "wechat_dm_zh": {
        "template_id": "wechat_dm_zh",
        "label": "微信 / 飞书短消息（熟人转介绍 / 私域建联）",
        "channel": "wechat_dm",
        "subject": "微信私信 — {{brand}}（{{score}}/100）",
        "body": (
            "{{prospect}}，刚顺手用 Adovo 给 {{brand}} 跑了个只读投放前体检，得分 {{score}}/100。"
            "最容易漏钱的点是：{{top_issue}}。建议先做：{{top_fix}}。"
            "体检明细和预算沙盘不用注册直接能看：{{audit_url}}，有需要我把 7 天净毛利对账模板也发你。"
        ),
    },
}

_HYPE_PATTERNS = (
    (re.compile(r"\b10x\s+guaranteed\b", re.I), "Avoid unverified ROI guarantee claims ('10x guaranteed')."),
    (re.compile(r"保证翻倍|稳赚不赔|100%\s*回本"), "避免使用违反广告法与 OVO 诚实边界的承诺词（保证翻倍/稳赚/100%回本）。"),
)


def list_outreach_templates() -> List[Dict[str, str]]:
    return [
        {
            "template_id": t["template_id"],
            "label": t["label"],
            "channel": t["channel"],
            "subject": t["subject"],
            "body": t["body"],
        }
        for t in OUTREACH_TEMPLATES.values()
    ]


def _substitute(template_text: str, variables: Mapping[str, str]) -> str:
    out = template_text
    for key, val in variables.items():
        out = out.replace("{{%s}}" % key, val)
    return out


def compose_audit_outreach(
    audit_report: Mapping[str, Any],
    *,
    template_id: str = "cold_email_zh",
    prospect_name: str = "团队负责人",
    sender_name: str = "Roy · OVO Lab",
    audit_url: str = "https://roy-tong.github.io/ovo/adovo-audit/",
    custom_subject: Optional[str] = None,
    custom_body: Optional[str] = None,
) -> Dict[str, Any]:
    """Render an editable, audit-bound cold outreach draft with honesty guardrails."""
    tpl_key = (template_id or "cold_email_zh").strip()
    if tpl_key not in OUTREACH_TEMPLATES:
        raise ValueError("unknown template_id %r (allowed: %s)" % (tpl_key, ", ".join(OUTREACH_TEMPLATES)))
    tpl = OUTREACH_TEMPLATES[tpl_key]

    checks = list(audit_report.get("checks") or [])
    bad_checks = [c for c in checks if c.get("status") == "bad"]
    focus_checks = bad_checks if bad_checks else [c for c in checks if c.get("status") == "warn"]
    top_check = focus_checks[0] if focus_checks else (checks[0] if checks else {})

    bullets = "\n".join(
        "- [%s] %s" % (c.get("label") or c.get("check_id"), c.get("summary") or "")
        for c in focus_checks[:3]
    ) or "- 确定性基线全部通过（建议用沙盘核验 7 天最小测试预算）"

    variables = {
        "brand": str(audit_report.get("brand_name") or "your storefront"),
        "prospect": (prospect_name or "there").strip(),
        "score": str(audit_report.get("score", 0)),
        "bad_count": str(len(bad_checks)),
        "review_subject": "发现 %d 处阻塞" % len(bad_checks) if bad_checks else "%d 项后台待核" % len(focus_checks),
        "review_heading": "标红最急的 %d 处问题：" % len(bad_checks) if bad_checks else "待复核的 %d 项事项：" % len(focus_checks),
        "waste_band": str(audit_report.get("estimated_waste_pct_band") or "未估算"),
        "top_issue": str(top_check.get("summary") or "未发现阻塞项"),
        "top_fix": str(top_check.get("fix_action") or "保持当前基线并锁定 Mandate 预算红线"),
        "findings_bullets": bullets,
        "audit_url": (audit_url or "https://roy-tong.github.io/ovo/adovo-audit/").strip(),
        "sender": (sender_name or "OVO Lab").strip(),
    }

    raw_subject = custom_subject if custom_subject is not None else tpl["subject"]
    raw_body = custom_body if custom_body is not None else tpl["body"]
    rendered_subject = _substitute(raw_subject, variables)
    rendered_body = _substitute(raw_body, variables)

    guard_warnings: List[str] = []
    combined = rendered_subject + "\n" + rendered_body
    for rx, msg in _HYPE_PATTERNS:
        if rx.search(combined):
            guard_warnings.append(msg)

    return {
        "schema": SCHEMA_OUTREACH_DRAFT,
        "draft_id": make_id("out"),
        "created_at": utc_now_iso(),
        "audit_id": audit_report.get("audit_id"),
        "template_id": tpl_key,
        "channel": tpl["channel"],
        "delivery_mode": "draft_only",
        "auto_send": False,
        "variables": variables,
        "template_subject": raw_subject,
        "template_body": raw_body,
        "rendered_subject": rendered_subject,
        "rendered_body": rendered_body,
        "char_count": len(rendered_body),
        "guard_warnings": guard_warnings,
        "verdict": "PASS_WITH_GAP" if guard_warnings else "PASS",
    }
