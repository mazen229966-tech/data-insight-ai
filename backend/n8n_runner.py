"""
DATA INSIGHT AI — n8n proxy (AGENT_MODE=n8n).

The browser talks to this backend only. When AGENT_MODE=n8n, the backend
forwards the question to the n8n Cloud webhook and returns n8n's JSON untouched.

Why proxy instead of calling n8n from the browser?
  * no CORS configuration needed on the n8n side;
  * the n8n webhook token stays on the server, never in the frontend;
  * the same frontend works in both modes without a single change.
"""
from __future__ import annotations

from typing import Any

import httpx

from config import settings


class N8nError(RuntimeError):
    pass


def is_configured() -> bool:
    return bool(settings.n8n_webhook_url)


def ask(question: str, language: str | None = None, session_id: str = "web") -> dict[str, Any]:
    if not is_configured():
        raise N8nError("N8N_WEBHOOK_URL is not configured (see .env.example).")

    payload = {
        "question": question,
        "language": language or "",
        "session_id": session_id,
        "source": "web",
    }
    headers = {"Content-Type": "application/json"}
    if settings.n8n_webhook_token:
        headers["X-Webhook-Token"] = settings.n8n_webhook_token

    try:
        with httpx.Client(timeout=settings.n8n_timeout) as client:
            resp = client.post(settings.n8n_webhook_url, json=payload, headers=headers)
    except httpx.HTTPError as exc:
        raise N8nError(f"Cannot reach n8n: {exc}") from exc

    if resp.status_code >= 400:
        raise N8nError(f"n8n responded with HTTP {resp.status_code}: {resp.text[:300]}")

    try:
        data = resp.json()
    except ValueError as exc:
        raise N8nError(f"n8n did not return JSON: {resp.text[:300]}") from exc

    # n8n webhook responses sometimes come wrapped as {"data": ...} or as a list
    if isinstance(data, list) and data:
        data = data[0]
    if isinstance(data, dict) and set(data.keys()) == {"data"} and isinstance(data["data"], dict):
        data = data["data"]
    if isinstance(data, dict):
        data.setdefault("source", "n8n")
    return data if isinstance(data, dict) else {"status": "error", "raw": data}
