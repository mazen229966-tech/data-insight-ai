"""
DATA INSIGHT AI — API server.

    uvicorn app:app --host 0.0.0.0 --port 8000
    (or: python3 -m uvicorn app:app --reload) from the backend/ directory

Serves the frontend (../frontend) and exposes the JSON API.

Endpoints
---------
GET  /                      → the web application
GET  /api/health            → service + DB + LLM status
GET  /api/config            → public configuration (no secrets)
GET  /api/dashboard         → KPI cards, monthly series, region/product splits
POST /api/ask               → {question, language} → full multi-agent answer
POST /api/transcribe        → audio → {text, language}
POST /api/ask/audio         → audio → transcription + full answer
GET  /api/reports           → previous reports
GET  /api/reports/{id}      → one report (full payload)
GET  /api/reports/{id}/csv  → CSV export of the report table
GET  /api/data              → tables, row counts, last update
"""
from __future__ import annotations

import csv
import io
import json
import logging
import os
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

import db
import llm
import n8n_runner
import pipeline
from config import BASE_DIR, settings

logging.basicConfig(level=settings.log_level, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("data-insight-ai")

FRONTEND_DIR = BASE_DIR / "frontend"

app = FastAPI(
    title="DATA INSIGHT AI",
    description="Autonomous business data analyst — multi-agent (Orchestrator, Data Query, Analysis, Reporting).",
    version="1.0.0",
)

# The frontend is normally served by this same origin, but CORS is enabled so the
# UI can also be opened from a different port during development.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["*"],
)


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------
def _check_token(request: Request) -> None:
    """Optional shared-secret protection (disabled when API_TOKEN is empty)."""
    if not settings.api_token:
        return
    token = request.headers.get("x-api-token") or request.query_params.get("token")
    if token != settings.api_token:
        raise HTTPException(status_code=401, detail="Invalid or missing API token.")


def _run_agents(question: str, language: str | None, source: str = "web") -> dict[str, Any]:
    question = (question or "").strip()
    if len(question) < 3:
        raise HTTPException(status_code=422, detail="Question is too short.")
    if len(question) > 800:
        raise HTTPException(status_code=422, detail="Question is too long (max 800 characters).")

    if settings.agent_mode == "n8n":
        try:
            return n8n_runner.ask(question, language, source)
        except n8n_runner.N8nError as exc:
            log.error("n8n mode failed, falling back to local agents: %s", exc)
            result = pipeline.run(question, language, source=f"{source}+n8n-fallback")
            result.setdefault("warnings", []).append(
                {
                    "ar": f"تعذّر الوصول إلى n8n، وتم تنفيذ الوكلاء محليًا. ({exc})",
                    "en": f"n8n was unreachable; the agents ran locally instead. ({exc})",
                }
            )
            return result
    return pipeline.run(question, language, source)


def _transcribe_upload(file_bytes: bytes, mime: str, language: str) -> dict[str, str]:
    if not file_bytes:
        raise HTTPException(status_code=422, detail="Empty audio file.")
    if len(file_bytes) > settings.stt_max_mb * 1024 * 1024:
        raise HTTPException(
            status_code=413,
            detail=f"Audio file too large (max {settings.stt_max_mb} MB).",
        )
    try:
        return llm.transcribe(file_bytes, mime, language)
    except llm.LLMUnavailable as exc:
        raise HTTPException(
            status_code=503,
            detail={
                "message_ar": "خدمة تحويل الصوت إلى نص غير متاحة حاليًا.",
                "message_en": "Speech-to-text is currently unavailable.",
                "detail": str(exc),
            },
        )


# --------------------------------------------------------------------------
# UI
# --------------------------------------------------------------------------
@app.get("/", include_in_schema=False)
def index() -> Any:
    index_file = FRONTEND_DIR / "index.html"
    if not index_file.exists():
        return JSONResponse({"status": "ok", "message": "Frontend not found; API is running."})
    return FileResponse(index_file)


# --------------------------------------------------------------------------
# meta
# --------------------------------------------------------------------------
@app.get("/api/health")
def health() -> dict[str, Any]:
    db_ok, db_detail = True, ""
    try:
        db.run_query("SELECT COUNT(*) AS c FROM sales")
    except Exception as exc:  # pragma: no cover
        db_ok, db_detail = False, str(exc)

    return {
        "status": "ok" if db_ok else "degraded",
        "database": {
            "ok": db_ok,
            "dialect": settings.dialect,
            "detail": db_detail,
        },
        "llm": {"enabled": llm.is_enabled(), "model": settings.gemini_model if llm.is_enabled() else None},
        "stt": {"enabled": settings.stt_enabled and llm.is_enabled()},
        "agent_mode": settings.agent_mode,
        "n8n_configured": n8n_runner.is_configured(),
        "version": app.version,
    }


@app.get("/api/config")
def public_config() -> dict[str, Any]:
    return {
        "currency": settings.currency,
        "company": {"ar": settings.company_name_ar, "en": settings.company_name_en},
        "capabilities": {
            "llm": llm.is_enabled(),
            "stt": settings.stt_enabled and llm.is_enabled(),
            "agent_mode": settings.agent_mode,
        },
        "limits": {"question_max_chars": 800, "audio_max_mb": settings.stt_max_mb},
    }


# --------------------------------------------------------------------------
# dashboard / data
# --------------------------------------------------------------------------
@app.get("/api/dashboard")
def dashboard(request: Request) -> dict[str, Any]:
    _check_token(request)
    try:
        return {"status": "ok", **db.dashboard_data()}
    except Exception as exc:
        log.exception("dashboard failed")
        raise HTTPException(
            status_code=503,
            detail={
                "message_ar": "تعذّر تحميل لوحة المؤشرات. تحقّق من قاعدة البيانات.",
                "message_en": "Could not load the dashboard. Check the database.",
                "detail": str(exc),
            },
        )


@app.get("/api/data")
def data_catalog(request: Request) -> dict[str, Any]:
    _check_token(request)
    try:
        stats, meta = db.table_stats()
        return {
            "status": "ok",
            "tables": stats,
            "schema": db.fetch_schema(),
            "meta": {**meta, "currency": settings.currency, "dialect": settings.dialect},
        }
    except Exception as exc:
        log.exception("data catalog failed")
        raise HTTPException(status_code=503, detail={"message_en": "Could not read metadata.", "detail": str(exc)})


# --------------------------------------------------------------------------
# the analyst
# --------------------------------------------------------------------------
@app.post("/api/ask")
async def ask(request: Request) -> dict[str, Any]:
    _check_token(request)
    body = await request.json()
    question = body.get("question", "")
    language = (body.get("language") or "").strip() or None
    return _run_agents(question, language)


@app.post("/api/transcribe")
async def transcribe(request: Request, file: UploadFile = File(...), language: str = Form("")) -> dict[str, Any]:
    _check_token(request)
    if not (settings.stt_enabled and llm.is_enabled()):
        raise HTTPException(
            status_code=503,
            detail={
                "message_ar": "تحويل الصوت يتطلب إعداد GEMINI_API_KEY.",
                "message_en": "Speech-to-text requires GEMINI_API_KEY to be configured.",
            },
        )
    audio = await file.read()
    result = _transcribe_upload(audio, file.content_type or "audio/webm", language)
    return {"status": "ok", **result}


@app.post("/api/ask/audio")
async def ask_audio(
    request: Request,
    file: UploadFile = File(...),
    language: str = Form(""),
) -> dict[str, Any]:
    _check_token(request)
    audio = await file.read()
    transcription = _transcribe_upload(audio, file.content_type or "audio/webm", language)
    result = _run_agents(transcription["text"], transcription.get("language") or language or None, source="voice")
    result["transcription"] = transcription
    return result


# --------------------------------------------------------------------------
# reports
# --------------------------------------------------------------------------
@app.get("/api/reports")
def reports(request: Request, limit: int = 50) -> dict[str, Any]:
    _check_token(request)
    rows = db.list_reports(limit)
    return {"status": "ok", "count": len(rows), "reports": rows}


@app.get("/api/reports/{report_id}")
def report_detail(report_id: int, request: Request) -> dict[str, Any]:
    _check_token(request)
    row = db.get_report(report_id)
    if not row:
        raise HTTPException(status_code=404, detail="Report not found.")
    try:
        payload = json.loads(row.pop("payload"))
    except json.JSONDecodeError:
        payload = {"status": "error", "error": {"message_en": "Corrupted report payload."}}
    return {"status": "ok", "report": payload, "meta": {**row, "payload": None}}


@app.get("/api/reports/{report_id}/csv")
def report_csv(report_id: int, request: Request) -> Response:
    _check_token(request)
    row = db.get_report(report_id)
    if not row:
        raise HTTPException(status_code=404, detail="Report not found.")
    payload = json.loads(row["payload"])
    table = payload.get("table") or {"columns": [], "rows": []}
    language = payload.get("language", "ar")

    buffer = io.StringIO()
    writer = csv.writer(buffer)
    columns = table["columns"]
    header = [c.get("ar" if language == "ar" else "en", c["key"]) for c in columns]
    writer.writerow(header)
    for row_data in table["rows"]:
        writer.writerow([row_data.get(c["key"], "") for c in columns])
    writer.writerow([])
    writer.writerow(["Question", payload.get("question", "")])
    writer.writerow(["Generated at", payload.get("execution", {}).get("started_at", "")])
    writer.writerow(["Primary SQL", payload.get("data_source", {}).get("primary_sql", "")])

    # utf-8-sig keeps Arabic readable in Excel
    return Response(
        content="\ufeff" + buffer.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="data-insight-report-{report_id}.csv"'},
    )


# --------------------------------------------------------------------------
# static frontend
# --------------------------------------------------------------------------
if FRONTEND_DIR.exists():
    app.mount("/css", StaticFiles(directory=FRONTEND_DIR / "css"), name="css")
    app.mount("/js", StaticFiles(directory=FRONTEND_DIR / "js"), name="js")
    app.mount("/assets", StaticFiles(directory=FRONTEND_DIR / "assets"), name="assets")


@app.exception_handler(HTTPException)
async def http_exception_handler(request: Request, exc: HTTPException) -> JSONResponse:
    detail = exc.detail
    if isinstance(detail, str):
        detail = {"message_en": detail, "message_ar": detail}
    return JSONResponse(status_code=exc.status_code, content={"status": "error", "error": detail})


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "app:app",
        host=os.environ.get("HOST", "0.0.0.0"),
        port=int(os.environ.get("PORT", "8000")),
        reload=os.environ.get("RELOAD", "0") == "1",
    )
