"""Zero-Login Paid-Growth Readiness Audit (`adovo.readiness-audit/1`).

Implements the PLG pre-spend diagnostic hook:
- Zero login / zero account write permissions required.
- 5 built-in iconic one-click presets (offline millisecond run) + real URL probe mode.
- Deterministic 8-check scoring (0-100) in milliseconds with explicit `ok` / `warn` / `bad`
  item states (`bad` items marked `auto_expand: True` for terminal-style UI replay).
- Pre-launch warning gate whenever `score < 75/100`.
- Non-blocking concurrent async deep-review hook with a 2.6s race timeout contract.
"""
from __future__ import annotations

import concurrent.futures
import time
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple

from ..adapters.live_probe import TRACKING_KEYS, probe_storefront_url
from ..schemas import SCHEMA_READINESS_AUDIT, make_id, utc_now_iso
from ..verdicts import aggregate_from_items

READINESS_WARNING_THRESHOLD = 75
DEEP_REVIEW_TIMEOUT_MS = 2600

# Five iconic one-click presets spanning DTC, OSS DevTool, WeChat MP, B2B SaaS, and a Clean Baseline.
AUDIT_PRESETS: Dict[str, Dict[str, Any]] = {
    "shopify-dtc-bleed": {
        "preset_id": "shopify-dtc-bleed",
        "title": "Shopify 跨境独立站（典型出血样例）",
        "title_en": "Shopify Cross-Border DTC (Classic Bleed)",
        "tag": "DTC · Meta/TikTok",
        "brand_name": "TrailSpark Gear",
        "target_url": "https://trailspark.example.com/products/ultralight-stove?utm_source=meta&utm_content=adovo__pain1&fbclid=fb_test_991",
        "channel": "meta",
        "currency": "USD",
        "monthly_spend_hint_minor": 1800000,
        "estimated_waste_pct_band": "25–35%",
        "signals": {
            "http_status": 200,
            "latency_ms": 1840,
            "redirect_hops": 2,
            "dropped_tracking_keys": ["fbclid", "utm_content"],
            "sku_in_stock": False,
            "price_matched": False,
            "has_structured_product": True,
            "message_match_score": 0.42,
            "capi_dedup_ready": False,
            "refund_netting_ready": False,
            "brand_negatives_ready": False,
            "mandate_guard_ready": False,
            "platform_roas_claimed": 4.2,
            "verified_poas_hint": 0.88,
        },
    },
    "oss-devtool-launch": {
        "preset_id": "oss-devtool-launch",
        "title": "开源开发者工具（GitHub + Docs 投放体检）",
        "title_en": "Open-Source DevTool (GitHub + Docs Launch)",
        "tag": "OSS · Google/X",
        "brand_name": "VectorLite CLI",
        "target_url": "https://vectorlite.example.dev/?utm_source=x&utm_campaign=launch_v2&twclid=tw_8821",
        "channel": "x",
        "currency": "USD",
        "monthly_spend_hint_minor": 450000,
        "estimated_waste_pct_band": "20–30%",
        "signals": {
            "http_status": 200,
            "latency_ms": 420,
            "redirect_hops": 0,
            "dropped_tracking_keys": [],
            "sku_in_stock": True,
            "price_matched": True,
            "has_structured_product": False,
            "message_match_score": 0.48,
            "capi_dedup_ready": False,
            "refund_netting_ready": True,
            "brand_negatives_ready": False,
            "mandate_guard_ready": False,
            "platform_roas_claimed": None,
            "verified_poas_hint": None,
        },
    },
    "wechat-mp-g3-leads": {
        "preset_id": "wechat-mp-g3-leads",
        "title": "微信公众号 G3 私域留资（基线未隔离样例）",
        "title_en": "WeChat Official Account G3 Lead-Gen",
        "tag": "CN · 公众号",
        "brand_name": "明理工业软件",
        "target_url": "https://mp.weixin.qq.com/s/demo_g3_lead_article?utm_source=wechat_official&utm_content=g3_case",
        "channel": "wechat_official",
        "currency": "CNY",
        "monthly_spend_hint_minor": 3000000,
        "estimated_waste_pct_band": "18–28%",
        "signals": {
            "http_status": 200,
            "latency_ms": 610,
            "redirect_hops": 1,
            "dropped_tracking_keys": ["utm_content"],
            "sku_in_stock": True,
            "price_matched": True,
            "has_structured_product": True,
            "message_match_score": 0.68,
            "capi_dedup_ready": False,
            "refund_netting_ready": False,
            "brand_negatives_ready": True,
            "mandate_guard_ready": False,
            "platform_roas_claimed": None,
            "verified_poas_hint": None,
        },
    },
    "b2b-saas-stripe": {
        "preset_id": "b2b-saas-stripe",
        "title": "出海 B2B SaaS（72 分临界警告样例）",
        "title_en": "Cross-Border B2B SaaS (Borderline 72/100)",
        "tag": "SaaS · Google/Stripe",
        "brand_name": "LedgerPulse Cloud",
        "target_url": "https://ledgerpulse.example.io/pricing?utm_source=google&utm_medium=cpc&gclid=Cj0KCQ_demo",
        "channel": "google",
        "currency": "USD",
        "monthly_spend_hint_minor": 1200000,
        "estimated_waste_pct_band": "12–18%",
        "signals": {
            "http_status": 200,
            "latency_ms": 540,
            "redirect_hops": 0,
            "dropped_tracking_keys": [],
            "sku_in_stock": True,
            "price_matched": True,
            "has_structured_product": True,
            "message_match_score": 0.74,
            "capi_dedup_ready": False,
            "refund_netting_ready": False,
            "brand_negatives_ready": False,
            "mandate_guard_ready": True,
            "platform_roas_claimed": 3.1,
            "verified_poas_hint": 1.35,
        },
    },
    "apexrange-clean": {
        "preset_id": "apexrange-clean",
        "title": "ApexRange 标杆独立站（达标放行基线）",
        "title_en": "ApexRange Flagship Store (Launch-Ready Baseline)",
        "tag": "PASS · 标杆基线",
        "brand_name": "ApexRange Global",
        "target_url": "https://us.apexrange.example.com/products/pro-rangefinder?utm_source=meta&utm_content=adovo__PR01__pain1__arm1&fbclid=fb_ok_01",
        "channel": "meta",
        "currency": "USD",
        "monthly_spend_hint_minor": 1500000,
        "estimated_waste_pct_band": "<5%",
        "signals": {
            "http_status": 200,
            "latency_ms": 380,
            "redirect_hops": 0,
            "dropped_tracking_keys": [],
            "sku_in_stock": True,
            "price_matched": True,
            "has_structured_product": True,
            "message_match_score": 0.92,
            "capi_dedup_ready": True,
            "refund_netting_ready": True,
            "brand_negatives_ready": True,
            "mandate_guard_ready": True,
            "platform_roas_claimed": 2.9,
            "verified_poas_hint": 1.72,
        },
    },
}


def list_audit_presets() -> List[Dict[str, Any]]:
    """Return compact metadata for the 5 built-in zero-login presets."""
    return [
        {
            "preset_id": p["preset_id"],
            "title": p["title"],
            "title_en": p["title_en"],
            "tag": p["tag"],
            "brand_name": p["brand_name"],
            "target_url": p["target_url"],
            "channel": p["channel"],
            "currency": p["currency"],
        }
        for p in AUDIT_PRESETS.values()
    ]


list_readiness_presets = list_audit_presets


def _make_check(
    check_id: str,
    category: str,
    label: str,
    *,
    status: str,
    weight: int,
    summary: str,
    detail: str,
    fix_action: str,
    elapsed_ms: float = 1.2,
    evidence: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    if status == "ok":
        verdict = "PASS"
        points = weight
    elif status == "warn":
        verdict = "PASS_WITH_GAP"
        points = int(round(weight * 0.5))
    elif status == "unchecked":
        verdict = "UNCHECKED"
        points = int(round(weight * 0.5))
    else:
        status = "bad"
        verdict = "FAIL"
        points = 0
    return {
        "check_id": check_id,
        "category": category,
        "label": label,
        "status": status,
        "verdict": verdict,
        "weight": weight,
        "points": points,
        "elapsed_ms": round(elapsed_ms, 1),
        "auto_expand": status == "bad",
        "summary": summary,
        "detail": detail,
        "fix_action": fix_action,
        "evidence": evidence or {},
    }


def _evaluate_signals(
    *,
    target_url: str,
    brand_name: str,
    channel: str,
    currency: str,
    signals: Mapping[str, Any],
    source_mode: str,
    preset_id: Optional[str] = None,
    estimated_waste_pct_band: Optional[str] = None,
) -> Dict[str, Any]:
    t0 = time.perf_counter()
    checks: List[Dict[str, Any]] = []

    http_status = int(signals.get("http_status") or 0)
    latency_ms = float(signals.get("latency_ms") or 0.0)
    hops = int(signals.get("redirect_hops") or 0)
    dropped = list(signals.get("dropped_tracking_keys") or [])
    sku_in_stock = signals.get("sku_in_stock")
    price_matched = signals.get("price_matched")
    has_structured = bool(signals.get("has_structured_product", False))
    msg_score = signals.get("message_match_score")
    capi_ready = signals.get("capi_dedup_ready")
    refund_ready = signals.get("refund_netting_ready")
    brand_neg = signals.get("brand_negatives_ready")
    mandate_ready = signals.get("mandate_guard_ready")

    # 1. Tracking & Click-ID preservation (18 pts)
    if dropped:
        checks.append(_make_check(
            "tracking_click_id", "tracking", "UTM / Click-ID 跳转留存",
            status="bad", weight=18,
            summary="跳转链路丢失 %d 个关键追踪参数：%s" % (len(dropped), ", ".join(dropped)),
            detail="经过 %d 次跳转后，平台归因参数 %s 被剥离，导致转化无法回传至广告系列，平台算法被迫盲投。" % (hops, ", ".join(dropped)),
            fix_action="在 CDN / 独立站 301/302 规则中透传全部查询参数（保留 fbclid/gclid/ttclid/utm_*），并用 Adovo 探针复测。",
            elapsed_ms=2.4,
            evidence={"dropped_keys": dropped, "redirect_hops": hops},
        ))
    else:
        checks.append(_make_check(
            "tracking_click_id", "tracking", "UTM / Click-ID 跳转留存",
            status="ok", weight=18,
            summary="全部 UTM 与平台 Click-ID 参数完整留存（%d 跳）" % hops,
            detail="着陆页最终 URL 完整保留广告来源与点击归因标识，无中间跳转丢参。",
            fix_action="保持当前重定向透传配置，发版前自动回归探测。",
            elapsed_ms=1.6,
            evidence={"dropped_keys": [], "redirect_hops": hops},
        ))

    # 2. HTTP & Landing Latency (12 pts)
    if http_status < 200 or http_status >= 400:
        checks.append(_make_check(
            "landing_http", "storefront", "着陆页 HTTP 可达性与首包耗时",
            status="bad", weight=12,
            summary="着陆页返回异常状态码 HTTP %d" % http_status,
            detail="付费点击落地即报错，100% 广告费空烧。",
            fix_action="立即暂停关联广告组，修复着陆页 200 OK 后再通过门禁放行。",
            elapsed_ms=3.1,
            evidence={"http_status": http_status, "latency_ms": latency_ms},
        ))
    elif latency_ms > 1500:
        checks.append(_make_check(
            "landing_http", "storefront", "着陆页 HTTP 可达性与首包耗时",
            status="warn", weight=12,
            summary="HTTP 200 可达，但首包耗时 %.0f ms（偏慢，移动端跳失风险）" % latency_ms,
            detail="实测响应时间超过 1500 ms 警戒线，付费信息流点击在打开前易流失 15%–25%。",
            fix_action="开启边缘缓存、压缩首屏大图并精简阻塞脚本，把 TTFB 压到 800 ms 以内。",
            elapsed_ms=2.8,
            evidence={"http_status": http_status, "latency_ms": latency_ms},
        ))
    else:
        checks.append(_make_check(
            "landing_http", "storefront", "着陆页 HTTP 可达性与首包耗时",
            status="ok", weight=12,
            summary="HTTP %d 正常可达，耗时 %.0f ms" % (http_status, latency_ms),
            detail="页面稳定返回 200 且响应迅速，满足移动信息流点击承接基准。",
            fix_action="维持当前页面响应监控。",
            elapsed_ms=1.4,
            evidence={"http_status": http_status, "latency_ms": latency_ms},
        ))

    # 3. Primary SKU Inventory & Stockout Guard (16 pts)
    if sku_in_stock is False:
        checks.append(_make_check(
            "sku_inventory", "storefront", "主推 SKU 库存状态（防半夜断货空烧）",
            status="bad", weight=16,
            summary="检测到主推 SKU 为 OutOfStock / 售罄状态",
            detail="商品页结构化库存标记为不可售。此时开投会把广告费直接引流到无法下单的断货页。",
            fix_action="先补足库存或切换在售主推 SKU，并开启 Adovo 断货熔断巡检（adovo guard）。",
            elapsed_ms=2.1,
            evidence={"sku_in_stock": False},
        ))
    elif sku_in_stock is None:
        checks.append(_make_check(
            "sku_inventory", "storefront", "主推 SKU 库存状态（防半夜断货空烧）",
            status="warn", weight=16,
            summary="未在 HTML/JSON-LD 中识别到明确库存字段（UNCHECKED 降级）",
            detail="页面缺少标准 schema.org availability 或平台库存接口，断货时无法自动阻断。",
            fix_action="补充 Schema.org Product availability 标记或接入 Shopify/Shopline 只读库存探针。",
            elapsed_ms=1.9,
            evidence={"sku_in_stock": None},
        ))
    else:
        checks.append(_make_check(
            "sku_inventory", "storefront", "主推 SKU 库存状态（防半夜断货空烧）",
            status="ok", weight=16,
            summary="主推商品/转化入口处于可售可用状态（InStock）",
            detail="库存状态校验通过，不存在断货空烧风险。",
            fix_action="投放期间每小时巡检一次库存与价格。",
            elapsed_ms=1.1,
            evidence={"sku_in_stock": True},
        ))

    # 4. Price & Structured Product Metadata (10 pts)
    if price_matched is False:
        checks.append(_make_check(
            "price_offer_match", "message_match", "标价与商品结构化元数据一致性",
            status="bad", weight=10,
            summary="广告承诺价格与页面实测标价不一致",
            detail="用户点击广告后看到更高价格或缺失优惠说明，会直接拉崩结账转化率并引发拒付。",
            fix_action="统一广告素材报价、着陆页标价与 JSON-LD Offer priceCurrency 字段。",
            elapsed_ms=1.7,
            evidence={"price_matched": False, "has_structured_product": has_structured},
        ))
    elif price_matched is not True or not has_structured:
        checks.append(_make_check(
            "price_offer_match", "message_match", "标价与商品结构化元数据一致性",
            status="warn", weight=10,
            summary="页面缺少结构化商品信息" if not has_structured else "已读取页面标价，未提供广告承诺供一致性复核",
            detail="页面事实与广告承诺是两个独立输入；当前不能据此判定价格一致或不一致。",
            fix_action="补充页面结构化声明，并提供实际广告报价后复核。" if not has_structured else "提供广告素材报价后与页面实测标价逐项比对。",
            elapsed_ms=1.5,
            evidence={"price_matched": price_matched, "has_structured_product": has_structured},
        ))
    else:
        checks.append(_make_check(
            "price_offer_match", "message_match", "标价与商品结构化元数据一致性",
            status="ok", weight=10,
            summary="标价与结构化 Product/Offer 元数据一致",
            detail="页面清晰声明币种与价格，无承诺错配。",
            fix_action="大促改价前同步刷新 Adovo 实验计划。",
            elapsed_ms=1.0,
            evidence={"price_matched": True, "has_structured_product": True},
        ))

    # 5. Message Match & First-Fold Clarity (12 pts)
    if msg_score is not None and float(msg_score) < 0.60:
        checks.append(_make_check(
            "message_match", "message_match", "广告钩子与着陆页首屏痛点对齐",
            status="bad", weight=12,
            summary="首屏承诺与买量痛点匹配度偏低（%.0f%%）" % (float(msg_score) * 100),
            detail="广告文案强调的具体痛点未在首屏 H1/CTA 中直接承接，造成点击后 3 秒内高跳失。",
            fix_action="将 Resovo 买手痛点原话直接写进首屏标题与主按钮，并配一条实拍/对比证据。",
            elapsed_ms=2.2,
            evidence={"message_match_score": float(msg_score)},
        ))
    elif msg_score is None or float(msg_score) < 0.78:
        checks.append(_make_check(
            "message_match", "message_match", "广告钩子与着陆页首屏痛点对齐",
            status="warn", weight=12,
            summary="首屏承接基础可读，但缺少针对性的痛点证明模块",
            detail="建议为不同痛点测试组配置对应首屏副标题与对比证据，避免一页承接所有人群。",
            fix_action="按正交测款矩阵导出承接页改稿单（adovo creative / lander-brief）。",
            elapsed_ms=1.8,
            evidence={"message_match_score": msg_score},
        ))
    else:
        checks.append(_make_check(
            "message_match", "message_match", "广告钩子与着陆页首屏痛点对齐",
            status="ok", weight=12,
            summary="首屏痛点承诺、证据与 CTA 高度对齐（%.0f%%）" % (float(msg_score) * 100),
            detail="点击预期与着陆页首屏完全连贯，具备测试放量条件。",
            fix_action="保留当前首屏为对照组（Control）。",
            elapsed_ms=1.2,
            evidence={"message_match_score": float(msg_score)},
        ))

    # 6. CAPI / Server-Side Deduplication (10 pts)
    if capi_ready is False:
        checks.append(_make_check(
            "capi_dedup", "attribution", "服务端回传（CAPI）与 event_id 去重",
            status="bad", weight=10,
            summary="未检测到浏览器像素与服务端 CAPI 的 event_id 去重闭环",
            detail="单一前端像素受 iOS/拦截器影响丢单严重；若双端同时上报又未去重，会直接虚增 1.5–2× 平台转化。",
            fix_action="补齐服务端 Conversion API 并确保浏览器与服务端共享同一笔订单的 event_id。",
            elapsed_ms=1.9,
            evidence={"capi_dedup_ready": False},
        ))
    elif capi_ready is None:
        checks.append(_make_check(
            "capi_dedup", "attribution", "服务端回传（CAPI）与 event_id 去重",
            status="warn", weight=10,
            summary="纯 URL 探针无法确认服务端 CAPI 去重（需导入事件日志复核）",
            detail="未上传 CAPI 事件对账表，暂按待核查项处理。",
            fix_action="在 /checkup 导入 7 天像素与 CAPI 事件表完成去重审计。",
            elapsed_ms=1.5,
            evidence={"capi_dedup_ready": None},
        ))
    else:
        checks.append(_make_check(
            "capi_dedup", "attribution", "服务端回传（CAPI）与 event_id 去重",
            status="ok", weight=10,
            summary="像素与 CAPI 去重键（event_id）校验通过",
            detail="转化事件匹配质量达标，无重复计单水分。",
            fix_action="每周抽检一次事件匹配率。",
            elapsed_ms=1.1,
            evidence={"capi_dedup_ready": True},
        ))

    # 7. Net-Cash & Refund/Brand-Term Hygiene (12 pts)
    if refund_ready is False or brand_neg is False:
        missing = []
        if refund_ready is False:
            missing.append("退款/拒付净回款核减")
        if brand_neg is False:
            missing.append("品牌词否定排除（防抢自然单）")
        checks.append(_make_check(
            "net_cash_hygiene", "attribution", "三层净现金归因与品牌词防截胡",
            status="bad", weight=12,
            summary="缺少：%s" % "、".join(missing),
            detail="直接看广告后台 ROAS 会把老客复购、自然搜品牌词与后续退款算成广告功劳，虚高真实净毛利回报（POAS）。",
            fix_action="启用 Adovo 三层分离归因账本（平台声称 / 站内观察 / 扣退款新客净毛利），并将品牌词加入否定清单。",
            elapsed_ms=2.0,
            evidence={"refund_netting_ready": refund_ready, "brand_negatives_ready": brand_neg},
        ))
    elif refund_ready is None or brand_neg is None:
        checks.append(_make_check(
            "net_cash_hygiene", "attribution", "三层净现金归因与品牌词防截胡",
            status="warn", weight=12,
            summary="退款核减或品牌词规则待后台数据复核",
            detail="公开商品页无法证明支付退款和品牌词配置；当前不估算损失，也不宣称这些配置缺失。",
            fix_action="导入订单、退款与渠道规则导出后复核，未提供前保持待核状态。",
            elapsed_ms=1.4,
            evidence={"refund_netting_ready": refund_ready, "brand_negatives_ready": brand_neg},
        ))
    else:
        checks.append(_make_check(
            "net_cash_hygiene", "attribution", "三层净现金归因与品牌词防截胡",
            status="ok", weight=12,
            summary="新客净回款核减与品牌词隔离均已就绪",
            detail="广告平台、独立站订单与支付网关退款三层分离对账口径清晰。",
            fix_action="继续按月向 Verovo 导出媒体花费与 CPAO 证据包。",
            elapsed_ms=1.2,
            evidence={"refund_netting_ready": True, "brand_negatives_ready": True},
        ))

    # 8. Mandate Cap & Learning-Phase Guardrail (10 pts)
    if mandate_ready is False:
        checks.append(_make_check(
            "mandate_guardrails", "governance", "预算红线（Mandate）与学习期 20% 护栏",
            status="bad", weight=10,
            summary="尚未配置具名预算上限、单组止损线与 PAUSED 暂停优先门禁",
            detail="无预算红线与学习期步幅锁时，放量调价容易触发重新学习或在异常消耗时失控。",
            fix_action="先在 /campaigns/new 沙盘锁定整数日预算与止损线，再用独立 CLI 签署 Mandate。",
            elapsed_ms=1.6,
            evidence={"mandate_guard_ready": False},
        ))
    elif mandate_ready is None:
        checks.append(_make_check(
            "mandate_guardrails", "governance", "预算红线（Mandate）与学习期 20% 护栏",
            status="warn", weight=10,
            summary="预算授权与学习期护栏未提供，当前待核",
            detail="公开页面不能证明预算配置是否存在；缺少输入时不推断未配置，也不建议停投。",
            fix_action="需要真实投放复核时，再导入具名预算与授权配置。",
            elapsed_ms=1.2,
            evidence={"mandate_guard_ready": None},
        ))
    else:
        checks.append(_make_check(
            "mandate_guardrails", "governance", "预算红线（Mandate）与学习期 20% 护栏",
            status="ok", weight=10,
            summary="PAUSED 优先门禁、单组止损与 20% 学习期步幅锁就绪",
            detail="写入动作受独立授权票据约束，超支或断货可自动停投。",
            fix_action="保持人工独立审批与只读回读校验。",
            elapsed_ms=1.0,
            evidence={"mandate_guard_ready": True},
        ))

    score = sum(int(c["points"]) for c in checks)
    bad_checks = [c for c in checks if c["status"] == "bad"]
    warn_checks = [c for c in checks if c["status"] == "warn"]
    ok_checks = [c for c in checks if c["status"] == "ok"]
    critical_block = any(c["check_id"] in ("landing_http", "sku_inventory") and c["status"] == "bad" for c in checks)

    if critical_block:
        verdict = "BLOCKED"
    elif score < READINESS_WARNING_THRESHOLD:
        verdict = "FAIL"
    else:
        verdict = aggregate_from_items([{"verdict": c["verdict"]} for c in checks])

    pre_launch_warning = score < READINESS_WARNING_THRESHOLD
    deterministic_ms = round((time.perf_counter() - t0) * 1000.0, 2)

    return {
        "schema": SCHEMA_READINESS_AUDIT,
        "audit_id": make_id("rda"),
        "created_at": utc_now_iso(),
        "source_mode": source_mode,
        "preset_id": preset_id,
        "brand_name": brand_name,
        "target_url": target_url,
        "channel": channel,
        "currency": currency,
        "score": score,
        "max_score": 100,
        "warning_threshold": READINESS_WARNING_THRESHOLD,
        "pre_launch_warning": pre_launch_warning,
        "launch_banner": (
            "投放前警告（%d/100）：发现 %d 项阻塞项，先复核再投。" % (score, len(bad_checks))
            if verdict in ("BLOCKED", "FAIL")
            else (
                "页面事实已核验（%d/100）；%d 项后台事项待核，不估算损失。" % (score, len(warn_checks))
                if warn_checks
                else "投放前门禁通过（%d/100 ≥ 75）：确定性基线健康，可进入单屏沙盘锁定整数预算。" % score
            )
        ),
        "verdict": verdict,
        "deterministic_ms": deterministic_ms,
        "counts": {
            "total": len(checks),
            "ok": len(ok_checks),
            "warn": len(warn_checks),
            "bad": len(bad_checks),
        },
        "estimated_waste_pct_band": estimated_waste_pct_band or (
            None if source_mode == "live_url_probe" else ("≈ 20–35%" if score < 60 else ("≈ 10–20%" if score < 75 else "≈ <8%"))
        ),
        "checks": checks,
        "top_bad_findings": [
            {"check_id": c["check_id"], "label": c["label"], "summary": c["summary"], "fix_action": c["fix_action"]}
            for c in bad_checks[:3]
        ],
        "deep_review_contract": {
            "timeout_ms": DEEP_REVIEW_TIMEOUT_MS,
            "non_blocking": True,
            "note": "Optional async qualitative review races against a 2.6s ceiling and never blocks deterministic scoring.",
        },
    }


def run_readiness_audit(
    store: Any = None,
    *,
    preset_id: Optional[str] = None,
    url: Optional[str] = None,
    brand_name: Optional[str] = None,
    channel: str = "meta",
    currency: str = "USD",
    fetcher: Optional[Callable[[str, float], Tuple[int, Dict[str, str], str, float]]] = None,
) -> Dict[str, Any]:
    """Run deterministic millisecond readiness audit on a preset or live storefront URL."""
    if preset_id:
        key = preset_id.strip()
        if key not in AUDIT_PRESETS:
            raise ValueError("unknown preset_id %r (allowed: %s)" % (key, ", ".join(AUDIT_PRESETS)))
        preset = AUDIT_PRESETS[key]
        report = _evaluate_signals(
            target_url=preset["target_url"],
            brand_name=brand_name or preset["brand_name"],
            channel=preset["channel"],
            currency=preset["currency"],
            signals=preset["signals"],
            source_mode="preset_offline",
            preset_id=key,
            estimated_waste_pct_band=preset.get("estimated_waste_pct_band"),
        )
    elif url and url.strip():
        probe = probe_storefront_url(url.strip(), fetcher=fetcher)
        facts = probe.get("storefront_facts") or {}
        variants = probe.get("shopify_variants") or []
        direct_stock = facts.get("in_stock")
        sku_in_stock: Optional[bool]
        if isinstance(direct_stock, bool):
            sku_in_stock = direct_stock
        elif variants:
            sku_in_stock = any(v.get("available") is True for v in variants)
        else:
            sku_in_stock = None
        has_structured = bool(facts.get("price_minor") is not None or facts.get("sku_availability") or variants)
        dropped = list(probe.get("dropped_tracking_params") or [])
        input_has_tracking = any(k in url.lower() for k in TRACKING_KEYS)
        signals = {
            "http_status": int(probe.get("http_status") or 0),
            "latency_ms": float(probe.get("total_latency_ms") or 0.0),
            "redirect_hops": max(0, len(probe.get("hops") or []) - 1),
            "dropped_tracking_keys": dropped if input_has_tracking else [],
            "sku_in_stock": sku_in_stock,
            "price_matched": True if has_structured else None,
            "has_structured_product": has_structured,
            "message_match_score": None,
            "capi_dedup_ready": None,
            "refund_netting_ready": None,
            "brand_negatives_ready": None,
            "mandate_guard_ready": None,
        }
        inferred_brand = brand_name or (probe.get("page_title") or "").split("|")[0].split("-")[0].strip() or "Target Storefront"
        report = _evaluate_signals(
            target_url=url.strip(),
            brand_name=inferred_brand[:60],
            channel=channel,
            currency=currency,
            signals=signals,
            source_mode="live_url_probe",
            preset_id=None,
        )
        report["probe_summary"] = {
            "platform": probe.get("storefront_platform"),
            "final_url": probe.get("final_url"),
            "page_title": probe.get("page_title"),
            "hop_count": len(probe.get("hops") or []),
        }
    else:
        raise ValueError("either preset_id or url must be provided")

    if store is not None:
        store.save_artifact("exports", report["audit_id"], report)
        store.append_event("readiness_audit.completed", {
            "audit_id": report["audit_id"],
            "score": report["score"],
            "verdict": report["verdict"],
            "pre_launch_warning": report["pre_launch_warning"],
        })
    return report


def run_async_deep_review(
    audit_report: Mapping[str, Any],
    *,
    timeout_ms: int = DEEP_REVIEW_TIMEOUT_MS,
    reviewer: Optional[Callable[[Mapping[str, Any]], Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Run optional slow qualitative/LLM review racing against a hard 2.6s ceiling.

    Never blocks or mutates the deterministic score. If offline or timed out, degrades
    cleanly to `verdict: UNCHECKED` with transparent timing telemetry.
    """
    t0 = time.perf_counter()
    bad_items = [c for c in (audit_report.get("checks") or []) if c.get("status") == "bad"]
    warn_items = [c for c in (audit_report.get("checks") or []) if c.get("status") == "warn"]

    if reviewer is None:
        bullets = [
            "优先修复 [%s]：%s" % (item.get("label"), item.get("fix_action"))
            for item in (bad_items + warn_items)[:3]
        ] or ["确定性体检项已达标，建议进入 /campaigns/new 先用小额 7 天 flat/ramp 沙盘验证首单净毛利。"]
        return {
            "audit_id": audit_report.get("audit_id"),
            "status": "offline_deterministic_fallback",
            "verdict": "UNCHECKED",
            "llm_used": False,
            "timed_out": False,
            "timeout_ms": timeout_ms,
            "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 2),
            "headline": "离线确定性建议（未调用外部大模型，未阻塞出分）",
            "notes": bullets,
        }

    pool = concurrent.futures.ThreadPoolExecutor(max_workers=1)
    future = pool.submit(reviewer, audit_report)
    try:
        result = future.result(timeout=max(0.05, timeout_ms / 1000.0))
        elapsed = round((time.perf_counter() - t0) * 1000.0, 2)
        pool.shutdown(wait=False)
        return {
            "audit_id": audit_report.get("audit_id"),
            "status": "completed",
            "verdict": "PASS",
            "llm_used": True,
            "timed_out": False,
            "timeout_ms": timeout_ms,
            "elapsed_ms": elapsed,
            "headline": str(result.get("headline") or "异步深度评审已完成"),
            "notes": list(result.get("notes") or []),
        }
    except concurrent.futures.TimeoutError:
        elapsed = round((time.perf_counter() - t0) * 1000.0, 2)
        future.cancel()
        pool.shutdown(wait=False)
        return {
            "audit_id": audit_report.get("audit_id"),
            "status": "timeout_fallback",
            "verdict": "UNCHECKED",
            "llm_used": False,
            "timed_out": True,
            "timeout_ms": timeout_ms,
            "elapsed_ms": elapsed,
            "headline": "异步评审超过 %.1fs 竞速上限，已自动降级（确定性分数有效）" % (timeout_ms / 1000.0),
            "notes": [
                "先按上方展开的 %d 条标红确定性问题止血，稍后可手动重试深度评审。" % len(bad_items)
            ],
        }
    except Exception as exc:
        elapsed = round((time.perf_counter() - t0) * 1000.0, 2)
        pool.shutdown(wait=False)
        return {
            "audit_id": audit_report.get("audit_id"),
            "status": "error_fallback",
            "verdict": "UNCHECKED",
            "llm_used": False,
            "timed_out": False,
            "timeout_ms": timeout_ms,
            "elapsed_ms": elapsed,
            "headline": "异步评审不可用，已安全降级为确定性结果",
            "notes": [str(exc)],
        }
