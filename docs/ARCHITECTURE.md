# ARCHITECTURE — DATA INSIGHT AI
### المعمارية الهندسية بالتفصيل

> الرسم العام: [`docs/architecture.svg`](architecture.svg) · صورة: [`docs/architecture.png`](architecture.png)

---

## 1. الطبقات / Layers

| الطبقة | المكوّن | المسؤولية | لا يعرف |
|---|---|---|---|
| 1 · العرض | `frontend/` (HTML/CSS/JS) | 4 صفحات، عربية/إنجليزية، RTL/LTR، رسوم SVG | أي جدول أو استعلام أو مفتاح |
| 2 · الخادم | `backend/app.py` (FastAPI) | التحقق، التوجيه، التخزين المؤقت للتقارير، تقديم الواجهة | — |
| 3 · التنسيق | n8n (4 وكلاء + معالج أخطاء) **أو** `backend/pipeline.py` | تنفيذ الوكلاء وتمرير العقود بينها | تفاصيل شكل الرسوم |
| 4 · البيانات والذكاء | PostgreSQL · Gemini | الصفوف الحقيقية · الفهم واللغة | — |

**لماذا طبقة خادم محلية بين المتصفح و n8n؟**

1. **CORS**: الواجهة على `localhost:8000` و n8n على `*.app.n8n.cloud` — المتصفح كان سيمنع الطلب. الخادم يمرّر الطلب من نفس الأصل.
2. **الأسرار**: رمز الـ webhook (`X-Webhook-Token`) يبقى في الخادم.
3. **المرونة**: `AGENT_MODE=local|n8n` يبدّل محرك الوكلاء دون تغيير سطر واحد في الواجهة.

---

## 2. دورة حياة الطلب / Request lifecycle

```
1  الواجهة: POST /api/ask {question, language}
2  FastAPI:   تحقق من الطول (3..800 حرف) ثم AGENT_MODE
3  Webhook:   يستقبل {question|audio_base64, language, session_id}
4  Validate:  تحقق بنيوي + تحديد نوع الإدخال (text | audio)
5  (صوت)     Prepare Audio → Gemini STT → Extract Transcription
6  Normalize: توحيد المسافات + كشف اللغة (نسبة الحروف العربية/اللاتينية)
7  Anchor:    SELECT MAX(sale_date) → أحدث شهر مكتمل في البيانات
8  Intent:    Gemini (JSON) → وإن فشل: محرك كلمات مفتاحية عربي/إنجليزي
9  Plan:      تحويل النية إلى خطة صريحة (needs_comparison/products/regions/anomalies)
10 Route:     Switch: deep scan (90 يومًا) أو quick metric
11 Query:     فحص المخطط → توليد SQL → درع التحقق → تنفيذ → تطبيع الصفوف
12 Analysis:  مؤشرات + فروق + مساهمات + z-score → نتائج مرتّبة بالأثر
13 Reporting: رسوم + صياغة مقيّدة بالأرقام + حفظ + عقد الاستجابة
14 Response:  JSON واحد → الواجهة ترسمه (رسوم، جدول، شفافية SQL)
```

كل خطوة تُوقَّت وتُعاد في `execution.agents[]`، وتُسجَّل في `query_logs`.

---

## 3. عقود الوكلاء / Agent contracts

### 3.1 Orchestrator → Data Query Agent

```json
{
  "question": "لماذا انخفضت المبيعات في المنطقة الشمالية؟",
  "language": "ar",
  "intent": "decline_analysis",
  "confidence": 0.92,
  "method": "gemini",
  "anchor": "2026-10",
  "previous": "2026-09",
  "plan": {"needs_comparison": true, "needs_products": true,
           "needs_regions": true, "needs_daily_anomalies": true,
           "focus_region": {"id": 2, "ar": "المنطقة الشمالية", "en": "North"}}
}
```

### 3.2 Data Query Agent → Analysis Agent

```json
{
  "agent": "data_query",
  "row_count": 145,
  "bundle": {
    "primary": {"rows": [{"month": "2026-10", "revenue": 424992.21, "orders": 130}], "row_count": 2},
    "month_totals":   [{"month": "2026-09", "revenue": 546214.67, "orders": 135}, "…"],
    "product_month":  [{"month": "2026-10", "name_ar": "…", "revenue": 76215.01}],
    "region_month":   [{"month": "2026-10", "name_ar": "المنطقة الشمالية", "revenue": 35804.1}],
    "daily":          [{"day": "2026-09-17", "revenue": 51939.4}],
    "monthly_series": [{"month": "2025-09", "revenue": 397412.3}]
  },
  "data_source": {"primary_sql": "SELECT …", "sql_generated_by": "gemini", "database": "PostgreSQL"}
}
```

### 3.3 Analysis Agent → Reporting Agent

```json
{
  "kpis": {"revenue": 424992.21, "previous_revenue": 546214.67, "change_amount": -121222.46,
           "change_pct": -22.2, "orders": 130, "avg_order_value": 3269.17},
  "products": {"decliners": [{"name_ar": "حزمة تحليل الأعمال برو", "delta": -157997.93,
                              "change_pct": -67.5, "impact_share": 130.3}]},
  "regions":  {"decliners": [{"name_ar": "المنطقة الشمالية", "delta": -104319.0,
                              "change_pct": -74.4, "impact_share": 86.1}]},
  "anomalies": {"status": "ok", "method": "daily z-score, threshold |z| >= 2.5",
                "anomalies": [{"day": "2026-09-17", "revenue": 51939.4, "z_score": 5.06}]},
  "findings": [{"code": "top_product_decline", "severity": "decline",
                "impact": 157997.93, "detail_ar": "…", "evidence": "product_month"}],
  "recommendations": [{"ar": "…", "en": "…"}]
}
```

### 3.4 Reporting Agent → الواجهة

انظر القسم 6 في [README](../README.md#6-الـ-api) — نفس البنية من n8n ومن الوضع المحلي.

---

## 4. تصنيف النوايا / Intent taxonomy

| النية | أمثلة | الاستعلام الأساسي | تحليلات مطلوبة |
|---|---|---|---|
| `monthly_total` | «إجمالي المبيعات آخر شهر» | تجميع الشهر الأحدث | منتجات + مناطق |
| `period_comparison` | «قارن الشهر الحالي بالسابق» | تجميع شهرين | مقارنة + منتجات + مناطق |
| `decline_analysis` | «لماذا انخفضت…» | تجميع شهرين | مقارنة + منتجات + مناطق + شذوذ يومي |
| `top_products` | «أكثر 3 منتجات» | ترتيب المنتجات | منتجات |
| `region_performance` | «أقل منطقة» | ترتيب المناطق | مناطق + مقارنة |
| `anomalies` | «تغيرات غير طبيعية» | سلسلة يومية 90 يومًا | z-score |
| `sales_trend` | «اتجاه المبيعات» | 12 شهرًا | اتجاه |

**الترتيب عند التعادل**: `decline_analysis > period_comparison > anomalies > region_performance > top_products > sales_trend > monthly_total`.

---

## 5. قاعدة البيانات / Data model

```
regions(id, name_en, name_ar, code)
products(id, name_en, name_ar, category, unit_price)
customers(id, full_name, email, city, segment)
sales(id, product_id→products, customer_id→customers, region_id→regions,
      quantity, unit_price, total_amount, sale_date, order_status)
reports(id, question, language, intent, status, payload, created_at)
query_logs(id, question, generated_sql, row_count, duration_ms, status, error_message, created_at)
```

* `order_status ∈ {completed, pending, cancelled}` — **المؤشرات تحسب `completed` فقط**، والطلبات المستثناة تُذكر كملاحظة في التقرير (شفافية).
* Views مساعدة: `v_monthly_sales`, `v_product_sales`, `v_region_sales`.
* الفهارس على `sale_date`, `product_id`, `region_id`, `order_status`.
* البيان التجريبي: **1,962** عملية بيع، 2025-09-01 → 2026-10-31، 7 منتجات، 5 مناطق، 40 عميلًا.

### الفترة المرجعية (قرار تصميمي مهم)

```
anchor    = MAX(sale_date) → "2026-10"      (آخر شهر مكتمل في البيانات)
previous  = الشهر السابق   → "2026-09"
```

لماذا لا نستخدم تاريخ اليوم؟ لأن بيانات العرض ثابتة؛ لو استخدمنا `CURRENT_DATE` (نوفمبر 2026) لكان «الشهر الحالي» شبه فارغًا (يومان) وتصبح كل المقارنات بلا معنى. في نظام إنتاجي حقيقي يُمرَّر `anchor` من التقويم وتظل بقية السلسلة كما هي.

---

## 6. الرياضيات / Analysis formulas

| المقياس | الصيغة |
|---|---|
| نسبة التغير | `change_pct = (current − previous) / previous × 100` (وتُترك `null` إذا كان السابق صفرًا) |
| متوسط قيمة الطلب | `AOV = revenue / orders` |
| مساهمة بُعد في التغير | `impact_share = −delta_dimension / |change_amount| × 100` — قد تتجاوز 100% إذا عوّضت أبعاد أخرى الانخفاض (تُشرح في التقرير بهذه الصياغة) |
| الشذوذ اليومي | `z = (revenue_day − μ) / σ` على نافذة 90 يومًا، `μ` المتوسط و`σ` الانحراف المعياري للسكان؛ يُعلَّم `|z| ≥ 2.5` بحد أدنى 20 يومًا |
| ترتيب النتائج | حسب `|الأثر بالريال|` تنازليًا — لا حسب ترتيب النص |

كل نتيجة (`finding`) تحمل حقل `evidence` يشير إلى الاستعلام الذي أنتجها (`month_totals` / `product_month` / `region_month` / `daily`) — لا عبارة بلا رقم.

---

## 7. درع SQL / SQL guard

ملف واحد للمنطق في بايثون (`backend/sql_guard.py`) ونظيره داخل عقدة n8n:

| القاعدة | مثال مرفوض |
|---|---|
| `SELECT` أو `WITH … SELECT` فقط | `UPDATE sales SET …` |
| جملة واحدة (لا `;`) | `SELECT 1; DROP TABLE sales` |
| لا تعليقات | `SELECT … -- ; DROP TABLE sales` |
| لا كلمات محظورة | `insert, update, delete, drop, alter, truncate, create, grant, revoke, copy, vacuum, attach, pragma, call, do, merge, execute, commit, rollback, begin, set, into, pg_sleep` |
| جداول من قائمة بيضاء | `pg_catalog.pg_user`, `secret_table` |
| `LIMIT` تلقائي | أي استعلام بلا حد |
| تهريب القيم | كل قيمة تُنفَّذ داخل استعلام n8n تُهرَّب `'` → `''` |

بالإضافة إلى: **دور قاعدة بيانات للقراءة فقط** (`analyst_ro`) و`SET TRANSACTION READ ONLY` على جلسة psycopg2.

---

## 8. التكافؤ بين الوضعين / Local ⇄ n8n parity

| الجانب | local (Python) | n8n |
|---|---|---|
| تصنيف النية | Gemini + rules | Gemini + rules (نفس القوائم) |
| توليد SQL | Gemini + قوالب | Gemini + قوالب |
| التحقق | `sql_guard.py` | عقدة `Validate SQL (Read-Only Guard)` |
| التنفيذ | `db.run_query` | عقد Postgres (4 استعلامات مساندة) |
| التحليل | `agents/analysis.py` | 4 عقد Code + Merge |
| الرسوم | `agents/reporting.py` | عقدة `Build Chart Data` |
| الحفظ | `db.save_report` | عقدة `Persist Report` |
| العقد النهائي | `pipeline.run()` | `Format Final Agent Output` |

الواجهة لا تفرّق — لذلك تصلح النسخة المحلية كخطة بديلة (fallback) تلقائية إذا تعذّر الوصول إلى n8n أثناء العرض.

---

## 9. الشبكات والمنافذ / Ports & networking

| المكوّن | المنفذ | ملاحظة |
|---|---|---|
| FastAPI + الواجهة | 8000 | يخدم `frontend/` من نفس الأصل |
| PostgreSQL | 5432 | محليًا؛ وفي السحابة عبر SSL |
| n8n | 5678 | محليًا عبر Docker؛ أو `*.app.n8n.cloud` |

* لا يحتاج المتصفح أي وصول مباشر إلى قاعدة البيانات أو n8n.
* إن استُخدمت الواجهة من منفذ آخر: أضف الأصل إلى `Allowed Origins` في عقدة Webhook.

---

## 10. قرارات تصميمية أُخذت ولِماذا

| القرار | السبب |
|---|---|
| Gemini بدل OpenAI | مفتاح واحد يغطي النص **والصوت** (Whisper بديل لكنه مزوّد ثانٍ) |
| HTTP Request لعقد LLM داخل n8n بدل عقد LangChain | استيراد أكثر استقرارًا، رؤية كاملة للطلب/الاستجابة أمام اللجنة، لا اعتماد على إصدارات إضافات |
| وكلاء كـ sub-workflows | فصل حقيقي قابل للاختبار والتشغيل المنفرد (`Execute Workflow`) |
| SQLite + PostgreSQL | مخططان متكافئان: العرض السريع بلا تثبيت، والإنتاج على PostgreSQL |
| رسوم SVG يدوية | لا CDN ولا مكتبة = يعمل دون إنترنت، وحجم صغير، وتحكم كامل بالـ RTL |
| PDF عبر طباعة المتصفح | العربية داخل PDF تحتاج تشكيل حروف؛ المتصفح هو المحرك الوحيد الجاهز لذلك |
| منطق rules احتياطي | العرض أمام اللجنة لا يجوز أن يفشل بسبب حصة API أو شبكة |
