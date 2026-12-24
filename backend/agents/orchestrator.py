"""
AGENT 1 — ORCHESTRATOR  (المُنسِّق)

Responsibilities
----------------
1. Understand the question and classify the analytical intent (Gemini, with a
   deterministic Arabic/English keyword engine as fallback).
2. Detect the language, the period anchor (latest complete month in the DB) and
   the entities mentioned (product / region) — grounded on real dimension tables.
3. Decide the *task plan*: which analyses the downstream agents must run.
4. Own the error handling of the whole chain.
"""
from __future__ import annotations

import re
from typing import Any

import llm
from db import run_query

INTENTS = [
    "monthly_total",
    "period_comparison",
    "decline_analysis",
    "top_products",
    "region_performance",
    "anomalies",
    "sales_trend",
]

# Priority when several intents score equally (higher = wins)
PRIORITY = {
    "decline_analysis": 7,
    "period_comparison": 6,
    "anomalies": 5,
    "region_performance": 4,
    "top_products": 3,
    "sales_trend": 2,
    "monthly_total": 1,
}

KEYWORDS: dict[str, list[str]] = {
    "decline_analysis": [
        "لماذا", "سبب", "أسباب", "السبب", "انخفض", "انخفاض", "تراجع", "هبوط", "انخفضت",
        "why", "reason", "decline", "declined", "drop", "dropped", "decrease",
    ],
    "period_comparison": [
        "قارن", "مقارنة", "مقابل", "بالمقارنة", "الفرق", "نسبة التغير", "الشهر السابق",
        "compare", "comparison", "versus", "vs", "difference", "last month", "previous month",
    ],
    "anomalies": [
        "غير طبيعي", "غير معتاد", "شاذ", "شذوذ", "تغيرات غير", "قفزة", "ارتفاع مفاجئ",
        "anomal", "unusual", "abnormal", "spike", "outlier", "surge",
    ],
    "top_products": [
        "أكثر المنتجات", "اكثر المنتجات", "المنتجات الأكثر", "المنتجات الاكثر", "أفضل المنتجات",
        "أكثر ثلاثة", "أكثر 3", "top products", "best selling", "best-selling", "top 3",
        "highest products", "product ranking",
    ],
    "region_performance": [
        "منطقة", "مناطق", "المناطق", "أقل مبيعات", "اقل مبيعات", "أعلى مبيعات",
        "region", "regions", "lowest", "highest", "worst", "best performing area", "area",
    ],
    "sales_trend": [
        "اتجاه", "الترند", "آخر 12", "12 شهر", "الأشهر الماضية", "trend", "over the last year",
        "12 months", "monthly trend", "growth over time",
    ],
    "monthly_total": [
        "إجمالي", "اجمالي", "كم", "كمية المبيعات", "قيمة المبيعات", "المبيعات",
        "total", "how much", "revenue", "sales", "sum", "this month",
    ],
}

AR_RE = re.compile(r"[\u0600-\u06FF]")
EN_RE = re.compile(r"[A-Za-z]")


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------
def detect_language(text: str) -> str:
    arabic = len(AR_RE.findall(text))
    latin = len(EN_RE.findall(text))
    return "ar" if arabic >= latin else "en"


def period_anchor() -> dict[str, str]:
    """The latest complete month *with data* is the reference period.

    Anchoring on the database (not on today's date) keeps the demo dataset
    meaningful and is also the honest choice for a real warehouse that lags
    behind the wall clock.
    """
    row = run_query("SELECT MAX(sale_date) AS last_date FROM sales")["rows"][0]
    last_date = str(row["last_date"])
    anchor = last_date[:7]
    year, month = int(anchor[:4]), int(anchor[5:7])
    month -= 1
    if month == 0:
        year, month = year - 1, 12
    return {"anchor": anchor, "previous": f"{year:04d}-{month:02d}", "last_sale_date": last_date}


def _dimension_matches(question: str) -> dict[str, Any]:
    """Ground entity detection on the real dimension tables."""
    found: dict[str, Any] = {}
    try:
        regions = run_query("SELECT id, name_ar, name_en, code FROM regions")["rows"]
        products = run_query("SELECT id, name_ar, name_en FROM products")["rows"]
    except Exception:  # pragma: no cover - DB unavailable is handled upstream
        return found

    q = question.lower()
    for r in regions:
        names = {str(r["name_ar"]).lower(), str(r["name_en"]).lower(), str(r["code"]).lower()}
        # also accept the bare word without the "ال" article ("شمالية" -> "الشمالية")
        names |= {n.replace("المنطقة ", "").replace("المنطقة", "") for n in names}
        if any(n and n in q for n in names):
            found["region"] = {"id": r["id"], "ar": r["name_ar"], "en": r["name_en"]}
            break

    for p in products:
        names = {str(p["name_ar"]).lower(), str(p["name_en"]).lower()}
        if any(n and n in q for n in names):
            found["product"] = {"id": p["id"], "ar": p["name_ar"], "en": p["name_en"]}
            break

    # generic references used by the demo ("المنتج A", "product a")
    if "region" not in found and re.search(r"منطقة (معينة|ما)|a certain region|some region", q):
        found["region_unspecified"] = True

    return found


def rule_based_intent(question: str) -> dict[str, Any]:
    q = question.lower()
    scores = {intent: 0 for intent in INTENTS}
    for intent, words in KEYWORDS.items():
        for word in words:
            if word in q:
                scores[intent] += 1

    # "لماذا انخفضت المبيعات في منطقة X؟" must reach the decline drill-down,
    # not the generic region ranking, even though both keywords are present.
    if scores["decline_analysis"] and any(w in q for w in ("انخفض", "تراجع", "decline", "drop", "why")):
        scores["decline_analysis"] += 2

    best = max(scores, key=lambda i: (scores[i], PRIORITY[i]))
    if scores[best] == 0:
        best = "monthly_total"
    total = sum(scores.values()) or 1
    return {
        "intent": best,
        "confidence": round(min(0.92, 0.55 + scores[best] / (total + 2)), 2),
        "method": "rules",
        "scores": scores,
    }


def llm_intent(question: str, language: str, schema_hint: str) -> dict[str, Any]:
    prompt = f"""You are the ORCHESTRATOR of a business data analyst system for an Arabic/Saudi company.
Classify the manager's question into exactly one intent.

Available intents:
- monthly_total: total sales / orders / average order value for the latest month.
- period_comparison: compare the latest month with the previous month (or two periods).
- decline_analysis: explain WHY sales fell (drill down into products and regions).
- top_products: rank products by revenue or units.
- region_performance: rank regions, find best/worst region.
- anomalies: detect statistically unusual days or jumps.
- sales_trend: long-term trend across the last 12 months.

Database schema:
{schema_hint}

Rules:
- Use only the intents above. Never invent intents.
- If the question asks "why" about a fall, choose decline_analysis.
- language_detected must be "ar" or "en".
- reasoning_ar and reasoning_en must be one short sentence each, no numbers.

Question (language={language}): "{question}"

Return JSON exactly in this shape:
{{"intent": "...", "confidence": 0.0, "language_detected": "ar|en",
  "reasoning_ar": "...", "reasoning_en": "..."}}"""
    data = llm.generate_json(prompt)
    intent = str(data.get("intent", "")).strip()
    if intent not in INTENTS:
        raise llm.LLMUnavailable(f"LLM returned an unsupported intent: {intent!r}")
    return {
        "intent": intent,
        "confidence": float(data.get("confidence") or 0.8),
        "method": "gemini",
        "reasoning_ar": str(data.get("reasoning_ar", "")).strip(),
        "reasoning_en": str(data.get("reasoning_en", "")).strip(),
    }


# --------------------------------------------------------------------------
# task plan = the routing decision of the orchestrator
# --------------------------------------------------------------------------
def build_task_plan(intent: str) -> dict[str, Any]:
    base = {
        "data_query": True,
        "analysis": True,
        "reporting": True,
        "needs_comparison": False,
        "needs_products": False,
        "needs_regions": False,
        "needs_daily_anomalies": False,
        "needs_custom_sql": False,
    }
    plans = {
        "monthly_total":        {"needs_products": True, "needs_regions": True},
        "period_comparison":    {"needs_comparison": True, "needs_products": True, "needs_regions": True},
        "decline_analysis":     {"needs_comparison": True, "needs_products": True, "needs_regions": True,
                                 "needs_daily_anomalies": True, "needs_custom_sql": True},
        "top_products":         {"needs_products": True},
        "region_performance":   {"needs_regions": True, "needs_comparison": True},
        "anomalies":            {"needs_daily_anomalies": True, "needs_comparison": True},
        "sales_trend":          {"needs_comparison": True},
    }
    base.update(plans.get(intent, {}))
    return base


# --------------------------------------------------------------------------
# public entry point
# --------------------------------------------------------------------------
def run(question: str, language: str | None = None) -> dict[str, Any]:
    question = (question or "").strip()
    if not question:
        raise ValueError("Empty question.")

    language = language or detect_language(question)
    period = period_anchor()
    entities = _dimension_matches(question)

    classification: dict[str, Any]
    if llm.is_enabled():
        try:
            from db import schema_as_prompt

            classification = llm_intent(question, language, schema_as_prompt())
        except llm.LLMUnavailable as exc:
            classification = rule_based_intent(question)
            classification["llm_fallback_reason"] = str(exc)
    else:
        classification = rule_based_intent(question)

    intent = classification["intent"]
    plan = build_task_plan(intent)

    # A named region turns a generic decline/comparison into a targeted drill-down
    if "region" in entities:
        plan["focus_region"] = entities["region"]
    if "product" in entities:
        plan["focus_product"] = entities["product"]

    return {
        "agent": "orchestrator",
        "question": question,
        "language": language,
        "intent": intent,
        "confidence": classification.get("confidence", 0.6),
        "classification_method": classification.get("method", "rules"),
        "reasoning": {
            "ar": classification.get("reasoning_ar") or _reasoning_ar(intent),
            "en": classification.get("reasoning_en") or _reasoning_en(intent),
        },
        "llm_fallback_reason": classification.get("llm_fallback_reason"),
        "period": period,
        "entities": entities,
        "plan": plan,
    }


def _reasoning_ar(intent: str) -> str:
    return {
        "monthly_total": "السؤال يطلب مؤشرات إجمالية للشهر الأحدث، لذا سأطلب بيانات الشهر الحالي ومقارنتها بالمنتجات والمناطق.",
        "period_comparison": "السؤال يطلب مقارنة بين فترتين، لذا سأجمع بيانات الشهرين ثم أحسب الفرق والنسبة.",
        "decline_analysis": "السؤال يسأل عن سبب انخفاض المبيعات، لذا سأقارن الشهرين وأحلل المنتجات والمناطق والأيام.",
        "top_products": "السؤال يطلب ترتيب المنتجات حسب الأداء.",
        "region_performance": "السؤال يطلب ترتيب المناطق وتحديد الأفضل والأضعف.",
        "anomalies": "السؤال يطلب كشف التغيرات غير الطبيعية، لذا سأحسب الانحراف المعياري للمبيعات اليومية.",
        "sales_trend": "السؤال يطلب اتجاه المبيعات على مدى عدة أشهر.",
    }.get(intent, "سأحدد المهمة ثم أوجهها للوكلاء المختصين.")


def _reasoning_en(intent: str) -> str:
    return {
        "monthly_total": "The question asks for headline metrics for the latest month, so I will pull that month plus product and region splits.",
        "period_comparison": "The question compares two periods, so I will aggregate both months and compute the delta and percentage.",
        "decline_analysis": "The question asks why sales fell, so I will compare the two months and drill into products, regions and days.",
        "top_products": "The question asks for a product ranking.",
        "region_performance": "The question asks for a region ranking with best and worst performers.",
        "anomalies": "The question asks for unusual changes, so I will compute the standard deviation of daily revenue.",
        "sales_trend": "The question asks for the multi-month sales trend.",
    }.get(intent, "I will classify the task and route it to the specialised agents.")
