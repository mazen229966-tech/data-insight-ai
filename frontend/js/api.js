/* ==========================================================================
   DATA INSIGHT AI — API client
   Talks to the FastAPI backend. If the backend is unreachable (e.g. the file is
   opened directly, or the app is previewed without network) it transparently
   falls back to DEMO_DATA — a snapshot captured from real system runs — and
   flags the UI as "demo mode" so nothing ever looks silently broken.
   ========================================================================== */
(function () {
  const DEMO = window.DEMO_DATA || {};
  const state = { online: null, checkedAt: 0, mode: "local" };

  async function tryFetch(path, options = {}, timeout = 120000) {
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), timeout);
    try {
      const res = await fetch(path, { ...options, signal: ctrl.signal, headers: options.headers || {} });
      if (!res.ok) {
        let body = null;
        try { body = await res.json(); } catch (_) { /* ignore */ }
        const msg = (body && body.error) || body || { message_en: `HTTP ${res.status}` };
        const err = new Error(msg.message_en || msg.message_ar || `HTTP ${res.status}`);
        err.payload = msg;
        err.status = res.status;
        throw err;
      }
      state.online = true;
      return await res.json();
    } finally {
      clearTimeout(timer);
    }
  }

  function offlineAnswer(question, language) {
    const q = (question || "").toLowerCase().trim();
    const answers = DEMO.answers || {};
    // 1) exact question match (demo questions are shipped verbatim)
    for (const key of Object.keys(answers)) {
      if (key.toLowerCase().trim() === q) return answers[key];
    }
    // 2) best keyword overlap
    const words = q.split(/[\s،,.؟?]+/).filter((w) => w.length > 2);
    let best = null, bestScore = 0;
    for (const key of Object.keys(answers)) {
      const hay = key.toLowerCase();
      const score = words.reduce((acc, w) => acc + (hay.includes(w) ? 1 : 0), 0);
      if (score > bestScore) { bestScore = score; best = answers[key]; }
    }
    if (best && bestScore > 0) return best;
    return null;
  }

  async function health() {
    try {
      const data = await tryFetch("/api/health", {}, 6000);
      state.mode = data.agent_mode || "local";
      return data;
    } catch (e) {
      state.online = false;
      return DEMO.health || { status: "offline", database: { ok: false, dialect: "snapshot" }, llm: { enabled: false }, stt: { enabled: false } };
    }
  }

  async function config() {
    try { return await tryFetch("/api/config", {}, 6000); }
    catch (e) { return DEMO.config || { currency: "SAR", capabilities: { llm: false, stt: false } }; }
  }

  async function dashboard() {
    try { return await tryFetch("/api/dashboard"); }
    catch (e) {
      state.online = false;
      if (!DEMO.dashboard) throw e;
      return DEMO.dashboard;
    }
  }

  async function dataCatalog() {
    try { return await tryFetch("/api/data"); }
    catch (e) {
      state.online = false;
      if (!DEMO.data) throw e;
      return DEMO.data;
    }
  }

  async function reports() {
    try { return await tryFetch("/api/reports"); }
    catch (e) {
      state.online = false;
      const list = (DEMO.reports || []).map((r) => ({
        id: r.id, question: r.question, language: r.language, intent: r.intent,
        status: r.status, created_at: r.created_at,
      }));
      return { status: "offline", count: list.length, reports: list };
    }
  }

  async function report(id) {
    try { return await tryFetch(`/api/reports/${id}`); }
    catch (e) {
      state.online = false;
      const found = (DEMO.reports || []).find((r) => String(r.id) === String(id));
      if (!found) throw e;
      const payload = (DEMO.answers || {})[found.question];
      if (!payload) throw e;
      return { status: "offline", report: payload, meta: { id: found.id, question: found.question } };
    }
  }

  async function ask(question, language) {
    try {
      return await tryFetch("/api/ask", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ question, language }),
      });
    } catch (e) {
      if (e.payload && e.payload.message_en && e.status) throw e;   // real API error (validation…)
      state.online = false;
      const demo = offlineAnswer(question, language);
      if (demo) return { ...demo, demo: true };
      // nothing close enough: explain honestly instead of inventing numbers
      return {
        status: "offline",
        demo: true,
        question,
        language: language || "ar",
        answer: {
          title_ar: "وضع العرض التجريبي",
          title_en: "Demo mode",
          short_ar: "لا يوجد اتصال بخادم التحليل حاليًا. شغّل الخادم (uvicorn app:app) لتُنفّذ الأسئلة الجديدة على قاعدة البيانات فعليًا.",
          short_en: "No connection to the analysis server. Start it (uvicorn app:app) to run new questions against the database.",
          summary_ar: "", summary_en: "",
        },
        key_metrics: [], charts: [], findings: [], recommendations: [], anomalies: {},
        table: { columns: [], rows: [] },
        data_source: {}, execution: {},
      };
    }
  }

  async function transcribe(file, language) {
    const form = new FormData();
    form.append("file", file, file.name || "audio.webm");
    form.append("language", language || "");
    return tryFetch("/api/transcribe", { method: "POST", body: form }, 90000);
  }

  function csvUrl(reportId) { return `/api/reports/${reportId}/csv`; }

  window.API = {
    health, config, dashboard, dataCatalog, reports, report, ask, transcribe, csvUrl,
    state,
    isOnline: () => state.online === true,
  };
})();
