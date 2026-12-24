# 110 条投流策略索引

每条策略的完整动作、适用目标、来源、日期和 PACE 接入方式可通过 `adovo playbook --channel <channel>` 获取。以下索引与 `channel_catalog.py` 一一对应；策略 ID 可直接写入实验臂的 `strategy_ids`。

| ID | 策略 | 产品接入点 |
| --- | --- | --- |
| **WXOA-01** | 加粉、阅读与成交分计划 | 实验目标 |
| **WXOA-02** | 加粉必须关联后续购买 | 关注到订单审计 |
| **WXOA-03** | 用读者问题决定广告选题 | 痛点节点 |
| **WXOA-04** | AI 草稿必须经过事实与证据编辑 | 证明机制 |
| **WXOA-05** | 关注后内容序列保持同一承诺 | 承诺一致性 |
| **WXOA-06** | 本地服务按门店与核销建组 | 线下结果对账 |
| **WXOA-07** | 公众号与小程序先完成授权 | 账户前置检查 |
| **WXOA-08** | 保存腾讯点击标识 | 点击标识审计 |
| **WXOA-09** | 互选合作与竞价费用分账 | 全成本核算 |
| **WXOA-10** | 按新客 cohort 决定扩量 | 已核验 cohort 调仓 |
| **XHS-01** | 三类笔记组成测试池 | 创意概念 |
| **XHS-02** | 信息流与搜索分预算 | 渠道内计划分工 |
| **XHS-03** | 关键词按意图分层 | 搜索意图 |
| **XHS-04** | 笔记必须回答搜索词 | 笔记与搜索词一致性 |
| **XHS-05** | 先用自然反馈筛选内容 | 内容基线 |
| **XHS-06** | 自动探索与成本控制分阶段 | 单变量修改 |
| **XHS-07** | 人群收缩依据结果质量 | 人群质量调仓 |
| **XHS-08** | 封面标题只承担一个测试变量 | 反同质折叠 |
| **XHS-09** | 私信响应进入获客漏斗 | 线索质量 |
| **XHS-10** | 按净成交而非互动扩量 | 已核验利润调仓 |
| **DY-01** | 先选对投放工具 | 投放产品选择 |
| **DY-02** | 痛点到证据再到行动 | 证明机制 |
| **DY-03** | 长短素材回答不同问题 | 形式测试 |
| **DY-04** | 信息流造需求，搜索接需求 | 搜索计划分工 |
| **DY-05** | 直播广告绑定当场货盘 | 直播与断货熔断 |
| **DY-06** | 有效线索回传训练深层目标 | 合格线索对账 |
| **DY-07** | 智能托管先做受控对照 | 自动化对照 |
| **DY-08** | 学习期一次只改一处 | 学习期修改约束 |
| **DY-09** | 同城计划绑定 POI 与核销 | 到店结果对账 |
| **DY-10** | 按退款后新客净毛利扩量 | 净利润调仓 |
| **WXCH-01** | 微信豆、小店推广与 ADQ 分工 | 投放产品选择 |
| **WXCH-02** | 短视频、预约与直播分计划 | 实验目标 |
| **WXCH-03** | 用社交互动质量筛选内容 | 社交证明 |
| **WXCH-04** | 真人场景与商品尽早就出现 | 创意钩子 |
| **WXCH-05** | 账号与转化授权先联调 | 账户前置检查 |
| **WXCH-06** | 直播计划绑定具体场次 | 场次对账 |
| **WXCH-07** | 公众号承担后续深度解释 | 内容角色交接 |
| **WXCH-08** | 保存腾讯点击与内容标识 | 点击标识审计 |
| **WXCH-09** | 按场次净成交决定下一场预算 | 直播利润调仓 |
| **WXCH-10** | 下播断货与页面异常硬停 | 熔断器 |
| **BILI-01** | 先判断产品是否值得讲解 | 内容适配 |
| **BILI-02** | 少量垂直 UP 主先做对照 | 创作者对照 |
| **BILI-03** | 起飞只放大已验证稿件 | 内容放大 |
| **BILI-04** | 教程、评测与对比分开测试 | 创意概念 |
| **BILI-05** | 商单与媒体费用全部入账 | 全成本核算 |
| **BILI-06** | 搜索承接单独建词与稿件 | 搜索意图 |
| **BILI-07** | 评论与弹幕成为异议输入 | 异议反馈 |
| **BILI-08** | 长决策增加回访与增量观察 | 长周期增量实验 |
| **BILI-09** | 视频与直播使用不同验收口径 | 内容与直播对账 |
| **BILI-10** | 按目标行为而非播放量调仓 | 已核验结果调仓 |
| **META-01** | Test concepts, not cosmetic variants | 反同质折叠 |
| **META-02** | A/B broad delivery against interest stacks | 受众实验 |
| **META-03** | Compare statics and video on production-adjusted profit | 创意成本核算 |
| **META-04** | Use customer identity cues in creative | 买家画像 |
| **META-05** | Mirror the winning promise on the landing page | 标题一致性 |
| **META-06** | Retarget objections and adjacent offers | 再营销原因 |
| **META-07** | Consolidate fragmented conversion signals | 信号密度 |
| **META-08** | Deduplicate Pixel and Conversions API | 事件去重检查 |
| **META-09** | Diagnose CPM, CTR and conversion rate separately | 指标诊断 |
| **META-10** | Scale on net cash and incrementality | 增量利润调仓 |
| **IG-01** | Use Trial Reels as a pre-amplification test | Trial Reel 预试 |
| **IG-02** | Design Reels and Stories inside native safe zones | 原生形式 |
| **IG-03** | Keep a clean master for every platform | 干净母版 |
| **IG-04** | Rank content by watch and sharing quality | 内容质量 |
| **IG-05** | Break out Instagram placements | 版位拆分 |
| **IG-06** | Align ad, profile and destination | 主页与 offer 一致性 |
| **IG-07** | Track creator usage rights and full cost | 创作者授权与成本 |
| **IG-08** | Give Reels and Feed different jobs | 版位角色 |
| **IG-09** | Detect fatigue against the account baseline | 自有基线疲劳诊断 |
| **IG-10** | Scale placements on verified new-customer profit | 已核验利润调仓 |
| **GADS-01** | Split brand and non-brand acquisition | 品牌拆分 |
| **GADS-02** | Apply brand exclusions with their actual scope | 品牌排除范围 |
| **GADS-03** | Group Search by intent and landing page | 搜索意图 |
| **GADS-04** | Keep primary conversions commercially meaningful | 主转化检查 |
| **GADS-05** | Return qualified CRM outcomes | 线下转化对账 |
| **GADS-06** | Treat the product feed as a live gate | Feed 库存门禁 |
| **GADS-07** | Build asset groups around coherent intent | 素材组 |
| **GADS-08** | Judge smart bidding over a complete conversion cycle | 智能出价周期 |
| **GADS-09** | Use a holdout for prospecting incrementality | 地域对照 |
| **GADS-10** | Rebalance on marginal verified POAS | 边际 POAS 调仓 |
| **YT-01** | Choose reach, views or conversions first | 实验目标 |
| **YT-02** | Produce for Shorts, in-stream and in-feed | 原生形式 |
| **YT-03** | Use ABCD with one explicit action | ABCD 创意检查 |
| **YT-04** | Let the wrong viewer self-select out | 受众自我筛选 |
| **YT-05** | Test depth for high-consideration offers | 视频深度测试 |
| **YT-06** | Retarget viewers with the next proof | 观看者再营销 |
| **YT-07** | Never label a view as an acquisition | 观看与成交分离 |
| **YT-08** | Separate placements and TV devices | 版位与设备诊断 |
| **YT-09** | Send CRM milestones back to Google | 线下转化对账 |
| **YT-10** | Use lift for upper-funnel budget decisions | 视频增量实验 |
| **TT-01** | Build vertical creative inside the safe zone | 原生形式 |
| **TT-02** | Test the opening message and hook | 创意钩子 |
| **TT-03** | Treat video length as a test variable | 视频深度测试 |
| **TT-04** | Use trends only with fit and licensed audio | 创意版权 |
| **TT-05** | Show real people and inspectable proof | 证明机制 |
| **TT-06** | Bind Spark Ads authorization to the campaign | Spark 授权 |
| **TT-07** | Maintain a diverse but affordable creative set | 创意容量 |
| **TT-08** | Audit automation conflicts before launch | 自动化冲突检查 |
| **TT-09** | Apply AI labels by delivery path | AI 披露 |
| **TT-10** | Scale only profit that survives more spend | 增量利润调仓 |
| **X-01** | Buy moments when live context matters | 语境时点 |
| **X-02** | Use X for concentrated expert audiences | 专家画像 |
| **X-03** | Rewrite the argument for a text-native feed | 原生论点 |
| **X-04** | Separate engagement from website conversion | 实验目标 |
| **X-05** | Deduplicate Pixel and Conversion API | conversion_id 检查 |
| **X-06** | Report engagement and click attribution separately | 互动归因分离 |
| **X-07** | Freeze attribution windows during comparisons | 归因窗口冻结 |
| **X-08** | Wait for reporting to settle | 报表延迟处理 |
| **X-09** | Optimize B2B toward qualified leads | 合格线索对账 |
| **X-10** | Earn core budget through verified outcomes | 已核验结果调仓 |

## 近期来源与证据分工

| 平台 | 近期代表来源 | 日期 | 采用方式 |
| --- | --- | --- | --- |
| 公众号 | [2026 公众号运营方法](https://www.woshipm.com/share/6316702.html) / [腾讯广告本地链路讨论](https://www.100ec.cn/brand/8246487.html) | 2026-01-04 / 2026-09-03 | 作者经验与行业投稿；未采用服务商效果数字 |
| 小红书 | [2026 聚光投放策略](https://www.opp2.com/385321.html) | 2026-08-20 | 从业者方法；固定 ROI 与效果承诺未采用 |
| 抖音 | [广告工具分工与投放建议](https://www.sohu.com/a/1108383554_121080556) / [双 11 素材样本](https://page.youcloud.com/s/RgRX8ea/) | 2026-11-30 / 2026-09-11 | 从业者指南与样本观察；投放前重测 |
| 视频号 | [视频号投流工具讨论](https://www.jianshu.com/p/cb010ce0a8e2) | 2026-08-24 | 社区经验；以当前账户能力为准 |
| B 站 | [三连、花火与起飞指南](https://www.dekuple.cn/knowledge/bilibili-ads-huahuo-guide.html) / [创作者实测](https://www.bilibili.com/video/BV1yXAmzAE6T/) | 2026-12-03 / 2026-02-26 | 从业者指南与单一创作者自述；后者仅产生假设 |
| Meta | [Andromeda 从业者策略](https://adlibrary.com/posts/meta-andromeda-creative-strategy) / [Reddit 波动讨论汇总](https://affectgroup.com/blog/meta-ads-performance-volatility-why-roas-and-cpa-are-fluctuating-in-2026/) | 2026-11-13 / 2026-10-27 | 区分系统事实、社区反馈与待测建议 |
| Instagram | [Reels 跨平台创作者讨论](https://www.favstash.app/blog/cross-posting-reels-tiktok-youtube-shorts) / [Reddit 互动诊断](https://www.newfollowers.net/blog/instagram-engagement-drop-reddit) | 2026-11-11 / 2026-07-05 | 社区汇总；未采用推广性增粉建议 |
| Google | [PMax 品牌排除](https://7seamarketing.com/blogs/guides/performance-max-brand-exclusions) / [线下转化](https://clicksambo.com/google-ads-offline-conversions) | 2026-09-28 / 2026-09-27 | 从业者配置指南；预期收益数字未采用 |
| YouTube | [按合格到会衡量 YouTube](https://marketing.mba/resources/youtube-ads-cost) / [创作者跨平台基线](https://www.favstash.app/blog/cross-posting-reels-tiktok-youtube-shorts) | 2026-12-18 / 2026-11-11 | 含 Reddit 案例；成本数字不设为默认值 |
| TikTok | [创意、Spark 与自动化更新](https://adtek.agency/en/tiktok-ads-tips/) / [AI 规则与 Reddit 卖家问题](https://adtestbench.com/guides/ai-ugc-for-tiktok-shop/) | 2026-10-19 / 2026-10-09 | 平台资料与社区问题分层；内部效果数字未采用 |
| X | [归因与 conversion_id 技术参考](https://auli.ai/reference/platforms/x-ads) / [X 与 Meta 从业者比较](https://adlibrary.com/posts/twitter-x-ads-vs-meta-ads-2026) | 2026-12-15 / 2026-05-17 | 官方文档汇编与从业者建议分开；未知字段不猜 |

所有来源的 `kind`、适用范围和 `reviewed_at` 都保存在产品目录中。社区策略需要经过客户自己的账户实验；官方文档用于确认产品能力和配置路径。
