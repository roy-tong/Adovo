"""Self-contained Executive HTML Report generator for cross-border brand owners and CFOs."""
from __future__ import annotations

import html
from typing import Any, Dict, Mapping, Optional


def _fmt_money(minor: Optional[int], currency: str = "USD") -> str:
    if minor is None:
        return "—"
    sym = {"USD": "$", "EUR": "€", "GBP": "£", "CNY": "¥", "JPY": "¥"}.get(currency.upper(), currency + " ")
    return f"{sym}{minor / 100.0:,.2f}"


def _esc(val: Any) -> str:
    return html.escape(str(val if val is not None else ""))


def render_executive_html_report(
    *,
    brand_name: str,
    audit: Optional[Mapping[str, Any]] = None,
    ledger: Optional[Mapping[str, Any]] = None,
    rebalance: Optional[Mapping[str, Any]] = None,
    fx_consolidation: Optional[Mapping[str, Any]] = None,
    geo_lift: Optional[Mapping[str, Any]] = None,
    fatigue: Optional[Mapping[str, Any]] = None,
    margin_guard: Optional[Mapping[str, Any]] = None,
) -> str:
    """Render a zero-dependency executive HTML report summarizing bleed audit, net POAS, and next actions."""
    curr = (
        (audit or {}).get("currency")
        or (ledger or {}).get("currency")
        or "USD"
    )
    am = (audit or {}).get("metrics") or {}
    ls = (ledger or {}).get("summary") or {}

    bleed_total = (
        int(am.get("broken_pipe_spend_minor") or 0)
        + int(am.get("brand_cannibal_spend_minor") or 0)
        + int(am.get("shallow_trap_spend_minor") or 0)
    )
    stop_rows = []
    for act in (audit or {}).get("stop_loss_actions") or []:
        stop_rows.append(
            "<tr><td>P%s</td><td><strong>%s</strong></td><td>%s</td><td>%s</td></tr>"
            % (
                _esc(act.get("priority", 1)),
                _esc(act.get("action")),
                _fmt_money(act.get("recoverable_spend_minor"), curr),
                _esc(act.get("detail")),
            )
        )

    pain_rows = []
    for pr in (ledger or {}).get("by_pain") or []:
        pain_rows.append(
            "<tr><td><code>%s</code></td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td><strong>%sx</strong></td></tr>"
            % (
                _esc(pr.get("pain_node_id")),
                _fmt_money(pr.get("spend_minor"), curr),
                _esc(pr.get("verified_new_customers")),
                _fmt_money(pr.get("verified_nc_cac_minor"), curr),
                _fmt_money(pr.get("verified_gross_profit_minor"), curr),
                _esc(pr.get("verified_poas") if pr.get("verified_poas") is not None else "—"),
            )
        )

    geo_section = ""
    if geo_lift:
        gm = geo_lift.get("metrics") or {}
        geo_section = """
        <section class="card">
          <h2>地域分组真实增量实测 (Geo-Holdout)</h2>
          <p class="sub">结论判决：<strong>%s</strong> · 统计置信 p=%s</p>
          <div class="grid4">
            <div class="kpi"><span>增量净营收</span><strong>%s</strong></div>
            <div class="kpi"><span>增量净毛利</span><strong>%s</strong></div>
            <div class="kpi"><span>真实增量 iROAS</span><strong>%sx</strong></div>
            <div class="kpi"><span>真实增量 iPOAS</span><strong>%sx</strong></div>
          </div>
        </section>
        """ % (
            _esc(geo_lift.get("verdict")),
            _esc(gm.get("p_value")),
            _fmt_money(gm.get("incremental_net_revenue_minor"), curr),
            _fmt_money(gm.get("incremental_profit_minor"), curr),
            _esc(gm.get("incremental_roas")),
            _esc(gm.get("incremental_poas")),
        )

    rebal_section = ""
    if rebalance:
        r_rows = "".join(
            "<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>"
            % (
                _esc(p["channel"].upper()),
                _fmt_money(p["current_daily_minor"], curr),
                _fmt_money(p["proposed_daily_minor"], curr),
                _esc(p["delta_pct"]),
                _esc(p["reason"]),
            )
            for p in rebalance.get("proposals") or []
        )
        rebal_section = """
        <section class="card">
          <h2>跨渠道预算调仓提案 (Meta / Google / TikTok)</h2>
          <table><thead><tr><th>渠道</th><th>当前日预算</th><th>建议日预算</th><th>调整幅度</th><th>决策依据</th></tr></thead>
          <tbody>%s</tbody></table>
        </section>
        """ % r_rows

    fx_section = ""
    if fx_consolidation:
        rep_curr = str(fx_consolidation.get("reporting_currency") or curr)
        cons = fx_consolidation.get("consolidated") or {}
        fx_rows = "".join(
            "<tr><td><strong>%s</strong> (%s)</td><td>%s</td><td>%s</td><td>%sx</td><td>%s</td></tr>"
            % (
                _esc(m.get("market")),
                _esc(m.get("native_currency")),
                _fmt_money((m.get("native") or {}).get("ad_spend_minor"), str(m.get("native_currency") or rep_curr)),
                _fmt_money((m.get("native") or {}).get("gross_profit_minor"), str(m.get("native_currency") or rep_curr)),
                _esc((m.get("native") or {}).get("verified_poas")),
                _fmt_money((m.get("reporting") or {}).get("gross_profit_minor"), rep_curr),
            )
            for m in fx_consolidation.get("markets") or []
        )
        fx_section = """
        <section class="card">
          <h2>多国家独立站盈利总账 (锁定汇率 %s)</h2>
          <p class="sub">折算总净毛利：<strong>%s</strong> · 综合 POAS：<strong>%sx</strong> · 综合 MER：<strong>%sx</strong></p>
          <table><thead><tr><th>站点 (原币)</th><th>原币花费</th><th>原币净毛利</th><th>站点 POAS</th><th>折算净毛利 (%s)</th></tr></thead>
          <tbody>%s</tbody></table>
        </section>
        """ % (
            _esc(fx_consolidation.get("fx_effective_date")),
            _fmt_money(cons.get("total_gross_profit_minor"), rep_curr),
            _esc(cons.get("consolidated_poas")),
            _esc(cons.get("consolidated_mer")),
            _esc(rep_curr),
            fx_rows,
        )

    fatigue_section = ""
    if fatigue:
        f_rows = "".join(
            "<tr><td><code>%s</code></td><td><strong>%s</strong></td><td>%s</td><td>-%s%%</td><td>+%s%%</td><td>%s</td></tr>"
            % (
                _esc(a.get("arm_id")),
                _esc(a.get("state")),
                _esc(a.get("frequency")),
                _esc(a.get("thumbstop_drop_pct")),
                _esc(a.get("nc_cac_rise_pct")),
                _esc(a.get("recommended_action")),
            )
            for a in fatigue.get("arms") or []
        )
        fatigue_section = """
        <section class="card">
          <h2>素材疲劳监测与换代建议</h2>
          <table><thead><tr><th>广告组</th><th>健康度</th><th>频次</th><th>3秒完播降幅</th><th>新客成本涨幅</th><th>建议动作</th></tr></thead>
          <tbody>%s</tbody></table>
        </section>
        """ % f_rows

    margin_note = ""
    if margin_guard:
        margin_note = (
            "<p class='foot-pill'>OVO 交付毛利监控：软件化毛利率 <strong>%.1f%%</strong>（红线 ≥ 70%%）· 每周人工 <strong>%.1f 小时</strong> · 状态 <strong>%s</strong></p>"
            % (
                float(margin_guard.get("gross_margin_pct") or 0.0),
                float(margin_guard.get("weekly_human_hours") or 0.0),
                _esc(margin_guard.get("verdict")),
            )
        )

    return """<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<title>Adovo 独立站投放止血与真实盈利报告 · %s</title>
<style>
  body { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; background:#F6F4F0; color:#1E1C1A; margin:0; padding:32px; }
  .wrap { max-width:1040px; margin:0 auto; }
  header { display:flex; justify-content:space-between; align-items:flex-end; border-bottom:2px solid #1E1C1A; padding-bottom:16px; margin-bottom:24px; }
  h1 { margin:0; font-size:28px; letter-spacing:-0.02em; }
  .tag { font-size:12px; font-weight:700; text-transform:uppercase; letter-spacing:0.08em; color:#A62B2B; }
  .card { background:#FFFFFF; border:1px solid #E2DCD3; border-radius:10px; padding:22px 24px; margin-bottom:20px; }
  h2 { margin:0 0 12px; font-size:18px; }
  .sub { margin:0 0 14px; color:#66605A; font-size:14px; }
  .grid4 { display:grid; grid-template-columns:repeat(4,1fr); gap:14px; }
  .kpi { background:#FAF8F5; border:1px solid #EAE4DC; border-radius:8px; padding:14px; }
  .kpi span { display:block; font-size:12px; color:#66605A; margin-bottom:6px; }
  .kpi strong { font-size:22px; color:#1E1C1A; }
  .kpi.danger strong { color:#A62B2B; }
  table { width:100%%; border-collapse:collapse; font-size:14px; }
  th, td { text-align:left; padding:10px 8px; border-bottom:1px solid #ECE7DF; }
  th { color:#66605A; font-weight:600; font-size:12px; text-transform:uppercase; }
  code { background:#F2EEE8; padding:2px 6px; border-radius:4px; font-size:12px; }
  .foot-pill { background:#23201E; color:#F5F2EC; padding:12px 16px; border-radius:8px; font-size:13px; }
  footer { font-size:12px; color:#77716B; margin-top:24px; border-top:1px solid #DFD9D0; padding-top:12px; }
</style>
</head>
<body>
<div class="wrap">
  <header>
    <div>
      <div class="tag">OVO Lab · Adovo Executive Profitability Audit</div>
      <h1>%s · 独立站投放止血与真实盈利报告</h1>
    </div>
    <div>币种：%s · 仅核验实收净结果</div>
  </header>

  <section class="card">
    <h2>一、投放水分与止血诊断总览</h2>
    <p class="sub">把广告后台自报成绩与独立站扣除退款、拒付、老客复购、货品成本和运费后的实收净毛利直接对账。</p>
    <div class="grid4">
      <div class="kpi"><span>账期总广告花费</span><strong>%s</strong></div>
      <div class="kpi danger"><span>已定位可止损出血</span><strong>%s</strong></div>
      <div class="kpi danger"><span>平台自报 vs 真实新客水分</span><strong>%sx</strong></div>
      <div class="kpi"><span>全站实收净营收 / 花费 (MER)</span><strong>%sx</strong></div>
    </div>
  </section>

  <section class="card">
    <h2>二、立即执行的止损动作清单</h2>
    <table>
      <thead><tr><th>优先级</th><th>止损动作</th><th>涉及金额</th><th>业务说明</th></tr></thead>
      <tbody>%s</tbody>
    </table>
  </section>

  <section class="card">
    <h2>三、按真实买家痛点核算的新客成本与首单净毛利</h2>
    <div class="grid4" style="margin-bottom:14px;">
      <div class="kpi"><span>实收纯新客数</span><strong>%s</strong></div>
      <div class="kpi"><span>真实新客成本 (NC-CAC)</span><strong>%s</strong></div>
      <div class="kpi"><span>新客首单净毛利总额</span><strong>%s</strong></div>
      <div class="kpi"><span>综合广告净毛利回报 (POAS)</span><strong>%sx</strong></div>
    </div>
    <table>
      <thead><tr><th>买家痛点节点</th><th>花费</th><th>实收新客</th><th>真实 NC-CAC</th><th>首单贡献净毛利</th><th>真实 POAS</th></tr></thead>
      <tbody>%s</tbody>
    </table>
  </section>

  %s
  %s
  %s
  %s
  %s

  <footer>
    证据边界：本报告将平台自报、独立站行为与实收净结算三层严格分开，不将平台浏览归因或未结算订单冒充实收现金；未满退换货观察期的队列单独标记为观察中。
  </footer>
</div>
</body>
</html>
""" % (
        _esc(brand_name),
        _esc(brand_name),
        _esc(curr),
        _fmt_money(am.get("total_ad_spend_minor"), curr),
        _fmt_money(bleed_total, curr),
        _esc(am.get("inflation_multiplier") if am.get("inflation_multiplier") is not None else "—"),
        _esc(am.get("storefront_mer") if am.get("storefront_mer") is not None else ls.get("storefront_mer", "—")),
        "".join(stop_rows) or "<tr><td colspan='4'>当前账期未检出高危出血项</td></tr>",
        _esc(ls.get("total_verified_new_customers", 0)),
        _fmt_money(ls.get("blended_nc_cac_minor"), curr),
        _fmt_money(ls.get("total_verified_gross_profit_minor"), curr),
        _esc(ls.get("blended_poas") if ls.get("blended_poas") is not None else "—"),
        "".join(pain_rows) or "<tr><td colspan='6'>暂无痛点归因明细</td></tr>",
        rebal_section,
        fx_section,
        geo_section,
        fatigue_section,
        margin_note,
    )
