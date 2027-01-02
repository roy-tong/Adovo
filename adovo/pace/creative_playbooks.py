"""Unified CN vs GLOBAL Viral Visual (好图) & Copy/Article (好文) Playbook Facade (adovo.creative-playbook/1)."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from ..schemas import SCHEMA_CREATIVE_PLAYBOOK
from .creative_playbooks_cn import CN_CREATIVE_PLAYBOOKS
from .creative_playbooks_global import GLOBAL_CREATIVE_PLAYBOOKS

ALL_CREATIVE_PLAYBOOKS: Dict[str, Dict[str, Any]] = {
    **CN_CREATIVE_PLAYBOOKS,
    **GLOBAL_CREATIVE_PLAYBOOKS,
}

PLATFORM_ALIASES: Dict[str, str] = {
    "wechat": "wechat_official",
    "wechat_mp": "wechat_official",
    "tencent_ads": "wechat_official",
    "wx": "wechat_official",
    "xhs": "xiaohongshu",
    "red": "xiaohongshu",
    "rednote": "xiaohongshu",
    "dy": "douyin",
    "wxc": "wechat_channels",
    "channels": "wechat_channels",
    "bili": "bilibili",
    "fb": "meta",
    "facebook": "meta",
    "ig": "instagram",
    "tt": "tiktok",
    "yt": "youtube",
    "twitter": "x",
    "gads": "google",
    "pmax": "google",
}

MARKET_CONTRAST_CN_VS_GLOBAL: Dict[str, Any] = {
    "summary": "中国与海外市场的爆款好图好文不能简单互译：中国侧重搜索心智、高密度首图与社交共鸣；海外侧重 1 秒扫读、去广告盲区（Ugly/Native）与直效对比证明。",
    "dimensions": [
        {
            "dimension": "首图/封面视觉密度",
            "CN": "信息密实更易建立信任（如小红书 3:4 对比/清单首图、公众号互补大字报、抖音强冲突大字）；过度极简冷淡反而显得“没干货”。",
            "GLOBAL": "极简克制 + 1 秒读完法则（YouTube 3元素法则、IG 大量留白、Meta 静态图单一主钩子）；满屏花字反而被视为廉价垃圾广告。",
        },
        {
            "dimension": "真实感与信任密码",
            "CN": "小红书重「校准真实感 + KOC 透明讲优缺点」；微信视频号重「朋友圈体面克制」；公众号重「真实经历与深度信息差」。",
            "GLOBAL": "Meta 破广告盲区靠「Ugly Ads（备忘录/原生截图）+ Us-vs-Them 红叉绿勾对比 + Feature Callout 工程拆解」；IG 偏品牌审美与情绪留白。",
        },
        {
            "dimension": "封面与标题的关系",
            "CN": "公众号封面大字做标题的情绪延伸（不重复）；小红书首图主标题概括价值、底部标题补全搜索 SEO 长尾词。",
            "GLOBAL": "YouTube 缩略图 3-5 词严格与标题互补；IG 轮播 Slide 1 故意隐藏答案制造好奇缺口逼右滑；Google RSA 15 槽位强调独立成句与语义多样性。",
        },
        {
            "dimension": "核心算法杠杆指标",
            "CN": "公众号看冷启动 CTR + 转发回流乘数；小红书看首图点击 + 收藏/赞比；视频号看熟人点赞转发；B 站看播放时长 + 三连。",
            "GLOBAL": "Meta/TikTok 看 Andromeda 创意多样性 + Hook Rate (3s) + Hold Rate；X 看前 6-9 词停滑与回复深度；Google 看意图匹配与认知阶段 PAS 对齐。",
        },
    ],
}


def resolve_creative_platform(platform: str) -> str:
    raw = (platform or "wechat_official").strip().lower()
    resolved = PLATFORM_ALIASES.get(raw, raw)
    if resolved not in ALL_CREATIVE_PLAYBOOKS:
        raise ValueError(
            "unsupported creative playbook platform %r (allowed: %s)"
            % (platform, ", ".join(sorted(ALL_CREATIVE_PLAYBOOKS)))
        )
    return resolved


def get_creative_playbook(platform: str) -> Dict[str, Any]:
    """Return full CN or GLOBAL creative playbook (`adovo.creative-playbook/1`) for one platform."""
    key = resolve_creative_platform(platform)
    pb = dict(ALL_CREATIVE_PLAYBOOKS[key])
    return {
        "schema": SCHEMA_CREATIVE_PLAYBOOK,
        **pb,
        "market_contrast_summary": MARKET_CONTRAST_CN_VS_GLOBAL["summary"],
    }


def list_creative_playbooks(region: str = "") -> Dict[str, Any]:
    """List CN (5), GLOBAL (6), or ALL (11) creative playbooks with concise visual & copy anchors."""
    reg = (region or "").strip().upper()
    if reg and reg not in ("CN", "GLOBAL"):
        raise ValueError("region must be CN, GLOBAL, or empty (got %r)" % region)
    items: List[Dict[str, Any]] = []
    for key, pb in ALL_CREATIVE_PLAYBOOKS.items():
        if reg and pb["region"] != reg:
            continue
        items.append({
            "platform": key,
            "region": pb["region"],
            "display_name": pb["display_name"],
            "decision_window_sec": pb["decision_window_sec"],
            "aesthetic_code": pb["aesthetic_code"],
            "primary_ratio": pb["visual_spec"]["primary_ratio"],
            "image_pattern_count": len(pb["good_image_patterns"]),
            "title_formula_count": len(pb["good_copy_patterns"]["title_formulas"]),
            "reviewed_at": pb["reviewed_at"],
        })
    return {
        "schema": SCHEMA_CREATIVE_PLAYBOOK,
        "region_filter": reg or "ALL",
        "count": len(items),
        "playbooks": items,
        "market_contrast": MARKET_CONTRAST_CN_VS_GLOBAL,
    }


def suggest_platform_rewrites(platform: str, *, topic: str, goal_label: str = "") -> Dict[str, Any]:
    """Generate platform-native headline/hook variants and visual direction from the CN/GLOBAL playbook."""
    pb = get_creative_playbook(platform)
    clean_topic = (topic or "核心业务痛点").strip()[:22]
    formulas = pb["good_copy_patterns"]["title_formulas"]
    variants = [f.replace("{topic}", clean_topic) for f in formulas[:4]]
    img_patterns = [
        {"name": p["name"], "structure": p["structure"], "best_for": p["best_for"]}
        for p in pb["good_image_patterns"][:3]
    ]
    return {
        "platform": pb["platform"],
        "region": pb["region"],
        "goal_label": goal_label,
        "headline_variants": variants,
        "recommended_visual_patterns": img_patterns,
        "opening_rule": pb["good_copy_patterns"]["opening_200_char_rule"],
        "attribution_and_cleanliness_rule": pb["good_copy_patterns"].get("attribution_and_cleanliness_rule", ""),
        "visual_spec": pb["visual_spec"],
        "anti_patterns_to_avoid": pb["anti_patterns"][:5],
    }
