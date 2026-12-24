"""Versioned paid-media channel catalog; product facts and operating playbooks stay together."""
from __future__ import annotations

from copy import deepcopy
from typing import Any, Dict, Mapping, Optional

from ..schemas import SUPPORTED_CHANNELS
from .channel_sources import RECENT_SOURCES
from .channel_strategy_library import CHANNEL_STRATEGIES

CATALOG_REVIEWED_AT = "2026-12-23"
OBJECTIVES = ("awareness", "consideration", "engagement", "leads", "sales")

CHANNEL_ALIASES = {
    "fb": "meta", "facebook": "meta", "gads": "google", "youtube_ads": "youtube",
    "yt": "youtube", "tt": "tiktok", "xhs": "xiaohongshu", "rednote": "xiaohongshu",
    "red": "xiaohongshu", "小红书": "xiaohongshu", "抖音": "douyin",
    "wechat": "wechat_official", "wechat_oa": "wechat_official", "公众号": "wechat_official",
    "视频号": "wechat_channels", "wechat_video": "wechat_channels", "b站": "bilibili",
    "b站三连": "bilibili", "ins": "instagram", "ig": "instagram", "twitter": "x",
}


def _channel(
    name: str,
    display_name: str,
    market: str,
    buying_platform: str,
    campaigns: Mapping[str, str],
    formats: tuple[str, ...],
    destinations: tuple[str, ...],
    scores: Mapping[str, int],
    structure: tuple[str, ...],
    creative: tuple[str, ...],
    measurement: tuple[str, ...],
    optimization: tuple[str, ...],
    avoid: tuple[str, ...],
    sources: tuple[Mapping[str, str], ...],
    tracking_params: tuple[str, ...] = (),
) -> Dict[str, Any]:
    return {
        "channel": name,
        "display_name": display_name,
        "market": market,
        "buying_platform": buying_platform,
        "campaign_by_objective": dict(campaigns),
        "creative_formats": formats,
        "destination_types": destinations,
        "objective_scores": dict(scores),
        "account_structure": structure,
        "creative_method": creative,
        "measurement_method": measurement,
        "optimization_method": optimization,
        "avoid": avoid,
        "tracking_params": tracking_params,
        "sources": [dict(s) for s in sources],
        "reviewed_at": CATALOG_REVIEWED_AT,
    }


CHANNEL_PLAYBOOKS: Dict[str, Dict[str, Any]] = {
    "wechat_official": _channel(
        "wechat_official", "微信公众号", "CN", "腾讯广告 / 微信广告",
        {"awareness": "公众号版位品牌活动推广", "consideration": "公众号文章与原生推广页访问", "engagement": "公众号关注或内容互动", "leads": "公众号关注后留资 / 微信原生表单", "sales": "公众号至小程序商城或 H5 购买"},
        ("wechat_article", "static_1x1", "video_16x9", "miniprogram_card"),
        ("profile", "lead_form", "mini_program", "website", "store"),
        {"awareness": 4, "consideration": 4, "engagement": 5, "leads": 4, "sales": 3},
        ("把公众号加粉、文章阅读和购买拆成不同营销目标，不用一个广告同时优化三种结果。", "加粉计划按内容主题分组；成交计划按商品与首购人群分组。", "公众号互选属于创作者内容合作，与腾讯广告竞价计划分开建账和验收。"),
        ("标题先承诺一篇具体文章能解决什么问题，避免只写品牌口号。", "用系列内容承接新关注用户，在关注后消息、菜单和小程序中保留同一 offer。", "深度产品解释优先用原创文章；促销素材与落地页价格、有效期保持一致。"),
        ("公众号加粉联调关注回传，并以 AID、openid 授权链路关联后续小程序购买。", "网站转化使用腾讯转化归因；微信流量保存 gdt_vid，非微信流量保存 qz_gdt。", "平台关注成本只用于诊断；最终比较新增有效关注、首购人数与净回款。"),
        ("先淘汰低质量关注来源，再看 7/30 日阅读、留资和购买，不把加粉当成交。", "有效果但量小的广告先放宽同类内容或地域，不频繁同时改定向、出价和素材。", "公众号与小程序需完成同一开发者体系关联和授权后再扩大预算。"),
        ("不要把曝光、关注、成交混为一个 ROI。", "不要绕过公众号与小程序授权，用无法关联的粉丝总数代替广告归因。"),
        ({"title": "腾讯广告：营销链路、数据接入与归因", "url": "https://e.qq.com/ads/helpcenter/detail?cid=3556&pid=10292"}, {"title": "腾讯有数：投放公众号加粉广告", "url": "https://mp.zhls.qq.com/youshu-docs/manual/youshu/ad_public_account.html"}),
        ("gdt_vid", "qz_gdt"),
    ),
    "xiaohongshu": _channel(
        "xiaohongshu", "小红书", "CN", "聚光（信息流 / 搜索）；蒲公英负责达人合作",
        {"awareness": "信息流笔记种草", "consideration": "搜索 + 信息流笔记访问", "engagement": "笔记互动 / 专业号关注", "leads": "私信咨询或表单留资", "sales": "笔记至店铺商品或合规外链购买"},
        ("note_image_text", "note_video", "static_3x4", "video_9x16"),
        ("profile", "lead_form", "store", "website"),
        {"awareness": 4, "consideration": 5, "engagement": 5, "leads": 5, "sales": 4},
        ("信息流负责发现需求，搜索负责承接主动查询；两类计划分开预算和词表。", "搜索词按品牌、品类、场景、痛点分层；笔记与词义一一对应。", "薯条用于轻量内容测试，蒲公英用于达人合作，聚光用于可控效果投放，费用分别记录。"),
        ("先测真实使用场景、选购对比和问题答案，再放大已有自然互动与收藏信号较好的笔记。", "封面和标题直接写人群、场景与结果；正文提供可验证细节，不堆夸张功效。", "搜索承接笔记要回答查询意图，并保留一致的商品、价格、咨询入口。"),
        ("笔记 ID、计划 ID、关键词和落地页参数进入同一张明细表。", "私信与表单线索回传有效/无效、到店和成交状态；平台互动不代替有效线索。", "种草周期另看品牌搜索和直接访问变化；成交仍核对店铺或独立站净订单。"),
        ("低点击先换封面标题，高点击低转化先查笔记承诺与承接页。", "搜索按词级成交质量加降价和否词；信息流按内容角度迭代，不用同文重复建计划。", "放量优先给已出现有效咨询或订单的笔记，保留新内容测试预算。"),
        ("不要把点赞收藏直接折算为收入。", "不要用同质化铺量替代真实体验、合规表达和搜索意图匹配。"),
        ({"title": "小红书聚光投放平台", "url": "https://ad.xiaohongshu.com/"},),
    ),
    "douyin": _channel(
        "douyin", "抖音", "CN", "巨量引擎 / 巨量千川；星图负责达人合作",
        {"awareness": "开屏或信息流品牌曝光", "consideration": "信息流短视频 / 搜索内容访问", "engagement": "DOU+ 内容加热或企业号互动", "leads": "信息流表单 / 私信 / 有效获客", "sales": "千川商品与直播成交 / 巨量引擎落地页转化"},
        ("video_9x16", "live_stream", "search_card", "static_1x1"),
        ("store", "live_stream", "lead_form", "website", "profile"),
        {"awareness": 5, "consideration": 4, "engagement": 5, "leads": 5, "sales": 5},
        ("短视频素材测试、搜索承接、直播间引流和店铺成交分计划，避免混用成交口径。", "每个转化计划只保留一个主优化事件；线索业务把有效线索和成交结果回传。", "DOU+ 测内容热度，千川承担电商成交，星图承担达人内容，三者的成本与结果分账。"),
        ("首屏直接出现问题或商品使用结果，中段给演示证据，结尾只保留一个行动。", "同一卖点制作真人演示、对比测试、场景故事等不同机制，不只做字幕换皮。", "直播引流素材与当场货盘、价格、库存和直播时段一致；下播或断货立即停。"),
        ("保存平台 click ID、计划、素材、直播间和 SKU 明细，核对飞鱼或店铺后续结果。", "线索业务区分表单数、有效线索、到会和成交；电商区分 GMV、退款后净成交和新客。", "深度转化回传只传经授权且真实发生的事件，避免重复订单训练平台模型。"),
        ("冷启动期减少大幅频繁修改；先用计划诊断区分审核、拿量、素材和承接问题。", "按有效线索成本或新客净毛利扩量，不按播放量或平台表面 GMV 扩量。", "搜索计划按高意图词收割，信息流继续造需求；品牌词单独观察增量。"),
        ("不要用 DOU+ 播放量证明千川成交能力。", "不要在直播货盘变化后沿用旧价格与库存素材。"),
        ({"title": "巨量引擎：抖音广告产品与投放场景", "url": "https://www.oceanengine.com/faq/rhsydygg.html"}, {"title": "巨量引擎：有效线索与深度转化回传", "url": "https://www.oceanengine.com/news/production/416"}),
        ("clickid",),
    ),
    "wechat_channels": _channel(
        "wechat_channels", "微信视频号", "CN", "腾讯广告 / 微信视频号原生广告",
        {"awareness": "视频号原生短视频曝光", "consideration": "视频号内容推广 / 直播预约", "engagement": "视频号关注与内容互动", "leads": "短视频或直播至原生表单 / 企业微信承接", "sales": "视频号短视频或直播间商品推广"},
        ("video_9x16", "live_stream", "miniprogram_card"),
        ("profile", "live_stream", "store", "lead_form", "mini_program"),
        {"awareness": 4, "consideration": 4, "engagement": 5, "leads": 4, "sales": 5},
        ("短视频推广、直播预约、直播间成交分别建计划，使用对应优化目标。", "按已授权视频号、内容主题和商品组组织广告；直播计划绑定具体场次。", "视频号、公众号、小程序与企业微信的角色分别记录，避免微信内部重复记功。"),
        ("优先使用视频号原生内容，开头展示真人、使用场景和明确利益点。", "直播素材提前说明当场卖点和权益；直播间首屏、讲解与商品卡保持一致。", "把公众号深度文章用于后续解释，视频号负责演示与直播触达。"),
        ("完成视频号授权、腾讯转化归因与小程序 AppID 授权并联调。", "直播看进场、停留、商品点击、支付和退款后净成交；短视频另看有效访问。", "保存 gdt_vid / qz_gdt 及广告、内容、场次、SKU 标识供独立对账。"),
        ("直播按场次复盘流量质量和货盘，不用历史高 ROI 直接推高下一场预算。", "素材疲劳时更换开头与证明机制，保持转化事件稳定。", "成交稳定后按 Mandate 步长加预算；断货、下播或页面异常立即暂停。"),
        ("不要把直播间 GMV 当净回款，也不要跨场次混合退款口径。", "不要在未完成账号授权和转化联调时启动成交计划。"),
        ({"title": "腾讯广告：视频号营销知识库", "url": "https://shipinhao.e.qq.com/"}, {"title": "微信视频号原生广告竞价推广能力", "url": "https://mp.weixin.qq.com/s/Adyv0GYqe49JpyObdoOVHQ"}),
        ("gdt_vid", "qz_gdt"),
    ),
    "bilibili": _channel(
        "bilibili", "B 站", "CN", "三连推广；花火负责 UP 主合作",
        {"awareness": "原生视频与品牌曝光", "consideration": "三连推广内容 / 搜索快投", "engagement": "起飞内容加热、播放与关注", "leads": "原生内容至表单或合规落地页", "sales": "三连推广带货 / 直播间转化"},
        ("video_16x9", "video_9x16", "live_stream", "static_1x1"),
        ("profile", "website", "lead_form", "store", "live_stream"),
        {"awareness": 4, "consideration": 5, "engagement": 5, "leads": 3, "sales": 3},
        ("把 UP 主商单、内容加热和效果广告分开预算，分别约定播放、互动、线索或成交。", "效果计划按内容主题与转化目标分组，搜索承接另建关键词结构。", "需要解释的数码、软件与知识型产品先用完整内容证明，再用效果广告放大。"),
        ("提供真实评测、教程、对比和完整推理，避免把短视频口播机械拉长。", "商业合作明确披露；植入段落与产品页面承诺一致。", "标题和封面服务目标观看人群，不用与内容无关的噱头吸引点击。"),
        ("记录稿件、UP 主、计划、搜索词和落地页标识，区分内容合作费与媒体消耗。", "视频观看和三连是内容诊断；线索与购买必须回读 CRM 或店铺结果。", "长决策周期增加观看后搜索、回访和地域/人群 holdout，不只比较末次点击。"),
        ("先用自然反馈与小额加热筛内容，再放大能带来目标行为的稿件。", "播放高但转化低时检查受众与植入承接，不只提高出价。", "保留社区反馈作为素材研究输入，负面问题进入下一轮内容验证。"),
        ("不要用播放量替代有效观看、线索或成交。", "不要把花火商单费用漏出媒体总成本与 CPAO 核算。"),
        ({"title": "B 站三连推广平台", "url": "https://ad.bilibili.com/"}, {"title": "B 站内容起飞投放操作说明", "url": "https://www.bilibili.com/read/cv25093119/"}),
    ),
    "meta": _channel(
        "meta", "Meta（Facebook）", "GLOBAL", "Meta Ads Manager / Marketing API",
        {"awareness": "Awareness / Video reach", "consideration": "Traffic or engagement with qualified-visit controls", "engagement": "Engagement / video views / messages", "leads": "Leads with instant forms or website conversion", "sales": "Sales with Purchase and customer exclusions"},
        ("video_9x16", "static_1x1", "carousel_1x1", "video_16x9"),
        ("website", "lead_form", "profile", "store"),
        {"awareness": 5, "consideration": 4, "engagement": 5, "leads": 5, "sales": 5},
        ("Separate prospecting, retargeting and existing-customer exclusions; keep one optimization event per ad set.", "Consolidate fragmented ad sets when none can collect enough optimization events.", "Test different pain, proof and format concepts instead of cosmetic rewrites."),
        ("Build vertical Reels/Stories and square Feed assets with the product visible early.", "Pair every promise with a demonstration, comparison or customer proof.", "Keep landing-page offer, product availability and ad identity consistent."),
        ("Run Pixel and Conversions API with matching event name and event_id deduplication.", "Separate 7-day click, view-through, existing buyers and verified new-customer net cash.", "Use first-party sessions, orders and geo holdouts to calibrate platform claims."),
        ("Diagnose delivery, creative, audience and landing page separately before editing.", "Avoid significant edits during learning; scale only after verified NC-CAC and POAS clear the Mandate.", "Refresh the concept when frequency rises and marginal verified profit falls."),
        ("Do not treat platform ROAS as incrementality.", "Do not train Purchase bidding with duplicate browser and server events."),
        ({"title": "Meta advertising", "url": "https://www.facebook.com/business/ads"}, {"title": "Meta Pixel and Conversions API deduplication", "url": "https://developers.facebook.com/docs/marketing-api/conversions-api/deduplicate-pixel-and-server-events/"}),
        ("fbclid",),
    ),
    "instagram": _channel(
        "instagram", "Instagram", "GLOBAL", "Meta Ads Manager（Instagram Feed / Stories / Reels 版位）",
        {"awareness": "Awareness across Reels, Stories, Explore and Feed", "consideration": "Profile, Reels and Feed visits with qualified-visit controls", "engagement": "Reels / Stories engagement or messages", "leads": "Leads with instant forms, messages or website conversion", "sales": "Sales with Instagram placements, catalog and Purchase"},
        ("video_9x16", "static_1x1", "static_4x5", "carousel_1x1"),
        ("website", "lead_form", "profile", "store"),
        {"awareness": 5, "consideration": 5, "engagement": 5, "leads": 4, "sales": 5},
        ("Use Meta campaign objectives, then diagnose Instagram placement results separately from Facebook.", "Separate Reels/Stories discovery from Feed/Profile retargeting when their roles or economics differ.", "Keep creator partnership fees and paid placement spend as separate cost lines."),
        ("Design vertical-first Reels and Stories; use Feed carousels for comparisons and product detail.", "Lead with visual proof and creator-native demonstration rather than a cropped television ad.", "Keep the Instagram profile, grid, highlights and destination consistent with the promised offer."),
        ("Use the shared Meta Pixel + Conversions API event_id and fbclid discipline.", "Break down delivery by placement without summing overlapping platform-attributed orders.", "Verify new-customer orders and net margin in the storefront after refunds."),
        ("Judge Reels on qualified visits and verified outcomes, not plays alone.", "Refresh weak hooks and proof before narrowing audiences or forcing bids.", "Scale only placements and concepts whose marginal POAS remains above the Mandate floor."),
        ("Do not assume an Instagram-only placement is incrementally better without a controlled readout.", "Do not count creator fees as zero-cost distribution."),
        ({"title": "Instagram ads", "url": "https://www.facebook.com/business/ads/instagram-ads"}, {"title": "Meta Reels ads", "url": "https://www.facebook.com/business/ads/reels"}),
        ("fbclid",),
    ),
    "google": _channel(
        "google", "Google（Search / Shopping / PMax）", "GLOBAL", "Google Ads",
        {"awareness": "Display / Video reach", "consideration": "Search, Shopping or Demand Gen qualified visits", "engagement": "Video views or Demand Gen engagement", "leads": "Search / PMax qualified lead conversion", "sales": "Search / Shopping / PMax new-customer purchase"},
        ("search_rsa", "shopping_feed", "static_1x1", "video_16x9", "video_9x16"),
        ("website", "lead_form", "store"),
        {"awareness": 3, "consideration": 5, "engagement": 3, "leads": 5, "sales": 5},
        ("Split brand and non-brand Search; isolate Shopping/PMax feed and asset-group diagnostics.", "Group keywords and assets by intent and landing page, not by cosmetic keyword variations.", "Keep customer lists, existing-buyer exclusions and new-customer acquisition goals explicit where supported."),
        ("Responsive search assets answer the query with specific proof, offer and next action.", "Maintain accurate product feed price, availability, titles and images.", "Use multiple orientations and channel-appropriate video when visual inventory is enabled."),
        ("Use Google Ads conversion actions with clear primary/secondary roles and enhanced conversions where permitted.", "Preserve gclid and inspect search terms, brand traffic, repeat buyers and cross-channel duplicate claims.", "Import authorized offline qualified leads or purchases with stable order identifiers."),
        ("Judge smart bidding over a complete conversion cycle and sufficient events, not daily noise.", "Add negatives and fix feed/page mismatches before raising targets or budgets.", "Scale non-brand incremental profit; brand performance remains a separate baseline."),
        ("Do not let PMax brand and returning-customer claims stand in for prospecting.", "Do not mix micro conversions into the primary Purchase or qualified-lead target."),
        ({"title": "Google Ads conversion tracking", "url": "https://support.google.com/google-ads/answer/1722054"}, {"title": "Google Ads Help", "url": "https://support.google.com/google-ads/"}),
        ("gclid",),
    ),
    "youtube": _channel(
        "youtube", "YouTube", "GLOBAL", "Google Ads（Video / Demand Gen；含 Shorts）",
        {"awareness": "Video Reach Campaign", "consideration": "Video View Campaign / Demand Gen", "engagement": "Video views across in-stream, in-feed and Shorts", "leads": "Demand Gen / video conversion campaign", "sales": "Demand Gen or video conversion campaign with Purchase"},
        ("video_16x9", "video_9x16", "static_1x1", "carousel_1x1"),
        ("website", "lead_form", "store", "profile"),
        {"awareness": 5, "consideration": 5, "engagement": 5, "leads": 4, "sales": 4},
        ("Choose reach, views or conversions first; do not ask one video campaign to optimize all three.", "Separate Shorts, in-stream and in-feed creative diagnostics when channel controls permit.", "Keep creator collaboration, organic channel content and paid media cost separate."),
        ("Supply purpose-built vertical, horizontal and square assets for the selected surfaces.", "Follow ABCD: attention, branding, connection and direction; make the next action explicit.", "Use Shorts-native pacing for vertical inventory and fuller demonstrations for consideration content."),
        ("Link the relevant YouTube and Google Ads assets and configure the intended primary conversion.", "Separate engaged views, view-through claims, site sessions and verified orders; preserve gclid.", "Use brand/search lift or geo holdouts for upper-funnel incrementality instead of last-click ROAS alone."),
        ("Evaluate a full conversion cycle; avoid resetting learning with frequent structural edits.", "Fix weak audience/creative fit before using higher bids to buy more views.", "Scale conversion campaigns on verified new-customer economics, not video completion rate alone."),
        ("Do not compare a view-optimized campaign with a purchase campaign on the same CPA target.", "Do not use one horizontal crop for every YouTube surface."),
        ({"title": "Google: video advertising best practices", "url": "https://ads.google.cn/intl/en_uk/home/resources/articles/build-awareness-with-video/"}, {"title": "YouTube Shorts ads: asset specs and best practices", "url": "https://support.google.com/google-ads/answer/16041697"}),
        ("gclid",),
    ),
    "tiktok": _channel(
        "tiktok", "TikTok", "GLOBAL", "TikTok Ads Manager / Business API；Spark Ads 可用授权内容",
        {"awareness": "Reach / video views", "consideration": "Traffic or Spark Ads qualified visits", "engagement": "Engagement / Spark Ads content interaction", "leads": "Lead Generation or website conversion", "sales": "Product Sales / Website Conversions with Purchase"},
        ("video_9x16", "carousel_1x1", "static_1x1", "live_stream"),
        ("website", "lead_form", "store", "live_stream", "profile"),
        {"awareness": 5, "consideration": 4, "engagement": 5, "leads": 4, "sales": 5},
        ("Separate prospecting, Spark Ads creator content, retargeting and shop/live objectives.", "Give each ad group a clear optimization event and avoid splitting the same audience into thin tests.", "Keep creator usage authorization, organic posts and paid delivery identifiers linked."),
        ("Use vertical, native demonstrations with an immediate visual hook and one clear call to action.", "Test distinct scenes, creators, objections and proof mechanisms instead of caption-only variants.", "Match product, price and availability in the video, product card and destination."),
        ("Configure Pixel and Events API with consistent event identifiers and ttclid persistence.", "Reconcile platform purchases with shop or storefront net orders and creator content IDs.", "Review learning status and conversion delay before declaring a winner."),
        ("Avoid frequent major edits during learning; diagnose delivery and creative separately.", "Refresh fatigued concepts while keeping the verified conversion event stable.", "Scale only when marginal verified NC-CAC and POAS remain within the Mandate."),
        ("Do not use Promote views as evidence of Ads Manager purchase efficiency.", "Do not double-count browser and Events API purchases."),
        ({"title": "TikTok Ads Manager Help", "url": "https://ads.tiktok.com/help/"}, {"title": "TikTok advertising best practices", "url": "https://www.tiktok.com/en-us/ads/best-practices"}),
        ("ttclid",),
    ),
    "x": _channel(
        "x", "X", "GLOBAL", "X Ads",
        {"awareness": "Reach / video views", "consideration": "Website traffic with qualified-visit controls", "engagement": "Engagements / followers / video views", "leads": "Website conversions or lead capture", "sales": "Website conversions with Purchase"},
        ("static_1x1", "video_16x9", "video_9x16", "carousel_1x1"),
        ("website", "lead_form", "profile", "store"),
        {"awareness": 4, "consideration": 4, "engagement": 5, "leads": 3, "sales": 3},
        ("Separate awareness, conversation engagement and website conversion campaigns.", "Use topic, interest, follower-lookalike or customer audiences as test hypotheses, not permanent truths.", "Keep promoted-post identity, landing page and conversion event consistent."),
        ("Write a specific point of view or timely proof; avoid generic corporate announcements.", "Use native video and concise copy; put the product or evidence in the first view.", "Build separate creative for conversation goals and purchase goals."),
        ("Configure X Pixel or available server conversion path and preserve twclid plus UTMs.", "Audit post-click sessions and qualified outcomes because engagement does not imply purchase intent.", "Reconcile website conversions to independent orders and exclude repeat buyers."),
        ("First diagnose delivery, response and landing-page conversion; do not scale on cheap engagements.", "Refresh message and proof when audience response decays.", "Require verified outcome economics before moving from a small X test to a core budget line."),
        ("Do not mistake impressions, replies or follower growth for sales.", "Do not compare X attribution totals directly with another platform's claimed totals."),
        ({"title": "X Ads", "url": "https://business.x.com/en/advertising.html"}, {"title": "X conversion tracking for websites", "url": "https://business.x.com/en/help/campaign-measurement-and-analytics/conversion-tracking-for-websites.html"}),
        ("twclid",),
    ),
}

for _channel_name, _playbook in CHANNEL_PLAYBOOKS.items():
    _sources = []
    for _idx, _source in enumerate(_playbook["sources"] + deepcopy(RECENT_SOURCES[_channel_name]), start=1):
        _source.setdefault("id", "source_%d" % _idx)
        _source.setdefault("published_at", "")
        _source.setdefault("kind", "official_reference")
        _source["reviewed_at"] = CATALOG_REVIEWED_AT
        _sources.append(_source)
    _source_by_id = {source["id"]: source for source in _sources}
    _strategies = deepcopy(CHANNEL_STRATEGIES[_channel_name])
    if not 10 <= len(_strategies) <= 20:
        raise RuntimeError("%s must contain 10-20 atomic strategies" % _channel_name)
    for _strategy in _strategies:
        if not set(_strategy["objectives"]) <= set(OBJECTIVES):
            raise RuntimeError("unknown objective in %s" % _strategy["strategy_id"])
        if not set(_strategy["source_refs"]) <= set(_source_by_id):
            raise RuntimeError("unknown source ref in %s" % _strategy["strategy_id"])
        _dates = [_source_by_id[ref]["published_at"] for ref in _strategy["source_refs"]]
        _strategy["published_at"] = max((date for date in _dates if date), default="")
        _strategy["reviewed_at"] = CATALOG_REVIEWED_AT
        if _strategy["pace_hook"] in {
            "plan.anti_collapse", "plan.native_format", "audit.event_deduplication",
            "audit.click_id", "guard.live_stockout", "guard.circuit_breaker",
            "check_match.headline", "check_match.promise", "check_match.feed_stock",
        }:
            _automation = "deterministic_check"
        elif _strategy["pace_hook"].startswith(("reconcile.", "rebalance.", "geo_lift.", "fatigue.")):
            _automation = "verified_metric_input"
        else:
            _automation = "operator_workflow"
        _strategy["product_integration"] = {
            "binding": "experiment.arm.strategy_ids",
            "hook": _strategy["pace_hook"],
            "automation": _automation,
        }
    _playbook["sources"] = _sources
    _playbook["strategies"] = _strategies
    _playbook["strategy_count"] = len(_strategies)
    _playbook["latest_strategy_source_at"] = max(
        (source["published_at"] for source in _sources if source["published_at"]), default=""
    )

if set(CHANNEL_PLAYBOOKS) != set(SUPPORTED_CHANNELS) or set(CHANNEL_STRATEGIES) != set(SUPPORTED_CHANNELS):
    raise RuntimeError("channel catalog, strategies and SUPPORTED_CHANNELS drifted")


def normalize_channel(value: str) -> str:
    raw = (value or "").strip().lower()
    return CHANNEL_ALIASES.get(raw, raw)


def get_playbook(channel: str) -> Dict[str, Any]:
    normalized = normalize_channel(channel)
    if normalized not in CHANNEL_PLAYBOOKS:
        raise ValueError("unsupported channel %r (allowed: %s)" % (channel, ", ".join(SUPPORTED_CHANNELS)))
    return deepcopy(CHANNEL_PLAYBOOKS[normalized])


def list_playbooks(region: Optional[str] = None) -> list[Dict[str, Any]]:
    normalized_region = (region or "").strip().upper()
    if normalized_region not in ("", "CN", "GLOBAL"):
        raise ValueError("region must be CN or GLOBAL")
    return [
        get_playbook(ch)
        for ch in SUPPORTED_CHANNELS
        if not normalized_region or CHANNEL_PLAYBOOKS[ch]["market"] == normalized_region
    ]
