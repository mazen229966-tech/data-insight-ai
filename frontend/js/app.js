/* ==========================================================================
   DATA INSIGHT AI — application shell (router + 4 pages + chat + reports)
   Vanilla JS, no build step, no external dependency.
   ========================================================================== */
(function () {
  const S = {
    lang: localStorage.getItem("dia.lang") || "ar",
    page: "dashboard",
    currency: "SAR",
    capabilities: { llm: false, stt: false },
    health: null,
    chat: [],          // {role:'user'|'bot', text?, response?, demo?}
    busy: false,
    reportsCache: null,
  };

  /* ------------------------------------------------------------------ i18n */
  function tr(key) {
    const dict = window.I18N[S.lang] || window.I18N.ar;
    return dict[key] !== undefined ? dict[key] : key;
  }
  function pick(obj, base) {
    if (!obj) return "";
    const primary = obj[`${base}_${S.lang}`];
    if (primary) return primary;
    return obj[base + "_" + (S.lang === "ar" ? "en" : "ar")] || "";
  }

  /* --------------------------------------------------------------- helpers */
  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

  function esc(str) {
    return String(str === null || str === undefined ? "" : str)
      .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
  }
  function curLabel() {
    if (S.currency === "SAR") return S.lang === "ar" ? "ر.س" : "SAR";
    return S.currency;
  }
  function nfmt(v, digits = 0) {
    if (v === null || v === undefined || isNaN(v)) return "—";
    return Number(v).toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits });
  }
  function money(v) { return `${nfmt(v)} ${curLabel()}`; }
  function compact(v) {
    const n = Number(v) || 0, a = Math.abs(n);
    if (a >= 1e6) return (n / 1e6).toFixed(1) + "M";
    if (a >= 1e3) return (n / 1e3).toFixed(0) + "k";
    return nfmt(n);
  }
  function pctBadge(v) {
    if (v === null || v === undefined || isNaN(v)) return `<span class="delta flat">—</span>`;
    const cls = v > 0.05 ? "up" : v < -0.05 ? "down" : "flat";
    const arrow = v > 0.05 ? "▲" : v < -0.05 ? "▼" : "•";
    return `<span class="delta ${cls}">${arrow} ${Math.abs(Number(v)).toFixed(1)}%</span>`;
  }
  function monthLabel(month) {
    const AR = ["يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو", "يوليو", "أغسطس", "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر"];
    const EN = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
    if (!month) return "";
    const y = String(month).slice(0, 4), m = parseInt(String(month).slice(5, 7), 10);
    return S.lang === "ar" ? `${AR[m - 1] || month} ${y}` : `${EN[m - 1] || month} ${y}`;
  }
  function dateLabel(value) {
    if (!value) return "";
    const d = new Date(String(value).replace(" ", "T"));
    if (isNaN(d.getTime())) return String(value);
    const text = d.toLocaleString(S.lang === "ar" ? "ar-EG-u-nu-latn" : "en-GB", {
      day: "2-digit", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit",
    });
    return text.replace(/\s*[مه]\s*$/, "").replace(/،/g, " ·");
  }

  function toast(message, kind = "") {
    const wrap = $("#toastWrap");
    const el = document.createElement("div");
    el.className = "toast " + kind;
    el.textContent = message;
    wrap.appendChild(el);
    setTimeout(() => { el.style.opacity = "0"; el.style.transform = "translateY(8px)"; }, 3600);
    setTimeout(() => el.remove(), 4100);
  }

  function skeletonDashboard() {
    return `<div class="kpi-grid">${'<div class="skeleton sk-kpi"></div>'.repeat(4)}</div>
            <div style="height:16px"></div>
            <div class="chart-grid"><div class="skeleton sk-chart"></div><div class="skeleton sk-chart"></div></div>`;
  }

  /* ---------------------------------------------------------------- router */
  const PAGES = {
    dashboard: { title: "page.dashboard.title", sub: "page.dashboard.sub", render: renderDashboard },
    analyst: { title: "page.analyst.title", sub: "page.analyst.sub", render: renderAnalyst },
    reports: { title: "page.reports.title", sub: "page.reports.sub", render: renderReports },
    data: { title: "page.data.title", sub: "page.data.sub", render: renderData },
  };

  function navigate(page, opts = {}) {
    if (!PAGES[page]) page = "dashboard";
    S.page = page;
    if (!opts.keepHash) window.location.hash = "#/" + page;
    $$(".nav-item").forEach((b) => b.classList.toggle("active", b.dataset.page === page));
    $("#pageTitle").textContent = tr(PAGES[page].title);
    $("#pageSubtitle").textContent = tr(PAGES[page].sub);
    $("#sidebar").classList.remove("open");
    $("#scrim").classList.remove("show");
    PAGES[page].render($("#content"));
  }

  /* ======================================================================
     PAGE 1 — DASHBOARD
     ====================================================================== */
  async function renderDashboard(root) {
    root.innerHTML = skeletonDashboard();
    let data;
    try {
      data = await API.dashboard();
    } catch (e) {
      root.innerHTML = errorState(e);
      return;
    }
    if (!data || data.empty) {
      root.innerHTML = `<div class="card"><div class="empty-state">
        <svg viewBox="0 0 24 24"><path d="M12 2a10 10 0 1 0 0 20 10 10 0 0 0 0-20Zm1 15h-2v-2h2v2Zm0-4h-2V7h2v6Z"/></svg>
        <div>${tr("common.error")}</div><div style="margin-top:10px"><button class="ghost-btn" onclick="location.reload()">${tr("common.retry")}</button></div>
      </div></div>`;
      return;
    }

    const k = data.kpis;
    const series = data.series || [];
    const sparkVals = series.slice(-7).map((r) => r.revenue);

    const kpis = [
      { label: tr("kpi.total_sales"), value: money(k.total_sales), icon: "M3 17h4V9H3v8Zm6 0h4V5H9v12Zm6 0h4v-6h-4v6Z", delta: k.growth_pct, spark: sparkVals, color: "#7c5cff" },
      { label: tr("kpi.orders"), value: nfmt(k.total_orders), icon: "M7 4h10l1 3h3v2h-2l-2 9H8L6 9H4V7h3l-.9-3H7Z", delta: null, spark: series.slice(-7).map((r) => r.orders), color: "#22d3ee" },
      { label: tr("kpi.aov"), value: money(k.avg_order_value), icon: "M12 2a10 10 0 1 0 0 20 10 10 0 0 0 0-20Zm1 15h-2v-1.2a3 3 0 0 1-2.4-2.3l1.9-.5c.2.7.7 1.1 1.5 1.1.7 0 1.1-.3 1.1-.8 0-.5-.4-.7-1.5-1-1.5-.4-2.7-1-2.7-2.6 0-1.2.9-2.1 2.1-2.4V6h2v1.2c1.2.2 2 1 2.2 2.1l-1.8.6c-.2-.6-.6-.9-1.3-.9-.6 0-1 .3-1 .7 0 .5.4.7 1.6 1 1.5.4 2.6 1 2.6 2.6 0 1.3-.9 2.2-2.3 2.5V17Z", delta: k.growth_pct, spark: series.slice(-7).map((r) => (r.orders ? r.revenue / r.orders : 0)), color: "#34d399" },
      { label: tr("kpi.growth"), value: (k.growth_pct > 0 ? "+" : "") + nfmt(k.growth_pct, 1) + "%", icon: "M4 18l6-6 4 4 6-8v6h2V4h-8v2h4.6L14 13.2 10 9 3.4 15.6 4 18Z", delta: null, spark: sparkVals, color: "#fbbf24", raw: true },
    ];

    root.innerHTML = `
      ${API.isOnline() ? "" : offlineBanner()}
      <div class="kpi-grid">
        ${kpis.map((kpi, i) => `
          <div class="kpi" style="animation:rise .4s ${i * 60}ms both">
            <div class="kpi-top">
              <span class="kpi-label">${esc(kpi.label)}</span>
              <span class="kpi-icon" style="background:${kpi.color}22;color:${kpi.color};border-color:${kpi.color}44">
                <svg viewBox="0 0 24 24"><path d="${kpi.icon}"/></svg>
              </span>
            </div>
            <div class="kpi-value"><bdi>${esc(kpi.value)}</bdi></div>
            <div class="kpi-foot">
              ${kpi.delta !== null && kpi.delta !== undefined ? pctBadge(kpi.delta) : `<span class="badge grey">${esc(monthLabel(data.current_month))}</span>`}
              <span>${kpi.delta !== null && kpi.delta !== undefined ? tr("kpi.vs_prev") : ""}</span>
            </div>
            <div class="spark" id="spark${i}"></div>
          </div>`).join("")}
      </div>

      <div class="section-title"><h2>${tr("chart.sales_performance")}</h2><span class="line"></span>
        <span class="badge grey">${tr("chart.last12")}</span></div>

      <div class="chart-grid">
        <div class="card hoverable">
          <div class="card-head"><h3>${tr("chart.sales_performance")}</h3>
            <span class="sub">${esc(monthLabel(data.current_month))}</span></div>
          <div class="chart-box" id="salesChart"></div>
        </div>
        <div class="card hoverable">
          <div class="card-head"><h3>${tr("chart.by_product")}</h3></div>
          <div class="chart-box" id="productChart"></div>
        </div>
      </div>

      <div class="section-title"><h2>${tr("chart.by_region")}</h2><span class="line"></span></div>
      <div class="card hoverable">
        <div class="chart-box" id="regionChart"></div>
      </div>

      <div class="section-title"><h2>${tr("recent.title")}</h2><span class="line"></span>
        <button class="mini-btn" id="seeAllReports">${tr("recent.view_all")}</button></div>
      <div id="recentList"></div>
    `;

    kpis.forEach((kpi, i) => {
      const box = $("#spark" + i, root);
      if (box) DIACharts.sparkline(box, kpi.spark, { color: kpi.color, height: 34 });
    });

    // line chart: monthly revenue
    DIACharts.line($("#salesChart", root), {
      categories: series.map((r) => ({ ar: monthLabel(r.month), en: monthLabel(r.month) })),
      series: [{ name_ar: "الإيرادات", name_en: "Revenue", data: series.map((r) => r.revenue) }],
      value_format: "currency",
    }, { lang: S.lang, currency: S.currency });

    // donut: product share
    const products = (data.products || []).slice(0, 8);
    if (products.length) {
      DIACharts.donut($("#productChart", root), {
        categories: products.map((p) => ({ ar: p.name_ar, en: p.name_en })),
        series: [{ name_ar: "الإيرادات", name_en: "Revenue", data: products.map((p) => p.revenue) }],
        value_format: "currency",
      }, { lang: S.lang, currency: S.currency, height: 250 });
    }

    // bar: regions
    if ((data.regions || []).length) {
      DIACharts.bar($("#regionChart", root), {
        categories: data.regions.map((r) => ({ ar: r.name_ar, en: r.name_en })),
        series: [{ name_ar: monthLabel(data.current_month), name_en: monthLabel(data.current_month), data: data.regions.map((r) => r.revenue) }],
        value_format: "currency",
      }, { lang: S.lang, currency: S.currency, height: 230 });
    }

    // recent analyses
    const recent = data.recent_reports || [];
    const list = $("#recentList", root);
    if (!recent.length) {
      list.innerHTML = `<div class="card"><div class="empty-state">${tr("recent.empty")}</div></div>`;
    } else {
      list.innerHTML = `<div class="reports-grid">${recent.map(reportCard).join("")}</div>`;
      bindReportCards(list);
    }
    $("#seeAllReports", root).addEventListener("click", () => navigate("reports"));
  }

  function offlineBanner() {
    return `<div class="card" style="border-color:rgba(251,191,36,.35);background:rgba(251,191,36,.07);margin-bottom:16px;padding:13px 16px">
      <div style="display:flex;gap:10px;align-items:center;font-size:12.5px;color:#fcd34d">
        <svg viewBox="0 0 24 24" width="17" height="17" fill="currentColor"><path d="M12 2 1 21h22L12 2Zm1 14h-2v2h2v-2Zm0-6h-2v4h2v-4Z"/></svg>
        ${tr("common.offline_banner")}
      </div></div>`;
  }

  function errorState(e) {
    const msg = (e && e.payload && (e.payload.message_en || e.payload.message_ar)) || (e && e.message) || tr("err.generic");
    return `<div class="card"><div class="empty-state">
      <svg viewBox="0 0 24 24"><path d="M12 2a10 10 0 1 0 0 20 10 10 0 0 0 0-20Zm1 15h-2v-2h2v2Zm0-4h-2V7h2v6Z"/></svg>
      <div>${esc(msg)}</div>
      <div style="margin-top:12px"><button class="ghost-btn" id="retryBtn">${tr("common.retry")}</button></div>
    </div></div>`;
  }

  /* ======================================================================
     PAGE 2 — AI ANALYST
     ====================================================================== */
  function renderAnalyst(root) {
    const examples = (window.EXAMPLE_QUESTIONS && window.EXAMPLE_QUESTIONS[S.lang]) || [];
    root.innerHTML = `
      ${API.isOnline() === false ? offlineBanner() : ""}
      <div class="analyst-wrap">
        <div class="card chat-card">
          <div class="chat-scroll" id="chatScroll">
            <div class="chat-empty" id="chatEmpty">
              <div class="orb">
                <svg viewBox="0 0 48 48" width="34" height="34">
                  <path d="M24 8l3.4 8.2L36 19.6l-8.6 3.4L24 31.2l-3.4-8.2L12 19.6l8.6-3.4L24 8Z" fill="rgba(196,181,253,.95)"/>
                  <circle cx="33" cy="33" r="3" fill="#22d3ee"/>
                </svg>
              </div>
              <h3>${tr("analyst.title")}</h3>
              <p>${tr("analyst.desc")}</p>
            </div>
          </div>
          <div class="composer">
            <div class="row">
              <textarea id="questionInput" rows="1" placeholder="${esc(tr("analyst.placeholder"))}"></textarea>
              <button class="send-btn" id="sendBtn">
                <svg viewBox="0 0 24 24"><path d="M2 21l21-9L2 3v7l15 2-15 2v7Z"/></svg>
                <span>${tr("analyst.send")}</span>
              </button>
            </div>
            <div class="tools">
              <button class="icon-action" id="micBtn">
                <svg viewBox="0 0 24 24"><path d="M12 15a3 3 0 0 0 3-3V6a3 3 0 0 0-6 0v6a3 3 0 0 0 3 3Zm5-3a5 5 0 0 1-10 0H5a7 7 0 0 0 6 6.9V22h2v-3.1A7 7 0 0 0 19 12h-2Z"/></svg>
                <span>${tr("analyst.record")}</span>
              </button>
              <button class="icon-action" id="uploadBtn">
                <svg viewBox="0 0 24 24"><path d="M12 3l5 5h-3v6h-4V8H7l5-5Zm-7 14h14v3H5v-3Z"/></svg>
                <span>${tr("analyst.upload")}</span>
              </button>
              <input type="file" id="audioInput" accept="audio/*" hidden />
              <span class="badge grey" style="margin-inline-start:auto">n8n · PostgreSQL · Gemini</span>
            </div>
          </div>
        </div>

        <div class="side-hints">
          <div class="hint-card">
            <h4>${tr("analyst.examples")}</h4>
            <div id="exampleChips">
              ${examples.map((q) => `<button class="chip" data-q="${esc(q)}">${esc(q)}</button>`).join("")}
            </div>
          </div>
          <div class="hint-card">
            <h4>${tr("analyst.how")}</h4>
            <ol style="margin:0;padding-inline-start:18px;font-size:12px;color:var(--text-dim);line-height:1.9">
              <li>${tr("analyst.how.1")}</li>
              <li>${tr("analyst.how.2")}</li>
              <li>${tr("analyst.how.3")}</li>
              <li>${tr("analyst.how.4")}</li>
            </ol>
          </div>
        </div>
      </div>
    `;

    const input = $("#questionInput", root);
    const scroll = $("#chatScroll", root);

    // restore previous conversation (kept in memory during the session)
    if (S.chat.length) {
      $("#chatEmpty", root) && $("#chatEmpty", root).remove();
      S.chat.forEach((m) => {
        if (m.role === "user") appendUserBubble(scroll, m.text);
        else appendBotBubble(scroll, m.response, m.demo);
      });
      scroll.scrollTop = scroll.scrollHeight;
    }

    input.addEventListener("input", () => {
      input.style.height = "auto";
      input.style.height = Math.min(input.scrollHeight, 150) + "px";
    });
    input.addEventListener("keydown", (e) => {
      if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); submit(); }
    });
    $("#sendBtn", root).addEventListener("click", submit);
    $$("#exampleChips .chip", root).forEach((chip) => {
      chip.addEventListener("click", () => {
        input.value = chip.dataset.q;
        input.focus();
        submit();
      });
    });
    $("#uploadBtn", root).addEventListener("click", () => $("#audioInput", root).click());
    $("#audioInput", root).addEventListener("change", (e) => {
      const file = e.target.files[0];
      if (file) handleAudio(file);
      e.target.value = "";
    });
    $("#micBtn", root).addEventListener("click", toggleRecording);

    async function submit() {
      const question = input.value.trim();
      if (!question || S.busy) return;
      input.value = "";
      input.style.height = "auto";
      const empty = $("#chatEmpty", root);
      if (empty) empty.remove();

      appendUserBubble(scroll, question);
      S.chat.push({ role: "user", text: question });
      S.busy = true;
      $("#sendBtn", root).disabled = true;

      const pending = appendThinking(scroll);
      scroll.scrollTop = scroll.scrollHeight;

      try {
        const response = await API.ask(question, S.lang);
        pending.remove();
        if (response.status === "error") {
          const msg = pick(response.error, "message");
          appendBotBubble(scroll, { status: "error", answer: { short_ar: msg, short_en: msg }, error: response.error }, false);
          S.chat.push({ role: "bot", response });
        } else {
          const demo = !!response.demo;
          appendBotBubble(scroll, response, demo);
          S.chat.push({ role: "bot", response, demo });
          if (response.report_id) toast(`${tr("result.report_saved")} ${response.report_id}`, "ok");
        }
      } catch (e) {
        pending.remove();
        const msg = (e && e.payload && (e.payload.message_en || e.payload.message_ar)) || tr("err.generic");
        appendBotBubble(scroll, { status: "error", answer: { short_ar: msg, short_en: msg } }, false);
        toast(msg, "err");
      } finally {
        S.busy = false;
        $("#sendBtn", root).disabled = false;
        scroll.scrollTop = scroll.scrollHeight;
      }
    }

    /* ------------------------------------------------------- voice capture */
    let recorder = null, chunks = [], recording = false;
    async function toggleRecording() {
      const btn = $("#micBtn", root);
      if (recording && recorder) {
        recorder.stop();
        return;
      }
      if (!navigator.mediaDevices || !window.MediaRecorder) {
        toast(tr("voice.unsupported"), "err");
        return;
      }
      if (S.capabilities && S.capabilities.stt === false) {
        toast(tr("voice.no_key"), "err");
      }
      try {
        const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
        recorder = new MediaRecorder(stream, { mimeType: pickMime() });
        chunks = [];
        recorder.ondataavailable = (ev) => ev.data && ev.data.size && chunks.push(ev.data);
        recorder.onstop = async () => {
          recording = false;
          btn.classList.remove("recording");
          btn.querySelector("span").textContent = tr("analyst.record");
          stream.getTracks().forEach((tk) => tk.stop());
          const blob = new Blob(chunks, { type: recorder.mimeType || "audio/webm" });
          const file = new File([blob], "recording.webm", { type: blob.type });
          await handleAudio(file);
        };
        recorder.start();
        recording = true;
        btn.classList.add("recording");
        btn.querySelector("span").textContent = tr("analyst.recording");
      } catch (err) {
        toast(tr("voice.unsupported"), "err");
      }
    }
    function pickMime() {
      const options = ["audio/webm;codecs=opus", "audio/webm", "audio/mp4", "audio/ogg"];
      for (const o of options) if (window.MediaRecorder.isTypeSupported && MediaRecorder.isTypeSupported(o)) return o;
      return "";
    }
    async function handleAudio(file) {
      if (S.busy) return;
      S.busy = true;
      $("#sendBtn", root).disabled = true;
      const empty = $("#chatEmpty", root);
      if (empty) empty.remove();
      const pending = appendThinking(scroll, tr("analyst.transcribing"));
      scroll.scrollTop = scroll.scrollHeight;
      try {
        const result = await API.transcribe(file, S.lang);
        pending.remove();
        toast(tr("voice.done"), "ok");
        input.value = result.text;
        S.busy = false;
        $("#sendBtn", root).disabled = false;
        await submit();
      } catch (e) {
        pending.remove();
        const msg = (e && e.payload && (e.payload.message_en || e.payload.message_ar)) || tr("voice.no_key");
        toast(msg, "err");
        S.busy = false;
        $("#sendBtn", root).disabled = false;
      }
    }
  }

  function appendUserBubble(scroll, text) {
    const el = document.createElement("div");
    el.className = "bubble user";
    el.innerHTML = `<div class="who">${tr("analyst.you").slice(0, 2)}</div>
      <div class="body"><div class="text">${esc(text)}</div></div>`;
    scroll.appendChild(el);
  }

  function appendThinking(scroll, label) {
    const steps = ["step.orchestrator", "step.data_query", "step.analysis", "step.reporting"];
    const el = document.createElement("div");
    el.className = "bubble bot";
    el.innerHTML = `<div class="who">AI</div>
      <div class="body"><div class="text">
        <div style="margin-bottom:10px;font-size:12.5px;color:var(--text-dim)">${esc(label || tr("common.loading"))}</div>
        <div class="pipeline">
          ${steps.map((s, i) => `<div class="step ${i === 0 ? "active" : ""}" data-step="${i}"><span class="bullet"></span><span>${tr(s)}</span></div>`).join("")}
        </div>
      </div></div>`;
    scroll.appendChild(el);
    let current = 0;
    const timer = setInterval(() => {
      const nodes = $$(".pipeline .step", el);
      if (!nodes.length) return clearInterval(timer);
      nodes.forEach((n, i) => {
        n.classList.toggle("done", i < current);
        n.classList.toggle("active", i === current);
      });
      current = Math.min(current + 1, nodes.length);
      if (current >= nodes.length) {
        nodes.forEach((n) => { n.classList.remove("active"); n.classList.add("done"); });
      }
    }, 900);
    el.__stop = () => clearInterval(timer);
    const originalRemove = el.remove.bind(el);
    el.remove = () => { clearInterval(timer); originalRemove(); };
    return el;
  }

  function appendBotBubble(scroll, response, demo) {
    const el = document.createElement("div");
    el.className = "bubble bot";
    el.innerHTML = `<div class="who">AI</div><div class="body"></div>`;
    const body = el.querySelector(".body");
    if (response.status === "error") {
      body.innerHTML = `<div class="text" style="border-color:rgba(251,113,133,.4);background:rgba(251,113,133,.08)">
        ${esc(pick(response.answer || {}, "short") || tr("err.generic"))}</div>`;
    } else {
      body.appendChild(buildResult(response, { compact: true, demo }));
    }
    scroll.appendChild(el);
    return el;
  }

  /* ======================================================================
     RESULT RENDERER (shared by the analyst chat and the report modal)
     ====================================================================== */
  function buildResult(response, opts = {}) {
    const wrap = document.createElement("div");
    wrap.className = "result";
    const lang = response.language || S.lang;
    const ds = response.data_source || {};
    const exec = response.execution || {};

    const kpis = (response.key_metrics || []).map((m) => {
      const label = m[`label_${S.lang}`] || m.label_en || m.label_ar;
      let value = m.value;
      let text;
      if (m.format === "currency") text = money(value);
      else if (m.format === "currency_signed") text = (value > 0 ? "+" : "") + money(value);
      else if (m.format === "percent") text = nfmt(value, 1) + "%";
      else text = nfmt(value);
      return `<div class="kv"><div class="k">${esc(label)}</div><div class="v"><bdi>${esc(text)}</bdi> ${m.delta_pct !== null && m.delta_pct !== undefined ? pctBadge(m.delta_pct) : ""}</div></div>`;
    }).join("");

    const findings = (response.findings || []).map((f) =>
      `<div class="finding ${f.severity}">
        <span class="mark"></span>
        <div class="fx"><span class="tag">${esc(pick(f, "title"))}</span>${esc(pick(f, "detail"))}</div>
      </div>`).join("");

    const recs = (response.recommendations || []).map((r, i) =>
      `<li><span class="num">${i + 1}</span><span>${esc(r[S.lang] || r.en || r.ar || "")}</span></li>`).join("");

    const table = response.table && response.table.rows && response.table.rows.length
      ? renderTable(response.table) : "";

    const warnings = (response.warnings || []).map((w) => w[S.lang] || w.en || w.ar || "").filter(Boolean);

    const queries = (ds.queries || []).slice(0, 5);

    wrap.innerHTML = `
      ${opts.demo ? offlineBanner() : ""}
      <div class="result-head">
        <div class="titles">
          <h3>${esc(pick(response.answer || {}, "title") || tr("modal.report"))}</h3>
          <div class="q">${esc(response.question || "")}${response.report_id !== undefined ? ` · ${tr("result.showing")} ${response.report_id}` : ""}</div>
        </div>
        <div class="result-actions">
          ${response.report_id !== undefined ? `<a class="mini-btn" href="${API.csvUrl(response.report_id)}" download>
            <svg viewBox="0 0 24 24"><path d="M12 16l-5-5h3V4h4v7h3l-5 5Zm-7 4h14v-2H5v2Z"/></svg><span>${tr("result.csv")}</span></a>` : ""}
          <button class="mini-btn" data-print><svg viewBox="0 0 24 24"><path d="M7 3h10v4H7V3Zm-2 6h14a2 2 0 0 1 2 2v6h-4v4H7v-4H3v-6a2 2 0 0 1 2-2Zm4 6h6v4H9v-4Z"/></svg><span>${tr("result.pdf")}</span></button>
          <button class="mini-btn" data-copy><svg viewBox="0 0 24 24"><path d="M8 2h9l5 5v13a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2Zm-4 4h2v14h11v2H4a2 2 0 0 1-2-2V6Z"/></svg><span>${tr("result.copy")}</span></button>
        </div>
      </div>

      <div class="short-answer">
        <span class="label">✦ ${tr("result.short_answer")}</span>
        <div>${esc(pick(response.answer || {}, "short"))}</div>
      </div>

      ${kpis ? `<div class="kv">${kpis}</div>` : ""}

      ${(response.charts || []).length ? `<div class="section-title" style="margin:18px 0 10px"><h2>${tr("result.charts")}</h2><span class="line"></span></div>
        <div class="chart-grid ${(response.charts || []).length > 2 ? "three" : ""}">
          ${(response.charts || []).map((c, i) => `
            <div class="card" style="padding:15px">
              <div class="card-head"><h3>${esc(pick(c, "title"))}</h3></div>
              <div class="chart-box" data-chart="${i}"></div>
            </div>`).join("")}
        </div>` : ""}

      ${pick(response.answer || {}, "summary") ? `<div class="card" style="padding:16px">
        <div class="card-head"><h3>${tr("result.explanation")}</h3>
          <span class="sub">${esc((response.answer || {}).narrative_source === "gemini" ? "Gemini" : (S.lang === "ar" ? "قالب مبني على الأرقام" : "number-grounded template"))}</span></div>
        <p class="summary-text">${esc(pick(response.answer || {}, "summary"))}</p>
      </div>` : ""}

      ${findings ? `<div class="card" style="padding:16px">
        <div class="card-head"><h3>${tr("result.findings")}</h3></div>
        <div class="findings">${findings}</div></div>` : ""}

      ${recs ? `<div class="card" style="padding:16px">
        <div class="card-head"><h3>${tr("result.recommendations")}</h3></div>
        <ul class="rec-list">${recs}</ul></div>` : ""}

      ${table ? `<div class="card" style="padding:16px">
        <div class="card-head"><h3>${tr("result.table")}</h3></div>${table}</div>` : ""}

      ${warnings.length ? `<div class="card" style="padding:14px 16px;border-color:rgba(251,191,36,.3);background:rgba(251,191,36,.06)">
        ${warnings.map((w) => `<div style="font-size:12.3px;color:#fcd34d">⚠ ${esc(w)}</div>`).join("")}</div>` : ""}

      <details class="disclose">
        <summary>🔍 ${tr("result.how")}</summary>
        <div class="body">
          <div class="kv">
            <div><div class="k">${tr("result.intent")}</div><div class="v">${esc((response.intent || {}).name || "—")}</div></div>
            <div><div class="k">${tr("result.confidence")}</div><div class="v">${nfmt(((response.intent || {}).confidence || 0) * 100, 0)}%</div></div>
            <div><div class="k">${tr("result.mode")}</div><div class="v">${esc((response.intent || {}).method || "—")}</div></div>
            <div><div class="k">${tr("result.source")}</div><div class="v">${esc(ds.database || "—")} · ${nfmt(ds.rows_scanned || 0)} ${tr("result.rows")}</div></div>
            <div><div class="k">${tr("result.generated_by")}</div><div class="v">${esc(ds.sql_generated_by || "—")}</div></div>
            <div><div class="k">${tr("result.duration")}</div><div class="v">${nfmt(exec.duration_ms || 0)} ms</div></div>
          </div>
          ${queries.map((q) => `<div>
            <div style="font-size:11px;color:var(--text-mute);margin-bottom:5px">${esc(q.label)} · ${q.rows} ${tr("result.rows")} · ${q.duration_ms} ms ${q.ok ? "" : "⚠"}</div>
            <pre class="sql">${esc(q.sql)}</pre></div>`).join("")}
          ${(exec.agents || []).length ? `<div style="font-size:11.5px;color:var(--text-mute)">
            ${exec.agents.map((a) => `${esc(a.agent)}: ${a.status} (${a.duration_ms}ms)`).join(" → ")}
          </div>` : ""}
        </div>
      </details>
    `;

    // charts
    requestAnimationFrame(() => {
      (response.charts || []).forEach((c, i) => {
        const box = wrap.querySelector(`[data-chart="${i}"]`);
        if (!box) return;
        const cOpts = { lang: S.lang, currency: ds.currency || S.currency, height: opts.compact ? 220 : 260 };
        if (c.type === "line") DIACharts.line(box, c, cOpts);
        else if (c.type === "bar") DIACharts.bar(box, c, cOpts);
        else if (c.type === "donut") DIACharts.donut(box, c, cOpts);
      });
    });

    // actions
    wrap.querySelectorAll("[data-print]").forEach((b) => b.addEventListener("click", () => window.print()));
    wrap.querySelectorAll("[data-copy]").forEach((b) => b.addEventListener("click", async () => {
      const text = [
        response.question,
        "",
        pick(response.answer || {}, "short"),
        "",
        pick(response.answer || {}, "summary"),
      ].join("\n");
      try { await navigator.clipboard.writeText(text); toast(tr("result.copied"), "ok"); }
      catch (_) { toast(tr("err.generic"), "err"); }
    }));

    return wrap;
  }

  function renderTable(table) {
    const cols = table.columns || [];
    const rows = table.rows || [];
    const head = cols.map((c) => `<th>${esc(c[`${S.lang}`] || c.en || c.key)}</th>`).join("");
    const body = rows.map((r) => `<tr>${cols.map((c) => {
      const v = r[c.key];
      if (c.format === "currency") return `<td class="num"><bdi>${nfmt(v)}</bdi></td>`;
      if (c.format === "currency_signed") return `<td class="num ${v > 0 ? "pos" : v < 0 ? "neg" : ""}"><bdi>${v > 0 ? "+" : ""}${nfmt(v)}</bdi></td>`;
      if (c.format === "percent") return `<td class="num ${v > 0 ? "pos" : v < 0 ? "neg" : ""}"><bdi>${v === null ? "—" : nfmt(v, 1) + "%"}</bdi></td>`;
      if (c.format === "integer") return `<td class="num"><bdi>${nfmt(v)}</bdi></td>`;
      const text = (c.key.startsWith("name") && S.lang === "en") ? (r.name_en || v) : v;
      return `<td>${esc(text)}</td>`;
    }).join("")}</tr>`).join("");
    return `<div class="table-wrap"><table class="data"><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table></div>`;
  }

  /* ======================================================================
     PAGE 3 — REPORTS
     ====================================================================== */
  function reportCard(r) {
    return `<div class="report-card" data-report="${r.id}">
      <div class="rc-top">
        <span class="badge">${esc(r.intent || "—")}</span>
        <span class="badge grey">#${r.id}</span>
      </div>
      <div class="q">${esc(r.question || "")}</div>
      <div class="rc-foot"><span>${esc(dateLabel(r.created_at))}</span><span>${tr("reports.open")} →</span></div>
    </div>`;
  }
  function bindReportCards(root) {
    $$("[data-report]", root).forEach((card) => {
      card.addEventListener("click", () => openReport(card.dataset.report));
    });
  }

  async function openReport(id) {
    const backdrop = document.createElement("div");
    backdrop.className = "modal-backdrop";
    backdrop.innerHTML = `<div class="modal">
      <div class="modal-head"><h3>${tr("modal.report")} #${esc(id)}</h3>
        <button class="icon-btn close" aria-label="close">✕</button></div>
      <div id="modalBody">${skeletonDashboard()}</div>
    </div>`;
    document.body.appendChild(backdrop);
    const close = () => backdrop.remove();
    backdrop.querySelector(".close").addEventListener("click", close);
    backdrop.addEventListener("click", (e) => { if (e.target === backdrop) close(); });
    document.addEventListener("keydown", function escKey(e) {
      if (e.key === "Escape") { close(); document.removeEventListener("keydown", escKey); }
    });

    const body = backdrop.querySelector("#modalBody");
    try {
      const result = await API.report(id);
      body.innerHTML = "";
      body.appendChild(buildResult(result.report || {}, { compact: false, demo: result.status === "offline" }));
      const printHeader = document.createElement("div");
      printHeader.className = "print-header";
      printHeader.innerHTML = `<h2>DATA INSIGHT AI — ${esc(tr("modal.report"))} #${esc(id)}</h2>`;
      body.prepend(printHeader);
    } catch (e) {
      body.innerHTML = errorState(e);
    }
  }

  async function renderReports(root) {
    root.innerHTML = skeletonDashboard();
    let data;
    try { data = await API.reports(); }
    catch (e) { root.innerHTML = errorState(e); return; }

    const list = data.reports || [];
    root.innerHTML = `
      ${API.isOnline() === false ? offlineBanner() : ""}
      <div style="display:flex;align-items:center;gap:12px;margin-bottom:16px">
        <div style="font-size:13px;color:var(--text-dim)">${list.length} ${tr("reports.count")}</div>
        <button class="mini-btn" id="refreshReports" style="margin-inline-start:auto">${tr("reports.refresh")}</button>
      </div>
      ${list.length
        ? `<div class="reports-grid">${list.map(reportCard).join("")}</div>`
        : `<div class="card"><div class="empty-state">${tr("reports.empty")}</div></div>`}
    `;
    bindReportCards(root);
    $("#refreshReports", root).addEventListener("click", () => renderReports(root));
  }

  /* ======================================================================
     PAGE 4 — DATA
     ====================================================================== */
  async function renderData(root) {
    root.innerHTML = skeletonDashboard();
    let data;
    try { data = await API.dataCatalog(); }
    catch (e) { root.innerHTML = errorState(e); return; }

    const meta = data.meta || {};
    const schema = data.schema || [];
    const rowsByTable = {};
    (data.tables || []).forEach((t) => { rowsByTable[t.table] = t.rows; });

    root.innerHTML = `
      ${API.isOnline() === false ? offlineBanner() : ""}
      <div class="kpi-grid" style="grid-template-columns:repeat(3,minmax(0,1fr))">
        <div class="kpi"><div class="kpi-top"><span class="kpi-label">${tr("data.engine")}</span></div>
          <div class="kpi-value" style="font-size:20px">${esc(meta.dialect === "postgres" ? "PostgreSQL" : "SQLite")}</div>
          <div class="kpi-foot">${esc(S.capabilities.llm ? "Gemini ready" : "rules-only")}</div></div>
        <div class="kpi"><div class="kpi-top"><span class="kpi-label">${tr("data.last_update")}</span></div>
          <div class="kpi-value" style="font-size:20px">${esc(meta.last_sale_date || "—")}</div></div>
        <div class="kpi"><div class="kpi-top"><span class="kpi-label">${tr("data.total_revenue")}</span></div>
          <div class="kpi-value" style="font-size:20px"><bdi>${esc(money(meta.total_revenue || 0))}</bdi></div></div>
      </div>

      <div class="section-title"><h2>${tr("data.tables")}</h2><span class="line"></span>
        <button class="mini-btn" id="refreshData">${tr("data.refresh")}</button></div>
      <div class="data-grid">
        ${(data.tables || []).map((tb) => {
          const cols = (schema.find((s) => s.table === tb.table) || {}).columns || [];
          return `<div class="table-card">
            <div class="tc-top">
              <svg viewBox="0 0 24 24" width="17" height="17" fill="#a08cff"><path d="M12 2c4.4 0 8 1.3 8 3v14c0 1.7-3.6 3-8 3s-8-1.3-8-3V5c0-1.7 3.6-3 8-3Zm0 2c-3.6 0-6 .9-6 1s2.4 1 6 1 6-.9 6-1-2.4-1-6-1Z"/></svg>
              <span class="tname">${esc(tb.table)}</span>
            </div>
            <div class="tc-rows">${nfmt(tb.rows)}<span>${tr("data.records")}</span></div>
            ${cols.length ? `<div class="cols">${cols.slice(0, 8).map((c) => `<span class="col-pill">${esc(c.name)}</span>`).join("")}
              ${cols.length > 8 ? `<span class="col-pill">+${cols.length - 8}</span>` : ""}</div>` : ""}
          </div>`;
        }).join("")}
      </div>
    `;
    $("#refreshData", root).addEventListener("click", () => renderData(root));
  }

  /* ======================================================================
     BOOT
     ====================================================================== */
  async function boot() {
    applyLang(S.lang, false);
    try {
      const [cfg, health] = await Promise.all([API.config(), API.health()]);
      S.currency = cfg.currency || "SAR";
      S.capabilities = (cfg.capabilities) || { llm: false, stt: false };
      S.health = health;
      updateStatus();
    } catch (e) {
      updateStatus();
    }

    // router
    const hash = window.location.hash.replace(/^#\/?/, "") || "dashboard";
    navigate(PAGES[hash] ? hash : "dashboard", { keepHash: true });
    window.addEventListener("hashchange", () => {
      const p = window.location.hash.replace(/^#\/?/, "") || "dashboard";
      navigate(PAGES[p] ? p : "dashboard", { keepHash: true });
    });

    $$(".nav-item").forEach((btn) => btn.addEventListener("click", () => navigate(btn.dataset.page)));
    $("#langToggle").addEventListener("click", () => {
      applyLang(S.lang === "ar" ? "en" : "ar", true);
    });
    $("#menuBtn").addEventListener("click", () => {
      $("#sidebar").classList.toggle("open");
      $("#scrim").classList.toggle("show");
    });
    $("#scrim").addEventListener("click", () => {
      $("#sidebar").classList.remove("open");
      $("#scrim").classList.remove("show");
    });
    window.addEventListener("resize", hideTipOnResize);
  }

  function hideTipOnResize() {
    const tip = document.querySelector(".chart-tip");
    if (tip) tip.classList.remove("show");
  }

  function updateStatus() {
    const badge = $("#modeBadge");
    const text = $("#modeText");
    const online = API.isOnline();
    badge.classList.toggle("offline", !online);
    if (online) {
      const db = (S.health && S.health.database) || {};
      text.textContent = `${tr("status.online")} · ${db.dialect === "postgres" ? "PostgreSQL" : "SQLite"}`;
    } else {
      text.textContent = tr("status.offline");
    }
    const foot = $("#agentPanelFoot");
    if (foot) {
      foot.textContent = online
        ? `n8n · ${S.capabilities.llm ? "Gemini" : "rules"} · ${S.currency}`
        : "snapshot · offline";
    }
  }

  function applyLang(lang, rerender) {
    S.lang = lang;
    localStorage.setItem("dia.lang", lang);
    const dict = window.I18N[lang];
    document.documentElement.lang = lang;
    document.documentElement.dir = dict.dir;
    $("#langToggle").textContent = lang === "ar" ? "EN" : "ع";
    $$("[data-i18n]").forEach((el) => {
      const key = el.dataset.i18n;
      if (dict[key]) el.textContent = dict[key];
    });
    updateStatus();
    if (rerender) {
      $("#pageTitle").textContent = tr(PAGES[S.page].title);
      $("#pageSubtitle").textContent = tr(PAGES[S.page].sub);
      PAGES[S.page].render($("#content"));
    }
  }

  document.addEventListener("DOMContentLoaded", boot);
})();
