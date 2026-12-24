# Adovo 外部账户与 L3 验收操作手册

这份手册对应仍需真实权限的外部项。代码测试、本地回执和离线执行包都已经验证；下面的命令负责采集真实账户证据。

## 1. 凭据配置

凭据只放进程环境变量，不写进 JSON 输入文件或工作区账本。

| 渠道 | 环境变量 | 最低要求 |
| --- | --- | --- |
| Instagram | `ADOVO_META_ACCESS_TOKEN` | Meta ad account 只读权限 |
| YouTube | `ADOVO_GOOGLE_ACCESS_TOKEN`、`ADOVO_GOOGLE_DEV_TOKEN` | Google Ads 只读权限 |
| X | `ADOVO_X_ACCESS_TOKEN` | X Ads v12 只读权限 |
| 抖音 | `ADOVO_OCEANENGINE_ACCESS_TOKEN` | 巨量引擎只读权限 |
| 腾讯 / 公众号 / 视频号 | `ADOVO_TENCENT_ACCESS_TOKEN` | 腾讯广告只读权限 |
| 小红书 | `ADOVO_XHS_ACCESS_TOKEN` | 聚光只读权限 |
| B 站 | `ADOVO_BILI_ACCESS_TOKEN` | 当前账号报表权限 |

所有只读连接器在 `read_base.py` 拒绝创建、更新、删除、预算修改和状态修改路径。Google 的 GAQL `googleAds:search` 是唯一允许的查询型 POST 示例；其他 POST 仅允许报表查询路径。

## 2. 运行只读 smoke

以下命令不带 `--workspace` 时使用当前目录的 `.adovo`，也可显式传 `--workspace <path>`。成功返回后，把结果 JSON 的 SHA-256 和 HTTP 状态写入 smoke 账本。

```bash
# Instagram 版位（只保留 publisher_platform=instagram）
adovo connector --provider instagram --op insights --account-id act_123

# YouTube 视频与 Demand Gen
adovo connector --provider youtube --op video_report --account-id 1234567890 --input yt-params.json

# X campaign stats
adovo connector --provider x --op stats --account-id x_ad_account --input x-stats.json

# 抖音 / 巨量千川
adovo connector --provider douyin --op report --account-id advertiser_id --input dy-report.json

# 腾讯广告日报
adovo connector --provider tencent --op report --account-id account_id --input tx-report.json

# 小红书聚光报表（report_path 由当期账户 API 文档确认）
adovo connector --provider xiaohongshu --op report --account-id advertiser_id --input xhs-report.json

# B 站报表
adovo connector --provider bilibili --op report --account-id account_id --input bili-report.json
```

各 `--input` 示例：

```json
{
  "start_date": "2026-12-01",
  "end_date": "2026-12-20",
  "buying_product": "巨量千川",
  "report_path": "v2/report/integrated/get/"
}
```

平台接口版本或路径在部分账户中不同，命令行 `--input` 可传当期官方路径；字段不在适配器中会被拒绝并输出原因，需更新规范化映射后再重跑。

把真实 smoke 证据登记到工作区：

```json
{
  "provider": "douyin",
  "mode": "live_read",
  "http_status": 200,
  "endpoint": "v2/report/integrated/get/",
  "response_sha256": "<64位结果SHA-256>",
  "notes": "真实账号只读 smoke；记录日期与操作者"
}
```

```bash
adovo --workspace <ws> ops --op connector_smoke --input smoke.json
```

`injected_test` 永远不能写成 `connectivity_verified=true`。

## 3. 受控写 canary（AD-1305）

只有完成真实只读 smoke、具备暂停创建与独立回读能力的候选才能申请。填写 `examples/controlled-canary-proof.template.json`：

- `scopes` 填平台实际授予的权限列表，并保存授权页或 API 权限回执哈希；
- `pause_semantics_supported` 与 `readback_supported` 必须来自实测，不按代码接口名勾选；
- `evidence_sha256` 指向权限与暂停语义证据文件。

执行前先确保：

- Mandate 已由具名负责人签署，含 `exclude_existing_customers_sha256`；
- `plan` 与 `check-match` 已通过；
- 输入 `canary_confirmed_by` 为具名审批人。

```json
{
  "plan_id": "exp_...",
  "match_id": "mm_...",
  "candidate_channel": "meta",
  "adapter": "meta",
  "mode": "live_candidate",
  "canary_confirmed_by": "<具名审批人>",
  "permission_proof": {
    "environment": "production",
    "live_permission_verified": true,
    "scopes": ["ads_management"],
    "pause_semantics_supported": true,
    "readback_supported": true,
    "evidence_sha256": "<64位哈希>"
  }
}
```

运行 `adovo --workspace <ws> ops --op canary --adapter meta --input canary.json`。canary 只创建并核对暂停对象，不自动上线。上线仍需单独的 `approve_stage_live` 与 `adovo activate`。

若平台没有可用的安全暂停接口，停止 `live_candidate` 路径，改用 `native_pack` 离线执行包和 `execution_receipt`。

## 4. 双场景 L3（AD-1306）

### 4.1 登记协议

复制 `examples/l3-dual-pilot.template.json`，填写海外独立站与国内业务两个真实客户场景：

- 具名客户与授权账户；
- 预先冻结的对照、验收规则和停止规则；
- 观察周期与完整退款/成交成熟天数。

执行：

```bash
adovo --workspace <ws> ops --op l3_protocol --input l3-filled.json
```

### 4.2 挂载证据引用

每个场景分别挂载 `mandate`、`execution_receipt`、`orders`、`settlements`、`anomaly_log`、`customer_acceptance`：

```json
{
  "pilot_id": "l3p_...",
  "scenario_key": "global_storefront",
  "evidence_type": "orders",
  "source_path": "/path/to/orders-export.json"
}
```

运行 `adovo --workspace <ws> ops --op l3_evidence --input evidence.json`。系统只保存文件路径、SHA-256 和时间，不复制含个人数据的原始文件。

客户验收 JSON 至少包含：

```json
{
  "verdict": "PASS",
  "signed_by": "<客户方具名负责人>",
  "is_customer_authority": true,
  "evidence_classification": "real_authorized"
}
```

### 4.3 真实复核会话

复核令牌只由 CLI 签发，MCP 调用会被拒绝：

```bash
adovo --workspace <ws> ops --op l3_token --input token-request.json
# token-request.json: {"pilot_id":"l3p_...","ttl_seconds":900}
```

15 分钟内，由负责人携带 `pilot_id`、返回的 `nonce`、`real_world_session: true` 和确认短语运行：

```bash
adovo --workspace <ws> ops --op l3_eval --input l3-review.json
```

`l3-review.json`：

```json
{
  "pilot_id": "l3p_...",
  "real_world_session": true,
  "token_nonce": "<token返回的nonce>",
  "confirmation_phrase": "VERIFY_REAL_EXTERNAL_L3"
}
```

令牌单次使用。若客户验收文件被修改、观察周期未满或缺少任一类证据，系统继续显示外部验收待完成、业务结果未证明。导出不复制原始客户文件的资料包：

```bash
adovo --workspace <ws> ops --op l3_export --input l3-export.json
```
