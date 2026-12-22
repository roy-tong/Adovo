# Adovo

**测出真转化，放大真回款。**
*Test what converts. Scale what pays back.*

面向跨境品牌与独立站团队的开源 AI 付费增长与转化核验服务。

*边界：覆盖 Meta / Google / TikTok 追踪断链与水分审计、实时独立站在线探针、基于实证痛点的反折叠创意实验矩阵、独立站商品页（PDP / 软文页）库存与承诺对齐门禁、受控 `PAUSED` 草稿推送网关、跨渠道预算调仓、多国多币种汇总、地域增量实验（Geo-Holdout）、多角色审批、财务级 `ovo.proof/1` 核验包与本地浏览器交互体验台（`adovo serve`）。当前工程版本 `v1.0.0`（L1 全绿；真实外部客户账期 L3 商业验收推进中）。*

[OVO Lab 统一官网](https://roy-tong.github.io/ovo/) · [English](README.md) · [产品架构正本](../01-族级文档/研发交付/OVO-Adovo-跨境付费增长与独立站转化核验方案-v1-20261221.md)

**关注进展：** [X @elliwoodtong](https://x.com/elliwoodtong) · [加入 OVO Lab Discord](https://discord.gg/UqrM8MCXb)

## 30 秒本地体验（命令行 + 浏览器交互台）

```bash
pip install -e .
adovo demo           # 命令行跑通全套跨境独立站止血、断货熔断、净毛利对账与地域增量实测
adovo serve          # 打开浏览器访问 http://127.0.0.1:8787 体验完整交互台与实时独立站体检
```

`adovo demo` 在本地运行一套跨境独立站合成夹具（Meta ASC + Google PMax/Search + TikTok Ads 交叉核对 Shopify 订单与 Stripe/PayPal 退款拒付结算单），依次校验 **PACE**（*Paid Acquisition & Conversion Engine*）七大确定性模块：

1. **四维追踪与出血审计（`adovo audit`）**：定位独立站外部收银台跳转丢参、Pixel 与服务端 CAPI 漏配 `event_id` 双倍记功、Google PMax 品牌词自来水截胡与老客复购混淆。
2. **Askovo 痛点只读投影（`adovo project-angles`）**：只读绑定 Askovo 七节点推理主链，上游假设失效自动阻断未投草稿。
3. **反折叠正交实验计划（`adovo plan`）**：按 `买家画像 × 痛点节点 × 证明机制 × 媒介版式` 四轴校验中英相似度，防止同质废片被 Meta Andromeda 折叠。
4. **独立站商品页库存与承诺门禁（`adovo check-match`）**：主推 SKU 尺码断货（`OutOfStock`）、折扣价不符或出现无证据违禁承诺时自动阻断上线。
5. **幂等受控投放写网关（`adovo stage` / `adovo guard`）**：强制 `PAUSED` 状态入库 + 独立回读核验 + 学习期 20% 扩量锁 + 断货/超损硬熔断。
6. **三层分离净毛利归因（`adovo reconcile`）**：严格隔离平台自报 ROAS、独立站行为漏斗与扣除退款/拒付/COGS/运费/通道费后的新客首单净获客成本（`Verified NC-CAC`）及广告净毛利回报（`Verified POAS`）。
7. **家族契约桥接（`adovo export-family`）**：向 **Verovo** 导出 `ovo.execution-usage/1` 与 `adovo.media-spend/1` 核算全成本 `CPAO`，向 **Askovo / Folovo / Growovo** 回写胜出痛点与承接瓶颈诊断。

## 运行测试

```bash
python3 -m unittest discover -s tests -v
```
