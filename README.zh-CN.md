# Adovo

**测出真转化，放大真回款。**
*Test what converts. Scale what pays back.*

面向国内外品牌、独立站与科技团队的开源全渠道商业增长引擎——**[OVO Lab](https://roy-tong.github.io/ovo/)** 结果导向增长主线（不卖软件工具，直接交付增长结果）的唯一对外商业获客产品。

> **OVO Lab 产品线整合说明（2026-12）：** Adovo 现已整合原 **[Growovo](https://github.com/roy-tong/Growovo)**（授权社媒运营、社区互动、红人/B2B 外联跟进、写后独立回读与 SEO/GEO）与原 **[Folovo](https://github.com/roy-tong/Folovo)** 营销侧（多渠道广告脚本与商品承接页改稿单）。上游只读消费 **[Resovo](https://github.com/roy-tong/Resovo)** 产出的唯一买手痛点正本，下游由 **[Verovo](https://github.com/roy-tong/Verovo)** 独立核算全成本 `CPAO` 与实收净毛利。

*边界：覆盖公众号、小红书、抖音、视频号、B 站、Meta、Instagram、Google、YouTube、TikTok、X 共 11 个渠道、110 条带来源原子策略，联动授权有机社媒与 B2B 外联（强制写后独立回读），以及 v2.0「80 分 AI 专业投手」老板 5 步通关流程（`adovo pilot` / `/pilot`）、无 API 渠道 2 分钟傻瓜操作卡 + CSV 净归因、账号长期记忆与老板纠偏账本、自动化 10 题盲测体检（`100/100`、0 红线违规）、追踪断链与水分审计、实时独立站在线探针、四层创意智能（`adovo creative` 评审量规、五轴创意 DNA 防同质化、漏斗诊断、DNA 胜率榜与国内外爆款图文方法论）、公众号 T+1 数据立方同步（`adovo pilot sync-datacube`）、反折叠创意实验矩阵、商品页库存与承诺对齐门禁、受控 `PAUSED` 草稿推送网关、跨渠道预算调仓、多国多币种汇总、地域增量实验（Geo-Holdout）、多角色审批、财务级 `ovo.proof/1` 核验包与本地浏览器交互体验台（`adovo serve`：`/`、`/workbench`、`/pilot`）。当前工程版本 `v2.1.5`（preview；L1/L2 验证通过；真实外部客户账期 L3 商业验收尚未通过，不宣称可委托）。*

[OVO Lab 统一官网](https://roy-tong.github.io/ovo/) · [Adovo 产品页](https://roy-tong.github.io/ovo/adovo/) · [English](README.md) · [平台投流手册](skills/adovo/references/multichannel-paid-media-playbooks.md)

**关注进展：** [X @elliwoodtong](https://x.com/elliwoodtong) · [加入 OVO Lab Discord](https://discord.gg/UqrM8MCXb)

## 30 秒本地体验（命令行 + 浏览器交互台）

```bash
pip install -e .
adovo demo           # 命令行跑通全套跨境独立站止血、断货熔断、净毛利对账与地域增量实测
adovo pilot demo     # 跑通 v2.0 公众号「老板 5 步通关」与 10 题盲测离线演示
adovo serve          # 打开浏览器访问 http://127.0.0.1:8787（/ 控制台、/workbench 多渠道工作台、/pilot 5步通关）
```

`adovo demo` 在本地运行一套跨境独立站合成夹具（Meta ASC + Google PMax/Search + TikTok Ads 交叉核对 Shopify 订单与 Stripe/PayPal 退款拒付结算单），依次校验 **PACE**（*Paid Acquisition & Conversion Engine*）七大确定性模块：

1. **四维追踪与出血审计（`adovo audit`）**：定位独立站外部收银台跳转丢参、Pixel 与服务端 CAPI 漏配 `event_id` 双倍记功、Google PMax 品牌词自来水截胡与老客复购混淆。
2. **Resovo 痛点只读投影（`adovo project-angles`）**：只读绑定 Resovo 七节点商业推理主链（原 Askovo），上游假设失效自动阻断未投草稿。
3. **反折叠正交实验计划（`adovo plan`）**：按 `买家画像 × 痛点节点 × 证明机制 × 媒介版式` 四轴校验中英相似度，防止同质废片被 Meta Andromeda 折叠。
4. **独立站商品页库存与承诺门禁（`adovo check-match`）**：主推 SKU 尺码断货（`OutOfStock`）、折扣价不符或出现无证据违禁承诺时自动阻断上线。
5. **幂等受控投放写网关（`adovo stage` / `adovo guard`）**：强制 `PAUSED` 状态入库 + 独立回读核验 + 学习期 20% 扩量锁 + 断货/超损硬熔断。
6. **三层分离净毛利归因（`adovo reconcile`）**：严格隔离平台自报 ROAS、独立站行为漏斗与扣除退款/拒付/COGS/运费/通道费后的新客首单净获客成本（`Verified NC-CAC`）及广告净毛利回报（`Verified POAS`）。
7. **三核契约桥接（`adovo export-family`）**：向 **Verovo** 导出 `ovo.execution-usage/1` 与 `adovo.media-spend/1` 核算全成本 `CPAO`，向 **Resovo** 回写胜出痛点与承接瓶颈诊断。

## 国内外平台投流策略

先选业务结果，再生成对应渠道的计划结构、原生素材、转化回传与扩量规则：

```bash
adovo channels --region CN       # 公众号、小红书、抖音、视频号、B 站
adovo channels --region GLOBAL   # Meta、Instagram、Google、YouTube、TikTok、X
adovo playbook --channel xiaohongshu --objective leads
adovo playbook --channel youtube --objective awareness
adovo strategy --input strategy.json
```

策略库包含 **110 条原子策略，每个平台 10 条**，来源覆盖近期从业者文章、社媒/论坛讨论与官方资料。策略生成器按业务目标、承接方式和已有素材筛选渠道，根据目标获客成本限制同时测试的渠道数量，并用最小货币单位整数分完每日预算。实验臂可绑定 `strategy_ids`，策略与来源快照会进入离线执行包和投后对账。每份手册包含账户结构、创意、衡量、优化与止损规则。Meta / Google / TikTok 保留现有实时 API 连接器；全部渠道均可生成带平台检查单的离线执行包，并进入三层结果对账。

完整方法、各平台打法、官方来源与 `strategy.json` 示例见[《国内外核心平台投流方法论》](skills/adovo/references/multichannel-paid-media-playbooks.md)。后续规划、工单及本轮执行状态见[《产品路线》](docs/multichannel-product-roadmap-20261224.md)、[《研发工单》](docs/multichannel-development-tickets-20261224.md)与[《研发执行记录》](docs/multichannel-development-execution-20261224.md)。

## 运行测试

```bash
python3 -m unittest discover -s tests -v
```
