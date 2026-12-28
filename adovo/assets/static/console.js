(function () {
  "use strict";

  var latestRebalanceId = "";

  function byId(id) { return document.getElementById(id); }
  function clearEl(el) { while (el && el.firstChild) el.removeChild(el.firstChild); }
  function makeEl(tag, cls, txt) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (txt !== undefined && txt !== null) n.textContent = String(txt);
    return n;
  }

  function money(m, c) {
    if (m === null || m === undefined) return "—";
    var sym = { USD: "$", EUR: "€", GBP: "£", CNY: "¥" }[c || "USD"] || ((c || "USD") + " ");
    return sym + (Number(m) / 100).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  }

  function pillNode(verdict) {
    var v = String(verdict || "—");
    var ok = v === "PASS" || v === "SCALE_WINNER" || v === "HEALTHY" || v === "APPLIED";
    var bad = v === "FAIL" || v === "BLOCKED" || v === "PAIN_FALSIFIED" || v === "EXHAUSTED";
    return makeEl("span", "pill " + (ok ? "pill-ok" : (bad ? "pill-bad" : "pill-warn")), v);
  }

  function makeKpi(cls, label, val, sub) {
    var box = makeEl("div", "kpi " + (cls || ""));
    box.appendChild(makeEl("div", "kpi-label", label));
    if (typeof val === "object" && val !== null && val.nodeType) {
      var wrap = makeEl("div", "kpi-val");
      wrap.appendChild(val);
      box.appendChild(wrap);
    } else {
      box.appendChild(makeEl("div", "kpi-val", val));
    }
    if (sub) box.appendChild(makeEl("div", "kpi-sub", sub));
    return box;
  }

  async function api(path, body, btn) {
    if (btn) btn.dataset.pending = "1";
    try {
      var r = await fetch(path, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body || {})
      });
      var j = await r.json();
      return { ok: r.ok, status: r.status, data: j };
    } finally {
      if (btn) delete btn.dataset.pending;
    }
  }

  function fillSampleCsv() {
    byId("impAdCsv").value =
      "广告系列名称,广告名称,搜索词,花费,展示次数,点击次数,网站购物次数,浏览转化,购物转化价值\n" +
      "Meta_US_Prospecting,arm_glare, ,1200.00,45000,980,4,5,1791.00\n" +
      "PMax_Brand_Leak,arm_brand,apexrange official,650.00,12000,420,3,1,796.00";
    byId("impOrderCsv").value =
      "订单号,订单总金额,币种,客户下单次数,着陆页\n" +
      "SHP-901,199.00,USD,1,https://apexrange.example.com/products/pro?utm_source=meta&fbclid=fb901\n" +
      "SHP-902,199.00,USD,3,https://apexrange.example.com/?utm_source=google&gclid=g902\n" +
      "SHP-903,199.00,USD,1,https://apexrange.example.com/products/pro?utm_source=meta&fbclid=fb903";
    byId("impGatewayCsv").value =
      "Order ID,Type,Amount,Fee\nSHP-903,refund,-199.00,5.80\nSHP-901,charge,199.00,6.10";
  }

  async function runCsvImportAudit() {
    var host = byId("csvAuditResult");
    clearEl(host);
    var res = await api("/api/import-audit", {
      channel: byId("impChannel").value,
      storefront_platform: byId("impPlatform").value,
      brand_terms: byId("impBrands").value,
      ad_csv: byId("impAdCsv").value,
      order_csv: byId("impOrderCsv").value,
      gateway_csv: byId("impGatewayCsv").value
    }, byId("runCsvAuditBtn"));
    if (!res.ok) {
      host.appendChild(makeEl("div", "alert alert-bad", "CSV 审计失败：" + (res.data.error || "未知错误")));
      return;
    }
    var d = res.data;
    var m = d.metrics || {};
    var head = makeEl("p", "card-lead");
    head.appendChild(document.createTextNode("实时 CSV 体检结论（单号 " + d.audit_id + "）："));
    head.appendChild(pillNode(d.verdict));
    host.appendChild(head);
    var grid = makeEl("div", "kpi-grid");
    grid.appendChild(makeKpi("", "导入广告总花费", money(m.total_ad_spend_minor)));
    grid.appendChild(makeKpi("bad", "抓出品牌词截胡花费", money(m.brand_cannibal_spend_minor)));
    grid.appendChild(makeKpi("bad", "平台自报虚高倍数", (m.inflation_multiplier || "—") + "x"));
    grid.appendChild(makeKpi("ok", "扣退款/老客后纯新客实收", money(m.verified_new_customer_net_cash_minor)));
    host.appendChild(grid);
    loadDashboard();
  }

  async function loadDashboard() {
    var r = await fetch("/api/dashboard");
    var d = await r.json();
    var brand = d.mandate ? d.mandate.brand_name : "Demo Brand";
    byId("topMeta").textContent =
      brand + " · 独立站 " + ((d.mandate && d.mandate.storefront && d.mandate.storefront.domain) || "") +
      " · 账本事件 " + d.event_chain.count + " 条哈希链核验: " + (d.event_chain.valid ? "PASS" : "ERR");

    if (d.rebalance) latestRebalanceId = d.rebalance.rebalance_id;
    if (d.latest_approval && !byId("applyApprovalId").value) {
      byId("applyApprovalId").value = d.latest_approval.approval_id;
    }

    if (d.audit) {
      var m = d.audit.metrics || {};
      var bleed = (m.broken_pipe_spend_minor || 0) + (m.brand_cannibal_spend_minor || 0) + (m.shallow_trap_spend_minor || 0);
      var ak = byId("auditKpis");
      clearEl(ak);
      ak.appendChild(makeKpi("", "账期总广告花费", money(m.total_ad_spend_minor)));
      ak.appendChild(makeKpi("bad", "已抓出可止损出血", money(bleed)));
      ak.appendChild(makeKpi("bad", "平台自报虚高倍数", (m.inflation_multiplier || "—") + "x"));
      ak.appendChild(makeKpi("", "全站实收净营收 / 花费 (MER)", (m.storefront_mer || "—") + "x"));

      var sl = byId("stopLossRows");
      clearEl(sl);
      var actions = d.audit.stop_loss_actions || [];
      if (actions.length === 0) {
        var tr0 = makeEl("tr");
        var td0 = makeEl("td", "", "当前账期未检出高危出血项");
        td0.colSpan = 4;
        tr0.appendChild(td0);
        sl.appendChild(tr0);
      } else {
        actions.forEach(function (a) {
          var tr = makeEl("tr");
          tr.appendChild(makeEl("td", "", "P" + a.priority));
          var tdAct = makeEl("td");
          tdAct.appendChild(makeEl("strong", "", a.action));
          tr.appendChild(tdAct);
          tr.appendChild(makeEl("td", "", money(a.recoverable_spend_minor)));
          tr.appendChild(makeEl("td", "", a.detail));
          sl.appendChild(tr);
        });
      }
    }

    if (d.ledger) {
      var s = d.ledger.summary || {};
      var lk = byId("ledgerKpis");
      clearEl(lk);
      lk.appendChild(makeKpi("ok", "实收纯新客数", String(s.total_verified_new_customers)));
      lk.appendChild(makeKpi("", "真实新客成本 (NC-CAC)", money(s.blended_nc_cac_minor)));
      lk.appendChild(makeKpi("ok", "新客首单贡献净毛利", money(s.total_verified_gross_profit_minor)));
      lk.appendChild(makeKpi("ok", "综合广告净毛利回报 (POAS)", (s.blended_poas || "—") + "x"));

      var pr = byId("painRows");
      clearEl(pr);
      (d.ledger.by_pain || []).forEach(function (p) {
        var tr = makeEl("tr");
        var td0 = makeEl("td"); td0.appendChild(makeEl("strong", "", p.pain_node_id)); tr.appendChild(td0);
        tr.appendChild(makeEl("td", "", money(p.spend_minor)));
        tr.appendChild(makeEl("td", "", String(p.verified_new_customers)));
        tr.appendChild(makeEl("td", "", money(p.verified_nc_cac_minor)));
        tr.appendChild(makeEl("td", "", money(p.verified_gross_profit_minor)));
        var td5 = makeEl("td"); td5.appendChild(makeEl("strong", "", (p.verified_poas || "—") + "x")); tr.appendChild(td5);
        pr.appendChild(tr);
      });
    }

    if (d.plan) {
      var ar = byId("armRows");
      clearEl(ar);
      (d.plan.arms || []).forEach(function (a) {
        var tr = makeEl("tr");
        [a.arm_id, a.pain_node_id, a.proof_mechanism, a.creative_format, money(a.daily_budget_minor), a.hook_headline].forEach(function (v) {
          tr.appendChild(makeEl("td", "", v));
        });
        ar.appendChild(tr);
      });
    }

    if (d.fatigue) {
      var fr = byId("fatigueRows");
      clearEl(fr);
      (d.fatigue.arms || []).forEach(function (a) {
        var tr = makeEl("tr");
        tr.appendChild(makeEl("td", "", a.arm_id));
        var tdS = makeEl("td"); tdS.appendChild(pillNode(a.state)); tr.appendChild(tdS);
        tr.appendChild(makeEl("td", "", String(a.frequency)));
        tr.appendChild(makeEl("td", "", "-" + a.thumbstop_drop_pct + "%"));
        tr.appendChild(makeEl("td", "", "+" + a.nc_cac_rise_pct + "%"));
        fr.appendChild(tr);
      });
      var calTxt = Object.keys(d.fatigue.dark_funnel_calibration || {}).map(function (ch) {
        var v = d.fatigue.dark_funnel_calibration[ch];
        return ch.toUpperCase() + " 问卷校准系数 " + v.dark_funnel_calibration_multiplier +
          "x（问卷 " + v.survey_reported_orders + " 单 vs 点击追踪 " + v.tracked_click_orders + " 单）";
      }).join(" · ");
      byId("surveyBox").textContent = calTxt;
    }

    if (d.vidovo_brief) {
      var vr = byId("vidovoRows");
      clearEl(vr);
      (d.vidovo_brief.cuts || []).slice(0, 6).forEach(function (c) {
        var tr = makeEl("tr");
        tr.appendChild(makeEl("td", "", c.arm_id));
        var tdA = makeEl("td"); tdA.appendChild(makeEl("strong", "", c.aspect_ratio)); tr.appendChild(tdA);
        tr.appendChild(makeEl("td", "", c.target_duration_seconds + "s"));
        tr.appendChild(makeEl("td", "", c.first_3s_direction));
        vr.appendChild(tr);
      });
    }

    var mr = byId("mutationRows");
    clearEl(mr);
    (d.mutations || []).forEach(function (m) {
      var tr = makeEl("tr");
      tr.appendChild(makeEl("td", "", m.arm_id));
      tr.appendChild(makeEl("td", "", String(m.channel || "").toUpperCase()));
      var tdSt = makeEl("td");
      tdSt.appendChild(pillNode(m.state === "paused_by_guard" ? "BLOCKED" : "PASS"));
      tdSt.appendChild(document.createTextNode(" " + m.state));
      tr.appendChild(tdSt);
      tr.appendChild(makeEl("td", "", money(m.desired_spec && m.desired_spec.daily_budget_minor)));
      tr.appendChild(makeEl("td", "", (m.guard_reasons || ["独立回读与老客排除核验通过"]).join(", ")));
      mr.appendChild(tr);
    });

    if (d.feedback) {
      var fbr = byId("feedbackRows");
      clearEl(fbr);
      (d.feedback.signals || []).forEach(function (s) {
        var tr = makeEl("tr");
        var td0 = makeEl("td"); td0.appendChild(makeEl("strong", "", s.pain_node_id)); tr.appendChild(td0);
        var td1 = makeEl("td"); td1.appendChild(pillNode(s.classification)); tr.appendChild(td1);
        tr.appendChild(makeEl("td", "", s.askovo_recommendation));
        tr.appendChild(makeEl("td", "", s.folovo_growovo_recommendation));
        fbr.appendChild(tr);
      });
    }

    var fb = byId("folovoBox");
    clearEl(fb);
    if (d.lander_brief && (d.lander_brief.briefs || []).length) {
      d.lander_brief.briefs.forEach(function (b) {
        fb.appendChild(makeEl("p", "", "[" + b.deliverable_kind + "] " + b.pain_node_id + " — " + b.objective));
      });
    } else {
      fb.textContent = "暂无改页任务";
    }

    var gb = byId("growovoBox");
    clearEl(gb);
    if (d.organic_sync) {
      var winners = (d.organic_sync.outbound_paid_winners_for_growovo || []).map(function (w) {
        return w.pain_node_id + " (POAS " + w.verified_poas + "x)";
      }).join(", ") || "无";
      gb.appendChild(makeEl("p", "", "有机转付费种子：" + (d.organic_sync.inbound_organic_seeds || []).length + " 条"));
      gb.appendChild(makeEl("p", "", "付费胜出同步有机渠道：" + winners));
    }

    var vb = byId("verovoBox");
    clearEl(vb);
    if (d.verovo_bundle) {
      var u = d.verovo_bundle.execution_usage || {};
      var ms = d.verovo_bundle.media_spend || {};
      vb.appendChild(makeEl("p", "", (u.schema || "") + " · " + (u.usage_id || "") + " · Tokens: " + ((u.resources && u.resources.tokens_in) || 0)));
      vb.appendChild(makeEl("p", "", (ms.schema || "") + " · 媒体花费 " + money(ms.total_media_spend_minor, ms.currency) + " · 实收毛利 " + money(ms.verified_gross_profit_minor, ms.currency)));
    }
  }

  async function runLiveProbe() {
    var host = byId("probeResult");
    clearEl(host);
    host.appendChild(makeEl("p", "muted", "正在访问目标着陆页并核查跳转与商品库存..."));
    var res = await api("/api/probe-url", { url: byId("probeUrl").value }, byId("runLiveProbeBtn"));
    clearEl(host);
    if (!res.ok) {
      host.appendChild(makeEl("pre", "code-out", JSON.stringify(res.data, null, 2)));
      return;
    }
    var d = res.data;
    var grid = makeEl("div", "kpi-grid");
    grid.appendChild(makeKpi("", "检测结果", pillNode(d.verdict)));
    grid.appendChild(makeKpi("", "建站平台 / HTTP", (d.storefront_platform || "custom") + " / " + (d.final_http_status || d.http_status || 200)));
    grid.appendChild(makeKpi("", "跳转次数 / 耗时", ((d.hops ? d.hops.length : d.hop_count) || 0) + " 跳 / " + Math.round(d.total_latency_ms || 0) + "ms"));
    var dropped = d.dropped_tracking_keys || d.dropped_tracking_params || [];
    grid.appendChild(makeKpi(dropped.length ? "bad" : "ok", "丢参数量", dropped.length + " 项"));
    host.appendChild(grid);
    host.appendChild(makeEl("p", "muted", "归档单号 " + d.probe_id + " · 最终落地地址：" + d.final_url));
    loadDashboard();
  }

  async function simStockout() {
    var res = await api("/api/simulate-stockout-block", {}, byId("simStockoutBtn"));
    var host = byId("stockoutResult");
    clearEl(host);
    var alert = makeEl("div", "alert alert-bad");
    alert.textContent = "总体拦截结论：" + res.data.verdict + "（已自动拒绝进入广告投放队列）";
    host.appendChild(alert);
    var ul = makeEl("ul");
    (res.data.arms || []).forEach(function (a) {
      (a.findings || []).forEach(function (f) {
        ul.appendChild(makeEl("li", "", "[" + f.verdict + "] " + f.id + "：" + f.summary));
      });
    });
    host.appendChild(ul);
  }

  async function testLearningLock(jumpPct, btn) {
    var res = await api("/api/learning-lock-test", { jump_pct: jumpPct, in_learning_phase: false }, btn);
    var host = byId("guardDemoBox");
    clearEl(host);
    if (!res.ok) {
      host.appendChild(makeEl("div", "alert alert-bad", "BLOCKED · 学习期预算锁已拦截 +" + jumpPct + "% 调价：" + res.data.error));
    } else {
      host.appendChild(makeEl("div", "alert alert-ok", "PASS · 安全放量 +" + jumpPct + "% 已生效，新日预算 " + money(res.data.desired_spec && res.data.desired_spec.daily_budget_minor)));
      loadDashboard();
    }
  }

  async function runCircuitBreakerDemo() {
    var res = await api("/api/circuit-breaker-demo", {}, byId("circuitDemoBtn"));
    var host = byId("guardDemoBox");
    clearEl(host);
    var d = res.data;
    if (d.paused_count > 0) {
      var a = (d.alerts || [])[0];
      host.appendChild(makeEl("div", "alert alert-bad", "BLOCKED · 已自动暂停 " + d.paused_count + " 个广告组，生成飞书告警单 " + (a ? a.alert_id : "")));
      loadDashboard();
    } else {
      host.appendChild(makeEl("div", "alert alert-ok", d.note || "当前所有广告组已处于安全暂停态"));
    }
  }

  async function runRebalance() {
    var res = await api("/api/rebalance", {}, byId("runRebalanceBtn"));
    var d = res.data;
    latestRebalanceId = d.rebalance_id;
    var host = byId("rebalanceBox");
    clearEl(host);
    host.appendChild(makeEl("p", "muted", "调仓单号：" + d.rebalance_id + " · 状态：" + d.status));
    var tbl = makeEl("table");
    var thead = makeEl("thead");
    var trh = makeEl("tr");
    ["渠道", "当前日预算", "建议日预算", "幅度", "真实 POAS", "业务理由"].forEach(function (h) { trh.appendChild(makeEl("th", "", h)); });
    thead.appendChild(trh);
    tbl.appendChild(thead);
    var tbody = makeEl("tbody");
    (d.proposals || []).forEach(function (p) {
      var tr = makeEl("tr");
      [String(p.channel || "").toUpperCase(), money(p.current_daily_minor), money(p.proposed_daily_minor), String(p.delta_pct), p.verified_poas + "x", p.reason].forEach(function (v) {
        tr.appendChild(makeEl("td", "", v));
      });
      tbody.appendChild(tr);
    });
    tbl.appendChild(tbody);
    host.appendChild(tbl);
  }

  async function applyRebalance() {
    var aid = byId("applyApprovalId").value.trim();
    var res = await api("/api/apply-rebalance", { rebalance_id: latestRebalanceId, approval_id: aid }, byId("applyRebalanceBtn"));
    var host = byId("rebalanceBox");
    if (!res.ok) {
      host.appendChild(makeEl("div", "alert alert-bad mt-10", "BLOCKED · 执行被 RBAC 权限拦截：" + res.data.error));
    } else {
      host.appendChild(makeEl("div", "alert alert-ok mt-10", "APPLIED · 调仓单 " + res.data.rebalance_id + " 已由 " + res.data.approved_by + " 审批生效。"));
    }
  }

  async function runMultiMarket() {
    var res = await api("/api/multi-market", {}, byId("runMultiMarketBtn"));
    var d = res.data;
    var c = d.consolidated || {};
    var host = byId("fxBox");
    clearEl(host);
    host.appendChild(makeEl("p", "", "折算总净毛利：" + money(c.total_gross_profit_minor, d.reporting_currency) + " · 综合 POAS：" + c.consolidated_poas + "x · 综合 MER：" + c.consolidated_mer + "x"));
    var tbl = makeEl("table");
    var tbody = makeEl("tbody");
    (d.markets || []).forEach(function (m) {
      var tr = makeEl("tr");
      [m.market + " (" + m.native_currency + ")", money(m.native.ad_spend_minor, m.native_currency), money(m.native.gross_profit_minor, m.native_currency), m.native.verified_poas + "x", money(m.reporting.gross_profit_minor, d.reporting_currency)].forEach(function (v) {
        tr.appendChild(makeEl("td", "", v));
      });
      tbody.appendChild(tr);
    });
    tbl.appendChild(tbody);
    host.appendChild(tbl);
  }

  async function runGeoLift() {
    var spendMinor = Math.round(Number(byId("geoSpend").value || 8000) * 100);
    var cogsBps = Math.round(Number(byId("geoCogs").value || 30) * 100);
    var mult = Number(byId("geoLiftMult").value || 1.75);
    var res = await api("/api/geo-lift", {
      incremental_ad_spend_minor: spendMinor,
      cogs_bps: cogsBps,
      treatment_regions: [
        { region: "CA", pre_net_revenue_minor: 1200000, post_net_revenue_minor: Math.round(1200000 * mult) },
        { region: "WA", pre_net_revenue_minor: 600000, post_net_revenue_minor: Math.round(600000 * (mult + 0.05)) },
        { region: "TX", pre_net_revenue_minor: 900000, post_net_revenue_minor: Math.round(900000 * (mult - 0.02)) }
      ]
    }, byId("runGeoLiftBtn"));
    var d = res.data;
    var m = d.metrics || {};
    var host = byId("geoBox");
    clearEl(host);
    host.appendChild(makeEl("p", "", "[" + d.verdict + "] " + d.summary));
    var grid = makeEl("div", "kpi-grid");
    grid.appendChild(makeKpi("ok", "真实增量净营收", money(m.incremental_net_revenue_minor)));
    grid.appendChild(makeKpi("ok", "真实增量 iROAS", m.incremental_roas + "x"));
    grid.appendChild(makeKpi("ok", "真实增量 iPOAS", m.incremental_poas + "x"));
    grid.appendChild(makeKpi("", "统计显著性 p 值", String(m.p_value)));
    host.appendChild(grid);
  }

  async function runRbac() {
    var role = byId("rbacRole").value;
    var res = await api("/api/role-approve", {
      role: role,
      action: byId("rbacAction").value,
      actor: role + "_user",
      target_artifact_id: latestRebalanceId || "rbl_demo"
    }, byId("runRbacBtn"));
    var host = byId("rbacBox");
    clearEl(host);
    if (!res.ok) {
      host.appendChild(makeEl("div", "alert alert-bad", "BLOCKED · 越权拦截生效：" + res.data.error));
    } else {
      byId("applyApprovalId").value = res.data.approval_id;
      host.appendChild(makeEl("div", "alert alert-ok", "PASS · 角色 " + res.data.role + " 批准 " + res.data.action + "（单号 " + res.data.approval_id + "，已填入第 3 页）"));
    }
  }

  async function runMarginGuard() {
    var res = await api("/api/margin-guard", {
      monthly_subscription_minor: Number(byId("mgRev").value),
      model_and_render_cost_minor: Number(byId("mgAi").value),
      weekly_human_hours: Number(byId("mgHrs").value)
    }, byId("runMarginBtn"));
    var d = res.data;
    var host = byId("marginBox");
    clearEl(host);
    var grid = makeEl("div", "kpi-grid");
    grid.appendChild(makeKpi(d.verdict === "PASS" ? "ok" : "bad", "毛利健康状态", d.verdict + " · " + d.gross_margin_pct + "%"));
    grid.appendChild(makeKpi("", "月毛利净额", money(d.gross_margin_minor)));
    grid.appendChild(makeKpi("", "月折算人工成本", money(d.monthly_human_cost_minor)));
    grid.appendChild(makeKpi("", "每周人工工时", d.weekly_human_hours + " 小时"));
    host.appendChild(grid);
  }

  async function exportProof() {
    var res = await api("/api/export-proof", {}, byId("exportProofBtn"));
    var host = byId("proofToast");
    clearEl(host);
    host.appendChild(makeEl("div", "alert alert-ok", "已生成 OVO 标准财务核验包 (ovo.proof/1) · Proof ID: " + res.data.proof_id + " · 目录：" + res.data.bundle_dir));
  }

  function init() {
    document.querySelectorAll(".tab-btn").forEach(function (btn) {
      btn.addEventListener("click", function () {
        document.querySelectorAll(".tab-panel").forEach(function (p) { p.classList.remove("active"); });
        document.querySelectorAll(".tab-btn").forEach(function (b) { b.classList.remove("active"); });
        byId(btn.dataset.tab).classList.add("active");
        btn.classList.add("active");
      });
    });

    byId("runLiveProbeBtn").addEventListener("click", runLiveProbe);
    byId("fillSampleCsvBtn").addEventListener("click", fillSampleCsv);
    byId("runCsvAuditBtn").addEventListener("click", runCsvImportAudit);
    byId("simStockoutBtn").addEventListener("click", simStockout);
    byId("lock35Btn").addEventListener("click", function () { testLearningLock(35, byId("lock35Btn")); });
    byId("lock15Btn").addEventListener("click", function () { testLearningLock(15, byId("lock15Btn")); });
    byId("circuitDemoBtn").addEventListener("click", runCircuitBreakerDemo);
    byId("runRebalanceBtn").addEventListener("click", runRebalance);
    byId("applyRebalanceBtn").addEventListener("click", applyRebalance);
    byId("runMultiMarketBtn").addEventListener("click", runMultiMarket);
    byId("runGeoLiftBtn").addEventListener("click", runGeoLift);
    byId("runRbacBtn").addEventListener("click", runRbac);
    byId("runMarginBtn").addEventListener("click", runMarginGuard);
    byId("exportProofBtn").addEventListener("click", exportProof);

    loadDashboard();
  }

  document.addEventListener("DOMContentLoaded", init);
})();
