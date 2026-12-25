# 国内外核心平台投流方法论

Adovo 把渠道选择、素材测试和预算调整放进同一套 PACE 流程。平台负责提供流量与归因声明，Adovo 负责约束授权、保存实验设计，并用 CRM、店铺或独立站结果复核真实获客与净回款。

当前策略库共有 **110 条原子策略，每个平台 10 条**。每个平台至少有一条 2026-06-23 之后的近期来源；高质量官方规则和 1–2 年内的从业者方法继续保留。社媒与论坛内容标为社区经验或从业者假设，不把单一账号结果写成平台普遍规律，也不收录固定 ROI、保证起量或未经证实的算法阈值。

渠道目录的机器可读正本位于 `adovo/pace/channel_catalog.py`，预算分配与渠道筛选位于 `adovo/pace/channel_strategy.py`。CLI、MCP 和离线执行包共用这两个模块。

## 先选业务结果，再选平台

`objective` 统一使用五种业务目标：

| 目标 | 平台优化信号 | Adovo 验收指标 |
| --- | --- | --- |
| `awareness` | 有效触达、频次、完整观看 | 增量触达、品牌/搜索提升或地域增量 |
| `consideration` | 有效观看、合格访问、主动搜索 | 到站行为、回访、后续合格线索或订单 |
| `engagement` | 内容互动、关注、咨询 | 受众质量与后续授权转化，不把互动直接计为收入 |
| `leads` | 表单、私信、有效线索 | 合格线索成本、SQL 率、到会率与成交回款 |
| `sales` | 新客购买 | `Verified NC-CAC`、`NC-ROAS`、`POAS`、`MER` |

投放前先确定承接方式：`website`、`lead_form`、`mini_program`、`store`、`live_stream`、`profile` 或 `app`。策略生成器会排除不支持该承接方式的渠道。

## 十一条渠道怎么分工

| 渠道 ID | 投放后台 | 适合承担的任务 | 原生实验单元 |
| --- | --- | --- | --- |
| `wechat_official` | 腾讯广告 / 微信广告 | 公众号加粉、深度内容、小程序留资与复购 | 原创文章、关注链路、小程序卡片 |
| `xiaohongshu` | 聚光；蒲公英做达人合作 | 种草、选购研究、搜索承接、私信与表单获客 | 图文笔记、视频笔记、关键词 |
| `douyin` | 巨量引擎 / 千川；星图做达人合作 | 短视频造需求、搜索承接、线索、直播与店铺成交 | 竖屏视频、直播、搜索内容 |
| `wechat_channels` | 腾讯广告视频号原生广告 | 原生短视频、视频号关注、直播与微信内成交 | 竖屏视频、直播场次、小程序 |
| `bilibili` | 三连推广；花火做 UP 主合作 | 深度评测、教程、内容加热、长决策转化 | 横屏/竖屏视频、稿件、直播 |
| `meta` | Meta Ads Manager | Facebook 新客、再营销、线索与销售 | Reels、Stories、Feed、轮播 |
| `instagram` | Meta Ads Manager | 视觉种草、创作者内容、Instagram 版位销售 | Reels、Stories、Feed、Explore |
| `google` | Google Ads | 主动搜索、Shopping、PMax 与销售线索 | RSA、商品 Feed、受众与素材组 |
| `youtube` | Google Ads | 触达、观看、Shorts 与视频转化 | 横屏、竖屏、方屏视频 |
| `tiktok` | TikTok Ads Manager | 原生短视频、Spark Ads、店铺与网站成交 | 竖屏视频、创作者内容、直播 |
| `x` | X Ads | 话题触达、内容互动、网站访问与小预算转化测试 | 原生帖文、图片、视频 |

## 国内平台操作要点

### 微信公众号：把加粉成本和后续购买分开看

- **计划结构**：公众号加粉、文章访问、原生表单和小程序购买分别建计划。互选内容合作单独记录创作者费用。
- **内容**：标题说明文章解决的具体问题；关注后消息、菜单、小程序与广告保留同一权益和商品信息。
- **衡量**：联调关注回传，关联公众号与小程序用户；网站转化接入腾讯转化归因。保存 `gdt_vid` / `qz_gdt`。
- **扩量**：先看有效关注，再看 7/30 日阅读、留资和首购。不要用粉丝总量替代广告带来的新增客户。

官方参考：[腾讯广告转化归因](https://e.qq.com/ads/helpcenter/detail?cid=3556&pid=10292)、[公众号加粉数据接入](https://mp.zhls.qq.com/youshu-docs/manual/youshu/ad_public_account.html)。

### 小红书：信息流发现需求，搜索承接需求

- **计划结构**：信息流和搜索分预算；搜索词按品牌、品类、场景、痛点分层。薯条、蒲公英和聚光分别记账。
- **内容**：先测真实场景、选购对比和问题答案。封面与标题写清人群和结果，正文给使用细节与证据。
- **衡量**：关联笔记、关键词、计划与承接页；私信和表单必须回读有效率、到会及成交。
- **扩量**：低点击先改封面标题，高点击低转化先查笔记承诺与承接页。预算流向已经产生有效咨询或订单的内容。

平台入口：[小红书聚光](https://ad.xiaohongshu.com/)。具体营销目标、外链和回传能力以当前专业号及聚光账户为准。

### 抖音：内容测试、线索和成交使用不同账户结构

- **计划结构**：DOU+ 测内容热度，巨量引擎承接落地页与线索，千川承担商品和直播成交，星图记录达人合作。
- **内容**：首屏展示问题或使用结果，中段演示证据，结尾只留一个行动。直播素材必须匹配当场货盘、价格和库存。
- **衡量**：线索区分表单、有效线索、到会和成交；电商区分 GMV、退款后净成交与新客。
- **扩量**：学习期减少频繁大改。按有效线索成本或新客净毛利扩量，不按播放量扩量。

官方参考：[抖音广告类型](https://www.oceanengine.com/faq/rhsydygg.html)、[有效线索与深度转化](https://www.oceanengine.com/news/production/416)。

### 微信视频号：按内容、场次和商品复盘

- **计划结构**：短视频、直播预约和直播间成交分别建计划；直播绑定具体场次。
- **内容**：使用原生竖屏内容，真人、场景和利益点尽早就出现。公众号文章承担后续深度解释。
- **衡量**：完成视频号、腾讯广告与小程序授权和转化联调；直播核对进场、停留、商品点击、支付和退款。
- **扩量**：每场直播单独核算流量质量与货盘表现。下播、断货或页面异常时停投。

官方参考：[视频号营销知识库](https://shipinhao.e.qq.com/)、[视频号原生广告竞价能力](https://mp.weixin.qq.com/s/Adyv0GYqe49JpyObdoOVHQ)。

### B 站：先用内容证明，再放大有效稿件

- **计划结构**：UP 主商单、起飞内容加热和效果广告分开预算。搜索承接另建词表。
- **内容**：真实评测、教程和对比优先，商业合作明确披露；不要把短口播机械拉长。
- **衡量**：关联稿件、UP 主、计划与订单；播放和三连用于内容诊断，成交回读店铺或 CRM。
- **扩量**：自然反馈和小额加热用于筛选，放大能带来目标行为的稿件。商单费用进入总获客成本。

参考：[三连推广平台](https://ad.bilibili.com/)、[平台内起飞操作说明](https://www.bilibili.com/read/cv25093119/)。

## 海外平台操作要点

### Meta 与 Instagram：共享信号，分版位诊断

- 两者共用 Meta  campaign 目标、Pixel 与 Conversions API；浏览器和服务端事件使用相同事件名与 `event_id`。
- Facebook 与 Instagram 拆分版位报表。Instagram 为 Reels / Stories 制作竖屏素材，Feed 轮播承担对比与细节。
- 新客、再营销和老客排除分开；创作者合作费与媒体消耗分开记账。
- 学习期避免重大频繁修改；只有边际 `NC-CAC` 和 `POAS` 达标才扩量。

参考：[Meta Ads](https://www.facebook.com/business/ads)、[Instagram Ads](https://www.facebook.com/business/ads/instagram-ads)、[Pixel 与 CAPI 去重](https://developers.facebook.com/docs/marketing-api/conversions-api/deduplicate-pixel-and-server-events/)。

### Google：品牌与非品牌、新客与老客分开

- Search 拆品牌词和非品牌词；Shopping / PMax 保留 Feed、搜索词和素材组诊断。
- RSA 回答查询意图，商品 Feed 保持价格和库存准确；主要转化只放购买或合格线索。
- 保存 `gclid`，在许可范围内使用增强型转化和线下结果回传。
- 智能出价按完整转化周期评估。先修否词、Feed 和承接页，再调预算。

参考：[Google Ads 转化跟踪](https://support.google.com/google-ads/answer/1722054)。

### YouTube：触达、观看和转化使用不同 campaign

- 触达选 Video Reach，观看选 Video View，网站转化使用当期可用的 Demand Gen / 视频转化能力。
- 为 Shorts、in-stream、in-feed 准备原生比例素材；不要用同一条横屏裁切覆盖所有场景。
- 创意遵循 ABCD：吸引注意、尽早品牌露出、建立联系、给出行动。
- 上层漏斗使用品牌/搜索提升或地域实验；转化计划仍核对新客净回款。

参考：[Google 视频广告方法](https://ads.google.cn/intl/en_uk/home/resources/articles/build-awareness-with-video/)、[Shorts 素材规范](https://support.google.com/google-ads/answer/16041697)。

### TikTok：创作者授权、内容身份与成交订单关联

- 新客、Spark Ads、再营销、店铺与直播目标分开。
- 使用竖屏原生演示，测试不同场景、创作者、异议和证明机制。
- Pixel 与 Events API 保持事件标识一致，保存 `ttclid`；平台订单与店铺净订单对账。
- 学习期减少大改，素材衰减时换概念，不频繁更换优化事件。

参考：[TikTok Ads Manager Help](https://ads.tiktok.com/help/)、[TikTok 创意方法](https://www.tiktok.com/en-us/ads/best-practices)。

### X：先证明高质量访问，再争取核心预算

- 触达、互动和网站转化分别建 campaign；话题、兴趣与受众只作为待验证假设。
- 帖文给出具体观点或时效性证据；互动素材与购买素材分开。
- 配置 X Pixel 或当前账户可用的服务端转化路径，保存 `twclid` 与 UTM。
- 低价互动不能作为扩量依据；先用小预算证明合格访问和独立订单。

参考：[X Ads](https://business.x.com/en/advertising.html)、[X 网站转化跟踪](https://business.x.com/en/help/campaign-measurement-and-analytics/conversion-tracking-for-websites.html)。

## 策略怎样进入产品

[110 条策略索引与近期来源](strategy-index.md)列出了每个平台的全部策略。每条记录包含：

- `strategy_id`、`title`、`action`：投手要执行的假设与动作；
- `objectives`：该策略适用的业务目标；
- `source_refs`、`published_at`、`reviewed_at`、`evidence_type`：来源、时间与证据类型；
- `pace_hook`：进入计划、审计、熔断、对账、增量实验或调仓的位置；
- `product_integration.automation`：产品当前能自动完成的程度。

| 接入层级 | 产品行为 |
| --- | --- |
| `deterministic_check` | 已接入确定规则，例如素材类型、反同质折叠、点击标识、事件去重、承诺一致性与断货熔断 |
| `verified_metric_input` | 策略进入对账、增量或调仓流程，结论仍由客户真实 CRM、订单、退款和结算数据决定 |
| `operator_workflow` | 策略与来源绑定实验臂，由获授权投手在平台后台执行并回传结果 |

实验臂通过 `strategy_ids` 绑定策略：

```json
{
  "arm_id": "arm_note_search",
  "pain_node_id": "pain_irritation",
  "proof_mechanism": "defect_comparison",
  "creative_format": "note_image_text",
  "strategy_ids": ["XHS-04", "XHS-10"],
  "landing_url": "https://cn.example.com/products/repair",
  "daily_budget_minor": 10000
}
```

`adovo plan` 会拒绝不属于该渠道或不适用于当前 `objective` 的策略，并把策略内容、接入点和来源快照写入 `plan_sha256` 锁定的实验设计。`export-offline` 的 JSON 与通用 CSV 继续携带这些 ID，`AttributionLedger` 的每个实验臂也保留 `strategy_ids`，可直接比较不同打法的已核验结果。

## 用 CLI 生成策略

查看渠道与单平台完整手册：

```bash
adovo channels --region CN
adovo channels --region GLOBAL
adovo playbook --channel xiaohongshu --objective leads
adovo playbook --channel youtube --objective awareness
```

`strategy.json` 示例：

```json
{
  "objective": "sales",
  "region": "CN",
  "currency": "CNY",
  "daily_budget_minor": 100000,
  "target_nc_cac_minor": 10000,
  "channels": ["douyin", "xiaohongshu", "wechat_channels"],
  "destination_type": "website",
  "available_formats": ["video_9x16", "note_image_text"],
  "test_days": 7,
  "min_verified_outcomes": 3
}
```

运行：

```bash
adovo strategy --input strategy.json
```

策略生成器按渠道目标适配度排序，并用 `日预算 × 测试天数 ÷（目标获客成本 × 每渠道最少核验结果数）` 限制同时测试的渠道数。默认每个渠道至少观察 3 个已核验结果，这是 Adovo 的预算规划参数，不是统计显著性结论或平台学习期门槛。金额使用最小货币单位整数，所有渠道分配之和严格等于输入日预算。

输出包含推荐 campaign、每日与测试期预算、建议止损线、原生素材缺口、衡量方法、优化规则和官方来源；每个入选渠道还返回匹配当前目标的 `matched_strategy_ids` 与完整策略记录。当前预算或承接方式无法支持任何所选渠道时，命令返回非零退出码；存在素材缺口、延后渠道或不兼容项时，输出会逐项列出需要处理的内容。

## 接入现有 PACE 主链

1. 用策略结果选择渠道，再通过 `adovo mandate draft` 冻结账户、预算和止损线，并由负责人签署。
2. `adovo plan` 校验渠道支持的素材类型，并锁定痛点、证明机制和媒介形式。
3. `adovo check-match` 检查网站承接页；站内店铺、直播和私信链路另按当前平台能力完成等价检查。
4. Meta / Google / TikTok 可使用现有 `live_api_or_offline` 路径。其他渠道使用 `adovo export-offline --platform auto`，由获授权投手在官方后台复核后上线。
5. `adovo import` 接受统一英文/中文 CSV、TSV 或 JSON 报表；`reconcile` 分开保存平台声明、可观察行为和已核验净回款。
6. `rebalance` 根据已核验 `POAS` 与 `NC-CAC` 提议调仓，实际扩量仍需 Mandate 与角色审批。

平台产品名称、版位、目标和 API 权限会变化。目录记录 `reviewed_at` 与来源；正式投放前仍需在当前账户复核当期规则。
