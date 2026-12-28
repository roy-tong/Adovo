(function () {
  "use strict";

  var DEEP_TIMEOUT_MS = 2600;
  var SEEN_STORAGE_KEY = "adovo-audit-seen-v2";
  var state = {
    presets: [],
    templates: [],
    currentAudit: null,
    replayTimer: null,
    deepAbort: null,
    pendingAudit: false
  };

  function initMeter() {
    var host = byId("scoreSegs");
    if (!host) return;
    clearEl(host);
    for (var i = 0; i < 20; i++) {
      host.appendChild(makeEl("span", "score-seg"));
    }
  }

  function updateMeter(score) {
    var host = byId("scoreSegs");
    if (!host) return;
    var lit = Math.max(0, Math.min(20, Math.round(Number(score || 0) / 5)));
    var cls = score >= 75 ? "on-ok" : (score >= 50 ? "on-warn" : "on-bad");
    Array.from(host.children).forEach(function (seg, idx) {
      seg.className = "score-seg" + (idx < lit ? " " + cls : "");
    });
    var lbl = byId("meterLabel");
    if (lbl) lbl.textContent = "READINESS METER · " + Math.round(Number(score || 0)) + " / 100（放行线 75）";
  }

  function hasSeenRun(runKey) {
    try {
      var arr = JSON.parse(window.localStorage.getItem(SEEN_STORAGE_KEY) || "[]");
      return Array.isArray(arr) && arr.indexOf(runKey) !== -1;
    } catch (_e) {
      return false;
    }
  }

  function markRunSeen(runKey) {
    try {
      var arr = JSON.parse(window.localStorage.getItem(SEEN_STORAGE_KEY) || "[]");
      if (!Array.isArray(arr)) arr = [];
      if (arr.indexOf(runKey) === -1) {
        arr.push(runKey);
        window.localStorage.setItem(SEEN_STORAGE_KEY, JSON.stringify(arr.slice(-40)));
      }
    } catch (_e) {}
  }

  function byId(id) { return document.getElementById(id); }

  function clearEl(el) {
    while (el.firstChild) el.removeChild(el.firstChild);
  }

  function makeEl(tag, className, text) {
    var node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  async function postJson(url, body, signal) {
    var resp = await fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body || {}),
      signal: signal
    });
    var data = await resp.json();
    if (!resp.ok) throw new Error(data.error || ("HTTP " + resp.status));
    return data;
  }

  function renderPresetButtons() {
    var strip = byId("presetStrip");
    clearEl(strip);
    state.presets.forEach(function (preset) {
      var btn = makeEl("button", "preset-chip");
      btn.type = "button";
      btn.dataset.presetId = preset.preset_id;
      btn.appendChild(makeEl("strong", "", preset.title));
      btn.appendChild(makeEl("small", "", preset.tag + " · " + preset.brand_name));
      btn.addEventListener("click", function () {
        runAudit({ preset_id: preset.preset_id });
      });
      strip.appendChild(btn);
    });
  }

  function renderTemplateOptions() {
    var sel = byId("tplSelect");
    clearEl(sel);
    state.templates.forEach(function (tpl) {
      var opt = makeEl("option", "", tpl.label);
      opt.value = tpl.template_id;
      sel.appendChild(opt);
    });
    if (state.templates.length > 0) {
      applyTemplateToEditor(state.templates[0].template_id);
    }
  }

  function applyTemplateToEditor(templateId) {
    var tpl = state.templates.find(function (t) { return t.template_id === templateId; });
    if (!tpl) return;
    byId("tplSubject").value = tpl.subject;
    byId("tplBody").value = tpl.body;
    if (state.currentAudit) {
      refreshOutreachPreview(true);
    }
  }

  function highlightActivePreset(presetId) {
    var buttons = byId("presetStrip").querySelectorAll(".preset-chip");
    buttons.forEach(function (btn) {
      btn.classList.toggle("active", Boolean(presetId && btn.dataset.presetId === presetId));
    });
  }

  function renderKpis(report) {
    var grid = byId("kpiGrid");
    clearEl(grid);
    var scoreClass = report.score < 75 ? "bad" : (report.score < 90 ? "warn" : "ok");
    var cards = [
      {
        cls: scoreClass,
        label: "确定性就绪分",
        val: report.score + " / 100",
        sub: report.score < 75 ? "低于 75 警戒线 · 投放前警告" : "达到 ≥ 75 放行门槛"
      },
      {
        cls: report.counts.bad > 0 ? "bad" : "ok",
        label: "标红阻塞项 (BAD)",
        val: String(report.counts.bad),
        sub: "警告 " + report.counts.warn + " · 通过 " + report.counts.ok
      },
      {
        cls: "warn",
        label: "估算可止损浪费区间",
        val: report.estimated_waste_pct_band,
        sub: "规划估测区间（非平台承诺）"
      },
      {
        cls: "ok",
        label: "服务端确定性耗时",
        val: report.deterministic_ms + " ms",
        sub: "Verdict: " + report.verdict
      }
    ];
    cards.forEach(function (c) {
      var box = makeEl("div", "kpi " + c.cls);
      box.appendChild(makeEl("div", "kpi-label", c.label));
      box.appendChild(makeEl("div", "kpi-val", c.val));
      box.appendChild(makeEl("div", "kpi-sub", c.sub));
      grid.appendChild(box);
    });
  }

  function buildCheckDetailsNode(check) {
    var details = makeEl("details", "term-item");
    if (check.auto_expand || check.status === "bad") {
      details.open = true;
    }
    var summary = makeEl("summary");
    var left = makeEl("span");
    var tagCls = check.status === "ok" ? "tag-ok" : (check.status === "warn" ? "tag-warn" : "tag-bad");
    var tagTxt = check.status === "ok" ? " OK " : (check.status === "warn" ? "WARN" : "BAD ");
    left.appendChild(makeEl("span", "term-tag " + tagCls, tagTxt));
    left.appendChild(document.createTextNode(check.label + " — " + check.summary));

    var right = makeEl("span", "muted", check.points + "/" + check.weight + " pts · " + check.elapsed_ms + "ms");
    summary.appendChild(left);
    summary.appendChild(right);
    details.appendChild(summary);

    var body = makeEl("div", "term-detail" + (check.status === "bad" ? " bad-box" : ""));
    body.appendChild(makeEl("div", "", check.detail));
    body.appendChild(makeEl("div", "term-fix", "修复动作：" + check.fix_action));
    details.appendChild(body);
    return details;
  }

  function replayChecks(report, instant) {
    if (state.replayTimer) {
      clearInterval(state.replayTimer);
      state.replayTimer = null;
    }
    var rows = byId("terminalRows");
    clearEl(rows);
    byId("termMeta").textContent =
      "$ adovo audit --target " + report.brand_name + " (" + report.source_mode + ", " + report.deterministic_ms + "ms)";

    var checks = report.checks || [];
    var runKey = (report.preset_id || report.target_url || "audit") + ":" + report.score;
    var seenBefore = hasSeenRun(runKey);
    markRunSeen(runKey);
    var noteEl = byId("replayMemoryNote");
    var reducedMotion = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (instant || reducedMotion || seenBefore) {
      checks.forEach(function (chk) { rows.appendChild(buildCheckDetailsNode(chk)); });
      updateMeter(report.score);
      if (noteEl) noteEl.textContent = seenBefore && !instant ? "已读缓存秒开（可点右侧重播）" : "已展开全部确定性检查";
      return;
    }

    if (noteEl) noteEl.textContent = "终端逐行回放中（BAD 阻塞项自动展开）...";
    updateMeter(0);
    var idx = 0;
    var runningPts = 0;
    state.replayTimer = setInterval(function () {
      if (idx >= checks.length) {
        clearInterval(state.replayTimer);
        state.replayTimer = null;
        updateMeter(report.score);
        if (noteEl) noteEl.textContent = "逐行回放完成 · BAD 项已自动展开";
        return;
      }
      var chk = checks[idx];
      rows.appendChild(buildCheckDetailsNode(chk));
      runningPts += Number(chk.points || 0);
      updateMeter(runningPts);
      idx += 1;
    }, 85);
  }

  async function runDeepReviewRace(report) {
    if (state.deepAbort) {
      state.deepAbort.abort();
    }
    var controller = new AbortController();
    state.deepAbort = controller;

    var pill = byId("deepReviewPill");
    var body = byId("deepReviewBody");
    pill.className = "pill pill-neutral";
    pill.textContent = "竞速中 (上限 2.6s)...";
    body.textContent = "确定性分数已立即输出；正在后台并发拉取慢速定性评审...";

    var timeoutId = null;
    var timeoutPromise = new Promise(function (resolve) {
      timeoutId = setTimeout(function () {
        controller.abort();
        resolve({
          status: "client_timeout_fallback",
          verdict: "UNCHECKED",
          timed_out: true,
          elapsed_ms: DEEP_TIMEOUT_MS,
          headline: "超过 2.6s 竞速上限，前端主动熔断（不阻塞确定性分数）",
          notes: ["请优先按上方自动展开的 BAD 阻塞项修复；可随时点击右侧按钮重试。"]
        });
      }, DEEP_TIMEOUT_MS);
    });

    var fetchPromise = postJson("/api/audit/deep-review", {
      audit_id: report.audit_id,
      timeout_ms: DEEP_TIMEOUT_MS
    }, controller.signal).catch(function (err) {
      if (err && err.name === "AbortError") {
        return {
          status: "client_timeout_fallback",
          verdict: "UNCHECKED",
          timed_out: true,
          elapsed_ms: DEEP_TIMEOUT_MS,
          headline: "超过 2.6s 竞速上限，已降级为确定性结论",
          notes: ["慢速评审未在 2.6s 内返回，已安全跳过。"]
        };
      }
      return {
        status: "error_fallback",
        verdict: "UNCHECKED",
        timed_out: false,
        elapsed_ms: 0,
        headline: "异步评审不可用，已安全降级",
        notes: [String(err)]
      };
    });

    var res = await Promise.race([fetchPromise, timeoutPromise]);
    if (timeoutId) clearTimeout(timeoutId);

    pill.className = "pill " + (res.status === "completed" ? "pill-ok" : "pill-warn");
    pill.textContent = res.verdict + " · " + (res.elapsed_ms || 0) + "ms";
    clearEl(body);
    body.appendChild(makeEl("div", "", res.headline));
    var ul = makeEl("ul");
    (res.notes || []).forEach(function (note) {
      ul.appendChild(makeEl("li", "", note));
    });
    body.appendChild(ul);
  }

  async function refreshOutreachPreview(useTemplateDefaults) {
    if (!state.currentAudit) return;
    var payload = {
      audit_id: state.currentAudit.audit_id,
      template_id: byId("tplSelect").value || "cold_email_zh",
      prospect_name: byId("prospectName").value.trim() || "团队负责人",
      sender_name: byId("senderName").value.trim() || "Roy · OVO Lab",
      audit_url: byId("auditShareUrl").value.trim() || "https://roy-tong.github.io/ovo/adovo-audit/"
    };
    if (!useTemplateDefaults) {
      payload.custom_subject = byId("tplSubject").value;
      payload.custom_body = byId("tplBody").value;
    }
    try {
      var draft = await postJson("/api/audit/outreach", payload);
      byId("outreachSubjectPreview").textContent = "Subject: " + draft.rendered_subject;
      byId("outreachBodyPreview").textContent = draft.rendered_body;
      var guardPill = byId("outreachGuardPill");
      if (draft.guard_warnings && draft.guard_warnings.length > 0) {
        guardPill.className = "pill pill-warn";
        guardPill.textContent = "合规提示 · DRAFT ONLY";
        byId("outreachWarnings").textContent = "边界提示：" + draft.guard_warnings.join("；");
      } else {
        guardPill.className = "pill pill-ok";
        guardPill.textContent = "DRAFT ONLY · " + draft.char_count + " 字符";
        byId("outreachWarnings").textContent = "已绑定真实体检项；不会自动外发，请人工核对收件人后发送。";
      }
    } catch (err) {
      byId("outreachWarnings").textContent = "渲染失败：" + String(err);
    }
  }

  async function runAudit(params) {
    if (state.pendingAudit) return;
    state.pendingAudit = true;
    var submitBtn = document.querySelector("#urlAuditForm button[type='submit']");
    if (submitBtn) submitBtn.dataset.pending = "1";
    highlightActivePreset(params.preset_id || null);
    try {
      var report = await postJson("/api/audit/run", params);
      state.currentAudit = report;
      byId("resultSection").classList.remove("hidden");

      var banner = byId("launchBanner");
      banner.className = "alert " + (report.pre_launch_warning ? "alert-bad" : "alert-ok");
      byId("launchBannerText").textContent = report.launch_banner;
      byId("toSandboxLink").href =
        "/campaigns/new?score=" + encodeURIComponent(report.score) +
        "&channel=" + encodeURIComponent(report.channel) +
        "&currency=" + encodeURIComponent(report.currency);

      renderKpis(report);
      replayChecks(report, false);
      runDeepReviewRace(report);
      refreshOutreachPreview(false);
    } catch (err) {
      byId("resultSection").classList.remove("hidden");
      var banner = byId("launchBanner");
      banner.className = "alert alert-bad";
      byId("launchBannerText").textContent = "体检请求失败：" + String(err);
    } finally {
      state.pendingAudit = false;
      if (submitBtn) delete submitBtn.dataset.pending;
    }
  }

  async function init() {
    initMeter();
    var res = await fetch("/api/audit/presets");
    var data = await res.json();
    state.presets = data.presets || [];
    state.templates = data.outreach_templates || [];
    DEEP_TIMEOUT_MS = Number(data.deep_review_timeout_ms) || 2600;
    renderPresetButtons();
    renderTemplateOptions();

    byId("urlAuditForm").addEventListener("submit", function (ev) {
      ev.preventDefault();
      var urlVal = byId("targetUrl").value.trim();
      if (!urlVal) return;
      runAudit({
        url: urlVal,
        channel: byId("auditChannel").value,
        currency: byId("auditCurrency").value
      });
    });

    byId("skipReplayBtn").addEventListener("click", function () {
      if (state.currentAudit) replayChecks(state.currentAudit, true);
    });

    var replayBtn = byId("replayAnimBtn");
    if (replayBtn) {
      replayBtn.addEventListener("click", function () {
        if (!state.currentAudit) return;
        try { window.localStorage.removeItem(SEEN_STORAGE_KEY); } catch (_e) {}
        replayChecks(state.currentAudit, false);
      });
    }

    byId("retryDeepBtn").addEventListener("click", function () {
      if (state.currentAudit) runDeepReviewRace(state.currentAudit);
    });

    byId("tplSelect").addEventListener("change", function (ev) {
      applyTemplateToEditor(ev.target.value);
    });

    ["prospectName", "senderName", "auditShareUrl", "tplSubject", "tplBody"].forEach(function (id) {
      byId(id).addEventListener("input", function () {
        refreshOutreachPreview(false);
      });
    });

    byId("renderOutreachBtn").addEventListener("click", function () {
      refreshOutreachPreview(false);
    });

    byId("copyOutreachBtn").addEventListener("click", async function () {
      var txt = byId("outreachSubjectPreview").textContent + "\n\n" + byId("outreachBodyPreview").textContent;
      try {
        await navigator.clipboard.writeText(txt);
        byId("copyHint").textContent = "已复制外联草稿";
      } catch (_e) {
        byId("copyHint").textContent = "浏览器限制剪贴板，请手动选中右侧预览复制";
      }
      setTimeout(function () { byId("copyHint").textContent = ""; }, 2400);
    });

    // Zero-friction PLG: auto-run the iconic Shopify bleed preset on first load
    if (state.presets.length > 0) {
      runAudit({ preset_id: state.presets[0].preset_id });
    }
  }

  document.addEventListener("DOMContentLoaded", init);
})();
