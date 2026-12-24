"""
DATA INSIGHT AI — database access layer.

One module, two dialects: PostgreSQL (production / n8n Cloud) and SQLite
(offline demo + automated tests). Analytical queries always run through
`run_query()`, which applies the SQL guard, a row limit and (on PostgreSQL) a
read-only session.
"""
from __future__ import annotations

import sqlite3
import time
from contextlib import contextmanager
from typing import Any, Iterator

from config import settings
from sql_guard import validate_sql

# --------------------------------------------------------------------------
# dialect helpers
# --------------------------------------------------------------------------
def month_expr(column: str = "sale_date") -> str:
    """Return an expression that yields 'YYYY-MM' for the active dialect."""
    if settings.dialect == "postgres":
        return f"substr(cast({column} as text), 1, 7)"
    return f"substr({column}, 1, 7)"


def month_start_expr(column: str = "sale_date") -> str:
    if settings.dialect == "postgres":
        return f"cast(date_trunc('month', {column}) as date)"
    return f"{column} || '-01'" if False else f"substr({column}, 1, 7) || '-01'"


def round_expr(expr: str, digits: int = 2) -> str:
    if settings.dialect == "postgres":
        return f"round(({expr})::numeric, {digits})"
    return f"round({expr}, {digits})"


@contextmanager
def connection(readonly: bool = True) -> Iterator[Any]:
    """Open a short-lived connection (a fresh one per request keeps things simple)."""
    if settings.dialect == "postgres":
        import psycopg2
        from psycopg2.extras import RealDictCursor

        con = psycopg2.connect(settings.database_url)
        try:
            if readonly:
                con.set_session(readonly=True, autocommit=False)
            yield con, RealDictCursor
        finally:
            con.close()
    else:
        path = settings.sqlite_path
        if not path.exists():
            raise RuntimeError(
                f"SQLite database not found at {path}. Run: python3 scripts/init_db.py --sqlite"
            )
        con = sqlite3.connect(str(path), timeout=15)
        con.row_factory = sqlite3.Row
        try:
            if readonly:
                con.execute("PRAGMA query_only = ON")
            yield con, None
        finally:
            con.close()


# --------------------------------------------------------------------------
# query execution
# --------------------------------------------------------------------------
def run_query(sql: str, limit: int | None = None, apply_guard: bool = True) -> dict[str, Any]:
    """Execute a validated read-only analytical query and return rows as dicts."""
    limit = limit or settings.query_row_limit
    statement = validate_sql(sql, limit) if apply_guard else sql

    started = time.perf_counter()
    with connection(readonly=True) as (con, dict_cursor):
        if dict_cursor:  # PostgreSQL
            with con.cursor(cursor_factory=dict_cursor) as cur:
                cur.execute(statement)
                rows = [dict(r) for r in cur.fetchall()]
        else:  # SQLite
            cur = con.execute(statement)
            rows = [dict(r) for r in cur.fetchall()]
        con.rollback()  # read-only session: nothing to keep
    duration_ms = int((time.perf_counter() - started) * 1000)

    return {
        "sql": statement,
        "rows": rows,
        "row_count": len(rows),
        "duration_ms": duration_ms,
    }


def run_write(sql: str, params: tuple = ()) -> int:
    """Insert/update used only by the reporting store (never by an agent)."""
    with connection(readonly=False) as (con, _):
        if settings.dialect == "postgres":
            with con.cursor() as cur:
                cur.execute(sql.replace("?", "%s"), params)
                con.commit()
                return cur.rowcount
        cur = con.execute(sql, params)
        con.commit()
        return cur.rowcount


# --------------------------------------------------------------------------
# schema introspection (used by the Data Query Agent prompt)
# --------------------------------------------------------------------------
SCHEMA_TABLES = ["regions", "products", "customers", "sales"]


def fetch_schema() -> list[dict[str, Any]]:
    if settings.dialect == "postgres":
        sql = """
            SELECT table_name, column_name, data_type
            FROM information_schema.columns
            WHERE table_schema = 'public'
              AND table_name IN ('regions','products','customers','sales')
            ORDER BY table_name, ordinal_position
        """
        result = run_query(sql)
        grouped: dict[str, list[dict[str, str]]] = {}
        for row in result["rows"]:
            grouped.setdefault(row["table_name"], []).append(
                {"name": row["column_name"], "type": row["data_type"]}
            )
        return [{"table": t, "columns": c} for t, c in grouped.items()]

    tables: list[dict[str, Any]] = []
    with connection(readonly=True) as (con, _):
        for table in SCHEMA_TABLES:
            cols = con.execute(f"PRAGMA table_info({table})").fetchall()
            tables.append(
                {
                    "table": table,
                    "columns": [{"name": c["name"], "type": c["type"]} for c in cols],
                }
            )
    return tables


def schema_as_prompt() -> str:
    """Compact textual schema handed to the LLM."""
    lines = []
    for t in fetch_schema():
        cols = ", ".join(f"{c['name']} {c['type']}" for c in t["columns"])
        lines.append(f"- {t['table']}({cols})")
    lines.append("- data range: sale_date between 2025-09-01 and 2026-10-31 (latest complete month = 2026-10)")
    lines.append("- order_status: 'completed' | 'pending' | 'cancelled' (KPIs use 'completed' only)")
    return "\n".join(lines)


# --------------------------------------------------------------------------
# catalogue / metadata used by the /api/data page
# --------------------------------------------------------------------------
def table_stats() -> list[dict[str, Any]]:
    stats = []
    for table in ["sales", "products", "customers", "regions", "reports", "query_logs"]:
        try:
            count = run_query(f"SELECT COUNT(*) AS c FROM {table}")["rows"][0]["c"]
        except Exception:  # pragma: no cover - table may be missing in a fresh DB
            continue
        stats.append({"table": table, "rows": int(count)})

    last_update = run_query("SELECT MAX(sale_date) AS last_date FROM sales")["rows"][0]["last_date"]
    last_date = str(last_update)
    revenue = run_query(
        "SELECT SUM(total_amount) AS revenue FROM sales WHERE order_status = 'completed'"
    )["rows"][0]["revenue"]
    return stats, {"last_sale_date": last_date, "total_revenue": float(revenue or 0)}


# --------------------------------------------------------------------------
# dashboard payload
# --------------------------------------------------------------------------
def dashboard_data() -> dict[str, Any]:
    latest = run_query(
        f"""
        SELECT {month_expr()} AS month, SUM(total_amount) AS revenue, COUNT(*) AS orders
        FROM sales WHERE order_status = 'completed'
        GROUP BY {month_expr()} ORDER BY month DESC
        """
    )["rows"]
    if not latest:
        return {"empty": True}

    current, previous = latest[0], (latest[1] if len(latest) > 1 else None)
    current_rev = float(current["revenue"])
    previous_rev = float(previous["revenue"]) if previous else 0.0
    growth = ((current_rev - previous_rev) / previous_rev * 100) if previous_rev else 0.0

    series = run_query(
        f"""
        SELECT {month_expr()} AS month,
               SUM(total_amount) AS revenue,
               COUNT(*)         AS orders
        FROM sales WHERE order_status = 'completed'
        GROUP BY {month_expr()} ORDER BY month
        """
    )["rows"]

    regions = run_query(
        f"""
        SELECT r.name_ar, r.name_en, SUM(s.total_amount) AS revenue
        FROM sales s JOIN regions r ON r.id = s.region_id
        WHERE s.order_status = 'completed' AND {month_expr('s.sale_date')} = '{current['month']}'
        GROUP BY r.name_ar, r.name_en ORDER BY revenue DESC
        """
    )["rows"]

    products = run_query(
        f"""
        SELECT p.name_ar, p.name_en, SUM(s.total_amount) AS revenue
        FROM sales s JOIN products p ON p.id = s.product_id
        WHERE s.order_status = 'completed' AND {month_expr('s.sale_date')} = '{current['month']}'
        GROUP BY p.name_ar, p.name_en ORDER BY revenue DESC
        """
    )["rows"]

    recent = run_query(
        """
        SELECT id, question, intent, status, created_at FROM reports
        ORDER BY id DESC LIMIT 6
        """
    )["rows"]

    total_orders = int(current["orders"])
    return {
        "empty": False,
        "current_month": current["month"],
        "previous_month": previous["month"] if previous else None,
        "kpis": {
            "total_sales": current_rev,
            "total_orders": total_orders,
            "avg_order_value": round(current_rev / total_orders, 2) if total_orders else 0,
            "growth_pct": round(growth, 1),
        },
        "series": [
            {"month": r["month"], "revenue": float(r["revenue"]), "orders": int(r["orders"])}
            for r in series
        ],
        "regions": [
            {"name_ar": r["name_ar"], "name_en": r["name_en"], "revenue": float(r["revenue"])}
            for r in regions
        ],
        "products": [
            {"name_ar": r["name_ar"], "name_en": r["name_en"], "revenue": float(r["revenue"])}
            for r in products
        ],
        "recent_reports": [
            {
                "id": r["id"],
                "question": r["question"],
                "intent": r["intent"],
                "status": r["status"],
                "created_at": str(r["created_at"]),
            }
            for r in recent
        ],
        "currency": settings.currency,
    }


# --------------------------------------------------------------------------
# report persistence + query logging
# --------------------------------------------------------------------------
def save_report(question: str, language: str, intent: str, payload: str) -> int:
    run_write(
        "INSERT INTO reports (question, language, intent, status, payload) VALUES (?, ?, ?, ?, ?)",
        (question, language, intent, "completed", payload),
    )
    row = run_query("SELECT MAX(id) AS id FROM reports")
    return int(row["rows"][0]["id"] or 1)


def list_reports(limit: int = 50) -> list[dict[str, Any]]:
    rows = run_query(
        f"SELECT id, question, language, intent, status, created_at FROM reports "
        f"ORDER BY id DESC LIMIT {int(limit)}"
    )["rows"]
    return [dict(r) for r in rows]


def get_report(report_id: int) -> dict[str, Any] | None:
    rows = run_query(f"SELECT * FROM reports WHERE id = {int(report_id)}")["rows"]
    return dict(rows[0]) if rows else None


def log_query(question: str, sql: str, row_count: int, duration_ms: int, status: str, error: str = "") -> None:
    try:
        run_write(
            "INSERT INTO query_logs (question, generated_sql, row_count, duration_ms, status, error_message) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (question[:1000], (sql or "")[:4000], row_count, duration_ms, status, (error or "")[:1000]),
        )
    except Exception:  # logging must never break the request
        pass
