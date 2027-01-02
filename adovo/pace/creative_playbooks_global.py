"""Global / Overseas market viral visual (好图) & copy/article (好文) creative playbooks.

Covers all 6 GLOBAL platforms in Adovo:
- meta (Facebook / Meta Feed & Reels: Ugly Ads, Us-vs-Them, Feature Callout, Carousels)
- instagram (Minimalist high-contrast Swipe-Gap Carousels & Reels)
- tiktok (Curiosity Gap + Visual Pattern Interrupt native short video)
- youtube (3-Element Rule Thumbnail + 1.3s mobile test + title-thumbnail complementarity)
- x (6-9 word stop-scroll opener + reply-provoking thread structure)
- google (PMax 80% safe-zone multi-aspect + 15-slot independent RSA + Schwartz PAS Advertorial)
"""
from __future__ import annotations

from typing import Any, Dict

GLOBAL_CREATIVE_PLAYBOOKS: Dict[str, Dict[str, Any]] = {
    "meta": {
        "platform": "meta",
        "region": "GLOBAL",
        "display_name": "Meta（Facebook / Advantage+ 静态图、轮播与 Reels）",
        "decision_window_sec": 1.0,
        "core_algorithm_signal": "Andromeda 多模态创意多样性（Entity ID 防折叠）+ Hook Rate (3s) + Hold Rate + Verified NC-CAC / POAS",
        "aesthetic_code": "1-Second Reading Rule + Anti-Ad-Blindness；刻意去过度精修，用原生/Ugly Ads 和清晰对比图破防",
        "visual_spec": {
            "primary_ratio": "4:5 竖版（1080x1350px 信息流首选）+ 9:16（Reels/Stories）+ 1:1",
            "text_density_rule": "静态图满足「1秒读完法则」：1 个主钩子 + 高对比主体/产品结果；不堆砌小字说明书",
            "safe_zone": "9:16 上下各留 14%-20% 避开 UI 控件与底部文案；4:5 核心元素居中 80%",
            "color_contrast": "强对比色块（如高饱和黄/橙 Ugly Ad 或干净红叉/绿勾 Us-vs-Them 对比表）",
        },
        "good_image_patterns": [
            {
                "id": "meta_ugly_ad",
                "name": "Ugly Ad / 原生反广告静态图",
                "structure": "模仿苹果备忘录截图、Reddit 帖、便签条或高对比纯色大字，刻意去除大厂精修感，绕开用户广告盲区",
                "best_for": "冷流量高效率低成本测试痛点角度与文案钩子",
            },
            {
                "id": "meta_us_vs_them",
                "name": "Us vs. Them 左右对比表",
                "structure": "左列旧方案/竞品（红叉 X + 隐性痛点/高价）vs 右列本品牌（绿勾 ✓ + 核心机制/透明优势）",
                "best_for": "Solution-Aware / Product-Aware 竞品替代型转化",
            },
            {
                "id": "meta_feature_callout",
                "name": "Feature Callout 箭头拆解图",
                "structure": "干净主体产品居中 + 3-4 条极简细线箭头指向具体材质/工程细节并配 3-5 词利益标注",
                "best_for": "硬件、消费品、SaaS 界面差异化证明",
            },
            {
                "id": "meta_seq_carousel",
                "name": "5 卡故事板轮播（Sequential Storyboard）",
                "structure": "Card 1 痛点钩子 → Card 2 痛点放大 → Card 3 机制引入 → Card 4 真实评价/数据 → Card 5 直接 Offer CTA",
                "best_for": "高客单独立站教育转化与多角度算法分发",
            },
        ],
        "good_copy_patterns": {
            "title_formulas": [
                "Us vs. Them: Why pay more for legacy {topic} when this solves it in half the time?",
                "Problem-First: Still losing budget to {topic}? Fix the root cause first.",
                "Proof-First: Built different — 3 engineering upgrades that eliminate {topic}.",
            ],
            "opening_200_char_rule": "Primary text 首行（折叠前约 125 字符）必须直接抛核心痛点或反常识结论，紧接具体数字/机制证明，再给清晰低摩擦 CTA。",
            "social_currency_triggers": [
                "真实用户评价截图/星级评分（4.9★ from 2,000+ users）",
                "清晰可见的物理/界面证明机制（Unique Mechanism）",
            ],
            "cta_patterns": [
                "明确风险逆转（30-day guarantee / free shipping）+ 与独立站 PDP 价格/库存 100% 一致",
            ],
        },
        "anti_patterns": [
            "上传 10 条仅微调底色/字体/换词的克隆素材，被 Andromeda 折叠为同一 Entity ID 互相抢量",
            "过度精修的传统品牌大片海报，在冷流量信息流 0.3 秒触发划走反射",
            "广告承诺的折扣/库存与独立站落地页不一致",
        ],
        "review_questions": [
            "静态图能否在 1 秒内看清「唯一主钩子 + 产品/结果」，且不是容易触发广告盲区的过度精修海报？",
            "本批素材是否混合了不同视觉范式（如 Ugly Ad / Us-vs-Them / Feature Callout / UGC）以防止 Andromeda 折叠？",
            "Primary Text 前 125 字符（See More 折叠前）是否直击痛点或核心机制？",
        ],
        "reviewed_at": "2026-12-24",
    },
    "instagram": {
        "platform": "instagram",
        "region": "GLOBAL",
        "display_name": "Instagram（极简高审美轮播 Carousels & Reels）",
        "decision_window_sec": 1.0,
        "core_algorithm_signal": "轮播滑动率（Swipe-through）+ 分享（Sends/Shares）+ 收藏（Saves）+ 停留时长",
        "aesthetic_code": "极简留白 + 强无衬线字体层次 + Slide 1 留悬念逼右滑（与小红书高密度首图截然相反）",
        "visual_spec": {
            "primary_ratio": "4:5 竖版（1080x1350px 轮播与单图）+ 9:16（Reels/Stories）",
            "text_density_rule": "图片上文字极简克制（1 行强钩子标题 + 大量负空间），详细说明放 Caption 或后续滑页",
            "safe_zone": "保持品牌色板统一与对称留白，禁止堆砌贴纸和多字体混排",
            "color_contrast": "高对比极简底色 + 干净无衬线字体（Helvetica/Montserrat 类）",
        },
        "good_image_patterns": [
            {
                "id": "ig_swipe_gap_slide1",
                "name": "Slide 1 好奇缺口逼滑封面",
                "structure": "干净留白背景 + 挑衅性负向钩子或清单承诺（故意把答案留到 Slide 2-3），底部轻微引导右滑",
                "best_for": "高分享与高主页访问的轮播增长",
            },
            {
                "id": "ig_aspirational_clean",
                "name": "高质感生活方式单图/Reels",
                "structure": "电影感自然光影 + 极少文字叠加，靠情绪和审美认同建立品牌溢价",
                "best_for": "品牌溢价建设与欧美消费品心智占领",
            },
        ],
        "good_copy_patterns": {
            "title_formulas": [
                "Negative Hook: Stop making this 1 mistake with {topic}.",
                "Curiosity Gap: The 3 things top brands never tell you about {topic}.",
                "Proof Listicle: How we fixed {topic} using these 5 exact frameworks.",
            ],
            "opening_200_char_rule": "Slide 1 或 Reels 前 1.5 秒必须制造未闭合的好奇缺口，把核心答案留到 Slide 2+ 或视频中段兑现。",
            "social_currency_triggers": [
                "高审美、可直接转发到 IG Story 彰显品味的金句或极简图卡",
            ],
            "cta_patterns": [
                "Save for later / Send to a founder who needs this / Tap link in bio",
            ],
        },
        "anti_patterns": [
            "直接把小红书式密密麻麻彩色贴字首图翻译成英文投 Instagram，欧美用户会觉得廉价杂乱",
            "Slide 1 就把所有结论讲完，导致用户不右滑、轮播交互信号极弱",
        ],
        "review_questions": [
            "Slide 1 是否克制留白、字体层级干净，且故意留出好奇缺口驱动用户右滑？",
            "是否避免了中式信息流密集贴字直译导致的海外审美水土不服？",
        ],
        "reviewed_at": "2026-12-24",
    },
    "tiktok": {
        "platform": "tiktok",
        "region": "GLOBAL",
        "display_name": "TikTok（原生 UGC / Spark Ads / 好奇缺口短视频）",
        "decision_window_sec": 1.5,
        "core_algorithm_signal": "前 2-3 秒留存（Hook Rate >=25%-35%）+ 完播率（Hold Rate）+ 复播 + 评论分享",
        "aesthetic_code": "Native-First + Curiosity Gap（蔡格尼克效应）+ Visual Pattern Interrupt",
        "visual_spec": {
            "primary_ratio": "9:16 竖屏（1080x1920px）",
            "text_density_rule": "使用 TikTok 原生风格字幕条居中偏上，前 1 秒即出现视觉钩子文字",
            "safe_zone": "严格避开右侧交互图标与底部 22% 字幕/音乐区",
            "color_contrast": "手持原生质感、绿幕（Green Screen）新闻/网页背景或突然跳切打破滑屏惯性",
        },
        "good_image_patterns": [
            {
                "id": "tt_pattern_interrupt",
                "name": "首帧反常视觉打断（Pattern Interrupt）",
                "structure": "第 1 帧手持意外道具、近景动作切入或绿幕指着真实数据截图 + 原生大字钩子",
                "best_for": "拉高前 3 秒停滑率，打断机械刷屏反射",
            },
        ],
        "good_copy_patterns": {
            "title_formulas": [
                "Nobody Is Talking About: Nobody is talking about the hidden cost of {topic}...",
                "Negative Bias Warning: Stop doing {topic} like this — it silently ruins your results.",
                "Contrarian Test: I tested {topic} for 30 days, and day 7 proved everyone wrong.",
                "Specific Outcome Anchor: How we went from X to Y on {topic} with one simple fix.",
            ],
            "opening_200_char_rule": "前 1.5-3 秒同步用「口播好奇缺口 + 画面动作打断 + 原生文字叠加」打开心理悬念环，禁止任何品牌片头 Logo。",
            "social_currency_triggers": [
                "反共识实测过程（30天挑战/真实对比翻车现场）",
                "一眼看懂的即时视觉验证（Visual Proof）",
            ],
            "cta_patterns": [
                "自然口播过渡到置顶评论/Shop 锚点，搭配 Spark Ads 保留原生互动信任",
            ],
        },
        "anti_patterns": [
            "前 2 秒出现企业片头动画或精修 TVC 镜头，TikTok 用户瞬间划走",
            "只有口播没有预渲染原生字幕条，静音刷屏用户完全流失",
        ],
        "review_questions": [
            "前 1.5-3 秒是否同时具备「未闭合好奇缺口 + 视觉打断动作 + 原生可读字幕」？",
            "整条视频是否像真实创作者原生分享，而非精修硬广片头？",
        ],
        "reviewed_at": "2026-12-24",
    },
    "youtube": {
        "platform": "youtube",
        "region": "GLOBAL",
        "display_name": "YouTube（3元素法则缩略图 + 长视频/Shorts 留存）",
        "decision_window_sec": 1.3,
        "core_algorithm_signal": "缩略图点击率（CTR）+ 前 30 秒留存 + 平均观看时长（AVD）",
        "aesthetic_code": "3-Element Rule（至多 3 个视觉元素）+ 1.3 秒手机小图（120-160px）扫视测试 + 标题封面严格互补",
        "visual_spec": {
            "primary_ratio": "16:9 横版（1280x720px）；Shorts 为 9:16",
            "text_density_rule": "缩略图文字严格限制 3-5 个英文词（超粗无衬线），与标题互补绝不重复；缩小到 140px 宽仍清晰可读",
            "safe_zone": "严禁在右下角放文字或核心主体（会被视频时长角标挡住）",
            "color_contrast": "强明暗对比与互补色（橙/蓝、红/青），在深色和浅色 UI 下均跳出",
        },
        "good_image_patterns": [
            {
                "id": "yt_3_element_thumb",
                "name": "3元素黄金缩略图（Thumbnail Triangle）",
                "structure": "① 占画面 40-60% 的强情绪主体/核心物件 + ② 虚化高对比互补色背景 + ③ 3-5 词补充悬念字",
                "best_for": "所有 YouTube 深度内容、评测与品牌视频广告",
            },
        ],
        "good_copy_patterns": {
            "title_formulas": [
                "Curiosity + Stakes: I Tested {topic} With Real Money — Here Is What Broke",
                "Contrarian Blueprint: Why 90% of {topic} Fails (And the 3-Step Fix)",
            ],
            "opening_200_char_rule": "前 5-15 秒立刻兑现缩略图与标题的承诺（Confirm the Click），防止标题党导致前 30 秒留存断崖下跌。",
            "social_currency_triggers": [
                "真金白银实测过程、清晰对比图表与可验证结论",
            ],
            "cta_patterns": [
                "在价值兑现高峰处自然引入下一步动作（而非硬生生放到片尾无人看的 10 秒）",
            ],
        },
        "anti_patterns": [
            "缩略图堆砌 5+ 个元素或写满两行小字，手机端 140px 缩略图完全糊成一团",
            "缩略图文字和视频标题一字不差重复，白白浪费信息互补机会",
            "右下角放置关键词被时长角标遮挡",
        ],
        "review_questions": [
            "缩略图是否严格控制在 <=3 个视觉元素、主体占 40-60%、且右下角无遮挡？",
            "缩略图上的 3-5 个词是否与视频标题形成互补好奇缺口，而不是重复标题？",
            "视频前 15 秒是否立刻兑现封面与标题的预期？",
        ],
        "reviewed_at": "2026-12-24",
    },
    "x": {
        "platform": "x",
        "region": "GLOBAL",
        "display_name": "X / Twitter（强停滑首帖 + 高回复深度长帖/Thread）",
        "decision_window_sec": 1.0,
        "core_algorithm_signal": "回复深度（Replies 权重远高于点赞）+ 停留时长（Dwell Time）+ 书签（Bookmarks）+ 转发",
        "aesthetic_code": "前 6-9 词停滑 + 高对比数据卡片/对比图 + 大量换行留白易扫读",
        "visual_spec": {
            "primary_ratio": "16:9 横图（1200x675px）或 1:1 / 4:5 数据图卡",
            "text_density_rule": "配图首选 0.5 秒一眼看懂的极简对比图卡、单焦点真实数据图或产品实操图（单图 <=80 字、零底部免责小字），严禁密集 PPT 总结墙",
            "safe_zone": "单图核心数据居中，暗色/亮色主题下均高对比可读",
            "color_contrast": "极简黑白/暖纸/深色数据卡片 + 1 个高亮强调色标注核心结论",
        },
        "good_image_patterns": [
            {
                "id": "x_data_proof_card",
                "name": "单页实证数据/架构对比图卡",
                "structure": "极简图表或真实后台截图红框圈出 1 个反常识数字，瞬间拉高停留与书签率",
                "best_for": "Founder Build-in-Public、开源传播、B2B/SaaS 获客",
            },
        ],
        "good_copy_patterns": {
            "title_formulas": [
                "Blueprint Hook: {topic} usually takes 3 months. We solved it in 48h with this exact 4-step system:",
                "Unpopular Truth: Almost everything you've been told about {topic} is wrong. Here's the real data:",
                "Curator Proof: I spent 40 hours auditing {topic} so you don't have to. Top 5 findings:",
            ],
            "opening_200_char_rule": "首帖前 6-9 个词必须给出具体数字、明确痛点或尖锐反共识立场；严禁以「Let me tell you about...」或空洞「A thread 🧵」开头；正文每条 1 个观点、短句多换行。",
            "social_currency_triggers": [
                "值得点 Bookmark 存下来反复查的实操清单或开源架构拆解",
                "引发同行在评论区争论/补充的清晰观点立场",
            ],
            "attribution_and_cleanliness_rule": "读者端零 [1]/[2] 学术角标、零文末长串参考资料表、零括号免责补丁、零「两本账/算账/留个问题：」套话与三段电报体标题；非必要不在主帖堆砌裸外链。",
            "cta_patterns": [
                "低摩擦互动收尾（顺着核心观点自然留白或抛出具体立场激发回复，禁用机械「留个问题：」尾巴；外链放到回复楼层减少降权）",
            ],
        },
        "anti_patterns": [
            "弱开头（“Let me share some thoughts…”）导致信息流零停滑",
            "大段无换行的文字墙，移动端读者直接跳过",
            "主帖生硬塞满外链且无独立信息价值",
            "残留 [1]/[2] 学术角标、文末参考文献表、免责括号补丁、三段电报体标题或「两本账/留个问题：」等 AI 味套话",
            "配图堆成密集 PPT 文字表或抽象难懂的符号谜语，0.5 秒看不清主旨",
        ],
        "review_questions": [
            "首帖前 6-9 个词是否直接抛出具体数字、命名痛点或反共识观点，且避开三段电报体与 AI 味套话？",
            "正文是否做到短句多留白、零 [1] 学术角标与免责补丁，每段只讲 1 个清晰洞察，并配有 0.5 秒可读的极简数据/对比图卡？",
        ],
        "reviewed_at": "2027-01-02",
    },
    "google": {
        "platform": "google",
        "region": "GLOBAL",
        "display_name": "Google Ads（PMax 多比例素材池 + Search RSA + DTC 软文落地页）",
        "decision_window_sec": 1.0,
        "core_algorithm_signal": "意图词匹配度 + RSA 语义多样性（Ad Strength）+ 落地页转化率与相关性",
        "aesthetic_code": "模块化多比例资产池（中央 80% 安全区）+ 独立成句无重复 RSA + Schwartz 认知阶段匹配 PAS 落地页",
        "visual_spec": {
            "primary_ratio": "三比例齐备：横版 1.91:1（1200x628）+ 方图 1:1（1200x1200）+ 竖图 4:5（960x1200）",
            "text_density_rule": "PMax 图片干净突出产品/场景，文字叠加极少；所有关键主体与文字必须在中央 80% 安全区内",
            "safe_zone": "中央 80% 安全区（防止 Discover / Gmail / Display / YouTube 自动裁切）；AI 生成图按区域合规开 AI 标签",
            "color_contrast": "高辨识度产品主体 + 干净背景，适配浅色/深色展示位",
        },
        "good_image_patterns": [
            {
                "id": "g_pmax_tri_aspect",
                "name": "PMax 三比例安全区模块化资产组",
                "structure": "同一卖点分别准备 1.91:1 / 1:1 / 4:5，核心主体严格落在中央 80% 区域，配 1:1 与 4:1 Logo",
                "best_for": "Google PMax 全域展示、Discover 与 Gmail 覆盖",
            },
        ],
        "good_copy_patterns": {
            "title_formulas": [
                "RSA 15槽位配比：3-4条精准意图词 + 4-5条独特价值主张(UVP) + 2-3条数字背书/评分 + 3-4条行动召唤(CTA)",
                "前 15-20 字符前置核心关键词或价值点（防移动端截断），每条标题独立成句且避免过度 Pin 固定",
                "DTC 软文落地页（PAS × Schwartz 5 认知阶段）：Unaware 抛生活症状 → Problem Aware 放大痛点代价 → Solution Aware 拆旧方案短板引出新机制 → Product Aware 摆实测证据与风险逆转 → Most Aware 直给限时 Offer",
            ],
            "opening_200_char_rule": "搜索流量意图明确，落地页首屏 H1 必须直接呼应搜索词承诺；冷流量软文页用「客观评测/第一人称踩坑复盘」包装，快速完成 Problem → Agitate → Unique Mechanism 转向。",
            "social_currency_triggers": [
                "具体可核验指标、第三方评测/评分背书与清晰退款保障",
            ],
            "cta_patterns": [
                "高意图直给明确行动与权益（Official Store / Free Shipping / 30-Day Trial），且价格与落地页完全一致",
            ],
        },
        "anti_patterns": [
            "15 条 RSA 标题写成同一句话的 15 种同义重复，拖垮算法组合优化",
            "过度 Pin 固定标题位置，锁死机器学习测试空间",
            "PMax 仅传横图不传 4:5 竖图或把文字放边缘被自动裁切",
            "对 Unaware 冷流量直接硬推折扣卖货，或对 Most Aware 热搜流量写 2000 字慢热科普",
        ],
        "review_questions": [
            "PMax 图片是否齐备 1.91:1 / 1:1 / 4:5 且主体与文字全部落在中央 80% 安全区？",
            "RSA 标题是否语义真正多样（意图词/UVP/背书/CTA 分层）、独立成句且前 20 字符前置重点？",
            "软文/落地页的 PAS 切入点是否匹配当前流量的 Schwartz 认知阶段？",
        ],
        "reviewed_at": "2026-12-24",
    },
}
