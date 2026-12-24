#!/usr/bin/env python3
"""
DATA INSIGHT AI — PostgreSQL parity test.

Runs the same analytical questions against PostgreSQL instead of SQLite and
verifies the agents return the same, database-backed numbers.

    export DATABASE_URL="postgresql://analyst_ro:pass@host:5432/data_insight"
    python3 tests/test_postgres.py

Expected (with the bundled demo dataset, latest month = 2026-10):
    revenue 424,992.21 · orders 130 · AOV 3,269.17 · MoM -22.2%
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE / "backend"))

if not os.environ.get("DATABASE_URL", "").startswith(("postgres://", "postgresql://")):
    sys.exit("DATABASE_URL must point to PostgreSQL (see .env.example).")

import db  # noqa: E402
import pipeline  # noqa: E402

QUESTIONS = [
    "ما إجمالي المبيعات خلال آخر شهر؟",
    "قارن مبيعات الشهر الحالي بالشهر السابق.",
    "ما أكثر ثلاثة منتجات مبيعاً؟",
    "أي منطقة حققت أقل مبيعات؟",
    "هل توجد تغيرات غير طبيعية في المبيعات؟",
    "لماذا انخفضت المبيعات في المنطقة الشمالية؟",
    "Why did sales drop in the North region?",
]

EXPECTED = {"revenue": 424992.21, "orders": 130, "change_pct": -22.2}


def main() -> None:
    assert db.settings.dialect == "postgres", "dialect detection failed"
    print(f"engine   : PostgreSQL ({db.settings.database_url.split('@')[-1]})")
    print("schema   :")
    print(db.schema_as_prompt())
    print()

    failures = 0
    for question in QUESTIONS:
        result = pipeline.run(question)
        lang = result["language"]
        ok = result["status"] == "success"
        print(f"[{'OK ' if ok else 'ERR'}] {result['intent']['name']:18s} "
              f"rows={result['data_source']['rows_scanned']:4d} "
              f"{result['execution']['duration_ms']:4d} ms")
        print(f"      Q: {question}")
        print(f"      A: {result['answer'][f'short_{lang}']}")
        if not ok:
            failures += 1

    dashboard = db.dashboard_data()["kpis"]
    print("\ndashboard KPIs:", dashboard)
    for key, expected in EXPECTED.items():
        actual = dashboard.get(key)
        ok = actual is not None and abs(float(actual) - expected) < 0.05
        print(f"  {'PASS' if ok else 'FAIL'}  {key} = {actual} (expected {expected})")
        if not ok:
            failures += 1

    stats, meta = db.table_stats()
    print("\ntables:", [(t["table"], t["rows"]) for t in stats])
    print("meta  :", meta)

    print("\n" + ("ALL POSTGRES CHECKS PASSED" if not failures else f"{failures} FAILURE(S)"))
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
