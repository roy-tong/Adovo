"""China (CN) market viral visual (好图) & copy/article (好文) creative playbooks.

Covers all 5 CN platforms in Adovo:
- wechat_official (微信公众号：长文 + 信息流/贴图)
- xiaohongshu (小红书：3:4 竖版图文种草笔记)
- douyin (抖音：公域强刺激短视频)
- wechat_channels (微信视频号：熟人社交+算法推荐)
- bilibili (B站：高质感/玩梗中长视频)
"""
from __future__ import annotations

from typing import Any, Dict

CN_CREATIVE_PLAYBOOKS: Dict[str, Dict[str, Any]] = {
    "wechat_official": {
        "platform": "wechat_official",
        "region": "CN",
        "display_name": "微信公众号（长文 + 推荐流/贴图）",
        "decision_window_sec": 0.5,
        "core_algorithm_signal": "前 1-2 小时冷启动点击率（CTR）+ 完读率 + 转发/分享率 + 精选留言互动",
        "aesthetic_code": "极简大字报 + 高对比情绪延伸，绝不在封面上机械重复标题",
        "visual_spec": {
            "primary_ratio": "2.35:1（头条横版 900x383px）；贴图/小绿书 3:4 竖图",
            "text_density_rule": "封面仅放 1 句补充金句（<=12字），不照抄标题；小图缩略状态下 0.5 秒一眼可读",
            "safe_zone": "主体与核心大字居中偏左/中，避免信息流折叠裁剪边缘",
            "color_contrast": "高对比纯色/深色质感底 + 亮色关键词强调，避免花哨多元素堆砌",
        },
        "good_image_patterns": [
            {
                "id": "wx_img_big_type",
                "name": "大字报情绪延伸封面",
                "structure": "极简质感背景 + 1个视觉主体 + 1句与标题互补的金句（不重复标题文字）",
                "best_for": "深度复盘、行业洞察、认知反常识长文",
            },
            {
                "id": "wx_img_split_contrast",
                "name": "双栏对比/数据反差封面",
                "structure": "左右分屏（旧做法 vs 新做法 / 真实数据反差），一眼制造认知冲突",
                "best_for": "实测复盘、效率/商业方法论",
            },
            {
                "id": "wx_img_sticker_note",
                "name": "小绿书/贴图高密首图",
                "structure": "单张高信息密度清单图或真实实拍 + 20字以内走心短文案",
                "best_for": "吃看一看推荐流冷启动流量红利",
            },
        ],
        "good_copy_patterns": {
            "title_formulas": [
                "数字量化 + 具体人群痛点：《{topic}：真正拉开差距的，不是努力，而是这 3 个底层动作》",
                "反常识认知颠覆：《别再盲目折腾{topic}了！实测证明：这种反直觉做法效率翻倍》",
                "利益直给清单体：《建议收藏！我把{topic}最值钱的 5 步自查清单整理好了》",
                "具体场景代入体：《花掉真实预算后才看懂：{topic}最容易踩的 3 个隐形坑》",
            ],
            "opening_200_char_rule": "0-50字具象痛点场景 → 50-120字抛反常识结果或悬念 → 120-200字亮实测身份建立信任；严禁寒暄、聊天气或冗长背景铺垫。",
            "social_currency_triggers": [
                "身份共鸣（“这说的不就是我吗”，借文章替自己发声）",
                "谈资与见识（稀缺数据/底层框架，转发显得自己有眼光）",
                "可转发工具（团队可直接抄作业的清单/表格，显著拉高停投回流乘数）",
            ],
            "cta_patterns": [
                "顺着正文痛点长出资源钩子（回复关键词领完整清单/模板）",
                "文末抛出具体二选一争议问题，拉高精选留言互动权重",
            ],
        },
        "anti_patterns": [
            "封面图直接把标题原封不动再打一遍，浪费第二层视觉钩子",
            "老旧震惊体/标题党（“震惊！全网疯传”），易被算法降权且取关率高",
            "开头前 200 字慢热铺垫公司背景或泛泛感慨，冷流量读者 5 秒直接划走",
            "标题含敏感大厂负面主语或绝对化宣称，导致过审后微信豆严重卡量（<3% 消耗）",
        ],
        "review_questions": [
            "手机推荐流缩略图大小下，封面大字能否 0.5 秒看清且与标题形成互补而非重复？",
            "前 200 字是否让完全不认识作者的冷流量读者立刻明白「跟我有什么关系」？",
            "全文是否存在至少 1 处值得读者转给同事/朋友圈的「社交货币」或清单？",
            "标题与正文是否含有易导致隐性卡量/拒审的敏感主语或夸大收益暗示？",
        ],
        "reviewed_at": "2026-12-24",
    },
    "xiaohongshu": {
        "platform": "xiaohongshu",
        "region": "CN",
        "display_name": "小红书（图文种草笔记 + 搜索心智）",
        "decision_window_sec": 0.5,
        "core_algorithm_signal": "双列首图点击率（CTR）+ 收藏/赞比（干货价值）+ 评论互动（CES 评分）+ 搜索关键词匹配",
        "aesthetic_code": "校准真实感（Calibrated Authenticity）+ 信息密实首图；过分精致的广告海报反而触发广告盲区",
        "visual_spec": {
            "primary_ratio": "3:4 竖版首选（1080x1440px），占屏面积最大",
            "text_density_rule": "首图主标题 10-12 字以内，粗体居中偏上，仅亮色强调 1-2 个核心词；文字总占比 <=1/3 留出呼吸感",
            "safe_zone": "避开底部标题栏与右下角页码/标签遮挡；同组内页图统一 3:4 比例防视觉跳动",
            "color_contrast": "温暖社区感原图（自然光、桌面/生活实拍）叠加清晰标签或手写批注",
        },
        "good_image_patterns": [
            {
                "id": "xhs_img_pain_trap",
                "name": "避坑/踩雷反差首图",
                "structure": "真实实拍背景 + 醒目避坑大字（“踩雷3次才懂…”）+ 红叉/绿勾对比标注",
                "best_for": "测评、避坑指南、工具与消费品筛选",
            },
            {
                "id": "xhs_img_checklist_grid",
                "name": "保姆级清单/多图拼贴首图",
                "structure": "4宫格/对比矩阵 + 清晰标题条（“建议收藏！5个相见恨晚的…”）",
                "best_for": "高收藏率干货合集、教程、对比横评",
            },
            {
                "id": "xhs_img_before_after",
                "name": "左右强烈对比首图",
                "structure": "左图「踩坑/乱做」vs 右图「改造后/正确示范」，手写箭头标注差异点",
                "best_for": "视觉改造、排版、美妆穿搭、效率前后对比",
            },
        ],
        "good_copy_patterns": {
            "title_formulas": [
                "听劝避坑体：《听劝！{topic}千万别乱选，踩雷3次整理的避坑清单》",
                "人群+搜索词直击：《适合新手/打工人！3步搞定{topic}（附实测对比）》",
                "数字量化清单：《90%的人不知道的{topic}细节，建议先码住慢慢看》",
            ],
            "opening_200_char_rule": "第一段 2 句内直击痛点共鸣 → 第二段亮过来人实测身份（“亲测14天/对比了6款”）→ 第三段用序号（1/2/3）分条输出可抄作业的干货细节。",
            "social_currency_triggers": [
                "“先码住防找不到”的高密度步骤/参数/平替清单（推高收藏率）",
                "透明列优缺点（主动讲 1 个小缺点，极大提升 KOC 真实信任度）",
            ],
            "cta_patterns": [
                "评论区提问钩子（“你们还想看哪款横评？评论区告诉我”）",
                "合规私信/主页企业号引导，严禁正文或评论直留微信/手机号",
            ],
        },
        "anti_patterns": [
            "使用横图导致信息流上下加白边，点击率腰斩",
            "过度精修的传统电商牛皮癣海报或冷冰冰极简广告图，被社区用户一眼划走",
            "正文或评论区夹带微信号/谐音站外导流，直接限流或判违规",
            "发布后 24 小时内频繁修改标题、正文或换图，打断系统冷启动重审",
        ],
        "review_questions": [
            "首图是否为 3:4 竖图、主标题 <=12 字居中偏上且一眼看得懂核心利益？",
            "视觉质感是否像真实 KOC 分享而非生硬硬广海报？",
            "标题与正文是否自然埋入了用户真实搜索词，并具备让读者点「收藏」的清单/对比价值？",
            "是否完全避开站外引流违禁词与无根据绝对化宣称？",
        ],
        "reviewed_at": "2026-12-24",
    },
    "douyin": {
        "platform": "douyin",
        "region": "CN",
        "display_name": "抖音（纯公域强刺激短视频 / 千川信息流）",
        "decision_window_sec": 1.5,
        "core_algorithm_signal": "3秒/5秒留存率（Hook Rate）+ 完播率（Hold Rate）+ 点赞转发 + 转化率",
        "aesthetic_code": "快节奏、强视觉冲突、首帧即高潮；信息密度拉满，零废话",
        "visual_spec": {
            "primary_ratio": "9:16 竖屏（1080x1920px）",
            "text_density_rule": "黄黑/红白强对比大字抛痛点或结果；字幕清晰居中偏下但避开底部文案区",
            "safe_zone": "避开右侧点赞评论按钮栏与底部 20% 描述区",
            "color_contrast": "强视觉反差（惊艳结果瞬间、前后对比、放大人脸情绪特写）",
        },
        "good_image_patterns": [
            {
                "id": "dy_frame_climax",
                "name": "结果高潮前置首帧",
                "structure": "第 0.5 秒直接展示改造后/实测极端结果画面 + 悬念大字",
                "best_for": "实物演示、测评对比、千川带货",
            },
            {
                "id": "dy_frame_face_conflict",
                "name": "人脸特写 + 冲突大字首帧",
                "structure": "清晰人物特写表情 + 顶部大字痛点警告（“千万别再买这3类…”）",
                "best_for": "口播干货、避坑警示、线索留资",
            },
        ],
        "good_copy_patterns": {
            "title_formulas": [
                "反常识警告：《所有人都以为{topic}要这样，但真相刚好相反》",
                "利益直击：《如果你也在为{topic}花冤枉钱，花30秒听完这3点》",
                "内幕揭秘：《实测曝光{topic}真实底价与坑点，建议先收藏》",
            ],
            "opening_200_char_rule": "前 3 秒（约 12-18 字口播）必须直接抛冲突、人群或惊人结果，严禁「大家好我是XXX」式自我介绍。",
            "social_currency_triggers": [
                "即时爽感与强反转（打破常规预期）",
                "具体可复用的避坑信息差",
            ],
            "cta_patterns": [
                "口播 + 字幕同步指向左下角组件/评论区置顶钩子",
            ],
        },
        "anti_patterns": [
            "前 3 秒慢镜头空镜或冗长自我介绍，3 秒留存直接跌破 20%",
            "画面 3 秒以上无景别切换或视觉信息变化，中段完播骤降",
            "字幕被右侧图标或底部文案遮挡",
        ],
        "review_questions": [
            "首帧静态画面与前 3 秒口播是否同时制造冲突/利益点，没有任何废话铺垫？",
            "中段是否每 3-5 秒提供新的视觉证据（实拍演示/数据/对比）支撑 Hold Rate？",
            "文字与贴片是否完全避开抖音右侧交互区与底部描述遮挡区？",
        ],
        "reviewed_at": "2026-12-24",
    },
    "wechat_channels": {
        "platform": "wechat_channels",
        "region": "CN",
        "display_name": "微信视频号（熟人社交裂变 + 算法推荐）",
        "decision_window_sec": 2.0,
        "core_algorithm_signal": "转发率 + 朋友点赞（熟人社交背书权重极高）+ 评论讨论 + 完播率",
        "aesthetic_code": "朋友圈高清纪实风 + 克制真诚；用户偏成熟，反感浮夸咆哮式抖音硬广风",
        "visual_spec": {
            "primary_ratio": "9:16 竖屏或 16:9 横屏（封面同时兼顾聊天卡片 1:1/4:3 裁切）",
            "text_density_rule": "克制常规黑体/宋体简短金句（<=10字），排版干净如朋友圈配图",
            "safe_zone": "核心人物与标题居中，防止转发至微信群/朋友圈卡片时文字被截断",
            "color_contrast": "真实自然光影、稳定构图、高可信度专业/生活场景",
        },
        "good_image_patterns": [
            {
                "id": "wxc_frame_editorial",
                "name": "朋友圈纪实金句封面",
                "structure": "高清人物正脸或真实工作/生活现场 + 1句克制扎心金句",
                "best_for": "创始人观点、行业内幕、高客单私域引流",
            },
        ],
        "good_copy_patterns": {
            "title_formulas": [
                "朋友聊天体：《刚才一个做{topic}的朋友找我聊，说到一半他沉默了…》",
                "理性洞察体：《越是成熟团队，越在{topic}上克制这 3 件事》",
            ],
            "opening_200_char_rule": "像面对面跟熟人说话一样自然切入真实事件或扎心现状，用平静笃定的语气输出高密度观点，忌咆哮喊麦。",
            "social_currency_triggers": [
                "转发给朋友/家族群/同事群不丢面子（体面、有见地、正能量或实用）",
                "真实案例引发评论区共鸣讨论",
            ],
            "cta_patterns": [
                "自然关联公众号文章/企微卡片/预约直播，避免生硬逼单",
            ],
        },
        "anti_patterns": [
            "照搬抖音高亢喊麦、夸张红黄闪字和贩卖极端焦虑的营销号风格，熟人不好意思点赞转发",
            "封面文字放边缘导致分享到微信聊天卡片时被裁切残缺",
        ],
        "review_questions": [
            "画面和语气是否体面克制，让成熟用户愿意点赞并转发给微信好友/工作群？",
            "封面核心信息是否处于中央安全区，转发成微信聊天卡片后依然完整？",
        ],
        "reviewed_at": "2026-12-24",
    },
    "bilibili": {
        "platform": "bilibili",
        "region": "CN",
        "display_name": "B 站（硬核深度 / 人格化 / 玩梗中长视频）",
        "decision_window_sec": 1.5,
        "core_algorithm_signal": "播放时长 + 一键三连（投币/收藏/点赞）+ 弹幕评论密度 + 搜索长尾",
        "aesthetic_code": "高美学/懂圈层梗/真诚硬核；观众对营销号套路零容忍",
        "visual_spec": {
            "primary_ratio": "16:9 横版（1920x1080px / 1146x717px 封面）",
            "text_density_rule": "高质感截图/手绘 + 精炼槽点或悬念短字，绝不直接剧透结论",
            "safe_zone": "右下角避开视频时长角标遮挡",
            "color_contrast": "高饱和视觉焦点或真实对比实验画面，突出 UP 主人格辨识度",
        },
        "good_image_patterns": [
            {
                "id": "bili_cover_experiment",
                "name": "硬核实验/成本悬念封面",
                "structure": "夸张实验道具/真实账单画面 + 情绪表情 + 悬念槽点字（“花一万块测了个啥？”）",
                "best_for": "深度评测、技术拆解、起飞/花火种草",
            },
        ],
        "good_copy_patterns": {
            "title_formulas": [
                "硬核实测体：《耗时30天实测{topic}！到底哪套方案最不交智商税？》",
                "反套路拆解体：《为什么大家都在吹{topic}？我扒完底层数据发现真相》",
            ],
            "opening_200_char_rule": "前 15 秒直接亮出本期硬核实验目标、高能切片或真诚自嘲，尊重观众智商，拒绝故弄玄虚。",
            "social_currency_triggers": [
                "干货浓度极高（值得投币+收藏当参考资料）",
                "有趣、有梗、有真诚的 UP 主人格魅力",
            ],
            "cta_patterns": [
                "评论区置顶蓝链/商品卡自然衔接，商业合作坦诚标注「恰饭但讲真话」反而更受认可",
            ],
        },
        "anti_patterns": [
            "硬照搬低质信息流口播套路或强行隐瞒商单，引发弹幕反噬",
            "封面右下角压字被时长标签遮挡",
        ],
        "review_questions": [
            "封面与标题是否制造了硬核好奇心而不显得像低质营销号？",
            "前 15 秒是否交代了清晰的高价值实验/拆解目标，值得用户花几分钟看完并三连？",
        ],
        "reviewed_at": "2026-12-24",
    },
}
