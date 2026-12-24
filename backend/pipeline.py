"""
DATA INSIGHT AI — pipeline runner (LOCAL MODE).

Executes the four agents in sequence, measures every step, persists the report
and returns the single response object consumed by the frontend (contract §9 of
the specification).

In AGENT_MODE=n8n the same contract is produced by the n8n workflows; this
module is then bypassed and n8n_runner.py proxies the request instead.
"""
from __future__ import annotations

import json
import time
import traceback
from datetime import datetime, timezone
from typing import Any

import db
import llm
from agents import analysis as analysis_agent
from agents import data_query as data_query_agent
from agents import orchestrator as orchestrator_agent
from agents import reporting as reporting_agent
from config import settings


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _month_label(month: str) -> dict[str, str]:
    return reporting_agent.month_label(month)


def _build_table(intent: str, analysis: dict[str, Any]) -> dict[str, Any]:
    """Tabular view of the result — used by the CSV export and the UI table."""
    products = analysis.get("products", {}).get("current", [])
    regions = analysis.get("regions", {}).get("current", [])
    trend = analysis.get("trend", [])

    if products and intent in ("top_products", "decline_analysis", "period_comparison", "monthly_total"):
        rows = [
            {
                "name_ar": p["name_ar"],
                "name_en": p["name_en"],
                "current": p["current"],
                "previous": p["previous"],
                "delta": p["delta"],
                "change_pct": p["change_pct"],
            }
            for p in products
        ]
        return {
            "columns": [
                {"key": "name_ar", "ar": "المنتج", "en": "Product", "format": "text", "wide": True},
                {"key": "current", "ar": "الحالي", "en": "Current", "format": "currency"},
                {"key": "previous", "ar": "السابق", "en": "Previous", "format": "currency"},
                {"key": "delta", "ar": "التغير", "en": "Change", "format": "currency_signed"},
                {"key": "change_pct", "ar": "التغير %", "en": "Change %", "format": "percent"},
            ],
            "rows": rows,
        }
    if regions:
        rows = [
            {
                "name_ar": r["name_ar"],
                "name_en": r["name_en"],
                "current": r["current"],
                "previous": r["previous"],
                "delta": r["delta"],
                "change_pct": r["change_pct"],
            }
            for r in regions
        ]
        return {
            "columns": [
                {"key": "name_ar", "ar": "المنطقة", "en": "Region", "format": "text", "wide": True},
                {"key": "current", "ar": "الحالي", "en": "Current", "format": "currency"},
                {"key": "previous", "ar": "السابق", "en": "Previous", "format": "currency"},
                {"key": "delta", "ar": "التغير", "en": "Change", "format": "currency_signed"},
                {"key": "change_pct", "ar": "التغير %", "en": "Change %", "format": "percent"},
            ],
            "rows": rows,
        }
    if trend:
        return {
            "columns": [
                {"key": "month", "ar": "الشهر", "en": "Month", "format": "text"},
                {"key": "revenue", "ar": "الإيرادات", "en": "Revenue", "format": "currency"},
                {"key": "orders", "ar": "الطلبات", "en": "Orders", "format": "integer"},
            ],
            "rows": trend,
        }
    return {"columns": [], "rows": []}


def _queries_trace(query_result: dict[str, Any], limit: int = 8) -> list[dict[str, Any]]:
    trace = []
    for item in query_result.get("executed", [])[:limit]:
        trace.append(
            {
                "label": item["label"],
                "sql": " ".join(str(item.get("sql", "")).split())[:600],
                "rows": item.get("rows", 0),
                "duration_ms": item.get("ms", 0),
                "ok": item.get("ok", True),
            }
        )
    return trace


def run(question: str, language: str | None = None, source: str = "web") -> dict[str, Any]:
    started = time.perf_counter()
    started_at = _now_iso()
    stages: list[dict[str, Any]] = []

    def stage(name: str, status: str, ms: int, detail: str = "") -> None:
        stages.append({"agent": name, "status": status, "duration_ms": ms, "detail": detail})

    try:
        # ------------------------------------------------------ 1. Orchestrator
        t0 = time.perf_counter()
        orchestration = orchestrator_agent.run(question, language)
        stage("orchestrator", "ok", int((time.perf_counter() - t0) * 1000),
              f"intent={orchestration['intent']} via {orchestration['classification_method']}")

        # ---------------------------------------------------- 2. Data Query Agent
        t0 = time.perf_counter()
        query_result = data_query_agent.run(orchestration)
        stage("data_query", query_result["status"], int((time.perf_counter() - t0) * 1000),
              f"{query_result['row_count']} rows / {len(query_result['executed'])} queries")
        db.log_query(
            question,
            query_result["data_source"].get("primary_sql", ""),
            query_result["row_count"],
            int((time.perf_counter() - t0) * 1000),
            query_result["status"],
            "; ".join(query_result.get("errors", []))[:900],
        )

        # ------------------------------------------------------ 3. Analysis Agent
        t0 = time.perf_counter()
        analysis = analysis_agent.run(orchestration, query_result)
        stage("analysis", analysis["status"], int((time.perf_counter() - t0) * 1000),
              f"{len(analysis['findings'])} findings")

        # ----------------------------------------------------- 4. Reporting Agent
        t0 = time.perf_counter()
        report = reporting_agent.run(orchestration, query_result, analysis)
        stage("reporting", "ok", int((time.perf_counter() - t0) * 1000),
              f"{len(report['charts'])} charts / narrative={report['narrative'].get('source')}")

        table = _build_table(analysis["intent"], analysis)
        anchor_label = _month_label(analysis["period"]["anchor"])

        response: dict[str, Any] = {
            "status": "success" if analysis["status"] != "empty" else "empty_result",
            "source": source,
            "question": question,
            "language": orchestration["language"],
            "intent": {
                "name": orchestration["intent"],
                "confidence": orchestration["confidence"],
                "method": orchestration["classification_method"],
                "plan": orchestration.get("plan", {}),
                "reasoning": orchestration.get("reasoning", {}),
            },
            "answer": {
                "title_ar": f"{reporting_agent.intent_title(orchestration['intent'], 'ar')} — {anchor_label['ar']}",
                "title_en": f"{reporting_agent.intent_title(orchestration['intent'], 'en')} — {anchor_label['en']}",
                "short_ar": report["short_answer"]["ar"],
                "short_en": report["short_answer"]["en"],
                "summary_ar": report["narrative"].get("summary_ar", ""),
                "summary_en": report["narrative"].get("summary_en", ""),
                "narrative_source": report["narrative"].get("source", "template"),
            },
            "key_metrics": report["kpis"],
            "comparison": report["comparison"],
            "findings": report["findings"],
            "recommendations": report["recommendations"],
            "anomalies": report["anomalies"],
            "charts": report["charts"],
            "table": table,
            "data_source": {
                **query_result["data_source"],
                "queries": _queries_trace(query_result),
                "rows_scanned": query_result["row_count"],
                "schema_tables": [t["table"] for t in query_result.get("schema", [])],
                "currency": settings.currency,
            },
            "execution": {
                "mode": "local-python",
                "workflow": "orchestrator → data_query → analysis → reporting",
                "started_at": started_at,
                "duration_ms": 0,
                "agents": stages,
                "llm": "gemini" if llm.is_enabled() else "rules-only",
                "models": {"llm": settings.gemini_model if llm.is_enabled() else None},
            },
            "warnings": report["warnings"],
            "error": None,
        }

        response["execution"]["duration_ms"] = int((time.perf_counter() - started) * 1000)
        response["report_id"] = db.save_report(
            question, orchestration["language"], orchestration["intent"], json.dumps(response, ensure_ascii=False)
        )
        return response

    except Exception as exc:  # -------------------------------------------------
        traceback.print_exc()
        db.log_query(question, "", 0, int((time.perf_counter() - started) * 1000), "failed", str(exc))
        stage("pipeline", "failed", int((time.perf_counter() - started) * 1000), str(exc))
        return {
            "status": "error",
            "source": source,
            "question": question,
            "language": language or "ar",
            "error": {
                "code": type(exc).__name__,
                "message_ar": "تعذر إكمال التحليل. تحقّق من اتصال قاعدة البيانات ثم أعد المحاولة.",
                "message_en": "The analysis could not be completed. Check the database connection and retry.",
                "detail": str(exc)[:500],
            },
            "execution": {
                "mode": "local-python",
                "started_at": started_at,
                "duration_ms": int((time.perf_counter() - started) * 1000),
                "agents": stages,
            },
        }
