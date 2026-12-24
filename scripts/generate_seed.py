#!/usr/bin/env python3
"""
DATA INSIGHT AI — Deterministic demo-dataset generator.

Produces database/02_seed.sql (portable: works on PostgreSQL AND SQLite).

The dataset tells a deliberate but realistic story so that the live demo
questions always have real, explainable answers:

  * Last complete month (2026-10)  : ~512,000 SAR
  * Previous month   (2026-09)     : ~627,000 SAR   -> ~ -18.4% MoM
  * Product A (Business Analytics Suite Pro) is the biggest decliner
  * North region (المنطقة الشمالية) drops much harder than the others
  * One statistically abnormal day (z-score > 3) inside the last 90 days

Run:  python3 scripts/generate_seed.py
"""
from __future__ import annotations

import random
from datetime import date, timedelta
from pathlib import Path

random.seed(20261102)

BASE = Path(__file__).resolve().parent.parent
OUT = BASE / "database" / "02_seed.sql"

CURRENCY = "SAR"

# --------------------------------------------------------------------------
# Reference data
# --------------------------------------------------------------------------
REGIONS = [
    (1, "Central", "المنطقة الوسطى", "CEN"),
    (2, "North", "المنطقة الشمالية", "NOR"),
    (3, "South", "المنطقة الجنوبية", "SOU"),
    (4, "East", "المنطقة الشرقية", "EAS"),
    (5, "West", "المنطقة الغربية", "WES"),
]

# (id, name_en, name_ar, category, unit_price)
PRODUCTS = [
    (1, "Business Analytics Suite Pro", "حزمة تحليل الأعمال برو", "Software", 4200.00),
    (2, "Sales Cloud Platform", "منصة إدارة المبيعات السحابية", "Software", 3100.00),
    (3, "Data Integration Service", "خدمة تكامل البيانات", "Services", 1850.00),
    (4, "POS Terminal X200", "جهاز نقاط البيع X200", "Hardware", 950.00),
    (5, "Cyber Security Bundle", "حزمة الأمن السيبراني", "Software", 2600.00),
    (6, "Enterprise Training Program", "برنامج التدريب المؤسسي", "Services", 1250.00),
    (7, "Premium Support Plan", "خطة الدعم الفني المتقدم", "Services", 640.00),
]

CUSTOMERS = [
    ("شركة الأفق للتجارة", "info@alofoq.sa", "الرياض", "Enterprise"),
    ("مؤسسة النخبة التجارية", "sales@alnokhba.sa", "جدة", "Enterprise"),
    ("شركة الرواد للتقنية", "hello@alrowad.sa", "الدمام", "Mid-Market"),
    ("مجموعة اليمامة", "contact@alyamama.sa", "الرياض", "Enterprise"),
    ("شركة الساحل للتوزيع", "ops@alsahil.sa", "جدة", "Mid-Market"),
    ("مؤسسة البناء الحديث", "info@modernbuild.sa", "الدمام", "SMB"),
    ("شركة قمم الشمال", "sales@qimam.sa", "تبوك", "Mid-Market"),
    ("مؤسسة نور الجزيرة", "info@noor.sa", "أبها", "SMB"),
    ("شركة الوفاء للخدمات", "care@alwafa.sa", "الرياض", "SMB"),
    ("مجموعة الفيصل التجارية", "gm@alfaisal.sa", "مكة", "Enterprise"),
    ("شركة درة الخليج", "info@durra.sa", "الخبر", "Mid-Market"),
    ("مؤسسة الصفوة للتجزئة", "retail@alsafwa.sa", "المدينة", "SMB"),
    ("شركة الابتكار الرقمي", "team@digital-inno.sa", "الرياض", "Mid-Market"),
    ("مؤسسة واحة الأعمال", "info@waha.sa", "بريدة", "SMB"),
    ("شركة الشرق للنقل", "logistics@alsharq.sa", "الدمام", "Mid-Market"),
    ("شركة إعمار الجنوب", "info@emar.sa", "خميس مشيط", "SMB"),
    ("مؤسسة الريادة المالية", "finance@reaya.sa", "الرياض", "Enterprise"),
    ("شركة سماء للاتصالات", "biz@sama.sa", "جدة", "Enterprise"),
    ("مؤسسة الخطوة الأولى", "info@firststep.sa", "الطائف", "SMB"),
    ("شركة ميزان للمحاسبة", "office@mizan.sa", "الرياض", "SMB"),
    ("مجموعة البحر الأحمر", "info@redsea.sa", "جدة", "Enterprise"),
    ("شركة أطلس للصناعة", "sales@atlas.sa", "الجبيل", "Mid-Market"),
    ("مؤسسة قوافل التجارة", "info@qawafil.sa", "حائل", "SMB"),
    ("شركة نبض التقنية", "hello@nabd.sa", "الرياض", "Mid-Market"),
    ("مؤسسة شروق للتعليم", "info@shorooq.sa", "أبها", "SMB"),
    ("شركة ركائز للاستشارات", "consult@rakaez.sa", "الرياض", "Mid-Market"),
    ("مؤسسة الأمين للتوريدات", "info@alamin.sa", "بريدة", "SMB"),
    ("شركة مسار للخدمات اللوجستية", "ops@masar.sa", "جدة", "Mid-Market"),
    ("مجموعة القصيم الزراعية", "agri@qassim.sa", "بريدة", "Mid-Market"),
    ("شركة تبادل للمدفوعات", "pay@tabadul.sa", "الرياض", "Enterprise"),
    ("مؤسسة صرح للعقار", "info@sarh.sa", "الدمام", "SMB"),
    ("شركة العنكبوت للبرمجة", "dev@ankabout.sa", "الرياض", "SMB"),
    ("مؤسسة محطة الأعمال", "info@station.sa", "جدة", "SMB"),
    ("شركة أفق الطاقة", "energy@ofoq-p.sa", "الجبيل", "Enterprise"),
    ("مؤسسة تميز للتجزئة", "info@tamayoz.sa", "الطائف", "SMB"),
    ("شركة الرياض للتقنية المالية", "fin@riyadhfin.sa", "الرياض", "Mid-Market"),
    ("مؤسسة دلتا للتوزيع", "info@delta.sa", "الخبر", "SMB"),
    ("شركة سمات للاستشارات", "hello@samat.sa", "جدة", "Mid-Market"),
    ("مجموعة النهضة الطبية", "info@nahda-med.sa", "الرياض", "Enterprise"),
    ("شركة صحارى للتوريد", "info@sahara.sa", "تبوك", "SMB"),
]

# --------------------------------------------------------------------------
# Month plan: (year, month) -> target revenue in SAR
# 14 months ending with 2026-10 (the latest complete month).
# --------------------------------------------------------------------------
MONTH_TOTALS = {
    (2025, 9): 398_000,
    (2025, 10): 421_000,
    (2025, 11): 468_000,
    (2025, 12): 512_000,
    (2026, 1): 447_000,
    (2026, 2): 462_000,
    (2026, 3): 501_000,
    (2026, 4): 528_000,
    (2026, 5): 556_000,
    (2026, 6): 578_000,
    (2026, 7): 604_000,
    (2026, 8): 640_000,
    (2026, 9): 627_000,
    (2026, 10): 512_000,   # <- the decline the demo explains
}

# Region weight per month (last two months tell the story)
def region_weights(year: int, month: int) -> dict[int, float]:
    w = {1: 0.26, 2: 0.24, 3: 0.17, 4: 0.19, 5: 0.14}
    if (year, month) == (2026, 10):
        # North collapses, Central/East absorb some volume with discounts
        w = {1: 0.295, 2: 0.135, 3: 0.183, 4: 0.245, 5: 0.142}
    elif (year, month) == (2026, 9):
        w = {1: 0.255, 2: 0.235, 3: 0.172, 4: 0.196, 5: 0.142}
    return w


# Product weight per month
def product_weights(year: int, month: int) -> dict[int, float]:
    w = {1: 0.28, 2: 0.22, 3: 0.13, 4: 0.11, 5: 0.12, 6: 0.08, 7: 0.06}
    if (year, month) == (2026, 10):
        # Product A (id=1) collapses; others nearly flat
        w = {1: 0.155, 2: 0.245, 3: 0.140, 4: 0.125, 5: 0.190, 6: 0.085, 7: 0.060}
    elif (year, month) == (2026, 9):
        w = {1: 0.275, 2: 0.222, 3: 0.131, 4: 0.112, 5: 0.120, 6: 0.080, 7: 0.060}
    return w


def month_days(year: int, month: int) -> list[date]:
    d = date(year, month, 1)
    days = []
    while d.month == month:
        days.append(d)
        d += timedelta(days=1)
    return days


def money(x: float) -> str:
    return f"{x:.2f}"


def q(s: str) -> str:
    return "'" + s.replace("'", "''") + "'"


def build():
    statements: list[str] = []
    statements.append("-- DATA INSIGHT AI — demo dataset (generated by scripts/generate_seed.py)")
    statements.append(f"-- currency: {CURRENCY}")
    statements.append("-- Portable: PostgreSQL + SQLite")
    statements.append("")

    statements.append("DELETE FROM sales;")
    statements.append("DELETE FROM customers;")
    statements.append("DELETE FROM products;")
    statements.append("DELETE FROM regions;")
    statements.append("")

    statements.append("INSERT INTO regions (id, name_en, name_ar, code) VALUES")
    rows = [f"  ({rid}, {q(en)}, {q(ar)}, {q(code)})" for rid, en, ar, code in REGIONS]
    statements.append(",\n".join(rows) + ";")
    statements.append("")

    statements.append("INSERT INTO products (id, name_en, name_ar, category, unit_price) VALUES")
    rows = [f"  ({pid}, {q(en)}, {q(ar)}, {q(cat)}, {money(price)})" for pid, en, ar, cat, price in PRODUCTS]
    statements.append(",\n".join(rows) + ";")
    statements.append("")

    statements.append(
        "INSERT INTO customers (id, full_name, email, city, segment) VALUES"
    )
    rows = [
        f"  ({i + 1}, {q(name)}, {q(email)}, {q(city)}, {q(seg)})"
        for i, (name, email, city, seg) in enumerate(CUSTOMERS)
    ]
    statements.append(",\n".join(rows) + ";")
    statements.append("")

    # ---------------------------------------------------------------- sales
    sale_id = 1
    values: list[str] = []
    price_by_product = {pid: price for pid, _, _, _, price in PRODUCTS}

    for (year, month), target in MONTH_TOTALS.items():
        days = month_days(year, month)
        rw = region_weights(year, month)
        pw = product_weights(year, month)

        # weekday effect: weekends (Fri/Sat in KSA) weaker
        day_weight = {}
        for d in days:
            base = 1.0
            if d.weekday() == 4:      # Friday
                base = 0.45
            elif d.weekday() == 5:    # Saturday
                base = 0.70
            elif d.weekday() == 6:    # Sunday
                base = 0.95
            day_weight[d] = base * random.uniform(0.82, 1.18)

        # one deliberately abnormal spike day in the last 90 days
        anomaly_day = date(2026, 9, 17)
        if anomaly_day in day_weight:
            day_weight[anomaly_day] *= 2.6

        total_w = sum(day_weight.values())
        for d in days:
            day_target = target * day_weight[d] / total_w
            budget = day_target
            guard = 0
            while budget > 1200 and guard < 40:
                guard += 1
                region_id = random.choices(list(rw), weights=list(rw.values()))[0]
                product_id = random.choices(list(pw), weights=list(pw.values()))[0]
                unit_price = price_by_product[product_id]
                qty = random.choice([1, 1, 1, 2, 2, 3])
                amount = round(unit_price * qty * random.uniform(0.93, 1.07), 2)
                if amount > budget * 1.35:
                    continue
                budget -= amount
                customer_id = random.randint(1, len(CUSTOMERS))
                # a deeper discount on the declining product in the last month
                status = random.choices(
                    ["completed", "pending", "cancelled"],
                    weights=[0.90, 0.07, 0.03],
                )[0]
                values.append(
                    f"  ({sale_id}, {product_id}, {customer_id}, {region_id}, {qty}, "
                    f"{money(unit_price)}, {money(amount)}, {q(d.isoformat())}, {q(status)})"
                )
                sale_id += 1

    statements.append(
        "INSERT INTO sales (id, product_id, customer_id, region_id, quantity, "
        "unit_price, total_amount, sale_date, order_status) VALUES"
    )
    statements.append(",\n".join(values) + ";")
    statements.append("")

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("\n".join(statements) + "\n", encoding="utf-8")

    print(f"seed written: {OUT}")
    print(f"sales rows  : {sale_id - 1}")
    print(f"customers   : {len(CUSTOMERS)}  products: {len(PRODUCTS)}  regions: {len(REGIONS)}")


if __name__ == "__main__":
    build()
