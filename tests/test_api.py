#!/usr/bin/env python3
"""
DATA INSIGHT AI — end-to-end test suite (no extra dependency, no pytest needed).

    python3 tests/test_api.py            # starts its own server on :8010

Covers the validation checklist of the specification (§13):
  text input · Arabic · English · real database queries · month comparison
  anomaly detection · empty results · invalid SQL · API failures
  report generation · CSV export · speech-to-text failure path · SQL guard
"""
from __future__ import annotations

import json
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE / "backend"))

PORT = 8010
BASE_URL = f"http://127.0.0.1:{PORT}"

PASSED, FAILED = [], []


def check(name: str, condition: bool, detail: str = "") -> None:
    (PASSED if condition else FAILED).append(name)
    icon = "PASS" if condition else "FAIL"
    print(f"  {icon}  {name}" + (f" — {detail}" if detail else ""))


def wait_for_port(port: int, timeout: float = 25.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        with socket.socket() as sock:
            if sock.connect_ex(("127.0.0.1", port)) == 0:
                return True
        time.sleep(0.3)
    return False


def start_server() -> subprocess.Popen:
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app:app", "--host", "127.0.0.1", "--port", str(PORT)],
        cwd=str(BASE / "backend"),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        env={**__import__("os").environ, "AGENT_MODE": "local"},
    )
    if not wait_for_port(PORT):
        proc.terminate()
        sys.exit("Could not start the API server (is port 8010 free?)")
    return proc


def main() -> None:
    db_file = BASE / "backend" / "data" / "data_insight.db"
    if not db_file.exists():
        print("Database missing — running scripts/init_db.py --sqlite …")
        subprocess.run([sys.executable, str(BASE / "scripts" / "init_db.py"), "--sqlite"], check=True)

    proc = start_server()
    client = httpx.Client(base_url=BASE_URL, timeout=90)
    try:
        # ---------------------------------------------------------- meta
        print("\nMeta & health")
        health = client.get("/api/health").json()
        check("health endpoint", health.get("status") in {"ok", "degraded"}, json.dumps(health.get("database")))
        check("database reachable", health.get("database", {}).get("ok") is True,
              health.get("database", {}).get("dialect", ""))

        cfg = client.get("/api/config").json()
        check("public config (no secrets)", "currency" in cfg and "api_token" not in json.dumps(cfg))

        dash = client.get("/api/dashboard").json()
        kpis = dash.get("kpis", {})
        check("dashboard KPIs from the database", kpis.get("total_sales", 0) > 0,
              f"sales={kpis.get('total_sales')}, orders={kpis.get('total_orders')}")
        check("dashboard series", len(dash.get("series", [])) >= 12, f"{len(dash.get('series', []))} months")

        catalog = client.get("/api/data").json()
        sales_table = next((t for t in catalog.get("tables", []) if t["table"] == "sales"), None)
        check("data catalogue", bool(sales_table) and sales_table["rows"] > 1000,
              f"sales rows = {sales_table['rows'] if sales_table else 0}")

        # ------------------------------------------------- text / languages
        print("\nText input — Arabic & English")
        ar = client.post("/api/ask", json={"question": "ما إجمالي المبيعات خلال آخر شهر؟"}).json()
        check("Arabic question returns a real answer",
              ar.get("status") == "success" and ar["key_metrics"][0]["value"] > 0,
              ar.get("answer", {}).get("short_ar", "")[:70])
        check("answer carries the executed SQL",
              bool(ar.get("data_source", {}).get("primary_sql")),
              ar.get("data_source", {}).get("primary_sql", "")[:60])
        check("report is persisted", isinstance(ar.get("report_id"), int), f"report_id={ar.get('report_id')}")

        en = client.post("/api/ask", json={"question": "What were total sales last month?"}).json()
        check("English question detected as EN", en.get("language") == "en", en.get("answer", {}).get("short_en", "")[:60])

        # ----------------------------------------------------- the six demos
        print("\nDemo questions from the evaluation script")
        demos = {
            "period comparison": ("قارن مبيعات الشهر الحالي بالشهر السابق.", "period_comparison"),
            "top products": ("ما أكثر ثلاثة منتجات مبيعاً؟", "top_products"),
            "lowest region": ("أي منطقة حققت أقل مبيعات؟", "region_performance"),
            "anomalies": ("هل توجد تغيرات غير طبيعية في المبيعات؟", "anomalies"),
            "why decline": ("لماذا انخفضت المبيعات في المنطقة الشمالية؟", "decline_analysis"),
        }
        results = {"monthly_total": ar}
        for label, (question, expected_intent) in demos.items():
            data = client.post("/api/ask", json={"question": question}).json()
            results[expected_intent] = data
            ok = data.get("intent", {}).get("name") == expected_intent and data.get("status") == "success"
            check(f"{label} → {expected_intent}", ok,
                  f"got {data.get('intent', {}).get('name')} ({data.get('intent', {}).get('method')})")

        comp = results["period_comparison"]
        compare = comp.get("comparison", {})
        check("month-over-month comparison computed",
              compare.get("previous_value", 0) > 0 and compare.get("change_pct") is not None,
              f"{compare.get('previous_value')} → {compare.get('current_value')} ({compare.get('change_pct')}%)")
        check("comparison charts produced", len(comp.get("charts", [])) >= 2,
              ", ".join(c["type"] for c in comp.get("charts", [])))

        anomalies = results["anomalies"].get("anomalies", {})
        check("z-score anomaly detection",
              anomalies.get("status") == "ok" and "z_score" in json.dumps(anomalies),
              f"{len(anomalies.get('anomalies', []))} flagged day(s)")

        decline = results["decline_analysis"]
        check("decline analysis names a cause",
              any("product" in f["code"] or "region" in f["code"] for f in decline.get("findings", [])),
              decline["findings"][0]["detail_ar"][:70] if decline.get("findings") else "")
        check("decline analysis recommends actions", len(decline.get("recommendations", [])) >= 1)

        # ------------------------------------------------------- guard rails
        print("\nSQL guard & failure paths")
        from sql_guard import UnsafeSQLError, validate_sql  # noqa: E402

        attacks = [
            "DROP TABLE sales",
            "SELECT * FROM sales; DELETE FROM sales",
            "UPDATE sales SET total_amount = 0",
            "SELECT * FROM pg_catalog.pg_user",
            "SELECT * FROM sales WHERE 1=1 -- ; DROP TABLE sales",
            "SELECT * FROM sales /* hidden */ WHERE 1=1",
        ]
        blocked = 0
        for sql in attacks:
            try:
                validate_sql(sql)
            except UnsafeSQLError:
                blocked += 1
        check("unsafe SQL rejected", blocked == len(attacks), f"{blocked}/{len(attacks)} blocked")

        safe = validate_sql("SELECT SUM(total_amount) AS revenue FROM sales")
        check("safe SQL allowed and LIMIT applied", "LIMIT" in safe.upper(), safe.splitlines()[-1])

        import db  # noqa: E402
        empty = db.run_query("SELECT SUM(total_amount) AS revenue FROM sales WHERE sale_date > '2030-01-01'")
        check("empty result handled (no crash)", empty["row_count"] == 1 and empty["rows"][0]["revenue"] is None,
              "SUM over zero rows returns NULL")

        bad = client.post("/api/ask", json={"question": "hi"})
        check("too-short question rejected", bad.status_code == 422, bad.json().get("error", {}).get("message_en", ""))
        long_q = client.post("/api/ask", json={"question": "x" * 900})
        check("too-long question rejected", long_q.status_code == 422)
        missing = client.get("/api/reports/999999")
        check("unknown report → 404", missing.status_code == 404)

        stt = client.post("/api/transcribe", files={"file": ("a.webm", b"fake", "audio/webm")})
        check("speech-to-text failure is explicit", stt.status_code in {503, 200},
              json.dumps(stt.json().get("error", {}).get("message_en", "stt configured"))[:60])

        # ----------------------------------------------------------- reports
        print("\nReports & export")
        reports = client.get("/api/reports").json()
        check("reports list", reports.get("count", 0) >= 6, f"{reports.get('count')} reports")
        newest = reports["reports"][0]["id"]
        detail = client.get(f"/api/reports/{newest}").json()
        check("report detail", detail.get("report", {}).get("question") is not None)
        csv_resp = client.get(f"/api/reports/{newest}/csv")
        check("CSV export", csv_resp.status_code == 200 and ";" not in csv_resp.text.splitlines()[0],
              f"{len(csv_resp.text.splitlines())} lines, {csv_resp.headers.get('content-type')}")
        check("CSV is Arabic-safe (BOM)", csv_resp.text.startswith("\ufeff"))

        # -------------------------------------------------------------- UI
        print("\nStatic frontend")
        index = client.get("/")
        check("index.html served", index.status_code == 200 and "DATA INSIGHT" in index.text)
        for asset in ("/css/styles.css", "/js/app.js", "/js/charts.js", "/js/i18n.js", "/js/demo-data.js"):
            r = client.get(asset)
            check(f"{asset} served", r.status_code == 200, f"{len(r.content)} bytes")

    finally:
        client.close()
        proc.terminate()
        proc.wait(timeout=10)

    print("\n" + "=" * 62)
    print(f"PASSED: {len(PASSED)}   FAILED: {len(FAILED)}")
    if FAILED:
        for name in FAILED:
            print("  failed:", name)
        sys.exit(1)
    print("All checks passed — the system answers from PostgreSQL/SQLite data end to end.")


if __name__ == "__main__":
    main()
