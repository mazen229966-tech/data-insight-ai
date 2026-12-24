# N8N SETUP — ربط الوكلاء على n8n
### (n8n Cloud أو n8n محلي) خطوة بخطوة

> هذا هو الملف الأهم للتشغيل الرسمي. اقرأ **§1** أولًا: فيه العقبة الوحيدة الحقيقية في المشروع وحلّها.

---

## 1. ⚠️ العقبة الأساسية: n8n Cloud لا يصل إلى `localhost`

إذا كانت قاعدة البيانات على جهازك (`localhost:5432`)، فإن n8n Cloud (خدمة على الإنترنت) **لا يستطيع** الوصول إليها: `localhost` من داخل n8n السحابي يعني خادم n8n نفسه، لا جهازك.

### الحل A — قاعدة بيانات سحابية مجانية (موصى به)

1. أنشئ قاعدة على **Neon** (https://neon.tech) أو **Supabase** (https://supabase.com) — الطبقة المجانية كافية تمامًا.
2. انسخ Connection String، مثل:
   ```
   postgresql://user:pass@ep-cool-name-123456.eu-central-1.aws.neon.tech/neondb?sslmode=require
   ```
3. شغّل السكربتات من جهازك:
   ```bash
   export DATABASE_URL="postgresql://user:pass@...neon.tech/neondb?sslmode=require"
   python3 scripts/init_db.py --postgres
   ```
4. في `.env` ضع نفس الرابط في `DATABASE_URL` (ليقرأ منه الخادم المحلي لوحات المؤشرات والتقارير).
5. استخدم نفس بيانات الاتصال في اعتماد PostgreSQL داخل n8n.

> **ملاحظة**: Neon/Supabase يتطلبان `sslmode=require`. داخل n8n، فعّل خيار **SSL** في الاعتماد (عادة `require` أو `verify-full` مع CA).

### الحل B — n8n محلي عبر Docker (بديل كامل بلا إنترنت)

```bash
docker compose up -d n8n db db-init      # n8n على http://localhost:5678 (admin/admin)
# في .env:  N8N_WEBHOOK_URL=http://localhost:5678/webhook/data-insight/ask
```
هنا كل شيء محلي: n8n يستطيع الوصول إلى `db:5432` داخل شبكة Docker.

### الحل C — نفق (Tunnel) مؤقت

`ngrok tcp 5432` يعرض قاعدة بياناتك للإنترنت — يعمل للعرض فقط، **لا تستخدمه في الإنتاج**.

---

## 2. استيراد الـ Workflows (5 ملفات)

الترتيب مهم لأن الـ Orchestrator ينادي الوكلاء بـ `Execute Workflow`:

| # | الملف | الاسم داخل n8n | العقد |
|---|---|---|---|
| 1 | `n8n/02_data_query_agent.json` | DI-AI 02 · Data Query Agent | 18 |
| 2 | `n8n/03_analysis_agent.json` | DI-AI 03 · Analysis Agent | 12 |
| 3 | `n8n/04_reporting_agent.json` | DI-AI 04 · Reporting Agent | 12 |
| 4 | `n8n/05_error_handler.json` | DI-AI 05 · Error Handler | 3 |
| 5 | `n8n/01_main_orchestrator.json` | DI-AI 01 · Main Orchestrator | 40 |

**كيف**: n8n → **Workflows** → زر `…` → **Import from File…** (أو `Ctrl/Cmd + O` في الواجهة الجديدة) → اختر الملف. كرّر لكل ملف.

### 2.1 ربط الوكلاء (خطوة لا يجوز نسيانها)

في كل عقدة `Execute Workflow` داخل الـ Orchestrator:

| العقدة | اربطها بـ |
|---|---|
| `Call Data Query Agent` | DI-AI 02 · Data Query Agent |
| `Call Analysis Agent` | DI-AI 03 · Analysis Agent |
| `Call Reporting Agent` | DI-AI 04 · Reporting Agent |

الملف يحتوي **عنصرًا بديلًا** `<<REPLACE_WITH_WORKFLOW_ID>>` (مع اسم الـ workflow محفوظًا للعرض). افتح كل عقدة، اختر الـ workflow من القائمة، احفظ. لا توجد طريقة برمجية آمنة لتضمين المعرّفات قبل الاستيراد — وهذا مذكور صراحة هنا بدلًا من ترك قيمة وهمية.

### 2.2 تعيين معالج الأخطاء

لكل workflow (01–04): **Settings → Error Workflow → DI-AI 05 · Error Handler**.

---

## 3. الاعتمادات / Credentials

أنشئ اعتمادين فقط:

### 3.1 `Postgres - Analytics Read-Only`

| الحقل | القيمة |
|---|---|
| Host | `ep-xxx.neon.tech` (أو `db` في Docker) |
| Database | `data_insight` |
| User | `analyst_ro` (قراءة فقط) |
| Password | من ملفك السري |
| Port | `5432` |
| SSL | `require` |

**أنشئ دور القراءة فقط** مرة واحدة بحساب مالك:

```sql
CREATE ROLE analyst_ro LOGIN PASSWORD 'STRONG_PASSWORD_HERE';
GRANT CONNECT ON DATABASE data_insight TO analyst_ro;
GRANT USAGE ON SCHEMA public TO analyst_ro;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO analyst_ro;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO analyst_ro;
-- n8n يحتاج الكتابة في جدولين فقط (التقارير والسجلات):
GRANT INSERT ON reports, query_logs TO analyst_ro;
GRANT USAGE, SELECT ON SEQUENCE reports_id_seq, query_logs_id_seq TO analyst_ro;
```

> إن أردت فصلًا تامًا: استخدم اعتمادًا ثانيًا `Postgres - Writer` لعقد `Persist Report` و`Log Execution to query_logs`. المشروع يستخدم اعتمادًا واحدًا لتسهيل العرض، والصلاحيات أعلاه هي الحد الأدنى.

### 3.2 `Gemini API Key (x-goog-api-key)`

النوع: **Header Auth**:

| الحقل | القيمة |
|---|---|
| Name | `x-goog-api-key` |
| Value | مفتاحك من https://aistudio.google.com/apikey |

يُستخدم في 4 عقد HTTP: `Gemini STT` · `Classify Intent` · `Generate SQL` · `Write Narrative`.

> **بديل**: يمكن استبدال كل عقدة HTTP بعقدة `Google Gemini Chat Model` الرسمية — لكن HTTP يبقى أوضح للشرح أمام اللجنة (ترى الطلب والاستجابة حرفيًا).

### 3.3 متغير بيئة اختياري

في n8n: **Settings → Variables** (أو متغير بيئة في Docker):
```
GEMINI_MODEL = gemini-2.5-flash
```
إن لم يُضبط، يعمل التعبير `{{ $env.GEMINI_MODEL || 'gemini-2.5-flash' }}` بالقيمة الافتراضية.

---

## 4. تشغيل الـ Webhook

1. افتح **DI-AI 01 · Main Orchestrator**.
2. راجع عقدة `Receive Analyst Question`:
   * **HTTP Method**: `POST`
   * **Path**: `data-insight/ask`
   * **Respond**: `Using 'Respond to Webhook' Node` ✅ (إلزامي، وإلا رجع الرد قبل انتهاء الوكلاء)
   * **Allowed Origins (CORS)**: أضف أصل الواجهة (مثل `http://localhost:8000`).
3. **Activate** الـ workflow (المفتاح أعلى اليمين). الوكلاء الثلاثة لا تحتاج Activation لأنها تُنادى داخليًا، لكن تركها inactive أفضل.
4. الروابط:

| النوع | الرابط | الاستخدام |
|---|---|---|
| Production | `https://YOUR-INSTANCE.app.n8n.cloud/webhook/data-insight/ask` | بعد Activate |
| Test | `https://YOUR-INSTANCE.app.n8n.cloud/webhook-test/data-insight/ask` | مرة واحدة بعد «Listen for test event» |

5. في `.env`:
   ```env
   AGENT_MODE=n8n
   N8N_WEBHOOK_URL=https://YOUR-INSTANCE.app.n8n.cloud/webhook/data-insight/ask
   # اختياري: إن أضفت تحققًا في عقدة Code استخدم:
   # N8N_WEBHOOK_TOKEN=...
   ```
6. أعد تشغيل الخادم: `cd backend && python3 -m uvicorn app:app --port 8000`.

### اختبار سريع من الطرفية

```bash
curl -X POST "https://YOUR-INSTANCE.app.n8n.cloud/webhook/data-insight/ask" \
  -H "Content-Type: application/json" \
  -d '{"question":"ما إجمالي المبيعات خلال آخر شهر؟","language":"ar"}'
```

يجب أن يعود JSON فيه `"status": "success"` و`"report_id"`.

---

## 5. الصوت عبر n8n

الواجهة ترسل الصوت إلى `/api/transcribe` (الخادم المحلي + Gemini) وتضع النص في حقل السؤال — لذلك يعمل الصوت في الوضعين بلا إعداد إضافي.

وإن أردت تحويل الصوت **داخل n8n** مباشرة (مسار `audio_base64`):

```bash
curl -X POST .../webhook/data-insight/ask -H "Content-Type: application/json" -d '{
  "audio_base64": "<BASE64 للصوت>",
  "audio_mime": "audio/webm",
  "language": "ar"
}'
```
يسلك الطلب مسار `Prepare Audio Payload → Gemini STT → Extract Transcription`، ويعيد `transcription` مع التحليل.

---

## 6. حل المشكلات / Troubleshooting

| الأعراض | السبب المرجّح | الحل |
|---|---|---|
| `404 workflow not found` | لم تُنشئ ربط `Execute Workflow` | §2.1 |
| `connect ECONNREFUSED 127.0.0.1:5432` داخل n8n Cloud | قاعدة بيانات محلية | §1 (Neon/Supabase أو Docker محلي) |
| `self signed certificate` / `no pg_hba.conf entry` | SSL مطلوب | فعّل SSL في الاعتماد (`require`) |
| الرد يعود فورًا `{ "message": "Workflow was started" }` | `Respond` غير مضبوط على `Respond to Webhook` | §4 خطوة 2 |
| `401 Invalid API key` | اعتماد Gemini خاطئ أو الاسم ليس `x-goog-api-key` | §3.2 |
| `429 quota exceeded` | حصة Gemini | سيعمل البديل rules تلقائيًا؛ أو انتظر/غيّر النموذج |
| المتصفح: `CORS policy` | طلبت n8n من المتصفح مباشرة | استخدم `AGENT_MODE=n8n` عبر الخادم المحلي (الطريق المصمّم) |
| `column "…" does not exist` | مخطط مختلف | شغّل `database/01_schema_postgres.sql` كما هو |
| `invalid input syntax for type numeric` | أرقام بصيغة عربية | النظام يرسل أرقامًا لاتينية؛ تحقق من ألا تكون عدّلت العقد |
| التقرير يُحفظ في القاعدة المحلية وليس السحابية | `DATABASE_URL` في الخادم مختلف عن اعتماد n8n | استخدم نفس القاعدة في الاثنين |
| الرد العربي مشوّش في CSV | فتح الملف بترميز خاطئ | الملف يحتوي BOM؛ افتحه بـ UTF-8 |
| أرقام مختلفة بين الوضع المحلي و n8n | قاعدة بيانات مختلفة | تأكد أن `DATABASE_URL` = اعتماد n8n |

---

## 7. ماذا يوجد داخل كل Workflow؟

| Workflow | المسار الرئيسي |
|---|---|
| **01 Main Orchestrator** | Webhook → Validate → (STT) → Normalize → Period → Intent (Gemini→rules) → Plan → Route → Data Query → Validate → Analysis → Reporting → Log → Respond (+ مسارات 422 / لا بيانات / نتيجة جزئية / استجابة مشوّهة) |
| **02 Data Query Agent** | Trigger → Inspect schema → Prompt → Gemini SQL → (fallback) → Guard → Execute → Normalize → Baseline → Dimensions → Daily → Trend → Output (+ خرج رفض SQL) |
| **03 Analysis Agent** | Trigger → KPIs → Compare → (3 فروع متوازية: منتجات/مناطق/شذوذ) → Merge → Findings → (توصيات أو حالة «لا تغير») → Validate |
| **04 Reporting Agent** | Trigger → Charts → Prompt → Gemini → (fallback) → Merge → Assemble → Persist → Attach ID → Final contract |
| **05 Error Handler** | Error Trigger → Format → Persist |

الجدول الكامل لكل عقدة (85 عقدة) في **[WORKFLOW_NODES.md](WORKFLOW_NODES.md)**.

---

## 8. التحقق قبل العرض

```bash
python3 tests/validate_workflows.py     # يتأكد من سلامة الملفات واتصالاتها وصحة JavaScript
python3 tests/test_api.py               # 37 فحصًا على الواجهة والوكلاء المحليين
curl -s localhost:8000/api/health | python3 -m json.tool    # n8n_configured: true
```

ثم من الواجهة: اسأل سؤالًا، وافتح لوحة «كيف حُسبت هذه النتيجة؟» — يجب أن يظهر `mode: n8n` داخل `execution` وأن يكون `Primary SQL` من قاعدة البيانات السحابية.
