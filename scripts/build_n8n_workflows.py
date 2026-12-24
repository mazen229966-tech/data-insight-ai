#!/usr/bin/env python3
"""
DATA INSIGHT AI — builds the four n8n workflows (plus the error handler).

Run:  python3 scripts/build_n8n_workflows.py
Then import the JSON files from n8n/ into n8n (Cloud or self-hosted).
"""
from __future__ import annotations

import json
from pathlib import Path

from n8n_lib import (
    GEMINI_CRED,
    PG_CRED,
    Workflow,
    code,
    execute_workflow,
    http_gemini,
    if_condition,
    pg_query,
    respond,
)

OUT = Path(__file__).resolve().parent.parent / "n8n"
OUT.mkdir(parents=True, exist_ok=True)


def switch_rule(rules):
    """rules: list of (left_expression, operation, right_value, output_key)"""
    values = []
    for left, op, right, key in rules:
        cond = if_condition(left, op, right)["conditions"]
        values.append({"conditions": cond, "renameOutput": True, "outputKey": key})
    return {"rules": {"values": values}, "options": {}}


# ===========================================================================
# 1. MAIN ORCHESTRATOR
# ===========================================================================
def build_main() -> Workflow:
    wf = Workflow("DI-AI 01 · Main Orchestrator")

    wf.add(
        "Receive Analyst Question", "n8n-nodes-base.webhook", 2,
        {
            "httpMethod": "POST",
            "path": "data-insight/ask",
            "responseMode": "responseNode",
            "options": {
                "allowedOrigins": "http://localhost:8000,http://localhost:3000,https://YOUR-FRONTEND.example.com",
                "rawBody": False,
            },
        },
        (0, 0),
        notes="Entry point. The frontend posts {question|audio_base64, language, session_id}.",
    )

    wf.add(
        "Validate Incoming Request", "n8n-nodes-base.code", 2,
        code(r"""
// Guard every field before an agent ever sees the request.
const body = $json.body || $json;
const question = (body.question || '').toString().trim();
const audio = body.audio_base64 || null;
const errors = [];

if (!question && !audio) errors.push("Missing 'question' or 'audio_base64'.");
if (question && question.length < 3) errors.push("Question is too short.");
if (question && question.length > 800) errors.push("Question exceeds 800 characters.");
if (audio && String(audio).length > 20000000) errors.push("Audio payload exceeds ~15 MB.");

return [{
  json: {
    valid: errors.length === 0,
    errors,
    question,
    audio_base64: audio,
    audio_mime: (body.audio_mime || 'audio/webm').toString(),
    language: (body.language || '').toString(),
    source: (body.source || 'web').toString(),
    session_id: (body.session_id || 'anonymous').toString(),
    input_type: audio ? 'audio' : 'text',
    received_at: new Date().toISOString()
  }
}];
"""),
        (220, 0),
        notes="Structural validation: length, audio size, input type detection.",
    )

    wf.add("Request Valid?", "n8n-nodes-base.if", 2, if_condition("={{ $json.valid }}", "true"),
           (440, 0), notes="Rejects malformed requests before any LLM/database call.")

    wf.add(
        "Return 422 - Invalid Request", "n8n-nodes-base.respondToWebhook", 1.1,
        respond("={{ JSON.stringify({ status: 'error', stage: 'validation', "
                "error: { message_en: $json.errors.join(' '), "
                "message_ar: 'الطلب غير صالح: ' + $json.errors.join(' ') } }) }}", code=422),
        (660, 160),
    )

    wf.add(
        "Detect Input Type", "n8n-nodes-base.switch", 3,
        switch_rule([
            ("={{ $json.input_type }}", "equals", "text", "text"),
            ("={{ $json.input_type }}", "equals", "audio", "audio"),
        ]),
        (660, -140),
        notes="Text goes straight to normalization; audio is transcribed first.",
    )

    wf.add(
        "Prepare Audio Payload", "n8n-nodes-base.code", 2,
        code(r"""
// Validate the audio envelope and strip the data-URL prefix before STT.
const item = $json;
const mime = (item.audio_mime || 'audio/webm').split(';')[0].toLowerCase();
const allowed = ['audio/wav','audio/x-wav','audio/mpeg','audio/mp3','audio/webm',
                 'audio/ogg','audio/mp4','audio/x-m4a','audio/aac','audio/flac'];
if (!allowed.includes(mime)) {
  throw new Error('UNSUPPORTED_AUDIO_FORMAT: ' + mime);
}
const base64 = String(item.audio_base64 || '').replace(/^data:[^,]+,/, '');
if (!base64) throw new Error('EMPTY_AUDIO_PAYLOAD');
return [{ json: { ...item, audio_mime: mime, audio_base64: base64,
                  audio_bytes: Math.round(base64.length * 0.75) } }];
"""),
        (880, -260),
    )

    wf.add(
        "Gemini STT - Transcribe Audio", "n8n-nodes-base.httpRequest", 4.2,
        {
            "method": "POST",
            "url": "=https://generativelanguage.googleapis.com/v1beta/models/"
                   "{{ $env.GEMINI_MODEL || 'gemini-2.5-flash' }}:generateContent",
            "authentication": "genericCredentialType",
            "genericAuthType": "httpHeaderAuth",
            "sendBody": True,
            "specifyBody": "json",
            "jsonBody": "={{ JSON.stringify({ contents: [{ role: 'user', parts: ["
                        "{ text: 'Transcribe this business question exactly (Arabic or English). "
                        "Keep numbers, product names and region names. Never translate, never add "
                        "commentary. Return JSON: {\"text\":\"<transcript>\",\"language\":\"ar\" or \"en\"}' },"
                        "{ inline_data: { mime_type: $json.audio_mime, data: $json.audio_base64 } } ] }],"
                        "generationConfig: { temperature: 0, responseMimeType: 'application/json', "
                        "maxOutputTokens: 512 } }) }}",
            "options": {"timeout": 90000},
        },
        (1100, -260),
        credentials=GEMINI_CRED,
        notes="Speech-to-text through the multimodal Gemini endpoint (Arabic + English).",
    )

    wf.add(
        "Extract Transcription", "n8n-nodes-base.code", 2,
        code(r"""
// Pull the transcript out of the Gemini candidate payload.
let text = '', language = '';
try {
  const raw = $json.candidates[0].content.parts[0].text;
  const parsed = JSON.parse(raw);
  text = (parsed.text || '').trim();
  language = (parsed.language || '').trim();
} catch (e) {
  text = '';
}
if (!text) throw new Error('STT_FAILED: the transcription service returned no text.');

const sessionId = $('Validate Incoming Request').first().json.session_id;
return [{ json: {
  valid: true, question: text, language, input_type: 'audio', source: 'voice',
  session_id: sessionId, transcribed: true, received_at: new Date().toISOString()
} }];
"""),
        (1320, -260),
    )

    wf.add("Merge Text & Voice Paths", "n8n-nodes-base.merge", 3, {"mode": "append", "options": {}},
           (1320, -20))

    wf.add(
        "Normalize Question + Detect Language", "n8n-nodes-base.code", 2,
        code(r"""
// Collapse whitespace, strip noise, detect Arabic vs English, keep provenance.
const out = [];
for (const item of $input.all()) {
  const d = item.json;
  const question = (d.question || '').toString().replace(/\s+/g, ' ').trim();
  if (!question) continue;
  const arabic = (question.match(/[\u0600-\u06FF]/g) || []).length;
  const latin = (question.match(/[A-Za-z]/g) || []).length;
  const language = (d.language === 'ar' || d.language === 'en')
    ? d.language : (arabic >= latin ? 'ar' : 'en');
  out.push({ json: { question, language, input_type: d.input_type || 'text',
                     source: d.source || 'web', session_id: d.session_id || 'anonymous',
                     transcribed: !!d.transcribed, received_at: d.received_at } });
}
if (!out.length) throw new Error('NO_QUESTION: nothing usable after normalization.');
return out;
"""),
        (1540, -20),
        notes="Single normalized contract for every downstream agent.",
    )

    wf.add(
        "Fetch Latest Sale Date", "n8n-nodes-base.postgres", 2.5,
        pg_query("SELECT MAX(sale_date)::text AS last_sale_date\n"
                 "FROM sales\nWHERE order_status = 'completed';"),
        (1760, -20),
        credentials=PG_CRED,
        notes="The reference period is anchored on the DATA, not on the wall clock.",
    )

    wf.add(
        "Resolve Analysis Period", "n8n-nodes-base.code", 2,
        code(r"""
// anchor = latest complete month with data; previous = the month before it.
const row = $input.first().json;
const last = (row.last_sale_date || '').toString().slice(0, 10);
if (!last) throw new Error('EMPTY_DATABASE: the sales table has no completed orders.');
const anchor = last.slice(0, 7);
const [y, m] = anchor.split('-').map(Number);
const previous = m === 1 ? `${y - 1}-12` : `${y}-${String(m - 1).padStart(2, '0')}`;
return [{ json: { last_sale_date: last, anchor, previous } }];
"""),
        (1980, -20),
    )

    wf.add(
        "Build Intent Prompt", "n8n-nodes-base.code", 2,
        code(r"""
// The orchestrator prompt: intent taxonomy + grounding rules.
const q = $('Normalize Question + Detect Language').first().json;
const period = $json;
const prompt = `You are the ORCHESTRATOR of a business data analyst system.
Classify the manager's question into exactly one intent:
monthly_total | period_comparison | decline_analysis | top_products | region_performance | anomalies | sales_trend
Rules: if the question asks WHY sales fell choose decline_analysis. Never invent an intent.
Latest month with data: ${period.anchor}. Previous month: ${period.previous}.
Question (language=${q.language}): "${q.question}"
Return JSON: {"intent":"...","confidence":0.0,"reasoning_ar":"...","reasoning_en":"..."}`;
return [{ json: { prompt, body: { contents: [{ role: 'user', parts: [{ text: prompt }] }],
  generationConfig: { temperature: 0.1, responseMimeType: 'application/json', maxOutputTokens: 512 } } } }];
"""),
        (2200, -20),
    )

    wf.add(
        "Gemini - Classify Intent", "n8n-nodes-base.httpRequest", 4.2,
        {
            "method": "POST",
            "url": "=https://generativelanguage.googleapis.com/v1beta/models/"
                   "{{ $env.GEMINI_MODEL || 'gemini-2.5-flash' }}:generateContent",
            "authentication": "genericCredentialType",
            "genericAuthType": "httpHeaderAuth",
            "sendBody": True,
            "specifyBody": "json",
            "jsonBody": "={{ JSON.stringify($json.body) }}",
            "options": {"timeout": 45000, "retry": {"retry": {"maxTries": 2, "waitBetweenTries": 1200}}},
        },
        (2420, -20),
        credentials=GEMINI_CRED,
        notes="LLM reasoning step: intent + confidence + explanation.",
    )

    wf.add(
        "Parse Intent JSON", "n8n-nodes-base.code", 2,
        code(r"""
// Tolerant JSON parsing: models sometimes wrap the object in code fences.
const raw = $json.candidates?.[0]?.content?.parts?.[0]?.text || '';
const match = String(raw).match(/\{[\s\S]*\}/);
if (!match) return [{ json: { parsed: false, reason: 'NO_JSON' } }];
let data;
try { data = JSON.parse(match[0]); } catch (e) { return [{ json: { parsed: false, reason: 'BAD_JSON' } }]; }
const allowed = ['monthly_total','period_comparison','decline_analysis','top_products',
                 'region_performance','anomalies','sales_trend'];
if (!allowed.includes(data.intent)) return [{ json: { parsed: false, reason: 'UNKNOWN_INTENT', raw: data.intent } }];
return [{ json: { parsed: true, intent: data.intent,
  confidence: Number(data.confidence) || 0.8,
  reasoning_ar: data.reasoning_ar || '', reasoning_en: data.reasoning_en || '',
  method: 'gemini' } }];
"""),
        (2640, -20),
    )

    wf.add("Intent Parsed?", "n8n-nodes-base.if", 2, if_condition("={{ $json.parsed }}", "true"),
           (2860, -20))

    wf.add(
        "Rule-Based Intent Fallback", "n8n-nodes-base.code", 2,
        code(r"""
// Deterministic Arabic/English keyword engine: the workflow still works when
// the LLM key is missing, quota-limited or the model returns junk.
const q = $('Normalize Question + Detect Language').first().json.question.toLowerCase();
const keywords = {
  decline_analysis: ['لماذا','سبب','أسباب','انخفض','انخفاض','تراجع','هبوط','why','reason','decline','drop','decrease'],
  period_comparison: ['قارن','مقارنة','مقابل','بالمقارنة','الفرق','compare','comparison','versus','vs','previous month','last month'],
  anomalies: ['غير طبيعي','شاذ','شذوذ','قفزة','anomal','unusual','abnormal','spike','outlier'],
  top_products: ['أكثر المنتجات','المنتجات الأكثر','أفضل المنتجات','top products','best selling','top 3'],
  region_performance: ['منطقة','مناطق','أقل مبيعات','أعلى مبيعات','region','regions','lowest','highest','worst'],
  sales_trend: ['اتجاه','آخر 12','12 شهر','trend','last year','over time'],
  monthly_total: ['إجمالي','اجمالي','كم','المبيعات','total','how much','revenue','sales']
};
const priority = { decline_analysis: 7, period_comparison: 6, anomalies: 5,
                   region_performance: 4, top_products: 3, sales_trend: 2, monthly_total: 1 };
const scores = {};
for (const [intent, words] of Object.entries(keywords)) {
  scores[intent] = words.reduce((acc, w) => acc + (q.includes(w) ? 1 : 0), 0);
}
if (scores.decline_analysis && /انخفض|تراجع|decline|drop|why/.test(q)) scores.decline_analysis += 2;
let best = 'monthly_total', bestScore = 0;
for (const [intent, score] of Object.entries(scores)) {
  if (score > bestScore || (score === bestScore && priority[intent] > priority[best])) {
    best = intent; bestScore = score;
  }
}
return [{ json: { parsed: true, intent: best, confidence: bestScore ? 0.7 : 0.4,
  reasoning_ar: 'تم تحديد نوع التحليل بقواعد الكلمات المفتاحية.', 
  reasoning_en: 'Intent derived from the deterministic keyword engine.',
  method: 'rules' } }];
"""),
        (3080, 140),
        notes="Guarantees a usable intent even with no LLM available.",
    )

    wf.add("Merge Intent Paths", "n8n-nodes-base.merge", 3, {"mode": "append", "options": {}},
           (3300, 40))

    wf.add(
        "Build Task Plan", "n8n-nodes-base.code", 2,
        code(r"""
// Routing decision: turn the intent into an explicit plan for the sub-agents.
const intent = $input.first().json;
const q = $('Normalize Question + Detect Language').first().json;
const period = $('Resolve Analysis Period').first().json;

const plans = {
  monthly_total:      { needs_comparison: true,  needs_products: true,  needs_regions: true,  needs_daily_anomalies: false },
  period_comparison:  { needs_comparison: true,  needs_products: true,  needs_regions: true,  needs_daily_anomalies: false },
  decline_analysis:   { needs_comparison: true,  needs_products: true,  needs_regions: true,  needs_daily_anomalies: true  },
  top_products:       { needs_comparison: true,  needs_products: true,  needs_regions: false, needs_daily_anomalies: false },
  region_performance: { needs_comparison: true,  needs_products: false, needs_regions: true,  needs_daily_anomalies: false },
  anomalies:          { needs_comparison: true,  needs_products: false, needs_regions: false, needs_daily_anomalies: true  },
  sales_trend:        { needs_comparison: true,  needs_products: false, needs_regions: false, needs_daily_anomalies: false }
};
const plan = Object.assign({ data_query: true, analysis: true, reporting: true },
                            plans[intent.intent] || plans.monthly_total);

return [{ json: {
  question: q.question, language: q.language, source: q.source, session_id: q.session_id,
  intent: intent.intent, confidence: intent.confidence, method: intent.method,
  reasoning_ar: intent.reasoning_ar, reasoning_en: intent.reasoning_en,
  anchor: period.anchor, previous: period.previous, last_sale_date: period.last_sale_date,
  plan_json: JSON.stringify(plan), depth: plan.needs_daily_anomalies ? 'deep' : 'quick'
} }];
"""),
        (3520, 40),
        notes="Converts intent into the agent contract (this is the real routing step).",
    )

    wf.add("Route by Analysis Depth", "n8n-nodes-base.switch", 3,
           switch_rule([
               ("={{ $json.depth }}", "equals", "deep", "deep"),
               ("={{ $json.depth }}", "equals", "quick", "quick"),
           ]),
           (3740, 40))

    wf.add(
        "Configure Deep Scan Request", "n8n-nodes-base.set", 3.4,
        {
            "assignments": {"assignments": [
                {"id": "d1", "name": "request", "value": "={{ $json }}", "type": "object"},
                {"id": "d2", "name": "scan", "value": "deep", "type": "string"},
                {"id": "d3", "name": "max_rows", "value": 5000, "type": "number"},
            ]},
            "options": {},
        },
        (3960, -80),
        notes="Deep scan: 90-day daily series + full drill-down (why-questions, anomalies).",
    )

    wf.add(
        "Configure Quick Metric Request", "n8n-nodes-base.set", 3.4,
        {
            "assignments": {"assignments": [
                {"id": "q1", "name": "request", "value": "={{ $json }}", "type": "object"},
                {"id": "q2", "name": "scan", "value": "quick", "type": "string"},
                {"id": "q3", "name": "max_rows", "value": 1000, "type": "number"},
            ]},
            "options": {},
        },
        (3960, 140),
        notes="Quick metric: headline numbers and rankings, smaller result sets.",
    )

    wf.add(
        "Call Data Query Agent", "n8n-nodes-base.executeWorkflow", 1.2,
        execute_workflow("DI-AI 02 · Data Query Agent", {
            "question": "={{ $json.request.question }}",
            "language": "={{ $json.request.language }}",
            "intent": "={{ $json.request.intent }}",
            "anchor": "={{ $json.request.anchor }}",
            "previous": "={{ $json.request.previous }}",
            "plan": "={{ $json.request.plan_json }}",
            "scan": "={{ $json.scan }}",
            "max_rows": "={{ $json.max_rows }}",
        }),
        (4180, 30),
        notes="Sub-workflow #2 — schema inspection, SQL generation, guarded execution.",
    )

    wf.add(
        "Validate Query Result", "n8n-nodes-base.code", 2,
        code(r"""
// A query result is only usable when rows exist AND the SQL was accepted.
const r = $input.first().json;
const rows = Number(r.row_count || 0);
const errors = r.errors || [];
const malformed = !r || !r.bundle || !r.data_source;
return [{ json: {
  malformed,
  usable: rows > 0 && !r.rejected && !malformed,
  row_count: rows,
  query_result: r,
  reason: r.rejected ? (r.rejection_reason || 'SQL rejected') : (rows === 0 ? 'EMPTY_RESULT' : ''),
  warnings: errors.length ? ['بعض الاستعلامات المساندة لم تُنفّذ.'] : []
} }];
"""),
        (4400, 30),
    )

    wf.add("Unexpected Agent Response?", "n8n-nodes-base.if", 2,
           if_condition("={{ $json.malformed }}", "true"), (4620, 30),
           notes="Guards against a sub-agent returning a malformed contract.")

    wf.add("Data Available?", "n8n-nodes-base.if", 2, if_condition("={{ $json.usable }}", "true"),
           (4840, 30))

    wf.add(
        "Log Empty Result", "n8n-nodes-base.postgres", 2.5,
        pg_query("INSERT INTO query_logs (question, generated_sql, row_count, duration_ms, status, error_message)\n"
                 "VALUES (\n"
                 "  '{{ $('Build Task Plan').first().json.question.replace(/'/g, \"''\") }}',\n"
                 "  '{{ String($json.query_result.data_source?.primary_sql || '').replace(/'/g, \"''\") }}',\n"
                 "  {{ $json.row_count }}, 0, 'empty',\n"
                 "  '{{ String($json.reason).replace(/'/g, \"''\") }}'\n"
                 ");"),
        (4840, 200),
        credentials=PG_CRED,
    )

    wf.add(
        "Build No-Data Response", "n8n-nodes-base.code", 2,
        code(r"""
// Honest limitation instead of an invented answer.
const ctx = $('Build Task Plan').first().json;
const reason = $json.reason || 'EMPTY_RESULT';
return [{ json: {
  status: 'empty_result',
  question: ctx.question,
  language: ctx.language,
  intent: { name: ctx.intent, confidence: ctx.confidence, method: ctx.method },
  answer: {
    title_ar: 'لا توجد بيانات كافية',
    title_en: 'Not enough data',
    short_ar: 'لم تُرجع قاعدة البيانات أي سجلات مطابقة للفترة المطلوبة، لذلك لا يمكن حساب مؤشرات موثوقة.',
    short_en: 'The database returned no matching rows for the requested period, so no reliable KPI can be computed.',
    summary_ar: '', summary_en: ''
  },
  key_metrics: [], charts: [], findings: [], recommendations: [],
  anomalies: { status: 'not_available', anomalies: [] },
  data_source: { primary_sql: $json.query_result?.data_source?.primary_sql || '', rows_scanned: 0 },
  execution: { mode: 'n8n', workflow: '01 Main Orchestrator', reason,
               finished_at: new Date().toISOString() },
  warnings: [{ ar: 'النظام لم يخمّن أي رقم؛ السبب: ' + reason,
               en: 'The system did not guess any figure. Reason: ' + reason }]
} }];
"""),
        (5060, 200),
    )

    wf.add("Return No-Data Response", "n8n-nodes-base.respondToWebhook", 1.1,
           respond("={{ JSON.stringify($json) }}"), (5280, 200))

    wf.add(
        "Call Analysis Agent", "n8n-nodes-base.executeWorkflow", 1.2,
        execute_workflow("DI-AI 03 · Analysis Agent", {
            "question": "={{ $('Build Task Plan').first().json.question }}",
            "language": "={{ $('Build Task Plan').first().json.language }}",
            "intent": "={{ $('Build Task Plan').first().json.intent }}",
            "anchor": "={{ $('Build Task Plan').first().json.anchor }}",
            "previous": "={{ $('Build Task Plan').first().json.previous }}",
            "plan": "={{ $('Build Task Plan').first().json.plan_json }}",
            "bundle_json": "={{ JSON.stringify($json.query_result.bundle) }}",
            "row_count": "={{ $json.row_count }}",
        }),
        (4840, 30),
        notes="Sub-workflow #3 — KPIs, deltas, contributions, z-score anomalies.",
    )

    wf.add("Analysis Valid?", "n8n-nodes-base.if", 2,
           if_condition("={{ $json.valid }}", "true"), (5060, 30))

    wf.add(
        "Build Partial Response", "n8n-nodes-base.code", 2,
        code(r"""
// Degraded but transparent: the analysis failed, the numbers that were read are kept.
const ctx = $('Build Task Plan').first().json;
return [{ json: {
  status: 'partial',
  question: ctx.question, language: ctx.language,
  intent: { name: ctx.intent, confidence: ctx.confidence, method: ctx.method },
  answer: {
    title_ar: 'تحليل غير مكتمل', title_en: 'Incomplete analysis',
    short_ar: 'تم استخراج البيانات لكن تعذّر إكمال التحليل الكامل.',
    short_en: 'Data was retrieved but the full analysis could not be completed.',
    summary_ar: '', summary_en: ''
  },
  key_metrics: [], charts: [], findings: [], recommendations: [], anomalies: {},
  data_source: { rows_scanned: $('Validate Query Result').first().json.row_count },
  execution: { mode: 'n8n', workflow: '01 Main Orchestrator', failed_agent: 'analysis',
               finished_at: new Date().toISOString() },
  warnings: [{ ar: 'لم تكتمل مرحلة التحليل؛ الأرقام المعروضة من الاستعلام فقط.',
               en: 'The analysis stage did not complete; only query output is shown.' }]
} }];
"""),
        (5280, 160),
    )

    wf.add("Return Partial Response", "n8n-nodes-base.respondToWebhook", 1.1,
           respond("={{ JSON.stringify($json) }}"), (5500, 160))

    wf.add(
        "Call Reporting Agent", "n8n-nodes-base.executeWorkflow", 1.2,
        execute_workflow("DI-AI 04 · Reporting Agent", {
            "question": "={{ $('Build Task Plan').first().json.question }}",
            "language": "={{ $('Build Task Plan').first().json.language }}",
            "intent": "={{ $('Build Task Plan').first().json.intent }}",
            "confidence": "={{ $('Build Task Plan').first().json.confidence }}",
            "method": "={{ $('Build Task Plan').first().json.method }}",
            "plan": "={{ $('Build Task Plan').first().json.plan_json }}",
            "analysis_json": "={{ JSON.stringify($json) }}",
            "query_meta_json": "={{ JSON.stringify($('Validate Query Result').first().json.query_result.data_source) }}",
        }),
        (5280, 30),
        notes="Sub-workflow #4 — charts, narrative, persistence, response contract.",
    )

    wf.add(
        "Validate Report Payload", "n8n-nodes-base.code", 2,
        code(r"""
// Contract check before anything is returned to the browser.
const report = $input.first().json;
const required = ['status', 'question', 'answer', 'key_metrics', 'charts', 'findings'];
const missing = required.filter((k) => report[k] === undefined);
if (missing.length) throw new Error('REPORT_CONTRACT_VIOLATION: ' + missing.join(', '));
report.execution = report.execution || {};
report.execution.mode = 'n8n';
report.execution.workflow = '01 Main Orchestrator';
report.execution.agents = [
  { agent: 'orchestrator', status: 'ok', method: $('Build Task Plan').first().json.method },
  { agent: 'data_query', status: 'ok', rows: $('Validate Query Result').first().json.row_count },
  { agent: 'analysis', status: 'ok' },
  { agent: 'reporting', status: 'ok' }
];
report.execution.finished_at = new Date().toISOString();
return [{ json: report }];
"""),
        (5500, 30),
    )

    wf.add(
        "Log Execution to query_logs", "n8n-nodes-base.postgres", 2.5,
        pg_query("INSERT INTO query_logs (question, generated_sql, row_count, duration_ms, status, error_message)\n"
                 "VALUES (\n"
                 "  '{{ String($json.question).replace(/'/g, \"''\") }}',\n"
                 "  '{{ String($json.data_source?.primary_sql || '').replace(/'/g, \"''\") }}',\n"
                 "  {{ Number($json.data_source?.rows_scanned || 0) }}, 0, 'success', ''\n"
                 ");"),
        (5720, 30),
        credentials=PG_CRED,
        notes="Audit trail: every question, its SQL and the row count.",
    )

    wf.add(
        "Format Final Response", "n8n-nodes-base.code", 2,
        code(r"""
// The n8n run id is useful in the audit trail and for demo explanations.
const report = $('Validate Report Payload').first().json;
report.execution.n8n_execution_id = $execution.id;
report.execution.workflow_name = $workflow.name;
report.source = 'n8n';
return [{ json: report }];
"""),
        (5940, 30),
    )

    wf.add("Return Analysis JSON", "n8n-nodes-base.respondToWebhook", 1.1,
           respond("={{ JSON.stringify($json) }}"), (6160, 30),
           notes="Single JSON contract consumed by the web frontend.")

    wf.add(
        "Build Error Response", "n8n-nodes-base.code", 2,
        code(r"""
// Used by the error path: never leak stack traces or credentials.
const ctx = (() => { try { return $('Build Task Plan').first().json; } catch (e) { return {}; } })();
return [{ json: {
  status: 'error',
  question: ctx.question || '',
  language: ctx.language || 'ar',
  error: {
    code: 'AGENT_EXECUTION_FAILED',
    message_en: 'The analysis could not be completed. Please retry or check the database connection.',
    message_ar: 'تعذّر إكمال التحليل. أعد المحاولة أو تحقّق من اتصال قاعدة البيانات.',
    detail: String($json.error || $json.message || '').slice(0, 300)
  },
  execution: { mode: 'n8n', finished_at: new Date().toISOString(), agents: [] }
} }];
"""),
        (5060, 260),
    )

    wf.add("Return Error JSON", "n8n-nodes-base.respondToWebhook", 1.1,
           respond("={{ JSON.stringify($json) }}", code=502), (5280, 260),
           notes="Last-resort path: a clear message instead of a stack trace.")

    # ------------------------------------------------------------------ links
    wf.link("Receive Analyst Question", "Validate Incoming Request")
    wf.link("Validate Incoming Request", "Request Valid?")
    wf.link("Request Valid?", "Detect Input Type", 0)
    wf.link("Request Valid?", "Return 422 - Invalid Request", 1)
    wf.link("Detect Input Type", "Merge Text & Voice Paths", 0, 0)
    wf.link("Detect Input Type", "Prepare Audio Payload", 1)
    wf.link("Prepare Audio Payload", "Gemini STT - Transcribe Audio")
    wf.link("Gemini STT - Transcribe Audio", "Extract Transcription")
    wf.link("Extract Transcription", "Merge Text & Voice Paths", 0, 1)
    wf.link("Merge Text & Voice Paths", "Normalize Question + Detect Language")
    wf.link("Normalize Question + Detect Language", "Fetch Latest Sale Date")
    wf.link("Fetch Latest Sale Date", "Resolve Analysis Period")
    wf.link("Resolve Analysis Period", "Build Intent Prompt")
    wf.link("Build Intent Prompt", "Gemini - Classify Intent")
    wf.link("Gemini - Classify Intent", "Parse Intent JSON")
    wf.link("Parse Intent JSON", "Intent Parsed?")
    wf.link("Intent Parsed?", "Merge Intent Paths", 0, 0)
    wf.link("Intent Parsed?", "Rule-Based Intent Fallback", 1)
    wf.link("Rule-Based Intent Fallback", "Merge Intent Paths", 0, 1)
    wf.link("Merge Intent Paths", "Build Task Plan")
    wf.link("Build Task Plan", "Route by Analysis Depth")
    wf.link("Route by Analysis Depth", "Configure Deep Scan Request", 0)
    wf.link("Route by Analysis Depth", "Configure Quick Metric Request", 1)
    wf.link("Configure Deep Scan Request", "Call Data Query Agent")
    wf.link("Configure Quick Metric Request", "Call Data Query Agent")
    wf.link("Call Data Query Agent", "Validate Query Result")
    wf.link("Validate Query Result", "Unexpected Agent Response?")
    wf.link("Unexpected Agent Response?", "Build Error Response", 0)
    wf.link("Build Error Response", "Return Error JSON")
    wf.link("Unexpected Agent Response?", "Data Available?", 1)
    wf.link("Data Available?", "Call Analysis Agent", 0)
    wf.link("Data Available?", "Log Empty Result", 1)
    wf.link("Log Empty Result", "Build No-Data Response")
    wf.link("Build No-Data Response", "Return No-Data Response")
    wf.link("Call Analysis Agent", "Analysis Valid?")
    wf.link("Analysis Valid?", "Call Reporting Agent", 0)
    wf.link("Analysis Valid?", "Build Partial Response", 1)
    wf.link("Build Partial Response", "Return Partial Response")
    wf.link("Call Reporting Agent", "Validate Report Payload")
    wf.link("Validate Report Payload", "Log Execution to query_logs")
    wf.link("Log Execution to query_logs", "Format Final Response")
    wf.link("Format Final Response", "Return Analysis JSON")
    return wf


# ===========================================================================
# 2. DATA QUERY AGENT
# ===========================================================================
def build_data_query() -> Workflow:
    wf = Workflow("DI-AI 02 · Data Query Agent", is_sub=True)

    wf.add("Receive Analysis Request", "n8n-nodes-base.executeWorkflowTrigger", 1.1, {},
           (0, 0), notes="Inputs: question, language, intent, anchor, previous, plan, scan.")

    wf.add(
        "Inspect Database Schema", "n8n-nodes-base.postgres", 2.5,
        pg_query("SELECT table_name, column_name, data_type\n"
                 "FROM information_schema.columns\n"
                 "WHERE table_schema = 'public'\n"
                 "  AND table_name IN ('sales','products','regions','customers')\n"
                 "ORDER BY table_name, ordinal_position;"),
        (220, 0),
        credentials=PG_CRED,
        notes="The agent reads the live schema — columns are never hard-coded in the prompt.",
    )

    wf.add(
        "Build Schema-Aware SQL Prompt", "n8n-nodes-base.code", 2,
        code(r"""
// Turn the information_schema rows into a compact schema description.
const rows = $input.all().map((i) => i.json);
const ctx = $('Receive Analysis Request').first().json;
const tables = {};
for (const r of rows) {
  tables[r.table_name] = tables[r.table_name] || [];
  tables[r.table_name].push(`${r.column_name} ${r.data_type}`);
}
const schema = Object.keys(tables).map((t) => `- ${t}(${tables[t].join(', ')})`).join('\n');

const prompt = `You are the DATA QUERY AGENT of a business intelligence system.
Write ONE read-only PostgreSQL statement that answers the manager's question.

Schema (authoritative — never invent columns):
${schema}

Period convention: latest month with data = ${ctx.anchor}, previous month = ${ctx.previous}.
Represent months with: substr(cast(sale_date as text), 1, 7)
Use sales.total_amount as revenue and only order_status = 'completed'.

Hard rules: SELECT or WITH...SELECT only, single statement, no semicolon,
no DML/DDL, always aggregate or add LIMIT (max 500 rows).

Intent: ${ctx.intent}
Question: "${String(ctx.question).replace(/"/g, "'")}"

Return JSON: {"sql":"<statement>","explanation_en":"...","explanation_ar":"..."}`;

return [{ json: { prompt, body: { contents: [{ role: 'user', parts: [{ text: prompt }] }],
  generationConfig: { temperature: 0, responseMimeType: 'application/json', maxOutputTokens: 1024 } } } }];
"""),
        (440, 0),
    )

    wf.add(
        "Gemini - Generate SQL", "n8n-nodes-base.httpRequest", 4.2,
        {
            "method": "POST",
            "url": "=https://generativelanguage.googleapis.com/v1beta/models/"
                   "{{ $env.GEMINI_MODEL || 'gemini-2.5-flash' }}:generateContent",
            "authentication": "genericCredentialType",
            "genericAuthType": "httpHeaderAuth",
            "sendBody": True,
            "specifyBody": "json",
            "jsonBody": "={{ JSON.stringify($json.body) }}",
            "options": {"timeout": 45000, "retry": {"retry": {"maxTries": 2, "waitBetweenTries": 1200}}},
        },
        (660, 0),
        credentials=GEMINI_CRED,
    )

    wf.add(
        "Parse Generated SQL", "n8n-nodes-base.code", 2,
        code(r"""
const raw = $json.candidates?.[0]?.content?.parts?.[0]?.text || '';
const match = String(raw).match(/\{[\s\S]*\}/);
if (!match) return [{ json: { generated: false, reason: 'NO_JSON' } }];
try {
  const data = JSON.parse(match[0]);
  const sql = String(data.sql || '').trim();
  if (!sql) return [{ json: { generated: false, reason: 'EMPTY_SQL' } }];
  return [{ json: { generated: true, sql, explanation_en: data.explanation_en || '',
                    explanation_ar: data.explanation_ar || '', sql_source: 'gemini' } }];
} catch (e) {
  return [{ json: { generated: false, reason: 'BAD_JSON' } }];
}
"""),
        (880, 0),
    )

    wf.add("SQL Generated?", "n8n-nodes-base.if", 2, if_condition("={{ $json.generated }}", "true"),
           (1100, 0))

    wf.add(
        "Template SQL Fallback", "n8n-nodes-base.code", 2,
        code(r"""
// Deterministic SQL per intent — the demo never depends on the LLM being up.
const ctx = $('Receive Analysis Request').first().json;
const month = (col) => `substr(cast(${col} as text), 1, 7)`;
const anchor = ctx.anchor, previous = ctx.previous;
const totals = `SELECT ${month('sale_date')} AS month, SUM(total_amount) AS revenue,
       COUNT(*) AS orders, AVG(total_amount) AS avg_order_value
FROM sales WHERE order_status = 'completed'
  AND ${month('sale_date')} IN ('${previous}', '${anchor}')
GROUP BY ${month('sale_date')} ORDER BY month`;
const topProducts = `SELECT p.name_ar, p.name_en, p.category, SUM(s.total_amount) AS revenue,
       SUM(s.quantity) AS units, COUNT(*) AS orders
FROM sales s JOIN products p ON p.id = s.product_id
WHERE s.order_status = 'completed' AND ${month('s.sale_date')} = '${anchor}'
GROUP BY p.name_ar, p.name_en, p.category ORDER BY revenue DESC LIMIT 5`;
const regions = `SELECT r.name_ar, r.name_en, SUM(s.total_amount) AS revenue, COUNT(*) AS orders
FROM sales s JOIN regions r ON r.id = s.region_id
WHERE s.order_status = 'completed' AND ${month('s.sale_date')} = '${anchor}'
GROUP BY r.name_ar, r.name_en ORDER BY revenue DESC`;
const daily = `SELECT sale_date AS day, SUM(total_amount) AS revenue, COUNT(*) AS orders
FROM sales WHERE order_status = 'completed'
GROUP BY sale_date ORDER BY sale_date DESC LIMIT 90`;
const trend = `SELECT ${month('sale_date')} AS month, SUM(total_amount) AS revenue, COUNT(*) AS orders
FROM sales WHERE order_status = 'completed'
GROUP BY ${month('sale_date')} ORDER BY month`;

const byIntent = { monthly_total: totals, period_comparison: totals, decline_analysis: totals,
                   top_products: topProducts, region_performance: regions,
                   anomalies: daily, sales_trend: trend };
const sql = byIntent[ctx.intent] || totals;
return [{ json: { generated: true, sql, sql_source: 'template',
  explanation_en: 'Deterministic query built from the declared schema.',
  explanation_ar: 'استعلام قياسي مبني على مخطط قاعدة البيانات.' } }];
"""),
        (1320, 160),
    )

    wf.add("Merge SQL Sources", "n8n-nodes-base.merge", 3, {"mode": "append", "options": {}},
           (1540, 80))

    wf.add(
        "Validate SQL (Read-Only Guard)", "n8n-nodes-base.code", 2,
        code(r"""
// Same guard as backend/sql_guard.py: read-only, single statement, allow-listed tables.
let sql = String($json.sql || '').trim().replace(/;\s*$/, '');
const strip = sql.replace(/--[^\n]*/g, ' ')
                 .replace(/\/\*[\s\S]*?\*\//g, ' ')
                 .replace(/'(?:[^']|'')*'/g, " '' ")
                 .toLowerCase()
                 .replace(/\s+/g, ' ')
                 .trim();

const forbidden = ['insert','update','delete','drop','alter','truncate','create','grant','revoke',
  'copy','vacuum','attach','detach','pragma','call','do','merge','execute','commit','rollback',
  'begin','set','into','pg_sleep'];
const allowedTables = ['sales','products','regions','customers','v_monthly_sales',
  'v_product_sales','v_region_sales','reports','query_logs','information_schema'];

const problems = [];
if (/--|\/\*/.test(sql)) problems.push('SQL comments are not allowed.');
if (!/^(select|with)\b/.test(strip)) problems.push('Only SELECT / WITH ... SELECT is allowed.');
if (strip.includes(';')) problems.push('Stacked statements are not allowed.');
for (const word of forbidden) {
  if (new RegExp(`\\b${word}\\b`).test(strip)) problems.push('Forbidden keyword: ' + word.toUpperCase());
}
const referenced = [...strip.matchAll(/\b(?:from|join)\s+([a-z_][a-z0-9_]*)/g)].map((m) => m[1]);
for (const t of referenced) {
  if (!allowedTables.includes(t)) problems.push('Table not allow-listed: ' + t);
}
if (!referenced.length) problems.push('No known table referenced.');
if (!/\blimit\b/.test(strip)) sql = `${sql}\nLIMIT 5000`;

return [{ json: {
  sql, safe: problems.length === 0, problems,
  sql_source: $json.sql_source || 'gemini',
  explanation_en: $json.explanation_en || '', explanation_ar: $json.explanation_ar || ''
} }];
"""),
        (1760, 80),
        notes="A generated statement never reaches the database without passing this guard.",
    )

    wf.add("SQL Safe?", "n8n-nodes-base.if", 2, if_condition("={{ $json.safe }}", "true"),
           (1980, 80))

    wf.add(
        "Execute Analytical Query", "n8n-nodes-base.postgres", 2.5,
        pg_query("={{ $json.sql }}"),
        (2200, -40),
        credentials=PG_CRED,
        notes="Read-only PostgreSQL role; the guard already approved this statement.",
    )

    wf.add(
        "Normalize Result Rows", "n8n-nodes-base.code", 2,
        code(r"""
// PostgreSQL returns numeric columns as strings (bigint/numeric) — normalise them.
const rows = $input.all().map((i) => i.json);
const numeric = (v) => {
  if (v === null || v === undefined || v === '') return v;
  const n = Number(v);
  return Number.isFinite(n) && String(v).trim() !== '' ? n : v;
};
const clean = rows.map((row) => {
  const out = {};
  for (const [k, v] of Object.entries(row)) out[k] = numeric(v);
  return out;
});
return [{ json: { rows: clean, row_count: clean.length } }];
"""),
        (2420, -40),
    )

    wf.add(
        "Fetch Comparison Baseline", "n8n-nodes-base.postgres", 2.5,
        pg_query("SELECT substr(cast(sale_date as text), 1, 7) AS month,\n"
                 "       SUM(total_amount) AS revenue,\n"
                 "       COUNT(*)          AS orders,\n"
                 "       AVG(total_amount) AS avg_order_value,\n"
                 "       SUM(quantity)     AS units\n"
                 "FROM sales\n"
                 "WHERE order_status = 'completed'\n"
                 "  AND substr(cast(sale_date as text), 1, 7) IN (\n"
                 "    '{{ $('Receive Analysis Request').first().json.previous }}',\n"
                 "    '{{ $('Receive Analysis Request').first().json.anchor }}')\n"
                 "GROUP BY substr(cast(sale_date as text), 1, 7)\n"
                 "ORDER BY month;"),
        (2640, -40),
        credentials=PG_CRED,
        notes="Both periods aggregated in one statement (baseline for every delta).",
    )

    wf.add(
        "Fetch Dimension Breakdown", "n8n-nodes-base.postgres", 2.5,
        pg_query("SELECT substr(cast(s.sale_date as text), 1, 7) AS month, 'product' AS dimension,\n"
                 "       p.name_ar, p.name_en, p.category, SUM(s.total_amount) AS revenue,\n"
                 "       SUM(s.quantity) AS units, COUNT(*) AS orders\n"
                 "FROM sales s JOIN products p ON p.id = s.product_id\n"
                 "WHERE s.order_status = 'completed'\n"
                 "  AND substr(cast(s.sale_date as text), 1, 7) IN (\n"
                 "    '{{ $('Receive Analysis Request').first().json.previous }}',\n"
                 "    '{{ $('Receive Analysis Request').first().json.anchor }}')\n"
                 "GROUP BY 1, 2, 3, 4, 5\n"
                 "UNION ALL\n"
                 "SELECT substr(cast(s.sale_date as text), 1, 7) AS month, 'region' AS dimension,\n"
                 "       r.name_ar, r.name_en, '' AS category, SUM(s.total_amount) AS revenue,\n"
                 "       SUM(s.quantity) AS units, COUNT(*) AS orders\n"
                 "FROM sales s JOIN regions r ON r.id = s.region_id\n"
                 "WHERE s.order_status = 'completed'\n"
                 "  AND substr(cast(s.sale_date as text), 1, 7) IN (\n"
                 "    '{{ $('Receive Analysis Request').first().json.previous }}',\n"
                 "    '{{ $('Receive Analysis Request').first().json.anchor }}')\n"
                 "GROUP BY 1, 2, 3, 4, 5\n"
                 "ORDER BY dimension, revenue DESC;"),
        (2860, -40),
        credentials=PG_CRED,
        notes="Products and regions for both months in a single result set.",
    )

    wf.add(
        "Fetch Daily Series", "n8n-nodes-base.postgres", 2.5,
        pg_query("SELECT sale_date::text AS day, SUM(total_amount) AS revenue, COUNT(*) AS orders\n"
                 "FROM sales\n"
                 "WHERE order_status = 'completed'\n"
                 "GROUP BY sale_date\n"
                 "ORDER BY sale_date DESC\n"
                 "LIMIT 90;"),
        (3080, -40),
        credentials=PG_CRED,
        notes="Feeds the z-score anomaly detector (90-day window).",
    )

    wf.add(
        "Fetch Monthly Trend", "n8n-nodes-base.postgres", 2.5,
        pg_query("SELECT substr(cast(sale_date as text), 1, 7) AS month,\n"
                 "       SUM(total_amount) AS revenue,\n"
                 "       COUNT(*)          AS orders\n"
                 "FROM sales\n"
                 "WHERE order_status = 'completed'\n"
                 "GROUP BY substr(cast(sale_date as text), 1, 7)\n"
                 "ORDER BY month;"),
        (3300, -40),
        credentials=PG_CRED,
        notes="Full monthly history — powers the trend chart and the long-term view.",
    )

    wf.add(
        "Build Query Agent Output", "n8n-nodes-base.code", 2,
        code(r"""
// Assemble the structured JSON contract consumed by the Analysis Agent.
const ctx = $('Receive Analysis Request').first().json;
const primary = $('Normalize Result Rows').first().json;
const baseline = $('Fetch Comparison Baseline').all().map((i) => i.json);
const dimensions = $('Fetch Dimension Breakdown').all().map((i) => i.json);
const daily = $('Fetch Daily Series').all().map((i) => i.json);
const monthlySeries = $('Fetch Monthly Trend').all().map((i) => i.json);
const guard = $('Validate SQL (Read-Only Guard)').first().json;

const bundle = {
  primary: { rows: primary.rows, row_count: primary.row_count },
  month_totals: baseline,
  product_month: dimensions.filter((d) => d.dimension === 'product'),
  region_month: dimensions.filter((d) => d.dimension === 'region'),
  daily,
  monthly_series: monthlySeries
};
const totalRows = primary.row_count + baseline.length + dimensions.length + daily.length + monthlySeries.length;

return [{ json: {
  agent: 'data_query',
  status: 'ok',
  bundle,
  row_count: totalRows,
  errors: [],
  data_source: {
    database: 'PostgreSQL',
    tables: ['sales', 'products', 'regions', 'customers'],
    row_count: totalRows,
    primary_sql: guard.sql,
    sql_generated_by: guard.sql_source,
    explanation_ar: guard.explanation_ar,
    explanation_en: guard.explanation_en,
    period: { anchor: ctx.anchor, previous: ctx.previous }
  },
  executed: [
    { label: 'primary', sql: guard.sql, rows: primary.row_count, ok: true },
    { label: 'month_totals', sql: 'Aggregated both periods', rows: baseline.length, ok: true },
    { label: 'product_month + region_month', sql: 'Dimension breakdown (UNION ALL)', rows: dimensions.length, ok: true },
    { label: 'daily', sql: '90-day daily series', rows: daily.length, ok: true },
    { label: 'monthly_series', sql: 'Full monthly history', rows: monthlySeries.length, ok: true }
  ]
} }];
"""),
        (3520, -40),
    )

    wf.add(
        "Build SQL Rejection Output", "n8n-nodes-base.code", 2,
        code(r"""
// The guard blocked the statement: report it, never execute it.
const ctx = $('Receive Analysis Request').first().json;
const guard = $('Validate SQL (Read-Only Guard)').first().json;
return [{ json: {
  agent: 'data_query',
  status: 'rejected',
  rejected: true,
  rejection_reason: (guard.problems || []).join(' '),
  rejected_sql: guard.sql,
  bundle: { primary: { rows: [], row_count: 0 }, month_totals: [], product_month: [],
            region_month: [], daily: [], monthly_series: [] },
  row_count: 0,
  errors: guard.problems || [],
  data_source: { database: 'PostgreSQL', primary_sql: guard.sql, sql_generated_by: guard.sql_source,
                 period: { anchor: ctx.anchor, previous: ctx.previous } },
  executed: []
} }];
"""),
        (2200, 240),
        notes="Unsafe SQL terminates here with an explicit reason.",
    )

    wf.link("Receive Analysis Request", "Inspect Database Schema")
    wf.link("Inspect Database Schema", "Build Schema-Aware SQL Prompt")
    wf.link("Build Schema-Aware SQL Prompt", "Gemini - Generate SQL")
    wf.link("Gemini - Generate SQL", "Parse Generated SQL")
    wf.link("Parse Generated SQL", "SQL Generated?")
    wf.link("SQL Generated?", "Merge SQL Sources", 0, 0)
    wf.link("SQL Generated?", "Template SQL Fallback", 1)
    wf.link("Template SQL Fallback", "Merge SQL Sources", 0, 1)
    wf.link("Merge SQL Sources", "Validate SQL (Read-Only Guard)")
    wf.link("Validate SQL (Read-Only Guard)", "SQL Safe?")
    wf.link("SQL Safe?", "Execute Analytical Query", 0)
    wf.link("SQL Safe?", "Build SQL Rejection Output", 1)
    wf.link("Execute Analytical Query", "Normalize Result Rows")
    wf.link("Normalize Result Rows", "Fetch Comparison Baseline")
    wf.link("Fetch Comparison Baseline", "Fetch Dimension Breakdown")
    wf.link("Fetch Dimension Breakdown", "Fetch Daily Series")
    wf.link("Fetch Daily Series", "Fetch Monthly Trend")
    wf.link("Fetch Monthly Trend", "Build Query Agent Output")
    return wf


# ===========================================================================
# 3. ANALYSIS AGENT
# ===========================================================================
def build_analysis() -> Workflow:
    wf = Workflow("DI-AI 03 · Analysis Agent", is_sub=True)

    wf.add("Receive Query Result", "n8n-nodes-base.executeWorkflowTrigger", 1.1, {},
           (0, 0), notes="Inputs: question, language, intent, anchor, previous, plan, bundle_json.")

    wf.add(
        "Compute Period Totals & KPIs", "n8n-nodes-base.code", 2,
        code(r"""
// Pure arithmetic on the rows returned by the Data Query Agent.
const ctx = $json;
const bundle = JSON.parse(ctx.bundle_json || '{}');
const anchor = ctx.anchor, previous = ctx.previous;

const sumBy = (rows, key) => rows.reduce((a, r) => a + Number(r[key] || 0), 0);
const monthTotals = bundle.month_totals || [];
const cur = monthTotals.find((m) => String(m.month).slice(0, 7) === anchor) || {};
const prev = monthTotals.find((m) => String(m.month).slice(0, 7) === previous) || {};

const revenue = Number(cur.revenue || 0), prevRevenue = Number(prev.revenue || 0);
const orders = Number(cur.orders || 0), prevOrders = Number(prev.orders || 0);
const aov = orders ? revenue / orders : 0;
const prevAov = prevOrders ? prevRevenue / prevOrders : 0;

return [{ json: {
  anchor, previous, bundle,
  kpis: {
    revenue, previous_revenue: prevRevenue,
    change_amount: +(revenue - prevRevenue).toFixed(2),
    change_pct: prevRevenue ? +(((revenue - prevRevenue) / prevRevenue) * 100).toFixed(1) : null,
    orders, previous_orders: prevOrders, orders_change: orders - prevOrders,
    avg_order_value: +aov.toFixed(2), previous_avg_order_value: +prevAov.toFixed(2),
    aov_change_pct: prevAov ? +(((aov - prevAov) / prevAov) * 100).toFixed(1) : null,
    units: Number(cur.units || 0)
  }
} }];
"""),
        (220, 0),
    )

    wf.add(
        "Compare Periods (delta & share)", "n8n-nodes-base.code", 2,
        code(r"""
// Month-over-month comparison block returned inside the final payload.
const d = $json;
const k = d.kpis;
const revenue = k.revenue, prev = k.previous_revenue;
let trend = 'flat';
if (prev) {
  const pct = ((revenue - prev) / prev) * 100;
  trend = pct > 1 ? 'up' : pct < -1 ? 'down' : 'flat';
}
return [{ json: { ...d, comparison: {
  current_period: { month: d.anchor },
  previous_period: { month: d.previous },
  current_value: +revenue.toFixed(2),
  previous_value: +prev.toFixed(2),
  change_amount: +(revenue - prev).toFixed(2),
  change_pct: k.change_pct,
  trend
} } }];
"""),
        (440, 0),
    )

    wf.add(
        "Rank Product Contributions", "n8n-nodes-base.code", 2,
        code(r"""
// Which products explain the change? Contribution is expressed in riyals AND %.
const d = $json;
const rows = d.bundle.product_month || [];
const anchor = d.anchor, previous = d.previous;
const totalChange = Math.abs(d.kpis.change_amount) || 0;
const labels = {}, values = {};
for (const r of rows) {
  const key = r.name_ar;
  labels[key] = { ar: r.name_ar, en: r.name_en, category: r.category || '' };
  values[key] = values[key] || {};
  values[key][String(r.month).slice(0, 7)] = Number(r.revenue || 0);
}
const movers = Object.keys(values).map((key) => {
  const cur = values[key][anchor] || 0, prev = values[key][previous] || 0;
  const delta = cur - prev;
  return {
    name_ar: labels[key].ar, name_en: labels[key].en, category: labels[key].category,
    current: +cur.toFixed(2), previous: +prev.toFixed(2), delta: +delta.toFixed(2),
    change_pct: prev ? +(((cur - prev) / prev) * 100).toFixed(1) : null,
    impact_share: totalChange ? +((-delta / totalChange) * 100).toFixed(1) : null
  };
});
movers.sort((a, b) => a.delta - b.delta);
return [{ json: { ...d, products: {
  current: movers.slice().sort((a, b) => b.current - a.current),
  decliners: movers.filter((m) => m.delta < 0),
  growers: movers.slice().reverse().filter((m) => m.delta > 0)
} } }];
"""),
        (660, 0),
    )

    wf.add(
        "Rank Region Contributions", "n8n-nodes-base.code", 2,
        code(r"""
// Same logic as the product ranking, applied to regions.
const d = $json;
const rows = d.bundle.region_month || [];
const anchor = d.anchor, previous = d.previous;
const totalChange = Math.abs(d.kpis.change_amount) || 0;
const labels = {}, values = {};
for (const r of rows) {
  const key = r.name_ar;
  labels[key] = { ar: r.name_ar, en: r.name_en };
  values[key] = values[key] || {};
  values[key][String(r.month).slice(0, 7)] = Number(r.revenue || 0);
}
const movers = Object.keys(values).map((key) => {
  const cur = values[key][anchor] || 0, prev = values[key][previous] || 0;
  const delta = cur - prev;
  return {
    name_ar: labels[key].ar, name_en: labels[key].en,
    current: +cur.toFixed(2), previous: +prev.toFixed(2), delta: +delta.toFixed(2),
    change_pct: prev ? +(((cur - prev) / prev) * 100).toFixed(1) : null,
    impact_share: totalChange ? +((-delta / totalChange) * 100).toFixed(1) : null
  };
});
movers.sort((a, b) => a.delta - b.delta);
return [{ json: { ...d, regions: {
  current: movers.slice().sort((a, b) => b.current - a.current),
  decliners: movers.filter((m) => m.delta < 0),
  growers: movers.slice().reverse().filter((m) => m.delta > 0)
} } }];
"""),
        (880, 0),
    )

    wf.add(
        "Detect Daily Anomalies (z-score)", "n8n-nodes-base.code", 2,
        code(r"""
// Classic statistical anomaly detection on the daily revenue series.
const d = $json;
const series = (d.bundle.daily || [])
  .map((r) => ({ day: String(r.day).slice(0, 10), revenue: Number(r.revenue || 0) }))
  .sort((a, b) => (a.day < b.day ? -1 : 1));

const Z = 2.5, MIN_DAYS = 20;
if (series.length < MIN_DAYS) {
  return [{ json: { ...d, anomalies: { status: 'insufficient_data', anomalies: [], stats: {} } } }];
}
const mean = series.reduce((a, r) => a + r.revenue, 0) / series.length;
const variance = series.reduce((a, r) => a + Math.pow(r.revenue - mean, 2), 0) / series.length;
const stdev = Math.sqrt(variance) || 1e-9;

const flagged = series.map((r) => {
  const z = (r.revenue - mean) / stdev;
  return { ...r, z };
}).filter((r) => Math.abs(r.z) >= Z)
  .sort((a, b) => Math.abs(b.z) - Math.abs(a.z))
  .slice(0, 5)
  .map((r) => ({
    day: r.day, revenue: +r.revenue.toFixed(2), z_score: +r.z.toFixed(2),
    direction: r.z > 0 ? 'spike' : 'drop',
    deviation_pct: +(((r.revenue - mean) / mean) * 100).toFixed(1)
  }));

return [{ json: { ...d, anomalies: {
  status: 'ok', method: `daily z-score, threshold |z| >= ${Z}`,
  stats: { days: series.length, mean: +mean.toFixed(2), stdev: +stdev.toFixed(2),
           window: `${series[0].day} .. ${series[series.length - 1].day}` },
  anomalies: flagged
} } }];
"""),
        (1100, 0),
        notes="Detects unusual days without any LLM involvement.",
    )

    wf.add("Merge Analytical Views", "n8n-nodes-base.merge", 3,
           {"mode": "append", "numberInputs": 3, "options": {}}, (1320, 0),
           notes="Collects the three analysis branches; each carries the full context.")

    wf.add(
        "Prioritise Findings by Impact", "n8n-nodes-base.code", 2,
        code(r"""
// Every finding carries the numbers it came from (evidence-based, no prose guesses).
// the three merged branches each carry the full analysis context
const items = $input.all().map((i) => i.json);
const d = items.reduce((best, it) => (it.findings || it.products || it.regions) ? (it.anomalies ? it : best) : best, items[0]);
const k = d.kpis;
const findings = [];
const push = (code, severity, impact, ar, en, evidence) =>
  findings.push({ code, severity, impact: +Number(impact || 0).toFixed(2), detail_ar: ar, detail_en: en, evidence });

if (k.change_pct !== null) {
  push('headline_change', k.change_amount < 0 ? 'decline' : 'growth', Math.abs(k.change_amount),
    `تغيّرت المبيعات بنسبة ${k.change_pct}% مقارنة بالشهر السابق (${Math.round(k.previous_revenue).toLocaleString()} ← ${Math.round(k.revenue).toLocaleString()}).`,
    `Revenue changed by ${k.change_pct}% versus the previous month (${Math.round(k.previous_revenue).toLocaleString()} → ${Math.round(k.revenue).toLocaleString()}).`,
    'month_totals');
}
const topDecliner = (d.products?.decliners || [])[0];
if (topDecliner) {
  push('top_product_decline', 'decline', Math.abs(topDecliner.delta),
    `سجل «${topDecliner.name_ar}» أكبر تراجع: ${Math.round(topDecliner.delta).toLocaleString()} (${topDecliner.change_pct}%).`,
    `'${topDecliner.name_en}' was the largest decliner: ${Math.round(topDecliner.delta).toLocaleString()} (${topDecliner.change_pct}%).`,
    'product_month');
}
const topGrower = (d.products?.growers || [])[0];
if (topGrower) {
  push('top_product_growth', 'growth', Math.abs(topGrower.delta),
    `في المقابل نما «${topGrower.name_ar}» بمقدار ${Math.round(topGrower.delta).toLocaleString()} (${topGrower.change_pct}%).`,
    `By contrast, '${topGrower.name_en}' grew by ${Math.round(topGrower.delta).toLocaleString()} (${topGrower.change_pct}%).`,
    'product_month');
}
const worstRegion = (d.regions?.decliners || [])[0];
if (worstRegion) {
  push('worst_region', 'decline', Math.abs(worstRegion.delta),
    `«${worstRegion.name_ar}» ساهمت في جزء كبير من التغير: ${Math.round(worstRegion.delta).toLocaleString()} (${worstRegion.change_pct}%).`,
    `'${worstRegion.name_en}' contributed a large part of the change: ${Math.round(worstRegion.delta).toLocaleString()} (${worstRegion.change_pct}%).`,
    'region_month');
}
for (const a of (d.anomalies?.anomalies || []).slice(0, 2)) {
  push('anomaly_day', 'anomaly', Math.abs(a.revenue - (d.anomalies.stats?.mean || 0)),
    `يوم ${a.day} سجل ${a.direction === 'spike' ? 'قفزة غير طبيعية' : 'انخفاضًا غير طبيعي'} في المبيعات: ${Math.round(a.revenue).toLocaleString()} (z = ${a.z_score}).`,
    `${a.day} shows an unusual ${a.direction} in revenue: ${Math.round(a.revenue).toLocaleString()} (z = ${a.z_score}).`,
    'daily');
}
findings.sort((a, b) => b.impact - a.impact);
return [{ json: { ...d, findings } }];
"""),
        (1540, 0),
    )

    wf.add("Material Findings?", "n8n-nodes-base.if", 2,
           if_condition("={{ $json.findings.length > 0 }}", "true"), (1760, 0))

    wf.add(
        "Build Recommendations", "n8n-nodes-base.code", 2,
        code(r"""
// Actions derived from the findings — no invented numbers, no forecasts.
const d = $json;
const recs = [];
const p = (d.products?.decliners || [])[0];
if (p) recs.push({ ar: `مراجعة أسباب تراجع «${p.name_ar}» (${p.change_pct}%) خلال ${d.anchor}: الأسعار، المخزون، وفريق البيع.`,
                   en: `Review why '${p.name_en}' fell (${p.change_pct}%) in ${d.anchor}: pricing, stock and sales coverage.` });
const r = (d.regions?.decliners || [])[0];
if (r) recs.push({ ar: `طلب تقرير مفصّل عن «${r.name_ar}» لمعرفة ما إذا كان التراجع مرتبطًا بعميل أو منتج واحد.`,
                   en: `Request a detailed breakdown for '${r.name_en}' to see whether the drop is driven by one customer or product.` });
const a = (d.anomalies?.anomalies || [])[0];
if (a) recs.push({ ar: `التحقق من يوم ${a.day}: هل الشذوذ ناتج عن صفقة كبيرة أم خطأ في تسجيل الطلبات؟`,
                   en: `Verify ${a.day}: is the outlier a large deal or an order-recording error?` });
if (d.kpis.change_pct !== null && d.kpis.change_pct < -5) {
  recs.push({ ar: 'إعادة توزيع هدف الشهر القادم على المناطق والمنتجات النامية لتعويض الانخفاض.',
              en: "Re-allocate next month's target to growing regions and products to offset the decline." });
}
if (!recs.length) recs.push({ ar: 'لا توجد إجراءات عاجلة؛ يُنصح بمتابعة المؤشرات أسبوعيًا.',
                              en: 'No urgent action; continue monitoring the KPIs weekly.' });
return [{ json: { ...d, recommendations: recs.slice(0, 4) } }];
"""),
        (1980, 0),
    )

    wf.add(
        "Validate Analysis Output", "n8n-nodes-base.code", 2,
        code(r"""
// Structural validation before handing over to the Reporting Agent.
const d = $json;
const problems = [];
if (!d.kpis || typeof d.kpis.revenue !== 'number') problems.push('missing kpis.revenue');
if (!Array.isArray(d.findings)) problems.push('missing findings');
if (!Array.isArray(d.recommendations)) problems.push('missing recommendations');
const trend = (d.bundle.monthly_series || []).map((r) => ({
  month: String(r.month).slice(0, 7), revenue: Number(r.revenue || 0), orders: Number(r.orders || 0)
}));
return [{ json: {
  ...d, trend,
  valid: problems.length === 0 && d.kpis.revenue > 0,
  validation_problems: problems,
  status: d.kpis.revenue > 0 ? 'ok' : 'empty',
  agent: 'analysis'
} }];
"""),
        (2200, 0),
    )

    wf.add(
        "Fallback Low-Evidence Output", "n8n-nodes-base.code", 2,
        code(r"""
// No material change: still a valid answer, explicitly labelled as such.
const d = $json;
return [{ json: {
  ...d,
  findings: [{ code: 'no_signal', severity: 'level', impact: 0,
    detail_ar: 'لا توجد تغيرات جوهرية في الفترة المطلوبة.',
    detail_en: 'No material change was detected for the requested period.',
    evidence: 'month_totals' }],
  recommendations: [{ ar: 'متابعة المؤشرات أسبوعيًا؛ لا يوجد انحراف يستدعي تدخلًا.',
                      en: 'Keep monitoring weekly; no deviation requires action.' }],
  valid: true, status: 'ok', agent: 'analysis', validation_problems: []
} }];
"""),
        (1980, 200),
    )

    wf.link("Receive Query Result", "Compute Period Totals & KPIs")
    wf.link("Compute Period Totals & KPIs", "Compare Periods (delta & share)")
    # three genuinely parallel analyses, merged back into one context
    wf.link("Compare Periods (delta & share)", "Rank Product Contributions")
    wf.link("Compare Periods (delta & share)", "Rank Region Contributions")
    wf.link("Compare Periods (delta & share)", "Detect Daily Anomalies (z-score)")
    wf.link("Rank Product Contributions", "Merge Analytical Views", 0, 0)
    wf.link("Rank Region Contributions", "Merge Analytical Views", 0, 1)
    wf.link("Detect Daily Anomalies (z-score)", "Merge Analytical Views", 0, 2)
    wf.link("Merge Analytical Views", "Prioritise Findings by Impact")
    wf.link("Prioritise Findings by Impact", "Material Findings?")
    wf.link("Material Findings?", "Build Recommendations", 0)
    wf.link("Material Findings?", "Fallback Low-Evidence Output", 1)
    wf.link("Build Recommendations", "Validate Analysis Output")
    return wf


# ===========================================================================
# 4. REPORTING AGENT
# ===========================================================================
def build_reporting() -> Workflow:
    wf = Workflow("DI-AI 04 · Reporting Agent", is_sub=True)

    wf.add("Receive Analysis", "n8n-nodes-base.executeWorkflowTrigger", 1.1, {},
           (0, 0), notes="Inputs: question, language, intent, analysis_json, query_meta_json.")

    wf.add(
        "Build Chart Data", "n8n-nodes-base.code", 2,
        code(r"""
// Chart-ready JSON: the frontend renders it directly (no client-side reshaping).
const ctx = $json;
const a = JSON.parse(ctx.analysis_json || '{}');
const meta = JSON.parse(ctx.query_meta_json || '{}');
const lang = ctx.language || 'ar';
const AR = ['يناير','فبراير','مارس','أبريل','مايو','يونيو','يوليو','أغسطس','سبتمبر','أكتوبر','نوفمبر','ديسمبر'];
const EN = ['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'];
const label = (m) => { const y = String(m).slice(0,4), i = Number(String(m).slice(5,7)) - 1;
  return { ar: `${AR[i]} ${y}`, en: `${EN[i]} ${y}` }; };

const trend = (a.trend || []).slice(-12);
const charts = [];

if (['decline_analysis','period_comparison','region_performance','anomalies'].includes(ctx.intent)) {
  const regions = (a.regions?.current || []).slice(0, 6);
  if (regions.length) charts.push({
    id: 'region_compare', type: 'bar', title_ar: 'المبيعات حسب المنطقة', title_en: 'Sales by region',
    categories: regions.map((r) => ({ ar: r.name_ar, en: r.name_en })),
    series: [
      { name_ar: label(a.previous).ar, name_en: label(a.previous).en, data: regions.map((r) => r.previous) },
      { name_ar: label(a.anchor).ar, name_en: label(a.anchor).en, data: regions.map((r) => r.current) }
    ], unit: 'SAR', value_format: 'currency'
  });
}
if (ctx.intent === 'top_products') {
  const products = (a.products?.current || []).slice(0, 8);
  if (products.length) charts.push({
    id: 'product_share', type: 'donut', title_ar: 'توزيع الإيرادات على المنتجات',
    title_en: 'Revenue share by product',
    categories: products.map((p) => ({ ar: p.name_ar, en: p.name_en })),
    series: [{ name_ar: 'الإيرادات', name_en: 'Revenue', data: products.map((p) => p.current) }],
    unit: 'SAR', value_format: 'currency'
  });
}
if (ctx.intent === 'decline_analysis') {
  const products = (a.products?.current || []).slice(0, 6);
  if (products.length) charts.push({
    id: 'product_delta', type: 'bar', title_ar: 'التغير في مبيعات المنتجات',
    title_en: 'Product sales change',
    categories: products.map((p) => ({ ar: p.name_ar, en: p.name_en })),
    series: [{ name_ar: 'صافي التغير', name_en: 'Net change', data: products.map((p) => p.delta), color: 'delta' }],
    unit: 'SAR', value_format: 'currency'
  });
}
if (trend.length >= 2) charts.push({
  id: 'revenue_trend', type: 'line', title_ar: 'أداء المبيعات الشهري', title_en: 'Monthly sales performance',
  categories: trend.map((t) => label(t.month)),
  series: [{ name_ar: 'الإيرادات', name_en: 'Revenue', data: trend.map((t) => t.revenue) }],
  unit: 'SAR', value_format: 'currency'
});

return [{ json: { ...ctx, analysis: a, meta, lang, charts: charts.slice(0, 3) } }];
"""),
        (220, 0),
    )

    wf.add(
        "Build Narrative Prompt", "n8n-nodes-base.code", 2,
        code(r"""
// Constrained prompt: the model may only use the computed facts.
const d = $json;
const a = d.analysis, k = a.kpis || {};
const facts = {
  question: d.question, intent: d.intent, period: { anchor: a.anchor, previous: a.previous },
  revenue: k.revenue, previous_revenue: k.previous_revenue, change_pct: k.change_pct,
  orders: k.orders, avg_order_value: k.avg_order_value,
  top_decliner: (a.products?.decliners || [])[0] || null,
  top_grower: (a.products?.growers || [])[0] || null,
  worst_region: (a.regions?.decliners || [])[0] || null,
  anomalies: (a.anomalies?.anomalies || []).slice(0, 2),
  findings: (a.findings || []).map((f) => f.detail_en)
};
const prompt = `You are the REPORTING AGENT of a business intelligence platform.
Write the final executive explanation, in Arabic and in English, using ONLY these facts.
Never introduce a number that is not present. Maximum three sentences each.
Do not mention SQL, agents, JSON or the database.

FACTS:
${JSON.stringify(facts, null, 2)}

Return JSON: {"summary_ar":"...","summary_en":"..."}`;
return [{ json: { ...d, prompt, body: { contents: [{ role: 'user', parts: [{ text: prompt }] }],
  generationConfig: { temperature: 0.35, responseMimeType: 'application/json', maxOutputTokens: 700 } } } }];
"""),
        (440, 0),
    )

    wf.add(
        "Gemini - Write Narrative", "n8n-nodes-base.httpRequest", 4.2,
        {
            "method": "POST",
            "url": "=https://generativelanguage.googleapis.com/v1beta/models/"
                   "{{ $env.GEMINI_MODEL || 'gemini-2.5-flash' }}:generateContent",
            "authentication": "genericCredentialType",
            "genericAuthType": "httpHeaderAuth",
            "sendBody": True,
            "specifyBody": "json",
            "jsonBody": "={{ JSON.stringify($json.body) }}",
            "options": {"timeout": 45000, "retry": {"retry": {"maxTries": 2, "waitBetweenTries": 1200}}},
        },
        (660, 0),
        credentials=GEMINI_CRED,
    )

    wf.add(
        "Parse Narrative JSON", "n8n-nodes-base.code", 2,
        code(r"""
const raw = $json.candidates?.[0]?.content?.parts?.[0]?.text || '';
const match = String(raw).match(/\{[\s\S]*\}/);
if (!match) return [{ json: { narrative_valid: false } }];
try {
  const data = JSON.parse(match[0]);
  return [{ json: {
    narrative_valid: !!(data.summary_ar && data.summary_en),
    summary_ar: data.summary_ar || '', summary_en: data.summary_en || '', narrative_source: 'gemini'
  } }];
} catch (e) {
  return [{ json: { narrative_valid: false } }];
}
"""),
        (880, 0),
    )

    wf.add("Narrative Valid?", "n8n-nodes-base.if", 2,
           if_condition("={{ $json.narrative_valid }}", "true"), (1100, 0))

    wf.add(
        "Template Narrative Fallback", "n8n-nodes-base.code", 2,
        code(r"""
// Fallback narrative assembled from the findings (still number-accurate).
const findings = (a) => (a.findings || []).slice(0, 3);
const ctx = $('Build Chart Data').first().json;
const a = ctx.analysis;
return [{ json: {
  narrative_valid: true,
  summary_ar: findings(a).map((f) => f.detail_ar).join(' '),
  summary_en: findings(a).map((f) => f.detail_en).join(' '),
  narrative_source: 'template'
} }];
"""),
        (1320, 160),
    )

    wf.add("Merge Narrative", "n8n-nodes-base.merge", 3, {"mode": "append", "options": {}},
           (1540, 60))

    wf.add(
        "Assemble Structured Report", "n8n-nodes-base.code", 2,
        code(r"""
// Final response contract (§9 of the specification) — exactly what the UI consumes.
const ctx = $('Build Chart Data').first().json;
const narrative = $input.first().json;
const a = ctx.analysis, k = a.kpis || {};
const meta = ctx.meta || {};
const AR = ['يناير','فبراير','مارس','أبريل','مايو','يونيو','يوليو','أغسطس','سبتمبر','أكتوبر','نوفمبر','ديسمبر'];
const EN = ['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'];
const label = (m) => { const y = String(m).slice(0,4), i = Number(String(m).slice(5,7)) - 1;
  return { ar: `${AR[i]} ${y}`, en: `${EN[i]} ${y}` }; };
const money = (v) => Number(v || 0).toLocaleString('en-US', { maximumFractionDigits: 0 });

const shortAr = k.change_pct === null
  ? `إجمالي مبيعات ${label(a.anchor).ar}: ${money(k.revenue)} ر.س عبر ${k.orders} طلبًا.`
  : `${k.change_pct < 0 ? 'انخفضت' : 'ارتفعت'} مبيعات ${label(a.anchor).ar} بنسبة ${Math.abs(k.change_pct)}% لتصل إلى ${money(k.revenue)} ر.س مقابل ${money(k.previous_revenue)} ر.س في ${label(a.previous).ar}.`;
const shortEn = k.change_pct === null
  ? `Total sales for ${label(a.anchor).en}: ${money(k.revenue)} SAR across ${k.orders} orders.`
  : `Revenue ${k.change_pct < 0 ? 'fell' : 'grew'} ${Math.abs(k.change_pct)}% in ${label(a.anchor).en} to ${money(k.revenue)} SAR versus ${money(k.previous_revenue)} SAR in ${label(a.previous).en}.`;

const table = (a.products?.current || a.regions?.current || []).map((r) => ({
  name_ar: r.name_ar, name_en: r.name_en, current: r.current, previous: r.previous,
  delta: r.delta, change_pct: r.change_pct
}));

const report = {
  status: 'success', source: 'n8n', question: ctx.question, language: ctx.language,
  intent: { name: ctx.intent, confidence: Number(ctx.confidence) || 0.8, method: ctx.method || 'gemini' },
  answer: {
    title_ar: 'تحليل بيانات المبيعات — ' + label(a.anchor).ar,
    title_en: 'Sales analysis — ' + label(a.anchor).en,
    short_ar: shortAr, short_en: shortEn,
    summary_ar: narrative.summary_ar, summary_en: narrative.summary_en,
    narrative_source: narrative.narrative_source
  },
  key_metrics: [
    { key: 'revenue', label_ar: 'إجمالي المبيعات', label_en: 'Total sales', value: k.revenue, format: 'currency', delta_pct: k.change_pct },
    { key: 'orders', label_ar: 'عدد الطلبات', label_en: 'Orders', value: k.orders, format: 'integer', delta_pct: null },
    { key: 'avg_order_value', label_ar: 'متوسط قيمة الطلب', label_en: 'Average order value', value: k.avg_order_value, format: 'currency', delta_pct: k.aov_change_pct },
    { key: 'change_amount', label_ar: 'صافي التغير', label_en: 'Net change', value: k.change_amount, format: 'currency_signed', delta_pct: null }
  ],
  comparison: { current_period: { month: a.anchor, ...label(a.anchor) },
                previous_period: { month: a.previous, ...label(a.previous) },
                current_value: k.revenue, previous_value: k.previous_revenue,
                change_amount: k.change_amount, change_pct: k.change_pct },
  findings: (a.findings || []).map((f) => ({ ...f, title_ar: f.severity === 'decline' ? 'انخفاض' : f.severity === 'growth' ? 'نمو' : 'ملاحظة',
                                              title_en: f.severity === 'decline' ? 'Decline' : f.severity === 'growth' ? 'Growth' : 'Note' })),
  recommendations: a.recommendations || [],
  anomalies: a.anomalies || {},
  charts: ctx.charts,
  table: {
    columns: [
      { key: 'name_ar', ar: 'الاسم', en: 'Name', format: 'text' },
      { key: 'current', ar: 'الشهر الحالي', en: 'Current', format: 'currency' },
      { key: 'previous', ar: 'الشهر السابق', en: 'Previous', format: 'currency' },
      { key: 'delta', ar: 'التغير', en: 'Change', format: 'currency_signed' },
      { key: 'change_pct', ar: 'نسبة التغير %', en: 'Change %', format: 'percent' }
    ],
    rows: table
  },
  data_source: {
    database: meta.database || 'PostgreSQL', tables: meta.tables || [],
    row_count: meta.row_count || 0, rows_scanned: meta.row_count || 0,
    primary_sql: meta.primary_sql || '', sql_generated_by: meta.sql_generated_by || 'gemini',
    explanation_ar: meta.explanation_ar || '', explanation_en: meta.explanation_en || '',
    period: { anchor: a.anchor, previous: a.previous }, currency: 'SAR'
  },
  execution: { mode: 'n8n', started_at: new Date().toISOString(),
               agents: [{ agent: 'orchestrator', status: 'ok' }, { agent: 'data_query', status: 'ok' },
                        { agent: 'analysis', status: 'ok' }, { agent: 'reporting', status: 'ok' }] },
  warnings: [], error: null
};
return [{ json: report }];
"""),
        (1760, 60),
    )

    wf.add(
        "Persist Report", "n8n-nodes-base.postgres", 2.5,
        pg_query("INSERT INTO reports (question, language, intent, status, payload)\n"
                 "VALUES (\n"
                 "  '{{ String($json.question).replace(/'/g, \"''\") }}',\n"
                 "  '{{ $json.language }}',\n"
                 "  '{{ $json.intent.name }}',\n"
                 "  'completed',\n"
                 "  '{{ JSON.stringify($json).replace(/'/g, \"''\") }}'\n"
                 ")\n"
                 "RETURNING id;"),
        (1980, 60),
        credentials=PG_CRED,
        notes="Every answer becomes a report the manager can reopen and export.",
    )

    wf.add(
        "Attach Report ID", "n8n-nodes-base.code", 2,
        code(r"""
// The INSERT ... RETURNING id result is merged back into the report payload.
const inserted = $input.first().json;
const report = $('Assemble Structured Report').first().json;
report.report_id = Number(inserted.id || 0) || null;
report.execution.report_saved_at = new Date().toISOString();
return [{ json: report }];
"""),
        (2200, 60),
    )

    wf.add(
        "Format Final Agent Output", "n8n-nodes-base.code", 2,
        code(r"""
// Last gate: guarantee the contract fields the frontend relies on.
const r = $json;
r.execution.duration_ms = r.execution.duration_ms || 0;
r.execution.workflow = 'orchestrator → data_query → analysis → reporting';
r.execution.llm = 'gemini';
r.agent = 'reporting';
['status','question','language','intent','answer','key_metrics','comparison','findings',
 'recommendations','anomalies','charts','table','data_source','execution','warnings'].forEach((key) => {
  if (r[key] === undefined) throw new Error('FINAL_CONTRACT_MISSING: ' + key);
});
return [{ json: r }];
"""),
        (2420, 60),
    )

    wf.link("Receive Analysis", "Build Chart Data")
    wf.link("Build Chart Data", "Build Narrative Prompt")
    wf.link("Build Narrative Prompt", "Gemini - Write Narrative")
    wf.link("Gemini - Write Narrative", "Parse Narrative JSON")
    wf.link("Parse Narrative JSON", "Narrative Valid?")
    wf.link("Narrative Valid?", "Merge Narrative", 0, 0)
    wf.link("Narrative Valid?", "Template Narrative Fallback", 1)
    wf.link("Template Narrative Fallback", "Merge Narrative", 0, 1)
    wf.link("Merge Narrative", "Assemble Structured Report")
    wf.link("Assemble Structured Report", "Persist Report")
    wf.link("Persist Report", "Attach Report ID")
    wf.link("Attach Report ID", "Format Final Agent Output")
    return wf


# ===========================================================================
# 5. ERROR HANDLER
# ===========================================================================
def build_error_handler() -> Workflow:
    wf = Workflow("DI-AI 05 · Error Handler")

    wf.add("Catch Workflow Error", "n8n-nodes-base.errorTrigger", 1, {}, (0, 0),
           notes="Set this workflow in each workflow's Settings → Error Workflow.")

    wf.add(
        "Format Error Details", "n8n-nodes-base.code", 2,
        code(r"""
// Normalise the error payload so it can be logged and read by a human.
const e = $json;
return [{ json: {
  workflow: e.workflow?.name || 'unknown',
  node: e.execution?.lastNodeExecuted || 'unknown',
  message: String(e.execution?.error?.message || e.error?.message || 'unknown error').slice(0, 800),
  stack: String(e.execution?.error?.stack || '').slice(0, 1500),
  execution_id: e.execution?.id || null,
  occurred_at: new Date().toISOString()
} }];
"""),
        (220, 0),
    )

    wf.add(
        "Persist Failure Log", "n8n-nodes-base.postgres", 2.5,
        pg_query("INSERT INTO query_logs (question, generated_sql, row_count, duration_ms, status, error_message)\n"
                 "VALUES (NULL, NULL, 0, 0, 'failed',\n"
                 "  '{{ String($json.workflow + ' / ' + $json.node + ': ' + $json.message).replace(/'/g, \"''\") }}');"),
        (440, 0),
        credentials=PG_CRED,
        notes="Failures are auditable, not silent.",
    )

    wf.link("Catch Workflow Error", "Format Error Details")
    wf.link("Format Error Details", "Persist Failure Log")
    return wf


# ===========================================================================
def main() -> None:
    workflows = {
        "01_main_orchestrator.json": build_main(),
        "02_data_query_agent.json": build_data_query(),
        "03_analysis_agent.json": build_analysis(),
        "04_reporting_agent.json": build_reporting(),
        "05_error_handler.json": build_error_handler(),
    }
    total_nodes = 0
    for filename, wf in workflows.items():
        payload = wf.payload()
        (OUT / filename).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        n = len(payload["nodes"])
        total_nodes += n
        print(f"{filename:32s} nodes={n:3d}  connections={len(payload['connections']):3d}")
    print(f"{'TOTAL':32s} nodes={total_nodes:3d}")


if __name__ == "__main__":
    main()
