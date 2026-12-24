# Adovo 20 项研发工单执行记录

- **日期**：2026-12-24
- **执行位置**：`临时工作区/adovo-multichannel-20261223/`（分支 `feat/multichannel-playbooks`）
- **依据**：`docs/multichannel-development-tickets-20261224.md`
- **结论口径**：工程完成、外部 smoke 待执行、真实 canary 待执行和 L3 客户验收分开标记

## 一、逐工单状态

| 工单 | 状态 | 实现与验证证据 |
| --- | --- | --- |
| `AD-1101` | 工程 DONE | `adovo/pace/channel_capability.py`：11 渠道能力模型与结果事件词表；`tests/test_r1_foundations.py` |
| `AD-1102` | 工程 DONE | `strategy_governance.py`：版本、90 天复核期、来源检查、替代与退役；历史快照不改写 |
| `AD-1103` | 工程 DONE | `channel_strategy.py`：单渠道、主渠道+承接、组合三方案；整数预算、延迟、素材和成本约束 |
| `AD-1104` | 工程 DONE | `execution_packs.py`：11 渠道专用字段执行包与幂等执行回执，差异进入 `NEEDS_REVIEW` |
| `AD-1105` | 工程 DONE | `outcomes.py`：表单/CRM/微信/直播/订单结果接入、去重、成熟度和分层账本 |
| `AD-1106` | 工程 DONE | `creative_rights.py`：Spark、音乐、AI 标签、UP 主授权、费用和敏感字段拦截 |
| `AD-1107` | 工程 DONE | `golden_replay.py`：22 个渠道销售+特色场景及恶意输入检查，22/22 PASS |
| `AD-1108` | 工程 DONE | Console `/workbench` 与 6 个 PACE HTTP 接口；CLI/MCP/Console 共用实现，`test_extended_surfaces.py` 验证 |
| `AD-1201` | 工程 DONE | `strategy_learning.py`：静态适配与成熟已核验表现分离，跨渠道/目标不外推 |
| `AD-1202` | 工程 DONE | `creative_baseline.py`：账号自身基线、比率与绝对量、开头/承接/流量变化区分 |
| `AD-1203` | 工程 DONE | `attribution_profiles.py`：版本化窗口快照、不可比周期阻断、`conversion_id` 去重和合格线索漏斗 |
| `AD-1204` | 工程 DONE | `incrementality_design.py`：地域/受众/时段设计、污染检查、观察期与转化延迟门禁 |
| `AD-1205` | 工程 DONE | `marginal_rebalance.py`：边际利润调仓、学习期与成熟锁、Mandate 上限、审批执行兼容 |
| `AD-1206` | 工程代码 DONE；真实只读 smoke 待执行 | `adapters/overseas_read.py`：Instagram、YouTube、X 只读接入；注入测试验证零写请求。环境未提供 Meta/Google/X 凭据 |
| `AD-1301` | 工程代码 DONE；真实只读 smoke 待执行 | `adapters/douyin_read.py`：巨量 AD/千川/本地推/DOU+ 标签、线索深层结果；未提供巨量凭据 |
| `AD-1302` | 工程代码 DONE；真实只读 smoke 待执行 | `adapters/tencent_read.py`：腾讯日报、关注 AID/openid 哈希关联和小程序订单；未提供腾讯凭据 |
| `AD-1303` | 工程代码 DONE；真实只读 smoke 待执行 | `adapters/xiaohongshu_read.py`：搜索/信息流拆分、笔记/词级线索质量；未提供聚光凭据 |
| `AD-1304` | 工程代码 DONE；真实只读 smoke 待执行 | `adapters/bilibili_read.py`：媒体、花火、制作全成本及未证实转化保护；未提供 B 站凭据 |
| `AD-1305` | 工程代码 DONE；真实生产 canary 待授权 | `controlled_write.py`：权限证明、具名确认、幂等暂停写入、超时恢复、独立回读、不自动激活。`test_controlled_and_l3.py` 验证超时只恢复一次。当前没有生产权限证明和具名 canary 确认 |
| `AD-1306` | 协议与门禁代码 DONE；真实客户验收 EXTERNAL_GATE | `l3_acceptance.py`：双场景协议、证据哈希引用、不复制原始文件、CLI 一次性复核令牌、MCP 禁发自证。合成数据无法得到 `L3_ACCEPTED` |

## 二、跨工单公共交付

1. **统一入口**：`adovo/ops.py` 连接 `adovo ops --op ...` 与现有 MCP 工具的 `op`；任务 MCP 仍为 **10 个**，总上限为 **12 个**。
2. **只读连接入口**：`adovo connector --provider ...` 支持 7 个平台提供商标识（覆盖 11 个业务渠道中的海外扩展与国内平台）；`read_base.py` 在传输前阻断修改类路径。
3. **Schema 登记**：`adovo.*` 共 54 个 URI 已加入 `ovo-lab/contracts/family-schemas.json`；`test_schema_registry_coverage.py` 已支持 `adovo` 命名空间。Adovo 未登记项为 0、登记未使用项为 0、命名空间错位为 0。
4. **外部执行手册**：`docs/external-verification-runbook-20261224.md` 及 `examples/*.template.json` 提供真实凭据、只读 smoke、生产 canary 和 L3 会话步骤。
5. **产品说明同步**：`AGENTS.md`、`README.md`、`README.zh-CN.md`、`llms.txt`、`skills/adovo/SKILL.md` 已同步。族级导航与架构正本此前已加入渠道方法论与策略库说明。

## 三、已完成的验证

- **全量回归**：`python3 -m unittest discover -s tests -v`，**59 项全部通过**。
- **黄金矩阵**：源码运行与隔离 wheel 安装后运行均为 **22/22 PASS**。
- **MCP**：`tools/list` 任务配置返回 **10** 个工具；L3 令牌经 MCP 请求会被拒绝。
- **打包**：`python3 -m build --wheel` 成功；在全新 venv 安装后，全部新模块可导入，`assets/workbench.html` 存在，CLI 可运行。
- **文档**：新研发路线、工单、外部执行手册和 README 的语言/边界检查通过；两份模板 JSON 解析通过。
- **代码规模与红线**：所有 Python 模块少于 800 行；跨产品 import、私人路径和 MCP 数量检查通过。

## 四、真实外部项为什么保持待执行

当前进程没有 Meta、Google、X、巨量、腾讯、聚光或 B 站的广告 API 凭据；也没有具名生产 canary 确认人、真实广告客户和已完成的转化/退款观察周期。系统因此把以下状态保留为真实未完成：

1. 5 张平台连接器工单的真实 `live_read` smoke；
2. `AD-1305` 的生产暂停写入 canary；
3. `AD-1306` 的双场景客户账期验收。

这些项目可以直接按 `docs/external-verification-runbook-20261224.md` 执行。系统不会用注入测试替代，也不会在没有客户证据时自动升级。

## 五、族级资产库与案例重放

- 默认 `case validate` / `case verify --root .` 在资产库新层级下会误拼路径；已按既有事故记录改用 `--root ..` 复核。
- 显式 `case validate --root ..` 仍有 **25 条既有案例文件缺失错误**（intent 错误为 0）。
- 首次正确根目录复核为 **124 passed / 53 failed / 16 blocked**，失败与阻断来自既有历史案例、迁移路径和版本锚点。
- 本次新增案例、意图和外部依赖记录完成修正后复验：Adovo 案例自身 `validate` 相关错误为 **0**，`evidence_only` 重放 **passed**；全库 `verify` 为 **125 passed / 53 failed / 16 blocked**，失败与阻断均未增加。既有 `case validate` 25 条错误和 4 条 incident 证据错误保持原样。
- 最终摘要归档为 `01-AI资料/族级文档/ovo-真实任务资产库/runs/verification-20261224T003917149533Z/summary.json`，并已登记到 `verification-index.jsonl`；可再生重放副本已删除。
