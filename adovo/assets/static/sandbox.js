(function () {
  "use strict";

  var SYMBOLS = { USD: "$", CNY: "¥", EUR: "€", GBP: "£" };
  var CN_CHANNELS = { wechat_official: true, xiaohongshu: true, douyin: true, wechat_channels: true, bilibili: true };
  var currentCurve = "ramp";
  var debounceTimer = null;
  var recommendedSafeDays = null;
  var latestGoogleCsv = "";

  function byId(id) { return document.getElementById(id); }

  function clearEl(el) {
    while (el && el.firstChild) el.removeChild(el.firstChild);
  }

  function makeEl(tag, className, text) {
    var node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function fmtMinor(minor, currency) {
    var sym = SYMBOLS[currency] || (currency + " ");
    return sym + (Number(minor || 0) / 100).toLocaleString("en-US", {
      minimumFractionDigits: 2,
      maximumFractionDigits: 2
    });
  }

  async function postJson(path, payload) {
    var resp = await fetch(path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload || {})
    });
    var data = await resp.json();
    if (!resp.ok) throw new Error(data.error || ("HTTP " + resp.status));
    return data;
  }

  function renderBarChart(schedule, currency) {
    var svg = byId("spendChart");
    clearEl(svg);
    var NS = "http://www.w3.org/2000/svg";
    var W = 680;
    var H = 210;
    var padL = 56;
    var padR = 14;
    var padT = 18;
    var padB = 28;
    var plotW = W - padL - padR;
    var plotH = H - padT - padB;

    var maxSpend = 1;
    schedule.forEach(function (d) {
      if (d.committed_spend_minor > maxSpend) maxSpend = d.committed_spend_minor;
    });

    [0, 0.5, 1].forEach(function (frac) {
      var y = padT + plotH * (1 - frac);
      var line = document.createElementNS(NS, "line");
      line.setAttribute("x1", String(padL));
      line.setAttribute("x2", String(W - padR));
      line.setAttribute("y1", y.toFixed(1));
      line.setAttribute("y2", y.toFixed(1));
      line.setAttribute("stroke", "#e5dfd6");
      line.setAttribute("stroke-dasharray", frac === 0 ? "none" : "3 3");
      svg.appendChild(line);

      var lbl = document.createElementNS(NS, "text");
      lbl.setAttribute("x", String(padL - 6));
      lbl.setAttribute("y", (y + 4).toFixed(1));
      lbl.setAttribute("text-anchor", "end");
      lbl.setAttribute("font-size", "10");
      lbl.setAttribute("fill", "#625c55");
      lbl.textContent = fmtMinor(Math.round(maxSpend * frac), currency).replace(/\.00$/, "");
      svg.appendChild(lbl);
    });

    var count = Math.max(1, schedule.length);
    var step = plotW / count;
    var barW = Math.max(4, Math.min(34, step * 0.72));

    schedule.forEach(function (d, idx) {
      var h = (d.committed_spend_minor / maxSpend) * plotH;
      var x = padL + idx * step + (step - barW) / 2;
      var y = padT + plotH - h;

      var rect = document.createElementNS(NS, "rect");
      rect.setAttribute("x", x.toFixed(1));
      rect.setAttribute("y", y.toFixed(1));
      rect.setAttribute("width", barW.toFixed(1));
      rect.setAttribute("height", Math.max(2, h).toFixed(1));
      rect.setAttribute("rx", "2");
      rect.setAttribute("fill", d.exceeds_learning_lock ? "#9a5b13" : "#181716");
      var splitTxt = Object.keys(d.channel_spend_minor || {}).map(function (ch) {
        return ch + ": " + fmtMinor(d.channel_spend_minor[ch], currency);
      }).join(" · ");
      var title = document.createElementNS(NS, "title");
      title.textContent = "Day " + d.day_index + " (" + d.date + "): " + fmtMinor(d.committed_spend_minor, currency) + " [" + splitTxt + "]";
      rect.appendChild(title);
      svg.appendChild(rect);

      if (count <= 15 || idx === 0 || idx === count - 1 || (idx + 1) % 5 === 0) {
        var tx = document.createElementNS(NS, "text");
        tx.setAttribute("x", (x + barW / 2).toFixed(1));
        tx.setAttribute("y", String(H - 8));
        tx.setAttribute("text-anchor", "middle");
        tx.setAttribute("font-size", "10");
        tx.setAttribute("fill", "#625c55");
        tx.textContent = "D" + d.day_index;
        svg.appendChild(tx);
      }
    });
  }

  function renderPlan(plan) {
    var curr = plan.currency;
    var kpiRow = byId("kpiRow");
    clearEl(kpiRow);
    var activeChannels = Object.keys(plan.channel_allocations_minor || {});
    var kpis = [
      {
        cls: "ok",
        label: "确定总预算 (整数分摊)",
        val: fmtMinor(plan.committed_budget_minor, curr),
        sub: plan.exact_sum_verified ? "逐日求和严丝合缝 · 零漂移" : "校验异常"
      },
      {
        cls: "",
        label: "日均预算 · " + plan.days + " 天",
        val: fmtMinor(plan.average_daily_minor, curr),
        sub: "曲线：" + plan.shape.toUpperCase()
      },
      {
        cls: (plan.rollovers && plan.rollovers.length > 0) ? "warn" : "ok",
        label: "生效渠道数",
        val: String(activeChannels.length),
        sub: activeChannels.map(function (c) {
          return c + " " + fmtMinor(plan.channel_allocations_minor[c], curr);
        }).join(" · ")
      },
      {
        cls: (plan.learning_lock_warnings && plan.learning_lock_warnings.length > 0) ? "warn" : "ok",
        label: "最大单日增幅",
        val: "+" + Number(plan.max_step_increase_pct || 0).toFixed(1) + "%",
        sub: "学习期护栏上限 " + plan.learning_step_limit_pct + "%"
      }
    ];
    kpis.forEach(function (k) {
      var box = makeEl("div", "kpi " + k.cls);
      box.appendChild(makeEl("div", "kpi-label", k.label));
      box.appendChild(makeEl("div", "kpi-val", k.val));
      box.appendChild(makeEl("div", "kpi-sub", k.sub));
      kpiRow.appendChild(box);
    });

    var warnBox = byId("readinessWarnBox");
    if (plan.readiness_gate && plan.readiness_gate.pre_launch_warning) {
      warnBox.classList.remove("hidden");
      byId("readinessWarnText").textContent = plan.readiness_gate.warning;
    } else if (plan.status === "BLOCKED_INSUFFICIENT_BUDGET") {
      warnBox.classList.remove("hidden");
      byId("readinessWarnText").textContent =
        "预算不足阻断：总预算 " + fmtMinor(plan.committed_budget_minor, curr) +
        " 低于主渠道最小有效样本门槛 " + fmtMinor(plan.primary_min_budget_minor, curr) + "。";
    } else {
      warnBox.classList.add("hidden");
    }

    var rollBox = byId("rolloverAlert");
    if (plan.rollovers && plan.rollovers.length > 0) {
      rollBox.classList.remove("hidden");
      var lines = plan.rollovers.map(function (r) {
        return "防碎片化自动并回：次渠道 " + r.from_channel + " 原拟分 " +
          fmtMinor(r.attempted_minor, curr) + "，低于最小样本门槛 " +
          fmtMinor(r.required_min_minor, curr) + "，已自动全额并回主渠道 " + r.to_channel + "。";
      });
      rollBox.textContent = lines.join(" ");
    } else {
      rollBox.classList.add("hidden");
    }

    var learnBox = byId("learningAlert");
    var learnTxt = byId("learningAlertText");
    var safeBtn = byId("applySafeDaysBtn");
    if (plan.learning_lock_warnings && plan.learning_lock_warnings.length > 0) {
      learnBox.classList.remove("hidden");
      recommendedSafeDays = plan.recommended_min_days_for_learning_lock || null;
      var msg = "学习期步幅提醒：共有 " + plan.learning_lock_warnings.length +
        " 天单日预算增幅超过 " + plan.learning_step_limit_pct + "%（图中琥珀色柱）。";
      if (recommendedSafeDays && recommendedSafeDays <= 30) {
        msg += "拉长至 " + recommendedSafeDays + " 天即可全部压回 20% 护栏内。";
        safeBtn.textContent = "一键拉长至 " + recommendedSafeDays + " 天";
        safeBtn.classList.remove("hidden");
      } else {
        msg += "建议切换为 Flat 匀速曲线以避免触发平台重新学习。";
        safeBtn.classList.add("hidden");
      }
      learnTxt.textContent = msg;
    } else {
      learnBox.classList.add("hidden");
      safeBtn.classList.add("hidden");
    }

    renderBarChart(plan.schedule || [], curr);
    byId("chartMeta").textContent =
      "Hamilton 最大余数法 · " + plan.start_date + " ~ " + plan.end_date + " · " + plan.shape_description;
    byId("chartSumBadge").textContent = plan.exact_sum_verified ? "EXACT SUM · 0 DRIFT" : "DRIFT";

    if (plan.estimated_outcomes) {
      byId("approxOutcomeVal").textContent = plan.estimated_outcomes.display_range + " 笔潜在净新客";
      byId("honestNote").textContent = plan.estimated_outcomes.framing_note;
    } else {
      byId("approxOutcomeVal").textContent = "≈ —";
      byId("honestNote").textContent = "未填写目标新客成本，仅输出确定性支出分摊。";
    }

    var tbody = byId("scheduleTbody");
    clearEl(tbody);
    (plan.schedule || []).forEach(function (row) {
      var tr = makeEl("tr");
      tr.appendChild(makeEl("td", "", "Day " + row.day_index));
      tr.appendChild(makeEl("td", "", row.date));
      tr.appendChild(makeEl("td", "", fmtMinor(row.committed_spend_minor, curr)));
      tr.appendChild(makeEl("td", "", fmtMinor(row.cumulative_spend_minor, curr)));
      var stepTxt = row.step_delta_pct === null ? "—" : ((row.step_delta_pct >= 0 ? "+" : "") + row.step_delta_pct + "%");
      tr.appendChild(makeEl("td", "", stepTxt + (row.exceeds_learning_lock ? " (超20%)" : "")));
      var splitStr = Object.keys(row.channel_spend_minor || {}).map(function (ch) {
        return ch + ": " + fmtMinor(row.channel_spend_minor[ch], curr);
      }).join(" / ");
      tr.appendChild(makeEl("td", "", splitStr));
      tbody.appendChild(tr);
    });
  }

  async function refreshScenarios(totalMinor, days, cacMinor, curr, primary) {
    var grid = byId("scenariosGrid");
    var region = CN_CHANNELS[primary] ? "CN" : "GLOBAL";
    var scenCurr = (region === "CN" && curr !== "CNY") ? "CNY" : curr;
    try {
      var res = await postJson("/api/portfolio-scenarios", {
        objective: byId("objectiveSel").value,
        region: region,
        currency: scenCurr,
        daily_budget_minor: Math.max(100, Math.round(totalMinor / Math.max(1, days))),
        target_nc_cac_minor: cacMinor,
        destination_type: "website"
      });
      clearEl(grid);
      (res.scenarios || []).forEach(function (sc) {
        var card = makeEl("div", "scenario-card");
        var top = makeEl("div");
        top.appendChild(makeEl("h3", "", sc.label || sc.scenario_id));
        var verdict = (sc.strategy && sc.strategy.verdict) || "PASS";
        top.appendChild(makeEl("span", "pill pill-ok", verdict));
        var allocs = (sc.strategy && sc.strategy.allocations) || [];
        var allocLine = allocs.map(function (a) {
          return a.channel + " " + fmtMinor(a.daily_budget_minor, scenCurr) + "/天";
        }).join(" · ") || "预算低于起投线";
        top.appendChild(makeEl("p", "muted mt-10", "日分配：" + allocLine));
        top.appendChild(makeEl("p", "muted", sc.rationale || ""));
        card.appendChild(top);
        if (allocs.length > 0) {
          var applyBtn = makeEl("button", "btn btn-pill", "带入此主渠道");
          applyBtn.type = "button";
          applyBtn.addEventListener("click", function () {
            byId("primaryChannel").value = allocs[0].channel;
            if (allocs.length > 1) {
              byId("secondaryChannel").value = allocs[1].channel;
              byId("secShareRange").value = "25";
            } else {
              byId("secShareRange").value = "0";
            }
            simulateNow();
          });
          card.appendChild(applyBtn);
        }
        grid.appendChild(card);
      });
    } catch (err) {
      clearEl(grid);
      grid.appendChild(makeEl("div", "muted", "组合方案计算提示：" + String(err.message || err)));
    }
  }

  async function simulateNow() {
    var curr = byId("currency").value;
    var totalMajor = Math.max(50, Number(byId("budgetMajor").value || 1500));
    var days = Number(byId("daysRange").value || 14);
    var cacMajor = Math.max(5, Number(byId("cacMajor").value || 50));
    var secShare = Number(byId("secShareRange").value || 0);
    var primary = byId("primaryChannel").value;
    var secondary = byId("secondaryChannel").value;
    var scoreRaw = byId("scoreInput").value.trim();

    byId("budgetOut").textContent = fmtMinor(Math.round(totalMajor * 100), curr);
    byId("daysOut").textContent = days + " 天";
    byId("curveOut").textContent = currentCurve;
    byId("cacOut").textContent = fmtMinor(Math.round(cacMajor * 100), curr);
    byId("secShareOut").textContent = secShare + "%";
    byId("scoreOut").textContent = scoreRaw ? (scoreRaw + " / 100") : "自动读取";

    var totalMinor = Math.round(totalMajor * 100);
    var cacMinor = Math.round(cacMajor * 100);
    var payload = {
      total_budget_minor: totalMinor,
      currency: curr,
      days: days,
      shape: currentCurve,
      primary_channel: primary,
      target_nc_cac_minor: cacMinor,
      secondary_channels: (secShare > 0 && secondary && secondary !== primary)
        ? [{ channel: secondary, share_pct: secShare }]
        : []
    };
    if (scoreRaw !== "") {
      payload.readiness_score = Number(scoreRaw);
    }

    try {
      var data = await postJson("/api/campaigns/simulate", payload);
      renderPlan(data);
      refreshScenarios(totalMinor, days, cacMinor, curr, primary);
    } catch (err) {
      byId("rolloverAlert").classList.remove("hidden");
      byId("rolloverAlert").textContent = "沙盘计算失败：" + String(err.message || err);
    }
  }

  function scheduleSimulate() {
    clearTimeout(debounceTimer);
    debounceTimer = setTimeout(simulateNow, 60);
  }

  async function buildExecutionPack() {
    var btn = byId("buildPackBtn");
    if (btn.dataset.pending === "1") return;
    btn.dataset.pending = "1";
    var notice = byId("packNotice");
    try {
      var dash = await (await fetch("/api/dashboard")).json();
      var planId = dash.workspace && dash.workspace.latest_plan_id;
      var supplied = Array.from(document.querySelectorAll(".ratioChk:checked")).map(function (el) { return el.value; });
      var res = await postJson("/api/native-execution-pack", {
        plan_id: planId,
        account_id: byId("packAccount").value.trim() || "act_demo_crossborder_01",
        preserve_post_id: byId("packPostId").value.trim(),
        creative_enhancement_lock: {
          allow_auto_crop: byId("lockCrop").checked,
          allow_text_generation: byId("lockText").checked,
          allow_music_overlay: byId("lockMusic").checked,
          allow_visual_touchups: byId("lockVisual").checked
        },
        required_aspect_ratios: ["1:1", "4:5", "9:16"],
        supplied_aspect_ratios: supplied
      });
      notice.className = "alert mt-10 " + (res.status === "READY_FOR_OPERATOR_EXECUTION" ? "alert-ok" : "alert-warn");
      notice.textContent =
        "已生成执行包 " + res.export_id + "（状态：" + res.status + "，含 " + (res.rows || []).length +
        " 条 PAUSED 实验臂，自动魔改锁已写入），已同步进入 Agent 审批箱 (/inbox)。";
      notice.classList.remove("hidden");
    } catch (err) {
      notice.className = "alert alert-bad mt-10";
      notice.textContent = "执行包生成失败：" + String(err.message || err);
      notice.classList.remove("hidden");
    } finally {
      delete btn.dataset.pending;
    }
  }

  async function exportProfitSignals() {
    var btn = byId("exportProfitBtn");
    if (btn.dataset.pending === "1") return;
    btn.dataset.pending = "1";
    var notice = byId("profitNotice");
    try {
      var res = await postJson("/api/export-profit-signals", {
        loss_order_policy: byId("lossPolicy").value,
        conversion_name: byId("convName").value.trim() || "Adovo_Verified_Gross_Profit"
      });
      latestGoogleCsv = res.google_offline_csv || "";
      notice.className = "alert alert-ok mt-10";
      notice.textContent =
        "已导出 " + res.exported_orders + " 笔成熟新客净毛利转化信号（" + res.export_id + "）：净回款 " +
        fmtMinor(res.total_net_cash_minor, res.currency) + " → 回传算法净毛利 " +
        fmtMinor(res.total_exported_profit_minor, res.currency) + "；已自动隔离未满 " +
        res.maturation_window_days + " 天观察期订单：" + ((res.excluded_maturing_orders || []).join(", ") || "无") + "。";
      notice.classList.remove("hidden");
      byId("dlProfitCsvBtn").classList.toggle("hidden", !latestGoogleCsv);
      byId("profitRawDetails").classList.remove("hidden");
      byId("profitRawPre").textContent = JSON.stringify({
        meta_capi_events: res.meta_capi_events,
        google_offline_csv: res.google_offline_csv
      }, null, 2);
    } catch (err) {
      notice.className = "alert alert-bad mt-10";
      notice.textContent = "导出失败：" + String(err.message || err);
      notice.classList.remove("hidden");
    } finally {
      delete btn.dataset.pending;
    }
  }

  function downloadGoogleCsv() {
    if (!latestGoogleCsv) return;
    var blob = new Blob([latestGoogleCsv], { type: "text/csv;charset=utf-8" });
    var a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = "adovo-google-profit-bidding.csv";
    a.click();
  }

  function init() {
    var qs = new URLSearchParams(window.location.search);
    if (qs.get("score") !== null && qs.get("score") !== "") {
      byId("scoreInput").value = qs.get("score");
    }
    if (qs.get("channel")) {
      var chSel = byId("primaryChannel");
      if (Array.from(chSel.options).some(function (o) { return o.value === qs.get("channel"); })) {
        chSel.value = qs.get("channel");
      }
    }
    if (qs.get("currency")) {
      var cSel = byId("currency");
      if (Array.from(cSel.options).some(function (o) { return o.value === qs.get("currency"); })) {
        cSel.value = qs.get("currency");
      }
    }

    byId("budgetRange").addEventListener("input", function () {
      byId("budgetMajor").value = byId("budgetRange").value;
      scheduleSimulate();
    });
    byId("budgetMajor").addEventListener("input", function () {
      var v = Math.max(100, Math.min(20000, Number(byId("budgetMajor").value) || 1500));
      byId("budgetRange").value = String(v);
      scheduleSimulate();
    });
    byId("cacRange").addEventListener("input", function () {
      byId("cacMajor").value = byId("cacRange").value;
      scheduleSimulate();
    });
    byId("cacMajor").addEventListener("input", function () {
      var v = Math.max(10, Math.min(300, Number(byId("cacMajor").value) || 50));
      byId("cacRange").value = String(v);
      scheduleSimulate();
    });

    document.querySelectorAll(".seg-btn").forEach(function (btn) {
      btn.addEventListener("click", function () {
        currentCurve = btn.dataset.curve;
        document.querySelectorAll(".seg-btn").forEach(function (b) {
          b.classList.toggle("active", b === btn);
        });
        simulateNow();
      });
    });

    byId("applySafeDaysBtn").addEventListener("click", function () {
      if (recommendedSafeDays && recommendedSafeDays <= 30) {
        byId("daysRange").value = String(recommendedSafeDays);
        simulateNow();
      }
    });

    ["objectiveSel", "primaryChannel", "currency", "daysRange", "secondaryChannel", "secShareRange", "scoreInput"]
      .forEach(function (id) {
        byId(id).addEventListener("input", scheduleSimulate);
        byId(id).addEventListener("change", scheduleSimulate);
      });

    byId("buildPackBtn").addEventListener("click", buildExecutionPack);
    byId("exportProfitBtn").addEventListener("click", exportProfitSignals);
    byId("dlProfitCsvBtn").addEventListener("click", downloadGoogleCsv);

    simulateNow();
  }

  document.addEventListener("DOMContentLoaded", init);
})();
