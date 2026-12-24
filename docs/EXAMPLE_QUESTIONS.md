# EXAMPLE QUESTIONS & EXPECTED OUTPUTS
### أسئلة جاهزة ومخرجاتها الحقيقية (من قاعدة البيانات المرفقة)

> كل رقم أدناه ناتج تنفيذ فعلي على `database/02_seed.sql` (آخر شهر مكتمل = **أكتوبر 2026**).
> لتوليد المخرجات بنفسك: `python3 scripts/build_demo_data.py` (يكتب اللقطة ويتحقق من الأرقام).

---

## الأسئلة الستة المطلوبة أمام اللجنة

### 1) ما إجمالي المبيعات خلال آخر شهر؟

* **النية**: `monthly_total`
* **الإجابة**: إجمالي مبيعات أكتوبر 2026: **424,992.21 ر.س** عبر **130** طلبًا بمتوسط قيمة **3,269.17 ر.س**.
* **الرسوم**: توزيع الإيرادات على المنتجات (donut) + اتجاه 12 شهرًا (line).
* **SQL المنفَّذ**:
  ```sql
  SELECT substr(cast(sale_date as text),1,7) AS month, SUM(total_amount) AS revenue,
         COUNT(*) AS orders, AVG(total_amount) AS avg_order_value, SUM(quantity) AS units
  FROM sales WHERE order_status='completed' AND substr(cast(sale_date as text),1,7) IN ('2026-10')
  GROUP BY substr(cast(sale_date as text),1,7) ORDER BY month;
  ```

### 2) قارن مبيعات الشهر الحالي بالشهر السابق.

* **النية**: `period_comparison`
* **الإجابة**: انخفضت مبيعات أكتوبر 2026 بنسبة **−22.2%** لتصل إلى **424,992.21 ر.س** مقابل **546,214.67 ر.س** في سبتمبر 2026.
* **الفرق**: −121,222.46 ر.س · الطلبات 130 مقابل 135 · متوسط الطلب 3,269.17 مقابل 4,046.03.
* **الرسوم**: مبيعات المناطق (bar، شهران) + توزيع المنتجات (donut) + الاتجاه (line).

### 3) ما أكثر ثلاثة منتجات مبيعاً؟

* **النية**: `top_products`
* **الإجابة** (أكتوبر 2026):
  | # | المنتج | الإيرادات | التغير عن سبتمبر |
  |---|---|---|---|
  | 1 | منصة إدارة المبيعات السحابية | 133,343.13 | +2.4% |
  | 2 | حزمة الأمن السيبراني | 98,200.88 | +23.6% |
  | 3 | حزمة تحليل الأعمال برو | 76,215.01 | −67.5% |
* **الرسم**: توزيع الإيرادات (donut) — الشرائح السبع كاملة.

### 4) أي منطقة حققت أقل مبيعات؟

* **النية**: `region_performance`
* **الإجابة**: أعلى منطقة في أكتوبر 2026 هي **«المنطقة الوسطى»** بـ **143,510 ر.س**، وأقلها **«المنطقة الشمالية»** بـ **35,804 ر.س** (بعد 140,123 في سبتمبر — انخفاض 74.4%).
* **الرسوم**: مقارنة المناطق بين الشهرين (bar).

### 5) هل توجد تغيرات غير طبيعية في المبيعات؟

* **النية**: `anomalies` · الطريقة: z-score على السلسلة اليومية (90 يومًا، |z| ≥ 2.5)
* **الإجابة**: أبرز شذوذ: **قفزة يوم 2026-09-17** بقيمة **51,939.40 ر.س** (z = **5.06**، أي +126% عن المتوسط اليومي). المتوسط 22,986.60 والانحراف 5,283.85 على 92 يومًا.
* **الرسم**: مبيعات المناطق + الاتجاه الشهري.

### 6) لماذا انخفضت المبيعات في منطقة معينة؟

* **النية**: `decline_analysis` (المُنسِّق يكتشف اسم المنطقة ويوجّه التحليل إليها)
* **الإجابة**: «المنطقة الشمالية»: **140,123 ← 35,804 ر.س (−74.4%)**، والانخفاض الكلي 22.2%.
* **النتائج المرتّبة بالأثر**:
  1. تغيّر إجمالي −22.2% (546,215 ← 424,992)
  2. «حزمة تحليل الأعمال برو» أكبر تراجع: **−157,998 (−67.5%)** أي ما يعادل 130.3% من صافي الانخفاض
  3. في المقابل نما «حزمة الأمن السيبراني» بمقدار **+18,727 (+23.6%)**
  4. «المنطقة الشمالية» ساهمت بـ **−104,319 (−74.4%)** = 86.1% من صافي الانخفاض
  5. يوم 2026-09-17 سجّل قفزة غير طبيعية: 51,939 (z = 5.06)
  6. ملاحظة بيانات: استُثنيت الطلبات غير المكتملة (pending: 16، cancelled: 5)
* **التوصيات**: مراجعة أسباب تراجع الحزمة · تقرير مفصّل للمنطقة الشمالية · التحقق من يوم الشذوذ · إعادة توزيع هدف الشهر القادم.
* **الرسوم**: مقارنة المناطق (bar) + صافي تغير المنتجات (bar) + الاتجاه (line).

---

## أسئلة إنجليزية (نفس المحرك)

| السؤال | الإجابة |
|---|---|
| What were total sales last month? | Total sales for Oct 2026: **424,992 SAR** across **130** orders (average order value 3,269 SAR). |
| Compare this month's sales with the previous month. | Revenue fell **22.2%** in Oct 2026 to 424,992 SAR versus 546,215 SAR in Sep 2026. |
| What are the top three products? | Sales Cloud Platform (133,343) · Cyber Security Bundle (98,201) · Business Analytics Suite Pro (76,215). |
| Which region had the lowest sales? | North with **35,804 SAR** (down 74.4% from 140,123 SAR in September). |
| Are there any unusual changes in sales? | Unusual spike on **2026-09-17**: 51,939 SAR (z = 5.06). |
| Why did sales drop in the North region? | North: 140,123 → 35,804 SAR (−74.4%). Revenue fell 22.2% in Oct 2026 vs Sep 2026. |

---

## أسئلة إضافية مفيدة للعرض

| السؤال | لماذا يسأله المدير | ماذا يعرض النظام |
|---|---|---|
| ما اتجاه المبيعات خلال آخر 12 شهرًا؟ | معرفة المسار العام | `sales_trend` + خط 12 شهرًا |
| ما عدد الطلبات المعلّقة هذا الشهر؟ | جودة البيانات | ملاحظة `excluded_orders` من `status_mix` |
| هل الأداء أفضل من متوسط آخر 6 أشهر؟ | سياق المقارنة | مقارنة ضمن `monthly_series` |
| أسئلة عن فترة بلا بيانات | اختبار الحدود | «لا توجد بيانات كافية» بلا اختلاق أرقام |

---

## شكل المخرج الكامل (نموذج فعلي مختصر)

```json
{
  "status": "success",
  "source": "web",
  "question": "لماذا انخفضت المبيعات في المنطقة الشمالية؟",
  "language": "ar",
  "intent": {
    "name": "decline_analysis",
    "confidence": 0.92,
    "method": "gemini",
    "plan": {"needs_comparison": true, "needs_products": true,
             "needs_regions": true, "needs_daily_anomalies": true,
             "focus_region": {"id": 2, "ar": "المنطقة الشمالية", "en": "North"}}
  },
  "answer": {
    "title_ar": "تحليل أسباب الانخفاض — أكتوبر 2026",
    "short_ar": "«المنطقة الشمالية»: 140,123 ← 35,804 ر.س (-74.4%). انخفضت مبيعات أكتوبر 2026 بنسبة 22.2% …",
    "summary_ar": "تغيّرت المبيعات بنسبة -22.2% … سجل «حزمة تحليل الأعمال برو» أكبر تراجع …",
    "narrative_source": "gemini"
  },
  "key_metrics": [
    {"key": "revenue", "value": 424992.21, "format": "currency", "delta_pct": -22.2},
    {"key": "orders", "value": 130, "format": "integer"},
    {"key": "avg_order_value", "value": 3269.17, "format": "currency", "delta_pct": -19.2},
    {"key": "change_amount", "value": -121222.46, "format": "currency_signed"}
  ],
  "comparison": {"current_period": {"month": "2026-10", "ar": "أكتوبر 2026", "en": "Oct 2026"},
                 "previous_period": {"month": "2026-09", "ar": "سبتمبر 2026", "en": "Sep 2026"},
                 "current_value": 424992.21, "previous_value": 546214.67,
                 "change_amount": -121222.46, "change_pct": -22.2},
  "findings": [
    {"code": "top_product_decline", "severity": "decline", "impact": 157997.93,
     "detail_ar": "سجل «حزمة تحليل الأعمال برو» أكبر تراجع: -157,998 (-67.5%) …",
     "evidence": "product_month"}
  ],
  "anomalies": {"status": "ok", "method": "daily z-score, threshold |z| >= 2.5",
                "stats": {"days": 92, "mean": 22986.6, "stdev": 5283.85, "window": "2026-08-01 .. 2026-10-31"},
                "anomalies": [{"day": "2026-09-17", "revenue": 51939.4, "z_score": 5.06, "direction": "spike"}]},
  "charts": [
    {"id": "region_compare", "type": "bar", "categories": [{"ar": "المنطقة الوسطى", "en": "Central"}], "series": []},
    {"id": "product_delta", "type": "bar", "categories": [], "series": []},
    {"id": "revenue_trend", "type": "line", "categories": [], "series": []}
  ],
  "data_source": {"database": "PostgreSQL", "tables": ["sales","products","regions","customers"],
                  "row_count": 145, "primary_sql": "SELECT substr(cast(sale_date as text),1,7) AS month, …",
                  "sql_generated_by": "gemini", "queries": [{"label": "primary", "rows": 2, "duration_ms": 11, "ok": true}]},
  "execution": {"mode": "local-python", "duration_ms": 78,
                "agents": [{"agent": "orchestrator", "status": "ok", "duration_ms": 2},
                           {"agent": "data_query", "status": "ok", "duration_ms": 26},
                           {"agent": "analysis", "status": "ok", "duration_ms": 1},
                           {"agent": "reporting", "status": "ok", "duration_ms": 49}]},
  "warnings": [],
  "report_id": 6
}
```

---

## كيف تُقرأ الإجابة أمام اللجنة

| العمود/الحقل | ماذا يعني |
|---|---|
| `intent.method = gemini` | المُنسِّق استخدم النموذج اللغوي؛ ولو ظهر `rules` فالمفتاح غير مضبوط ويعمل البديل الحتمي |
| `data_source.primary_sql` | الاستعلام الحقيقي الذي نُفِّذ — اضغط «كيف حُسبت هذه النتيجة؟» لرؤيته كاملًا |
| `data_source.sql_generated_by` | `gemini` (مولَّد من النموذج) أو `template` (قالب حتمي عند غياب المفتاح) |
| `findings[].evidence` | الاستعلام الذي أنتج كل نتيجة (`product_month`, `region_month`, `daily`) |
| `execution.agents[]` | زمن كل وكيل بالمللي ثانية — يثبت أن الوكلاء منفصلون فعليًا |
| `anomalies.method` | الطريقة الإحصائية صراحة، لا ادعاء «ذكاء» مبهم |
