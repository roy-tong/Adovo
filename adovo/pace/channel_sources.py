"""Recent practitioner, community and official sources used by atomic channel strategies."""
from __future__ import annotations

from typing import Any, Dict, List

RECENT_SOURCES: Dict[str, List[Dict[str, Any]]] = {
    "wechat_official": [
        {"id": "recent", "title": "2026 微信公众号运营方法与策略", "url": "https://www.woshipm.com/share/6316702.html", "published_at": "2026-01-04", "kind": "practitioner_guide", "scope": "选题、内容质量、更新节奏与微信电商；属于作者经验判断"},
        {"id": "local", "title": "腾讯广告本地转化与数据交付讨论", "url": "https://www.100ec.cn/brand/8246487.html", "published_at": "2026-09-03", "kind": "industry_contributed_article", "scope": "本地服务链路和报表透明；服务商自述与效果数字未采用"},
    ],
    "xiaohongshu": [
        {"id": "recent", "title": "2026 小红书广告投放策略", "url": "https://www.opp2.com/385321.html", "published_at": "2026-08-20", "kind": "practitioner_guide", "scope": "信息流、搜索、内容、出价和复盘；固定 ROI 与效果承诺未采用"},
    ],
    "douyin": [
        {"id": "recent", "title": "巨量 AD、千川、本地推与 DOU+ 投放分工", "url": "https://www.sohu.com/a/1108383554_121080556", "published_at": "2026-11-30", "kind": "practitioner_guide", "scope": "产品选型、账户准备、搜索与原生内容；服务商效果承诺未采用"},
        {"id": "seasonal", "title": "抖音双 11 短视频素材策略样本分析", "url": "https://page.youcloud.com/s/RgRX8ea/", "published_at": "2026-09-11", "kind": "industry_data_analysis", "scope": "大促素材与权益表达的样本观察；外推前需重测"},
    ],
    "wechat_channels": [
        {"id": "recent", "title": "视频号投流工具与内容策略讨论", "url": "https://www.jianshu.com/p/cb010ce0a8e2", "published_at": "2026-08-24", "kind": "practitioner_guide", "scope": "微信豆、小店推广与 ADQ 分工及内容漏斗；社区经验需账户实测"},
        {"id": "local", "title": "腾讯广告原生内容与微信承接讨论", "url": "https://www.100ec.cn/brand/8246487.html", "published_at": "2026-09-03", "kind": "industry_contributed_article", "scope": "原生内容、微信承接和明细数据交付；服务商自述未采用"},
    ],
    "bilibili": [
        {"id": "recent", "title": "B 站三连推广、花火与起飞指南", "url": "https://www.dekuple.cn/knowledge/bilibili-ads-huahuo-guide.html", "published_at": "2026-12-03", "kind": "practitioner_guide", "scope": "账户、UP 主合作、内容加热和适配行业；以后台当期规则为准"},
        {"id": "community", "title": "B 站必火推广真实消耗记录视频", "url": "https://www.bilibili.com/video/BV1yXAmzAE6T/", "published_at": "2026-02-26", "kind": "creator_self_report", "scope": "单个创作者自费测试，仅用于提出内容加热假设"},
    ],
    "meta": [
        {"id": "recent", "title": "Meta Andromeda creative strategy: practitioner plays", "url": "https://adlibrary.com/posts/meta-andromeda-creative-strategy", "published_at": "2026-11-13", "kind": "practitioner_guide", "scope": "创意概念、受众、承接页和再营销；效果数字与普遍因果主张未采用"},
        {"id": "community", "title": "Meta volatility: Reddit reports and metric diagnosis", "url": "https://affectgroup.com/blog/meta-ads-performance-volatility-why-roas-and-cpa-are-fluctuating-in-2026/", "published_at": "2026-10-27", "kind": "community_synthesis", "scope": "汇总 r/FacebookAds 讨论并区分季节、竞价、素材与低样本噪声"},
        {"id": "official_andromeda", "title": "Meta Engineering: Andromeda ads retrieval", "url": "https://engineering.fb.com/2024/12/02/production-engineering/meta-andromeda-supercharging-advantage-automation-with-next-gen-personalized-ads-retrieval-engine/", "published_at": "2024-12-02", "kind": "official_engineering", "scope": "Andromeda 的系统角色；不直接证明具体创意数量或 ROI"},
    ],
    "instagram": [
        {"id": "recent", "title": "Cross-posting winners across Reels, TikTok and Shorts", "url": "https://www.favstash.app/blog/cross-posting-reels-tiktok-youtube-shorts", "published_at": "2026-11-11", "kind": "community_synthesis", "scope": "汇总 35 个 Reddit/Quora 来源与平台规则；作者未做受控同片实验"},
        {"id": "community", "title": "Instagram engagement diagnoses from Reddit", "url": "https://www.newfollowers.net/blog/instagram-engagement-drop-reddit", "published_at": "2026-07-05", "kind": "community_synthesis", "scope": "触达、格式与互动率的诊断假设；页面含推广内容，不采用其增粉建议"},
    ],
    "google": [
        {"id": "recent", "title": "Performance Max brand exclusions and measurement scope", "url": "https://7seamarketing.com/blogs/guides/performance-max-brand-exclusions", "published_at": "2026-09-28", "kind": "practitioner_guide", "scope": "品牌拆分、适用边界与账户级衡量；预期收益数字未采用"},
        {"id": "offline", "title": "Google Ads offline conversion setup", "url": "https://clicksambo.com/google-ads-offline-conversions", "published_at": "2026-09-27", "kind": "practitioner_guide", "scope": "GCLID、CRM 与线下成交回传；产品收益数字未采用"},
        {"id": "community", "title": "BlackHatWorld: Google Ads strategies in 2026", "url": "https://www.blackhatworld.com/seo/what-strategies-are-working-best-with-google-ads-in-2026.1808368/", "published_at": "2026-04-13", "kind": "forum_thread", "scope": "论坛意图与 PMax 讨论；仅作假设来源，未当作平台事实"},
    ],
    "youtube": [
        {"id": "recent", "title": "YouTube ads judged by qualified calls", "url": "https://marketing.mba/resources/youtube-ads-cost", "published_at": "2026-12-18", "kind": "practitioner_guide", "scope": "含 Reddit 音乐推广案例、视频目标、观看人群再营销与 CRM 核验；成本数字不作为 Adovo 默认值"},
        {"id": "community", "title": "Creator cross-posting and per-platform baselines", "url": "https://www.favstash.app/blog/cross-posting-reels-tiktok-youtube-shorts", "published_at": "2026-11-11", "kind": "community_synthesis", "scope": "Reddit/Quora 创作者反馈、Shorts 包装与平台内基线；非受控研究"},
    ],
    "tiktok": [
        {"id": "recent", "title": "TikTok creative, Spark Ads, Smart+ and GMV Max update", "url": "https://adtek.agency/en/tiktok-ads-tips/", "published_at": "2026-10-19", "kind": "practitioner_guide", "scope": "原生创意、授权、自动化与平台官方更新；内部效果数字未采用"},
        {"id": "community", "title": "TikTok Shop AI rules and Reddit seller questions", "url": "https://adtestbench.com/guides/ai-ugc-for-tiktok-shop/", "published_at": "2026-10-09", "kind": "community_synthesis", "scope": "AI 内容规则与 Reddit 卖家问题；按投放路径分别核验"},
    ],
    "x": [
        {"id": "recent", "title": "X Ads attribution, conversion_id and reporting reference", "url": "https://auli.ai/reference/platforms/x-ads", "published_at": "2026-12-15", "kind": "technical_reference_synthesis", "scope": "基于 X 官方帮助和开发文档；未公开字段保持未记录"},
        {"id": "practitioner", "title": "X Ads vs Meta: contextual and creative differences", "url": "https://adlibrary.com/posts/twitter-x-ads-vs-meta-ads-2026", "published_at": "2026-05-17", "kind": "practitioner_guide", "scope": "实时语境、B2B、内容形式与衡量；固定预算比例和成本数字未采用"},
    ],
}
