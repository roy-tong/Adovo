(function () {
  "use strict";

  var cachedInbox = null;
  var activeFilter = "all";

  function byId(id) { return document.getElementById(id); }
  function clearEl(el) { while (el && el.firstChild) el.removeChild(el.firstChild); }
  function makeEl(tag, cls, txt) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (txt !== undefined && txt !== null) n.textContent = String(txt);
    return n;
  }

  function fmtCurrency(minor, currency) {
    if (minor === null || minor === undefined) return "—";
    var sym = { USD: "$", CNY: "¥", EUR: "€", GBP: "£" }[currency] || (currency + " ");
    return sym + (Number(minor) / 100).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  }

  function buildChips(card) {
    var chips = makeEl("div", "chip-list");
    var why = card.why || {};
    var after = card.after || {};
    chips.appendChild(makeEl("span", "chip", "ID: " + card.artifact_id));
    chips.appendChild(makeEl("span", "chip", "类型: " + card.kind));
    if (why.pain_node_id) chips.appendChild(makeEl("span", "chip", "痛点正本: " + why.pain_node_id));
    if (why.verified_poas !== undefined && why.verified_poas !== null) {
      chips.appendChild(makeEl("span", "chip", "实收 POAS: " + why.verified_poas + "x"));
    }
    if (why.readback_verified) chips.appendChild(makeEl("span", "chip", "独立只读回读: PASS"));
    if (after.preserve_post_id) chips.appendChild(makeEl("span", "chip", "保留 Post ID: " + after.preserve_post_id));
    if (after.creative_enhancement_lock) {
      var lockedCount = Object.keys(after.creative_enhancement_lock).filter(function (k) {
        return after.creative_enhancement_lock[k] === false;
      }).length;
      chips.appendChild(makeEl("span", "chip", "防自动魔改锁: " + lockedCount + " 项已锁死"));
    }
    if (card.learning_lock_triggered) {
      chips.appendChild(makeEl("span", "chip", "触发 20% 学习期步幅警戒"));
    }
    return chips;
  }

  function renderCards(data) {
    var list = byId("inboxCards");
    clearEl(list);
    var allCards = data.cards || [];
    var filtered = allCards.filter(function (c) {
      if (activeFilter === "pending") return Boolean(c.needs_owner_action);
      if (activeFilter === "high") return c.risk_level === "HIGH";
      return true;
    });

    if (filtered.length === 0) {
      list.appendChild(makeEl("div", "card", "当前筛选条件下没有提案卡片。可前往「投放沙盘与工作台」生成带防魔改锁的执行包。"));
      return;
    }

    filtered.forEach(function (card) {
      var sec = makeEl("section", "card");
      var head = makeEl("div", "deep-head");
      head.appendChild(makeEl("h2", "", card.title));
      var pillRow = makeEl("div", "form-row");
      var riskCls = card.risk_level === "HIGH" ? "pill-bad" : (card.risk_level === "MEDIUM" ? "pill-warn" : "pill-ok");
      pillRow.appendChild(makeEl("span", "pill pill-neutral", String(card.channel || "").toUpperCase()));
      pillRow.appendChild(makeEl("span", "pill " + riskCls, card.risk_level + " · " + card.status));
      head.appendChild(pillRow);
      sec.appendChild(head);

      var before = card.before || {};
      var after = card.after || {};
      var diff = makeEl("div", "inbox-diff");

      var cBefore = makeEl("div", "inbox-cell");
      cBefore.appendChild(makeEl("span", "kpi-label", "BEFORE（变更前）"));
      cBefore.appendChild(makeEl("strong", "", before.daily_budget_display || before.status || "—"));
      cBefore.appendChild(makeEl("small", "", "状态: " + (before.status || "未上线")));

      var cArrow = makeEl("div", "inbox-arrow", "→");

      var cAfter = makeEl("div", "inbox-cell");
      cAfter.appendChild(makeEl("span", "kpi-label", "AFTER（建议日预算 / 状态）"));
      cAfter.appendChild(makeEl("strong", "", after.daily_budget_display || after.initial_status || "—"));
      var afterSub = "目标状态: " + (after.status || after.initial_status || "PAUSED");
      if (after.stop_loss_display && after.stop_loss_display !== "—") {
        afterSub += " · 止损线 " + after.stop_loss_display;
      } else if (after.arm_count) {
        afterSub += " · " + after.arm_count + " 条实验臂";
      }
      cAfter.appendChild(makeEl("small", "", afterSub));

      var cDelta = makeEl("div", "inbox-cell");
      cDelta.appendChild(makeEl("span", "kpi-label", "DELTA（净变动）"));
      var deltaMain = card.delta_display || "PAUSED Draft";
      if (card.delta_pct !== null && card.delta_pct !== undefined) {
        var sign = Number(card.delta_pct) > 0 ? "+" : "";
        deltaMain += " (" + sign + Number(card.delta_pct).toFixed(1) + "%)";
      }
      cDelta.appendChild(makeEl("strong", "", deltaMain));
      cDelta.appendChild(makeEl("small", "", card.needs_owner_action ? "需人工独立审批" : "已处置 / 只读记录"));

      diff.appendChild(cBefore);
      diff.appendChild(cArrow);
      diff.appendChild(cAfter);
      diff.appendChild(cDelta);
      sec.appendChild(diff);

      var whyText = (card.why && card.why.summary) ? card.why.summary : "基于实收净毛利与库存探针生成的确定性提案。";
      sec.appendChild(makeEl("p", "card-lead", "决策依据 (WHY)：" + whyText));
      sec.appendChild(buildChips(card));

      var reasons = card.risk_reasons || [];
      if (reasons.length > 0) {
        var rBox = makeEl("div", "alert " + (card.risk_level === "HIGH" ? "alert-bad" : "alert-warn"));
        rBox.appendChild(makeEl("div", "", "风控与护栏提示：" + reasons.join("；")));
        sec.appendChild(rBox);
      }

      var auth = card.authority_requirement || {};
      if (auth.next_command) {
        var cmdBar = makeEl("div", "cmd-bar");
        cmdBar.appendChild(makeEl("code", "", auth.next_command));
        var copyBtn = makeEl("button", "btn btn-pill", "复制独立审批 CLI");
        copyBtn.type = "button";
        copyBtn.addEventListener("click", function () {
          if (navigator.clipboard && navigator.clipboard.writeText) {
            navigator.clipboard.writeText(auth.next_command);
          }
          copyBtn.textContent = "已复制命令";
          setTimeout(function () { copyBtn.textContent = "复制独立审批 CLI"; }, 1800);
        });
        cmdBar.appendChild(copyBtn);
        sec.appendChild(cmdBar);
      }

      list.appendChild(sec);
    });
  }

  async function loadInbox() {
    var btn = byId("refreshInboxBtn");
    if (btn) btn.dataset.pending = "1";
    try {
      var resp = await fetch("/api/agent-inbox");
      var data = await resp.json();
      cachedInbox = data;

      var fp = String(data.inbox_fingerprint || "").slice(0, 16);
      byId("inboxGovernanceNote").textContent =
        (data.brand_name || "Adovo") + " · 指纹 " + fp + " · 独立 Ed25519 审批边界生效（Agent 零自签权限）";

      var summary = byId("inboxSummary");
      clearEl(summary);
      var vSummary = data.verified_summary || {};
      [
        { cls: "", label: "审批卡片总数", val: String(data.total_cards || 0), sub: "含暂存计划、POAS 调仓与原生执行包" },
        { cls: (data.pending_owner_actions || 0) > 0 ? "warn" : "ok", label: "待人工拍板", val: String(data.pending_owner_actions || 0), sub: "默认 PAUSED，未核签绝不消耗" },
        { cls: (data.high_risk_cards || 0) > 0 ? "bad" : "ok", label: "高风险提醒 (HIGH)", val: String(data.high_risk_cards || 0), sub: "断货熔断 / 超 20% 学习期锁" },
        { cls: "ok", label: "工作区实收 POAS / NC-CAC", val: (vSummary.verified_poas ? vSummary.verified_poas + "x" : "—"), sub: "NC-CAC: " + fmtCurrency(vSummary.verified_nc_cac_minor, data.currency || "USD") }
      ].forEach(function (item) {
        var box = makeEl("div", "kpi " + item.cls);
        box.appendChild(makeEl("div", "kpi-label", item.label));
        box.appendChild(makeEl("div", "kpi-val", item.val));
        box.appendChild(makeEl("div", "kpi-sub", item.sub));
        summary.appendChild(box);
      });

      renderCards(data);
    } finally {
      if (btn) delete btn.dataset.pending;
    }
  }

  function init() {
    document.querySelectorAll("[data-filter]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        activeFilter = btn.dataset.filter;
        document.querySelectorAll("[data-filter]").forEach(function (b) {
          b.classList.toggle("selected", b === btn);
        });
        if (cachedInbox) renderCards(cachedInbox);
      });
    });
    var refreshBtn = byId("refreshInboxBtn");
    if (refreshBtn) refreshBtn.addEventListener("click", loadInbox);
    loadInbox();
  }

  document.addEventListener("DOMContentLoaded", init);
})();
