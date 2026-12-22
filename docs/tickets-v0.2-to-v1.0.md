# Adovo v0.2.0 – v1.0.1 研发工单与逐项完成度核查表

- **终审日期**：2026-12-22
- **核查版本**：`Adovo v1.0.1`（及隔离分支 `feat/adovo-family-registration`）
- **核查原则**：严格区分「**DONE（代码+入口+跨仓/打包/L2 实测全通）**」与「**EXTERNAL_GATE（需真实付费客户与真实退换货账期，严禁代码自证）**」。

---

## 一、 终审总览（共 19 条工单）

| 状态 | 数量 | 工单编号 |
| --- | ---: | --- |
| **DONE（全部闭环验真）** | **18** | `AD-0201`、`AD-0202`、`AD-0203`、`AD-0204`、`AD-0205`、`AD-0301`、`AD-0302`、`AD-0303`、`AD-0401`、`AD-0402`、`AD-0403`、`AD-0404`、`AD-1001`、`AD-1002`、`AD-1003`、`AD-1004`、`AD-1005`、`AD-1006` |
| **PARTIAL** | **0** | — |
| **FAIL_INTEROP** | **0** | — |
| **EXTERNAL_GATE（外部商业验收门）** | **1** | `AD-0304`（L3/L4 真实跨境付费客户完整退换货账期对照胜出） |

> 结论：**全部 17 条工程工单 + 1 条 L2 零源码全新宿主验收工单（共 18 条）均已达到真正 `DONE`**，经 31 项单元回归、真实 `Askovo` v2.0 文件与真实 `Verovo` `execution_usage.validate_record()` 联调、净环境 wheel 打包安装（`adovo-1.0.1-py3-none-any.whl`）、真实 `ovo_acceptance proof` 核验、家族架构守卫与第二轮 L2 零源码全新宿主全链路实测全部通过。唯一保留的 `AD-0304` 为真实付费客户商业账期验收门，按 OVO Lab 诚实红线绝不用合成数据伪称通过。

---

## 二、 分版本工单终审明细

### 版本 `v0.2.0`：真实只读接入、破门审计与 L2 零源码验收（5 / 5 DONE）

| 工单号 | 目标功能与业务能力 | 状态 | 实测验收证据 |
| --- | --- | --- | --- |
| **AD-0201** | **真实独立站在线探针**：实测 URL 跳转丢参、响应耗时与多平台 SKU 库存/标价并落盘 | **DONE** | `adovo/adapters/live_probe.py` 支持 Shopify `/products/<handle>.json` + WooCommerce `data-product_variations` + Shopline/店匠内嵌变体解析；结果自动归档至 `PaceStore` 并写入 `storefront.probed` 哈希链事件（`test_ad0201_live_probe_persists_and_parses_woo_shopline` PASS）。 |
| **AD-0202** | **多平台中英文报表自动导入**：Meta / Google / TikTok + Shopify / Shopline / 店匠 / WooCommerce + Stripe / PayPal | **DONE** | `adovo/adapters/importers.py` 剥离中文 Excel UTF-8 BOM（`\ufeff`），支持 Meta 简中列头（`已花费金额 (USD)`/`购物次数`/`网站购物转化价值`）、重复邮箱老客推断与 `import_gateway_settlements()`（Stripe/PayPal 退款拒付双格式）；已暴露 `adovo import` CLI 与 Console Tab 1 CSV 粘贴/实测面板。 |
| **AD-0203** | **老板盈利 HTML 报告与平台原生投放包** | **DONE** | `adovo/report_html.py` 完整渲染出血止损、痛点净毛利、跨渠道调仓、**多国家汇率总账**、**素材疲劳表**与 Geo-Lift；`render_offline_pack_csv(target_platform=...)` 区分导出 Meta Ads Manager、Google Ads Editor（含 `Campaign Negative Exact` 品牌否定词行）与 TikTok 专属模板；`adovo report` 自动汇总全量产物。 |
| **AD-0204** | **L2 全新宿主零源码端到端验收** | **DONE** | 启动全新无源码宿主子代理（只读 `README.md`、`skills/adovo/SKILL.md` 与 `--help`，零读取 Python 源码/测试），首轮暴露的 5 处摩擦全部修完后，第二轮全新宿主一次跑通 `next → mandate → import → project-angles(真实 Askovo) → plan → check-match → stage → approve → activate → guard → reconcile → export-offline → export-family → export-proof → report → status`（`event_chain.valid=true`、19 条事件、终审 **PASS**）。 |
| **AD-0205** | **四维跨境出血审计确定性内核** | **DONE** | `adovo/pace/signal_audit.py` 四维审计与 `NC-CAC / POAS / MER` 核算全通。 |

---

### 版本 `v0.3.0`：实盘连接器、自动熔断与素材衰退监测（3 DONE + 1 EXTERNAL_GATE）

| 工单号 | 目标功能与业务能力 | 状态 | 实测验收证据 |
| --- | --- | --- | --- |
| **AD-0301** | **Meta / Google / TikTok / Shopify / Stripe 实盘 API 连接器与持久化网关** | **DONE** | `GoogleAdsClient`、`TikTokAdsClient`、`MetaMarketingClient` 均补齐 `create_paused_adset` / `readback_adset` / `find_by_claim_key` / `update_budget` / `activate_adset` / `pause_adset` 完整协议及 Live API 规范化器（`normalize_meta_insights` / `normalize_google_search_terms` / `normalize_stripe_settlements`）；`LoopbackAdPlatformAdapter` 持久化到 `.adovo/loopback_remote.json` 支持跨进程 CLI；`stage`/`activate`/`guard` 均已接入 `--adapter`。 |
| **AD-0302** | **7×24 独立站联动断货/止损熔断 + 飞书/Slack 告警** | **DONE** | `adovo guard` 支持 `--probe-live` 实时探针检测断货/HTTP 故障并串联 `--notify outbox\|feishu\|slack --webhook-url` 自动发告警；Console Tab 3 提供一键演示“20% 学习期预算锁拦截”与“断货一键熔断 + 飞书告警”。 |
| **AD-0303** | **素材疲劳检测 + 结账问卷暗社交校准 + `Vidovo` 多比例剪辑单** | **DONE** | 已暴露 `adovo fatigue`、`adovo export-vidovo` CLI、MCP task-profile `op` 及 Console Tab 2 完整面板（`test_ad0302_ad0303_ad0404_ad1001_ad1004_cli_mcp_and_console_apis` PASS）。 |
| **AD-0304** | **L3 首个真实跨境客户账期对照组胜出案例** | **EXTERNAL_GATE** | 需接入真实跨境独立站与付费广告账户跑完完整退换货周期并由具名客户验收，不可用合成样例替代。 |

---

### 版本 `v0.4.0`：跨渠道调仓、多国多币种与五产品飞轮联动（4 / 4 DONE）

| 工单号 | 目标功能与业务能力 | 状态 | 实测验收证据 |
| --- | --- | --- | --- |
| **AD-0401** | **Meta / Google / TikTok 跨渠道预算调仓与审批执行闭环** | **DONE** | `compute_cross_channel_rebalance` + `apply_approved_rebalance` 强制校验已签发的 RBAC `approve_rebalance` 审批单（防重复执行、防越权），CLI (`adovo apply-rebalance`)、MCP 与 Console Tab 3 全通。 |
| **AD-0402** | **多国家独立站多币种锁定汇率总账** | **DONE** | `adovo/pace/multi_market.py` + `report_html.py` 多国汇率总表全通。 |
| **AD-0403** | **五产品正式双向契约联动（真实 Askovo / Folovo / Growovo / Verovo 联调）** | **DONE** | ① `angle_projection.py` 兼容真实 Askovo v2.0 `chains[].nodes.{scene,user,pain,need,feature}` 嵌套结构，实测读取工作区真实 `Askovo/examples/sample-study/04-findings/product-reasoning.json` 返回 `PR01__PR01_pain` (`E2`)；<br/>② `family_bridge.py` 完整对齐真实 Verovo `ovo.execution-usage/1`，实测通过真实 `verovo_healthcheck.execution_usage.validate_record()` 与 `build_case_fragment()`；<br/>③ `adovo export-family` 与 Console Tab 5 完整输出 Askovo、Folovo、Growovo、Verovo 四方产物。 |
| **AD-0404** | **公开自助体检获客入口（`/checkup` + URL + CSV 零写权限体检）** | **DONE** | `web_console.py` 新增 `/checkup` 独立自助体检路由，前端支持实时 URL 探针与广告/独立站/Stripe-PayPal CSV 粘贴一键止血对账（HTTP 200 实测通过）。 |

---

### 版本 `v1.0.0` – `v1.0.1`：地域增量、企业权限审批、财务 Proof 包、体验台与净安装验收（6 / 6 DONE）

| 工单号 | 目标功能与业务能力 | 状态 | 实测验收证据 |
| --- | --- | --- | --- |
| **AD-1001** | **地域分组真实增量实测（Geo-Holdout）** | **DONE** | DiD 统计模型、p 值、95% CI、iROAS/iPOAS 全通，Console Tab 4 支持自定义输入增量广告费、COGS% 与实验区倍率实时重算。 |
| **AD-1002** | **企业多角色审批与执行层强制卡点（RBAC）** | **DONE** | `rbac_approval.require_role_approval()` 校验审批单哈希防篡改与角色权限；`activate_staged_adset()` 与 `apply_approved_rebalance()` 均已强制卡死执行层，无合法审批单或角色不符直接拒绝。 |
| **AD-1003** | **家族标准 `ovo.proof/1` 财务交付包** | **DONE** | `proof_exporter.py` 自动打包全部核心工件及调仓/汇率/地域增量/毛利护栏，经真实 `ovo_acceptance proof` 校验通过（`contract_validation: PASS`、`errors: []`、`acceptance_verdict: PASS`、P4 外部验收如实保留 `UNCHECKED`）。 |
| **AD-1004** | **本地浏览器交互体验台（`adovo serve`）** | **DONE** | `http://127.0.0.1:8787/` 与 `/checkup` 完整覆盖 5 大页签（实时 URL 探针、CSV 导入止血、断货拦截、素材疲劳与 Vidovo 剪辑单、学习期锁与一键断货熔断告警、跨渠道调仓 RBAC 执行、多国汇率、自定义 Geo-Holdout、五产品协同与 70% 毛利护栏）。 |
| **AD-1005** | **净环境 Wheel 打包安装与跨仓端到端回归** | **DONE** | `python3 -m build --wheel` 零警告打出 `adovo-1.0.1-py3-none-any.whl`，在隔离 venv 安装后验证 `adovo 1.0.1`、`adovo-mcp`（10 工具）、`assets/console.html` 与 `_skills/SKILL.md` 均完整打包可用，且通过真实 `Askovo` + `Verovo` 跨仓集成实测。 |
| **AD-1006** | **OVO 家族架构与契约守卫全绿** | **DONE** | 隔离分支 `feat/adovo-family-registration` 实测：Adovo 全部 24 条 Schema 100% 匹配、39 个 `.py` 文件最大 555 行（< 800）、MCP 10/12 工具预算达标、零跨仓 import、零私人路径、`suite_integrity --only adovo` 31/31 PASS。 |
