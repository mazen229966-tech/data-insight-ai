# DATA INSIGHT AI — محلّل بيانات الأعمال الذكي (Autonomous Business Data Analyst)

نظام **Multi-Agent** يحوّل أسئلة المدير بالعربية أو الإنجليزية (نصًا أو صوتًا) إلى استعلامات SQL حقيقية على قاعدة بيانات المبيعات، ثم تحليل إحصائي فعلي، ثم رسوم بيانية وتقرير قابل للتصدير — داخل واجهة ويب مستقلة فخمة. **n8n يعمل في الخلفية، ولا يراه المستخدم إطلاقًا.**

> A multi-agent business analyst: natural-language question → **real SQL** → **real statistics** → **charts + report** in a premium bilingual web app. n8n orchestrates the agents behind the scenes; the browser only talks to the app's own JSON API.

<p align="center">
  <img src="docs/architecture.png" alt="DATA INSIGHT AI — architecture" width="100%" />
</p>

---

## 1. لمحة سريعة / At a glance

| | |
|---|---|
| **الوكلاء** | 4 أدوار منفصلة فعليًا: Orchestrator · Data Query · Analysis · Reporting |
| **n8n** | 5 ملفات Workflows قابلة للاستيراد — **85 عقدة** موصولة ومُتحقَّق منها برمجيًا |
| **قاعدة البيانات** | PostgreSQL (و SQLite للعرض السريع) — 1,962 عملية بيع على 14 شهرًا |
| **الذكاء الاصطناعي** | Google Gemini: تصنيف النية + توليد SQL + صياغة التقرير + تحويل الصوت إلى نص |
| **الواجهة** | Dark Premium · RTL/LTR · 4 صفحات · رسوم SVG تفاعلية مكتوبة يدويًا (بدون مكتبات خارجية) |
| **الاختبارات** | 37 فحصًا آليًا + تحقق على PostgreSQL + تحقق من صحة 85 عقدة n8n |
| **بدون مفاتيح API** | النظام يعمل بالكامل بمنطق حتمي (rules) — عرض آمن دون إنترنت |

**نتيجة حقيقية من قاعدة البيانات** (أكتوبر 2026): مبيعات **424,992.21 ر.س** عبر **130** طلبًا، بانخفاض **−22.2%** عن سبتمبر (546,214.67 ر.س)، بسبب تراجع «حزمة تحليل الأعمال برو» (−67.5%) وانهيار «المنطقة الشمالية» (−74.4%)، مع اكتشاف يوم شاذ إحصائيًا في 2026-09-17 (z = 5.06).

---

## 2. التشغيل السريع (3 أوامر — بدون n8n وبدون مفاتيح)

```bash
pip install -r requirements.txt
python3 scripts/init_db.py --sqlite          # ينشئ قاعدة البيانات + 1,962 سجلًا
cd backend && python3 -m uvicorn app:app --host 0.0.0.0 --port 8000
```

افتح: **http://localhost:8000** — الواجهة والخادم على نفس المنفذ (لا مشاكل CORS).

اسأل: «لماذا انخفضت المبيعات هذا الشهر مقارنة بالشهر الماضي؟» — ستحصل على الإجابة من قاعدة البيانات، مع الاستعلام المنفَّذ ظاهرًا أسفل كل نتيجة (شفافية الوكلاء).

### التشغيل على PostgreSQL (المسار الحقيقي للمشروع)

```bash
cp .env.example .env
# ضع في .env المفتاح:  DATABASE_URL=postgresql://analyst_ro:PASS@HOST:5432/data_insight
python3 scripts/init_db.py --postgres
python3 tests/test_postgres.py               # يتحقق من التطابق على PostgreSQL
cd backend && python3 -m uvicorn app:app --port 8000
```

### التشغيل الكامل (PostgreSQL + n8n + الواجهة) بأمر واحد

```bash
cp .env.example .env        # أضف GEMINI_API_KEY (اختياري)
docker compose up -d --build
# الواجهة: http://localhost:8000   |   n8n: http://localhost:5678 (admin/admin)
```
ثم استورد ملفات `n8n/*.json` مرة واحدة — التفاصيل في **[docs/N8N_SETUP.md](docs/N8N_SETUP.md)**.

---

## 3. المعمارية / Architecture

```
 Browser (HTML/CSS/JS, AR+EN, RTL/LTR)
        │  same-origin JSON (/api/ask, /api/dashboard, /api/reports …)
        ▼
 Local API — FastAPI  (backend/app.py)      ← لا مفاتيح ولا كلمات مرور في الواجهة
        │  AGENT_MODE=n8n                 AGENT_MODE=local
        ▼                                    ▼
 n8n Webhook                          الوكلاء الأربعة داخل Python
   ├─ 01 Main Orchestrator (40 عقدة)
   ├─ 02 Data Query Agent   (18)  ──► PostgreSQL (قراءة فقط) + Gemini (SQL)
   ├─ 03 Analysis Agent     (12)  ──► حساب/مقارنة/z-score
   ├─ 04 Reporting Agent    (12)  ──► رسوم + صياغة + حفظ التقرير
   └─ 05 Error Handler       (3)
```

الوضعان يُنتجان **نفس عقد JSON** بالكامل، لذلك الواجهة لا تتغير:

| | `AGENT_MODE=local` | `AGENT_MODE=n8n` |
|---|---|---|
| الوكلاء | Python داخل الخادم | Workflows n8n (4 وكلاء منفصلون) |
| يحتاج n8n؟ | لا | نعم |
| يحتاج مفتاح Gemini؟ | لا (rules) | نعم للـ LLM، ويعمل ببديل rules بدونه |
| الاستخدام | عرض سريع / تطوير | العرض الرسمي أمام اللجنة |

### أدوار الوكلاء الأربعة

| الوكيل | المسؤولية | المخرجات |
|---|---|---|
| **1. Orchestrator** | فهم السؤال، تصنيف النية (7 نوايا)، تحديد الفترة، بناء خطة المهمة وتوجيهها | `intent`, `confidence`, `plan`, `period` |
| **2. Data Query Agent** | فحص المخطط الحقيقي، توليد SQL، التحقق الأمني، التنفيذ، إرجاع صفوف منظّمة | `bundle` (صفوف + SQL + عدّادات) |
| **3. Analysis Agent** | المؤشرات، الفروق الشهرية، مساهمة المنتجات/المناطق، اكتشاف الشذوذ z-score، ترتيب النتائج بالأثر | `kpis`, `findings`, `recommendations` |
| **4. Reporting Agent** | بيانات الرسوم، الصياغة المقيّدة بالأرقام، حفظ التقرير، عقد الاستجابة النهائي | `charts`, `answer`, `table`, `report_id` |

التفاصيل الكاملة في **[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)** · جرد العقد الـ85 في **[docs/WORKFLOW_NODES.md](docs/WORKFLOW_NODES.md)**.

---

## 4. الواجهة / The web app

| الصفحة | المحتوى |
|---|---|
| **لوحة المؤشرات** | إجمالي المبيعات · عدد الطلبات · متوسط قيمة الطلب · نسبة النمو · رسم شهري · توزيع المنتجات · المناطق · أحدث التحليلات |
| **المحلّل الذكي** | حقل سؤال + تسجيل صوتي + رفع ملف صوتي، مؤشر تقدم يمر على الوكلاء الأربعة، إجابة + رسوم + نتائج + توصيات + جدول + **لوحة شفافية تعرض SQL المنفَّذ ومدته** |
| **التقارير** | كل تحليل محفوظ تلقائيًا، يُفتح بكامل تفاصيله، تصدير **CSV** وتصدير **PDF** |
| **قاعدة البيانات** | الجداول، عدد السجلات، المخطط، آخر عملية بيع، إجمالي الإيرادات |

<p align="center">
  <img src="docs/screenshots/01-dashboard-ar.png" width="49%" alt="Dashboard AR" />
  <img src="docs/screenshots/09-dashboard-en.png" width="49%" alt="Dashboard EN" />
</p>
<p align="center">
  <img src="docs/screenshots/04-analyst-result-ar.png" width="49%" alt="Analyst result AR" />
  <img src="docs/screenshots/10-analyst-result-en.png" width="49%" alt="Analyst result EN" />
</p>

كل اللقطات في **[docs/screenshots/](docs/screenshots/)** (تم التقاطها باختبار آلي حقيقي — `tests/screenshots.js`).

**تصدير PDF**: يُنفَّذ من المتصفح (Print → Save as PDF) عبر ورقة أنماط طباعة مخصّصة — لأن هذا هو الأسلوب الوحيد الذي يعطي عربية سليمة الاتجاه داخل PDF دون تضمين محرّك تشكيل حروف. زر «تصدير PDF» في كل نتيجة يستدعي هذه الورقة.

---

## 5. هيكل المشروع / Project structure

```
data-insight-ai/
├── backend/                     # API + الوكلاء المحليون
│   ├── app.py                   # FastAPI: /api/ask, /api/dashboard, /api/reports …
│   ├── pipeline.py              # تشغيل الوكلاء الأربعة محليًا + عقد الاستجابة
│   ├── agents/                  # orchestrator · data_query · analysis · reporting
│   ├── db.py                    # PostgreSQL/SQLite بمستوى وصول واحد
│   ├── sql_guard.py             # درع SQL: SELECT فقط · قائمة جداول · LIMIT
│   ├── llm.py                   # Gemini (نص + JSON + صوت)
│   ├── n8n_runner.py            # بروكسي إلى n8n (يحل CORS ويخفي المفاتيح)
│   ├── data/data_insight.db     # قاعدة SQLite للعرض السريع
│   └── Dockerfile
├── frontend/                    # بدون أي مكتبة خارجية
│   ├── index.html
│   ├── css/styles.css           # نظام تصميم داكن + RTL/LTR + طباعة PDF
│   └── js/  app.js · charts.js · api.js · i18n.js · demo-data.js
├── database/
│   ├── 01_schema_postgres.sql   # المخطط + الفهارس + Views + دور القراءة فقط
│   ├── 01_schema_sqlite.sql     # نفس النموذج المنطقي
│   └── 02_seed.sql              # 1,962 عملية بيع (مُولَّدة برمجيًا)
├── n8n/                         # 5 ملفات جاهزة للاستيراد (85 عقدة)
├── scripts/                     # init_db · generate_seed · build_demo_data · build_n8n_workflows
├── tests/                       # test_api · test_postgres · validate_workflows · screenshots.js
├── docs/                        # ARCHITECTURE · N8N_SETUP · DEPLOYMENT · TESTING · DEMO_SCRIPT …
├── docker-compose.yml · Makefile · requirements.txt · .env.example
```

---

## 6. الـ API

| الطريقة | المسار | الوظيفة |
|---|---|---|
| `POST` | `/api/ask` | `{question, language}` → تحليل كامل عبر الوكلاء |
| `POST` | `/api/transcribe` | ملف صوتي → `{text, language}` |
| `POST` | `/api/ask/audio` | ملف صوتي → نسخ + تحليل كامل |
| `GET` | `/api/dashboard` | مؤشرات الشهر الأحدث + 14 شهرًا + منتجات + مناطق |
| `GET` | `/api/data` | الجداول، عدد السجلات، المخطط، آخر تحديث |
| `GET` | `/api/reports` | سجل التحليلات |
| `GET` | `/api/reports/{id}` | تقرير كامل (JSON محفوظ) |
| `GET` | `/api/reports/{id}/csv` | تصدير CSV (UTF-8 BOM → يفتح سليمًا في Excel العربي) |
| `GET` | `/api/health` · `/api/config` | الحالة والإعدادات العامة (بدون أسرار) |

نموذج الاستجابة النهائي (مبسّط):

```json
{
  "status": "success",
  "question": "لماذا انخفضت المبيعات هذا الشهر؟",
  "language": "ar",
  "intent": {"name": "decline_analysis", "confidence": 0.92, "method": "gemini"},
  "answer": {"title_ar": "تحليل أسباب الانخفاض — أكتوبر 2026", "short_ar": "…", "summary_ar": "…"},
  "key_metrics": [{"key": "revenue", "value": 424992.21, "delta_pct": -22.2}],
  "comparison": {"current_value": 424992.21, "previous_value": 546214.67, "change_pct": -22.2},
  "findings": [{"severity": "decline", "detail_ar": "…", "evidence": "product_month"}],
  "anomalies": {"status": "ok", "anomalies": [{"day": "2026-09-17", "z_score": 5.06}]},
  "charts": [{"type": "bar"}, {"type": "line"}],
  "data_source": {"primary_sql": "SELECT …", "sql_generated_by": "gemini", "rows_scanned": 145},
  "execution": {"mode": "local-python", "duration_ms": 78, "agents": [...]},
  "report_id": 7
}
```

---

## 7. الاختبارات / Testing

```bash
python3 tests/test_api.py              # 37 فحصًا: نص/صوت/عربي/إنجليزي/مقارنة/شذوذ/أخطاء/CSV
python3 tests/validate_workflows.py    # تحقق من 85 عقدة n8n + صحة JavaScript + عدم وجود عقد ميتة
python3 tests/test_postgres.py         # تطابق النتائج على PostgreSQL (يتطلب DATABASE_URL)
node tests/screenshots.js              # لقطات + تحقق من الواجهة في متصفح حقيقي
```

نتائج آخر تشغيل (محفوظة في `docs/evidence/`):

```
SQLite + API :  37 PASSED / 0 FAILED
PostgreSQL   :  نفس الأرقام تمامًا (424,992.21 · 130 · −22.2%)
n8n          :  5 workflows · 85 nodes · 39 Code nodes (صحة JavaScript) · OK
UI           :  12 لقطة · 7 تأكيدات · 0 أخطاء في الـ console
```

مصفوفة الاختبار الكاملة وحالات الحواف في **[docs/TESTING.md](docs/TESTING.md)**.

---

## 8. الإعدادات / Configuration

| المتغير | الوصف | افتراضي |
|---|---|---|
| `DATABASE_URL` | PostgreSQL (فارغ ⇒ SQLite) | — |
| `GEMINI_API_KEY` | مفتاح Google AI Studio (نص + صوت) | — |
| `GEMINI_MODEL` | النموذج | `gemini-2.5-flash` |
| `AGENT_MODE` | `local` أو `n8n` | `local` |
| `N8N_WEBHOOK_URL` | رابط الـ webhook في n8n | — |
| `N8N_WEBHOOK_TOKEN` | رأس أمان اختياري `X-Webhook-Token` | — |
| `CURRENCY` | العملة في كل التقارير | `SAR` |
| `QUERY_ROW_LIMIT` | سقف الصفوف لكل استعلام | `5000` |
| `STT_MAX_MB` · `STT_ENABLED` | حدود الصوت | `15` · `true` |
| `API_TOKEN` | حماية اختيارية لـ API | — |

كل القيم في `.env.example` — **لا توجد أي بيانات اعتماد حقيقية داخل الملفات**. أماكن الاعتماد في n8n فمعلّمة بوضوح: `Postgres - Analytics Read-Only` و`Gemini API Key (x-goog-api-key)`.

---

## 9. ملاحظات أمنية / Security

* **قراءة فقط**: دور PostgreSQL مخصص `analyst_ro` بصلاحية `SELECT` فقط (السكربت يوضح إنشاءه).
* **درع SQL مزدوج** (Python + n8n): `SELECT/WITH` فقط، جملة واحدة، لا تعليقات `--`، لا كلمات `INSERT/UPDATE/DELETE/DROP…`، قائمة جداول مسموحة، و`LIMIT` تلقائي.
* **لا أسرار في المتصفح**: الواجهة تنادي `/api/*` فقط؛ مفاتيح Gemini وقاعدة البيانات تبقى في الخادم.
* **حماية من الحقن في n8n**: كل قيمة تُدخل في استعلام تُهرَّب بـ `replace(/'/g, "''")`.
* **تصغير البيانات**: الصفوف محدودة، والأعمدة المالية تُعاد كأرقام لا نصوص.
* **السجلات**: كل سؤال يُسجَّل في `query_logs` (السؤال، SQL، عدد الصفوف، الحالة) — تدقيق كامل.

---

## 10. حدود معروفة (بصراحة) / Known limitations

1. **n8n Cloud لا يستطيع الوصول إلى `localhost`** — لذلك مسار المشروع الرسمي يستخدم قاعدة سحابية مجانية (Neon / Supabase). البديل: n8n محلي عبر Docker (مشمول). التفاصيل والحلول خطوة بخطوة في [docs/N8N_SETUP.md](docs/N8N_SETUP.md).
2. **بدون مفتاح Gemini** يعمل النظام بمنطق حتمي (rules) — صحيح رقميًا، لكن الصياغة تصبح قالبية لا لغوية. الواجهة تُظهر ذلك صراحة (`rules` / `number-grounded template`).
3. **الصوت** يحتاج مفتاح Gemini (نفس المفتاح). عند غيابه يظهر زر التسجيل رسالة واضحة، وليس فشلًا صامتًا.
4. **الفترة المرجعية** = آخر شهر مكتمل **موجود في البيانات** (أكتوبر 2026)، لا تاريخ اليوم — لأن بيانات العرض لا تُحدَّث تلقائيًا. القرار موثّق في الكود والتعليقات.
5. **تصدير PDF** يتم عبر المتصفح (سلوك مقصود لسلامة العربية).
6. **لا تنبؤ ولا أنظمة توصية معقدة** — بقرار من صاحب المشروع للحفاظ على تركيز العرض.

---

## 11. مطابقة التسليمات مع المواصفات

| المطلوب (§11) | الموجود |
|---|---|
| 1. Workflow رئيسي | `n8n/01_main_orchestrator.json` — 40 عقدة |
| 2. ثلاثة وكلاء منفصلون | `02_data_query_agent.json` (18) · `03_analysis_agent.json` (12) · `04_reporting_agent.json` (12) |
| 3. سكربت إنشاء القاعدة | `database/01_schema_postgres.sql` (+ SQLite) |
| 4. بيانات تجريبية | `database/02_seed.sql` — 1,962 عملية بيع / 14 شهرًا |
| 5. كود الواجهة | `frontend/` كاملًا |
| 6. كود الـ API | `backend/` (FastAPI) |
| 7. `.env.example` | ✅ |
| 8. `requirements.txt` | ✅ (وDockerfile) |
| 9. تعليمات التثبيت | هذا الملف + `docs/DEPLOYMENT.md` |
| 10. README للمعمارية والوصلات | هذا الملف + `docs/ARCHITECTURE.md` + `docs/WORKFLOW_NODES.md` |
| 11. تعليمات الاختبار | `docs/TESTING.md` + `tests/` |
| 12. أسئلة وأمثلة مخرجات | `docs/EXAMPLE_QUESTIONS.md` |
| + معالج أخطاء | `n8n/05_error_handler.json` + مسارات خطأ داخلية |
| + دليل عرض عملي | `docs/DEMO_SCRIPT.md` |

---

## 12. خريطة التوثيق / Documentation map

| الملف | المحتوى |
|---|---|
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | المعمارية، عقود الوكلاء، المخطط، درع SQL، الرياضيات |
| [docs/N8N_SETUP.md](docs/N8N_SETUP.md) | استيراد الـ workflows، الاعتمادات، الروابط، حل المشكلات |
| [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) | تشغيل محلي / PostgreSQL / Docker / سحابي |
| [docs/TESTING.md](docs/TESTING.md) | مصفوفة الاختبار + النتائج الفعلية + حالات الحواف |
| [docs/EXAMPLE_QUESTIONS.md](docs/EXAMPLE_QUESTIONS.md) | 12 سؤالًا بمخرجاتها الحقيقية |
| [docs/DEMO_SCRIPT.md](docs/DEMO_SCRIPT.md) | نص العرض أمام اللجنة خطوة بخطوة + أسئلة متوقعة |
| [docs/WORKFLOW_NODES.md](docs/WORKFLOW_NODES.md) | جدول يشرح وظيفة كل عقدة من الـ85 |
| [docs/screenshots/](docs/screenshots/) | 12 لقطة شاشة (عربي/إنجليزي/هاتف) |
| [docs/evidence/](docs/evidence/) | سجلات تشغيل حقيقية (SQLite · PostgreSQL · n8n) |

---

**الحالة:** يعمل من طرف إلى طرف — السؤال في الواجهة ← استعلام SQL حقيقي على قاعدة البيانات ← تحليل إحصائي ← رسم بياني وتقرير محفوظ وقابل للتصدير. تم التحقق على SQLite وPostgreSQL، وتم التحقق من صحة كل عقد n8n برمجيًا.
