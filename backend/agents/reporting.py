"""
AGENT 4 — REPORTING AGENT  (وكيل التقارير)

Converts the analysis into (a) chart-ready JSON the frontend can render with no
extra processing, (b) a bilingual business narrative, and (c) the final
structured response defined by the API contract.

The narrative is either written by Gemini — constrained to the computed numbers
— or generated from bilingual templates. Either way it can only mention figures
that the Analysis Agent actually measured.
"""
from __future__ import annotations

from typing import Any

import llm
from config import settings

AR_MONTHS = {
    1: "يناير", 2: "فبراير", 3: "مارس", 4: "أبريل", 5: "مايو", 6: "يونيو",
    7: "يوليو", 8: "أغسطس", 9: "سبتمبر", 10: "أكتوبر", 11: "نوفمبر", 12: "ديسمبر",
}
EN_MONTHS = {
    1: "Jan", 2: "Feb", 3: "Mar", 4: "Apr", 5: "May", 6: "Jun",
    7: "Jul", 8: "Aug", 9: "Sep", 10: "Oct", 11: "Nov", 12: "Dec",
}


def month_label(month: str) -> dict[str, str]:
    try:
        year, mon = int(str(month)[:4]), int(str(month)[5:7])
    except (ValueError, IndexError):
        return {"ar": str(month), "en": str(month)}
    return {"ar": f"{AR_MONTHS[mon]} {year}", "en": f"{EN_MONTHS[mon]} {year}"}


def money(value: float) -> str:
    return f"{value:,.0f}"


CUR_AR = {"SAR": "ر.س", "USD": "$", "EUR": "€", "YER": "ريال", "AED": "د.إ"}
CUR_EN = {"SAR": "SAR", "USD": "USD", "EUR": "EUR", "YER": "YER", "AED": "AED"}


def cur(language: str) -> str:
    return (CUR_AR if language == "ar" else CUR_EN).get(settings.currency, settings.currency)


INTENT_TITLES = {
    "monthly_total": {"ar": "مؤشرات المبيعات الشهرية", "en": "Monthly sales KPIs"},
    "period_comparison": {"ar": "مقارنة الفترات", "en": "Period comparison"},
    "decline_analysis": {"ar": "تحليل أسباب الانخفاض", "en": "Decline root-cause analysis"},
    "top_products": {"ar": "أفضل المنتجات مبيعًا", "en": "Top products"},
    "region_performance": {"ar": "أداء المناطق", "en": "Region performance"},
    "anomalies": {"ar": "التغيرات غير الطبيعية", "en": "Anomaly detection"},
    "sales_trend": {"ar": "اتجاه المبيعات", "en": "Sales trend"},
}


def intent_title(intent: str, language: str) -> str:
    return INTENT_TITLES.get(intent, {}).get(language, intent.replace("_", " "))


def _chart_revenue_trend(trend: list[dict[str, Any]]) -> dict[str, Any]:
    last = trend[-12:]
    return {
        "id": "revenue_trend",
        "type": "line",
        "title_ar": "أداء المبيعات الشهري",
        "title_en": "Monthly sales performance",
        "categories": [month_label(r["month"]) for r in last],
        "series": [
            {
                "name_ar": "الإيرادات",
                "name_en": "Revenue",
                "data": [round(r["revenue"], 2) for r in last],
            }
        ],
        "unit": settings.currency,
        "value_format": "currency",
    }


def _chart_region_compare(regions: dict[str, Any], period: dict[str, str]) -> dict[str, Any] | None:
    rows = regions.get("current", [])
    if not rows:
        return None
    rows = sorted(rows, key=lambda r: -r["current"])[:6]
    return {
        "id": "region_compare",
        "type": "bar",
        "title_ar": "المبيعات حسب المنطقة",
        "title_en": "Sales by region",
        "categories": [{"ar": r["name_ar"], "en": r["name_en"]} for r in rows],
        "series": [
            {
                "name_ar": month_label(period["previous"])["ar"],
                "name_en": month_label(period["previous"])["en"],
                "data": [round(r["previous"], 2) for r in rows],
            },
            {
                "name_ar": month_label(period["anchor"])["ar"],
                "name_en": month_label(period["anchor"])["en"],
                "data": [round(r["current"], 2) for r in rows],
            },
        ],
        "unit": settings.currency,
        "value_format": "currency",
    }


def _chart_product_share(products: dict[str, Any]) -> dict[str, Any] | None:
    rows = sorted(products.get("current", []), key=lambda r: -r["current"])[:8]
    if not rows:
        return None
    return {
        "id": "product_share",
        "type": "donut",
        "title_ar": "توزيع الإيرادات على المنتجات",
        "title_en": "Revenue share by product",
        "categories": [{"ar": r["name_ar"], "en": r["name_en"]} for r in rows],
        "series": [
            {
                "name_ar": "الإيرادات",
                "name_en": "Revenue",
                "data": [round(r["current"], 2) for r in rows],
            }
        ],
        "unit": settings.currency,
        "value_format": "currency",
    }


def _chart_product_delta(products: dict[str, Any]) -> dict[str, Any] | None:
    rows = sorted(products.get("current", []), key=lambda r: r["delta"])[:6]
    if not rows:
        return None
    return {
        "id": "product_delta",
        "type": "bar",
        "title_ar": "التغير في مبيعات المنتجات",
        "title_en": "Product sales change",
        "categories": [{"ar": r["name_ar"], "en": r["name_en"]} for r in rows],
        "series": [
            {
                "name_ar": "صافي التغير",
                "name_en": "Net change",
                "data": [round(r["delta"], 2) for r in rows],
                "color": "delta",
            }
        ],
        "unit": settings.currency,
        "value_format": "currency",
    }


def build_charts(analysis: dict[str, Any], intent: str) -> list[dict[str, Any]]:
    charts: list[dict[str, Any]] = []
    period = analysis["period"]

    if intent in ("decline_analysis", "period_comparison", "region_performance", "anomalies"):
        c = _chart_region_compare(analysis.get("regions", {}), period)
        if c:
            charts.append(c)
    elif intent in ("top_products",):
        c = _chart_product_share(analysis.get("products", {}))
        if c:
            charts.append(c)

    if intent == "decline_analysis":
        c = _chart_product_delta(analysis.get("products", {}))
        if c:
            charts.append(c)
    elif intent == "monthly_total":
        c = _chart_product_share(analysis.get("products", {}))
        if c:
            charts.append(c)

    trend_chart = _chart_revenue_trend(analysis.get("trend", []))
    if len(trend_chart["categories"]) >= 2:
        charts.append(trend_chart)

    return charts[:3]


# --------------------------------------------------------------------------
# narrative
# --------------------------------------------------------------------------
def _short_answer(analysis: dict[str, Any], intent: str) -> dict[str, str]:
    k = analysis["kpis"]
    anchor = month_label(analysis["period"]["anchor"])
    prev = month_label(analysis["period"]["previous"])
    rev, prev_rev = k["revenue"], k["revenue"] - k["change_amount"]
    change = k["change_pct"]

    if intent in ("decline_analysis", "period_comparison") and change is not None:
        direction_ar = "انخفضت" if change < 0 else "ارتفعت"
        direction_en = "fell" if change < 0 else "grew"
        return {
            "ar": f"{direction_ar} مبيعات {anchor['ar']} بنسبة {abs(change)}% لتصل إلى "
                  f"{money(rev)} {cur('ar')} مقابل {money(prev_rev)} {cur('ar')} في {prev['ar']}.",
            "en": f"Revenue {direction_en} {abs(change)}% in {anchor['en']} to "
                  f"{money(rev)} {cur('en')} versus {money(prev_rev)} {cur('en')} in {prev['en']}.",
        }

    if intent == "top_products" and analysis.get("products", {}).get("current"):
        top = analysis["products"]["current"][:3]
        names_ar = "، ".join(f"«{p['name_ar']}» ({money(p['current'])})" for p in top)
        names_en = ", ".join(f"{p['name_en']} ({money(p['current'])})" for p in top)
        return {
            "ar": f"أكثر المنتجات مبيعًا في {anchor['ar']}: {names_ar} {cur('ar')}.",
            "en": f"Top products in {anchor['en']}: {names_en} {cur('en')}.",
        }

    if intent == "region_performance" and analysis.get("regions", {}).get("current"):
        rows = analysis["regions"]["current"]
        best, worst = rows[0], rows[-1]
        return {
            "ar": f"أعلى منطقة في {anchor['ar']} هي «{best['name_ar']}» بـ {money(best['current'])} "
                  f"{cur('ar')}، وأقلها «{worst['name_ar']}» بـ {money(worst['current'])} {cur('ar')}.",
            "en": f"In {anchor['en']} the top region is {best['name_en']} with {money(best['current'])} "
                  f"{cur('en')}; the lowest is {worst['name_en']} with {money(worst['current'])} {cur('en')}.",
        }

    if intent == "anomalies":
        anomalies = analysis.get("anomalies", {}).get("anomalies", [])
        if anomalies:
            a = anomalies[0]
            kind_ar = "قفزة" if a["direction"] == "spike" else "انخفاض"
            kind_en = "spike" if a["direction"] == "spike" else "drop"
            return {
                "ar": f"أبرز شذوذ في آخر 90 يومًا: {kind_ar} يوم {a['day']} بقيمة {money(a['revenue'])} "
                      f"{cur('ar')} (z = {a['z_score']}).",
                "en": f"Most significant outlier in the last 90 days: an unusual {kind_en} on {a['day']} "
                      f"at {money(a['revenue'])} {cur('en')} (z = {a['z_score']}).",
            }

    return {
        "ar": f"إجمالي مبيعات {anchor['ar']}: {money(k['revenue'])} {cur('ar')} "
              f"عبر {k['orders']:,} طلبًا بمتوسط قيمة {money(k['avg_order_value'])} {cur('ar')}.",
        "en": f"Total sales for {anchor['en']}: {money(k['revenue'])} {cur('en')} "
              f"across {k['orders']:,} orders (average order value {money(k['avg_order_value'])} {cur('en')}).",
    }


def _template_narrative(analysis: dict[str, Any]) -> dict[str, str]:
    findings = analysis.get("findings", [])[:3]
    summary_ar = " ".join(f["detail_ar"] for f in findings)
    summary_en = " ".join(f["detail_en"] for f in findings)
    return {
        "summary_ar": summary_ar or "لا توجد نتائج كافية لصياغة تفسير.",
        "summary_en": summary_en or "Not enough evidence to build an explanation.",
        "source": "template",
    }


def _llm_narrative(orchestration: dict[str, Any], analysis: dict[str, Any],
                   short_answer: dict[str, str]) -> dict[str, str]:
    k = analysis["kpis"]
    facts = {
        "question": orchestration["question"],
        "intent": orchestration["intent"],
        "period": analysis["period"],
        "revenue": k["revenue"],
        "previous_revenue": k["previous_revenue"],
        "change_pct": k["change_pct"],
        "orders": k["orders"],
        "avg_order_value": k["avg_order_value"],
        "top_decliner": (analysis.get("products", {}).get("decliners") or [{}])[0],
        "top_grower": (analysis.get("products", {}).get("growers") or [{}])[0],
        "worst_region": (analysis.get("regions", {}).get("decliners") or [{}])[0],
        "anomalies": analysis.get("anomalies", {}).get("anomalies", [])[:2],
        "findings": [f["detail_en"] for f in analysis.get("findings", [])],
    }
    prompt = f"""You are the REPORTING AGENT of a business intelligence platform.
Write the final executive explanation of the analysis below, in Arabic and in English.

FACTS (the only numbers you may mention — never invent or round differently):
{facts}

Rules:
- Arabic must be formal, concise, business-oriented, 3 sentences maximum.
- English must be a faithful 3-sentence equivalent.
- State what changed, which product/region explains it, and one action the manager should take.
- Do not mention SQL, agents, JSON or the database.
- Never introduce a number that is not in FACTS.

Answer with JSON only:
{{"summary_ar": "...", "summary_en": "..."}}"""
    data = llm.generate_json(prompt, temperature=0.35)
    summary_ar = str(data.get("summary_ar", "")).strip()
    summary_en = str(data.get("summary_en", "")).strip()
    if not summary_ar or not summary_en:
        raise llm.LLMUnavailable("Narrative response was incomplete.")
    return {"summary_ar": summary_ar, "summary_en": summary_en, "source": "gemini"}


# --------------------------------------------------------------------------
# public entry point
# --------------------------------------------------------------------------
def run(orchestration: dict[str, Any], query_result: dict[str, Any],
        analysis: dict[str, Any]) -> dict[str, Any]:
    intent = orchestration["intent"]
    language = orchestration["language"]
    short_answer = _short_answer(analysis, intent)

    # when the manager named a region, lead the answer with that region's numbers
    focus = (orchestration.get("plan") or {}).get("focus_region")
    if focus:
        for r in analysis.get("regions", {}).get("current", []):
            if r["name_ar"] == focus["ar"]:
                short_answer = {
                    "ar": f"«{r['name_ar']}»: {money(r['previous'])} ← {money(r['current'])} "
                          f"{cur('ar')} ({r['change_pct']}%). " + short_answer["ar"],
                    "en": f"{r['name_en']}: {money(r['previous'])} → {money(r['current'])} "
                          f"{cur('en')} ({r['change_pct']}%). " + short_answer["en"],
                }
                break

    narrative: dict[str, str]
    if llm.is_enabled():
        try:
            narrative = _llm_narrative(orchestration, analysis, short_answer)
        except llm.LLMUnavailable as exc:
            narrative = _template_narrative(analysis)
            narrative["llm_fallback_reason"] = str(exc)
    else:
        narrative = _template_narrative(analysis)

    charts = build_charts(analysis, intent)
    k = analysis["kpis"]
    kpis = [
        {
            "key": "revenue",
            "label_ar": f"إجمالي المبيعات — {month_label(analysis['period']['anchor'])['ar']}",
            "label_en": f"Total sales — {month_label(analysis['period']['anchor'])['en']}",
            "value": k["revenue"],
            "format": "currency",
            "delta_pct": k["change_pct"],
        },
        {
            "key": "orders",
            "label_ar": "عدد الطلبات",
            "label_en": "Orders",
            "value": k["orders"],
            "format": "integer",
            "delta_pct": None,
        },
        {
            "key": "avg_order_value",
            "label_ar": "متوسط قيمة الطلب",
            "label_en": "Average order value",
            "value": k["avg_order_value"],
            "format": "currency",
            "delta_pct": k["aov_change_pct"],
        },
        {
            "key": "change_amount",
            "label_ar": "صافي التغير مقارنة بالشهر السابق",
            "label_en": "Net change vs previous month",
            "value": k["change_amount"],
            "format": "currency_signed",
            "delta_pct": None,
        },
    ]

    warnings = []
    if analysis["status"] == "empty":
        warnings.append({
            "ar": "لم تُرجع قاعدة البيانات أي سجلات للفترة المطلوبة، لذلك لا يمكن حساب مؤشرات موثوقة.",
            "en": "The database returned no records for the requested period, so no reliable KPI can be computed.",
        })
    if query_result.get("errors"):
        warnings.append({
            "ar": "بعض الاستعلامات المساندة لم تُنفَّذ؛ النتائج معتمدة على البيانات المتاحة فقط.",
            "en": "Some supporting queries failed; results rely only on the data that was retrieved.",
        })

    return {
        "agent": "reporting",
        "language": language,
        "short_answer": short_answer,
        "narrative": narrative,
        "charts": charts,
        "kpis": kpis,
        "findings": analysis.get("findings", []),
        "recommendations": analysis.get("recommendations", []),
        "anomalies": analysis.get("anomalies", {}),
        "comparison": {
            "current_period": {**{"month": analysis["period"]["anchor"]},
                               **month_label(analysis["period"]["anchor"])},
            "previous_period": {**{"month": analysis["period"]["previous"]},
                                **month_label(analysis["period"]["previous"])},
            "current_value": k["revenue"],
            "previous_value": k["previous_revenue"],
            "change_amount": k["change_amount"],
            "change_pct": k["change_pct"],
        },
        "warnings": warnings,
        "csv_columns": _csv_plan(intent),
    }


def _csv_plan(intent: str) -> list[str]:
    if intent in ("top_products",):
        return ["name_ar", "name_en", "category", "current", "previous", "delta", "change_pct"]
    if intent in ("region_performance", "decline_analysis", "period_comparison"):
        return ["name_ar", "name_en", "current", "previous", "delta", "change_pct", "impact_share"]
    return ["month", "revenue", "orders"]
