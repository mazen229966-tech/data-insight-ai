"""
AGENT 3 — ANALYSIS AGENT  (وكيل التحليل)

Pure, deterministic statistics on top of the rows returned by the Data Query
Agent: totals, averages, month-over-month deltas, product/region contribution
to the change, and z-score anomaly detection on daily revenue.

The agent produces *evidence*, not prose: every finding carries the numbers it
was derived from, so the Reporting Agent can never invent a figure.
"""
from __future__ import annotations

import statistics
from typing import Any

Z_THRESHOLD = 2.5
MIN_DAYS_FOR_ANOMALY = 20


def _num(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _sum(rows: list[dict], key: str) -> float:
    return round(sum(_num(r.get(key)) for r in rows), 2)


def _pct(current: float, previous: float) -> float | None:
    if not previous:
        return None
    return round((current - previous) / previous * 100, 1)


def _by_month(rows: list[dict]) -> dict[str, dict[str, float]]:
    out: dict[str, dict[str, float]] = {}
    for r in rows:
        month = str(r.get("month") or r.get("month_start"))[:7]
        if not month:
            continue
        agg = out.setdefault(month, {"revenue": 0.0, "orders": 0.0, "units": 0.0})
        agg["revenue"] = round(agg["revenue"] + _num(r.get("revenue")), 2)
        agg["orders"] += _num(r.get("orders"))
        agg["units"] += _num(r.get("units"))
    return out


def _pivot_dimension(rows: list[dict]) -> dict[str, dict[str, float]]:
    """{dimension name_ar: {month: revenue}} plus en label map."""
    out: dict[str, dict[str, float]] = {}
    for r in rows:
        key = str(r.get("name_ar") or r.get("name_en") or "")
        month = str(r.get("month"))[:7]
        out.setdefault(key, {})
        out[key][month] = round(out[key].get(month, 0.0) + _num(r.get("revenue")), 2)
    return out


def _labels(rows: list[dict]) -> dict[str, dict[str, str]]:
    labels: dict[str, dict[str, str]] = {}
    for r in rows:
        ar = str(r.get("name_ar") or "")
        if not ar:
            continue
        labels[ar] = {
            "ar": ar,
            "en": str(r.get("name_en") or ar),
            "category": str(r.get("category") or ""),
        }
    return labels


def _movers(pivot: dict[str, dict[str, float]], labels: dict[str, dict[str, str]],
            anchor: str, previous: str, total_change: float) -> list[dict[str, Any]]:
    movers = []
    for name, months in pivot.items():
        cur = round(months.get(anchor, 0.0), 2)
        prev = round(months.get(previous, 0.0), 2)
        delta = round(cur - prev, 2)
        movers.append(
            {
                "name_ar": labels.get(name, {}).get("ar", name),
                "name_en": labels.get(name, {}).get("en", name),
                "category": labels.get(name, {}).get("category", ""),
                "current": cur,
                "previous": prev,
                "delta": delta,
                "change_pct": _pct(cur, prev),
                "impact_share": round(-delta / total_change * 100, 1) if total_change else None,
            }
        )
    movers.sort(key=lambda m: m["delta"])
    return movers


def detect_anomalies(daily: list[dict[str, Any]]) -> dict[str, Any]:
    series = [
        {"day": str(r.get("day"))[:10], "revenue": _num(r.get("revenue"))}
        for r in daily
        if r.get("day") is not None
    ]
    series.sort(key=lambda r: r["day"])
    if len(series) < MIN_DAYS_FOR_ANOMALY:
        return {"status": "insufficient_data", "anomalies": [], "stats": {}}

    values = [r["revenue"] for r in series]
    mean = statistics.fmean(values)
    stdev = statistics.pstdev(values) or 1e-9
    flagged = []
    for row in series:
        z = (row["revenue"] - mean) / stdev
        if abs(z) >= Z_THRESHOLD:
            flagged.append(
                {
                    "day": row["day"],
                    "revenue": round(row["revenue"], 2),
                    "z_score": round(z, 2),
                    "direction": "spike" if z > 0 else "drop",
                    "deviation_pct": round((row["revenue"] - mean) / mean * 100, 1),
                }
            )
    flagged.sort(key=lambda a: abs(a["z_score"]), reverse=True)
    return {
        "status": "ok",
        "method": f"daily z-score, threshold |z| >= {Z_THRESHOLD}",
        "stats": {
            "days": len(series),
            "mean": round(mean, 2),
            "stdev": round(stdev, 2),
            "window": f"{series[0]['day']} .. {series[-1]['day']}",
        },
        "anomalies": flagged[:5],
    }


def run(orchestration: dict[str, Any], query_result: dict[str, Any]) -> dict[str, Any]:
    intent = orchestration["intent"]
    plan = orchestration.get("plan", {})
    anchor = orchestration["period"]["anchor"]
    previous = orchestration["period"]["previous"]
    bundle = query_result["bundle"]

    month_totals = _by_month(bundle.get("month_totals", []))
    cur = month_totals.get(anchor, {"revenue": 0.0, "orders": 0.0, "units": 0.0})
    prev = month_totals.get(previous, {"revenue": 0.0, "orders": 0.0, "units": 0.0})

    revenue, prev_revenue = cur["revenue"], prev["revenue"]
    change_amount = round(revenue - prev_revenue, 2)
    change_pct = _pct(revenue, prev_revenue)
    orders = int(cur["orders"])
    aov = round(revenue / orders, 2) if orders else 0.0
    prev_orders = int(prev["orders"])
    prev_aov = round(prev_revenue / prev_orders, 2) if prev_orders else 0.0

    # ------------------------------------------------------------- breakdowns
    products: dict[str, Any] = {}
    if bundle.get("product_month"):
        pivot = _pivot_dimension(bundle["product_month"])
        labels = _labels(bundle["product_month"])
        movers = _movers(pivot, labels, anchor, previous, abs(change_amount) if change_amount else 0)
        products = {
            "current": [m for m in sorted(movers, key=lambda m: -m["current"])],
            "decliners": [m for m in movers if m["delta"] < 0],
            "growers": [m for m in sorted(movers, key=lambda m: -m["delta"]) if m["delta"] > 0],
        }

    regions: dict[str, Any] = {}
    if bundle.get("region_month"):
        pivot = _pivot_dimension(bundle["region_month"])
        labels = _labels(bundle["region_month"])
        movers = _movers(pivot, labels, anchor, previous, abs(change_amount) if change_amount else 0)
        regions = {
            "current": sorted(movers, key=lambda m: -m["current"]),
            "decliners": [m for m in movers if m["delta"] < 0],
            "growers": [m for m in sorted(movers, key=lambda m: -m["delta"]) if m["delta"] > 0],
        }

    anomalies = detect_anomalies(bundle.get("daily", [])) if plan.get("needs_daily_anomalies") else {
        "status": "not_requested",
        "anomalies": [],
        "stats": {},
    }

    monthly = _by_month(bundle.get("monthly_series", []))
    months_sorted = sorted(monthly)
    trend = [
        {"month": m, "revenue": monthly[m]["revenue"], "orders": int(monthly[m]["orders"])}
        for m in months_sorted
    ]

    # ---------------------------------------------------------------- findings
    findings: list[dict[str, Any]] = []

    def add(code: str, severity: str, impact: float, ar: str, en: str, evidence: str) -> None:
        findings.append(
            {
                "code": code,
                "severity": severity,
                "impact": round(impact, 2),
                "title_ar": {"decline": "انخفاض", "growth": "نمو", "anomaly": "شذوذ إحصائي",
                             "quality": "ملاحظة على البيانات", "level": "مستوى عام"}.get(severity, "ملاحظة"),
                "title_en": {"decline": "Decline", "growth": "Growth", "anomaly": "Statistical anomaly",
                             "quality": "Data note", "level": "Overview"}.get(severity, "Note"),
                "detail_ar": ar,
                "detail_en": en,
                "evidence": evidence,
            }
        )

    if change_pct is not None:
        severity = "decline" if change_amount < 0 else "growth"
        add(
            "headline_change",
            severity,
            abs(change_amount),
            f"تغيّرت المبيعات بنسبة {change_pct}% مقارنة بالشهر السابق "
            f"({prev_revenue:,.0f} ← {revenue:,.0f}).",
            f"Revenue changed by {change_pct}% versus the previous month "
            f"({prev_revenue:,.0f} → {revenue:,.0f}).",
            "month_totals",
        )

    if products.get("decliners"):
        top = products["decliners"][0]
        share = (f" أي ما يعادل {top['impact_share']}% من صافي الانخفاض"
                 if top.get("impact_share") is not None else "")
        add(
            "top_product_decline",
            "decline",
            abs(top["delta"]),
            f"سجل «{top['name_ar']}» أكبر تراجع: {top['delta']:,.0f} "
            f"({top['change_pct']}%){share}.",
            f"'{top['name_en']}' was the largest decliner: {top['delta']:,.0f} "
            f"({top['change_pct']}%){share}.",
            "product_month",
        )
    if products.get("growers"):
        top = products["growers"][0]
        add(
            "top_product_growth",
            "growth",
            abs(top["delta"]),
            f"في المقابل نما «{top['name_ar']}» بمقدار {top['delta']:,.0f} ({top['change_pct']}%).",
            f"By contrast, '{top['name_en']}' grew by {top['delta']:,.0f} ({top['change_pct']}%).",
            "product_month",
        )

    if regions.get("decliners"):
        worst = regions["decliners"][0]
        share = (f" أي ما يعادل {worst['impact_share']}% من صافي الانخفاض"
                 if worst.get("impact_share") is not None else "")
        add(
            "worst_region",
            "decline",
            abs(worst["delta"]),
            f"«{worst['name_ar']}» ساهمت في جزء كبير من التغير: {worst['delta']:,.0f} "
            f"({worst['change_pct']}%){share}.",
            f"'{worst['name_en']}' contributed a large part of the change: {worst['delta']:,.0f} "
            f"({worst['change_pct']}%){share}.",
            "region_month",
        )

    focus_region = plan.get("focus_region")
    if focus_region:
        for m in regions.get("current", []):
            if m["name_ar"] == focus_region["ar"]:
                add(
                    "focus_region",
                    "decline" if m["delta"] < 0 else "growth",
                    abs(m["delta"]),
                    f"بالتركيز على «{m['name_ar']}»: {m['previous']:,.0f} ← {m['current']:,.0f} "
                    f"({m['change_pct']}%).",
                    f"Focus on '{m['name_en']}': {m['previous']:,.0f} → {m['current']:,.0f} "
                    f"({m['change_pct']}%).",
                    "region_month",
                )
                break

    for a in anomalies.get("anomalies", [])[:2]:
        label_ar = "قفزة غير طبيعية" if a["direction"] == "spike" else "انخفاض غير طبيعي"
        label_en = "unusual spike" if a["direction"] == "spike" else "unusual drop"
        add(
            "anomaly_day",
            "anomaly",
            abs(a["revenue"] - anomalies["stats"]["mean"]),
            f"يوم {a['day']} سجل {label_ar} في المبيعات: {a['revenue']:,.0f} "
            f"(z = {a['z_score']}).",
            f"{a['day']} shows an {label_en} in revenue: {a['revenue']:,.0f} "
            f"(z = {a['z_score']}).",
            "daily",
        )

    status_mix = bundle.get("status_mix", [])
    excluded = [r for r in status_mix if r.get("order_status") != "completed"]
    if excluded:
        parts_ar = "، ".join(f"{r['order_status']}: {int(_num(r['orders']))}" for r in excluded)
        parts_en = ", ".join(f"{r['order_status']}: {int(_num(r['orders']))}" for r in excluded)
        add(
            "excluded_orders",
            "quality",
            0,
            f"استُثنيت الطلبات غير المكتملة من المؤشرات ({parts_ar}).",
            f"Non-completed orders are excluded from the KPIs ({parts_en}).",
            "status_mix",
        )

    if not findings:
        add(
            "no_signal",
            "level",
            0,
            "لا توجد تغيرات جوهرية في الفترة المطلوبة.",
            "No material change was detected for the requested period.",
            "month_totals",
        )

    # --------------------------------------------------------- recommendations
    recommendations = _recommendations(products, regions, anomalies, change_pct, anchor)

    orders_delta = orders - prev_orders
    return {
        "agent": "analysis",
        "status": "ok" if (revenue or prev_revenue) else "empty",
        "period": {"anchor": anchor, "previous": previous},
        "kpis": {
            "revenue": revenue,
            "previous_revenue": prev_revenue,
            "change_amount": change_amount,
            "change_pct": change_pct,
            "orders": orders,
            "previous_orders": prev_orders,
            "orders_change": orders_delta,
            "avg_order_value": aov,
            "previous_avg_order_value": prev_aov,
            "aov_change_pct": _pct(aov, prev_aov),
            "units": int(cur.get("units", 0)),
        },
        "products": products,
        "regions": regions,
        "anomalies": anomalies,
        "trend": trend,
        "findings": findings,
        "recommendations": recommendations,
        "evidence": {
            "rows_scanned": query_result.get("row_count", 0),
            "queries_executed": len(query_result.get("executed", [])),
            "data_source": query_result.get("data_source", {}),
        },
        "intent": intent,
    }


def _recommendations(products: dict, regions: dict, anomalies: dict,
                     change_pct: float | None, anchor: str) -> list[dict[str, str]]:
    recs: list[dict[str, str]] = []

    if products.get("decliners"):
        p = products["decliners"][0]
        recs.append(
            {
                "ar": f"مراجعة أسباب تراجع «{p['name_ar']}» ({p['change_pct']}%) خلال {anchor}: الأسعار، المخزون، وفريق البيع.",
                "en": f"Review why '{p['name_en']}' fell ({p['change_pct']}%) in {anchor}: pricing, stock and sales coverage.",
            }
        )
    if regions.get("decliners"):
        r = regions["decliners"][0]
        recs.append(
            {
                "ar": f"طلب تقرير مفصّل عن «{r['name_ar']}» لمعرفة ما إذا كان التراجع مرتبطًا بعميل أو منتج واحد.",
                "en": f"Request a detailed breakdown for '{r['name_en']}' to see whether the drop is driven by one customer or product.",
            }
        )
    if anomalies.get("anomalies"):
        a = anomalies["anomalies"][0]
        recs.append(
            {
                "ar": f"التحقق من يوم {a['day']}: هل القفزة/الهبوط ناتج عن صفقة كبيرة أم خطأ في تسجيل الطلبات؟",
                "en": f"Verify {a['day']}: is the outlier a large deal or an order-recording error?",
            }
        )
    if change_pct is not None and change_pct < -5:
        recs.append(
            {
                "ar": "إعادة توزيع هدف الشهر القادم على المناطق والمنتجات النامية لتعويض الانخفاض.",
                "en": "Re-allocate next month's target to growing regions and products to offset the decline.",
            }
        )
    if not recs:
        recs.append(
            {
                "ar": "لا توجد إجراءات عاجلة؛ يُنصح بمتابعة المؤشرات أسبوعيًا.",
                "en": "No urgent action; continue monitoring the KPIs weekly.",
            }
        )
    return recs[:4]
