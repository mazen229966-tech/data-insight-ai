"""
DATA INSIGHT AI — Google Gemini client (text + speech-to-text).

Only two REST calls are needed, so we use `httpx` directly instead of a heavy
SDK: it keeps the deployment simple and the same code path works from n8n
(HTTP Request node) and from this backend.

If GEMINI_API_KEY is missing, every function raises LLMUnavailable and the
agents fall back to their deterministic rule-based engines — the system keeps
working end-to-end (important for live demos with no Wi-Fi).
"""
from __future__ import annotations

import base64
import json
import re
from typing import Any

import httpx

from config import settings

API_ROOT = "https://generativelanguage.googleapis.com/v1beta/models"


class LLMUnavailable(RuntimeError):
    pass


def is_enabled() -> bool:
    return settings.llm_enabled


def _endpoint(model: str) -> str:
    return f"{API_ROOT}/{model}:generateContent"


def _extract_text(data: dict[str, Any]) -> str:
    try:
        return data["candidates"][0]["content"]["parts"][0]["text"]
    except (KeyError, IndexError) as exc:  # pragma: no cover
        raise LLMUnavailable(f"Unexpected Gemini response: {json.dumps(data)[:300]}") from exc


def generate_json(prompt: str, *, temperature: float = 0.15, model: str | None = None) -> dict[str, Any]:
    """Ask Gemini for strict JSON and parse it defensively."""
    if not settings.llm_enabled:
        raise LLMUnavailable("GEMINI_API_KEY is not configured.")

    body = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": temperature,
            "responseMimeType": "application/json",
            "maxOutputTokens": 2048,
        },
    }
    url = _endpoint(model or settings.gemini_model)
    try:
        with httpx.Client(timeout=settings.llm_timeout) as client:
            resp = client.post(url, params={"key": settings.gemini_api_key}, json=body)
        if resp.status_code == 429:
            raise LLMUnavailable("Gemini quota exceeded (429).")
        if resp.status_code >= 400:
            raise LLMUnavailable(f"Gemini HTTP {resp.status_code}: {resp.text[:200]}")
        text = _extract_text(resp.json())
    except (httpx.HTTPError, ValueError) as exc:
        raise LLMUnavailable(f"Gemini request failed: {exc}") from exc

    return _parse_json(text)


def _parse_json(text: str) -> dict[str, Any]:
    text = text.strip()
    text = re.sub(r"^```(?:json)?|```$", "", text, flags=re.MULTILINE).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", text, flags=re.DOTALL)
        if match:
            try:
                return json.loads(match.group(0))
            except json.JSONDecodeError:
                pass
    raise LLMUnavailable("Model did not return valid JSON.")


def generate_text(prompt: str, *, temperature: float = 0.3, max_tokens: int = 700) -> str:
    if not settings.llm_enabled:
        raise LLMUnavailable("GEMINI_API_KEY is not configured.")

    body = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": temperature, "maxOutputTokens": max_tokens},
    }
    try:
        with httpx.Client(timeout=settings.llm_timeout) as client:
            resp = client.post(
                _endpoint(settings.gemini_model),
                params={"key": settings.gemini_api_key},
                json=body,
            )
        if resp.status_code >= 400:
            raise LLMUnavailable(f"Gemini HTTP {resp.status_code}: {resp.text[:200]}")
        return _extract_text(resp.json()).strip()
    except (httpx.HTTPError, ValueError) as exc:
        raise LLMUnavailable(f"Gemini request failed: {exc}") from exc


# --------------------------------------------------------------------------
# Speech-to-text (Gemini multi-modal audio input)
# --------------------------------------------------------------------------
SUPPORTED_AUDIO = {
    "audio/wav": "wav", "audio/x-wav": "wav", "audio/mpeg": "mp3", "audio/mp3": "mp3",
    "audio/webm": "webm", "audio/ogg": "ogg", "audio/mp4": "m4a", "audio/x-m4a": "m4a",
    "audio/aac": "aac", "audio/flac": "flac",
}


def transcribe(audio_bytes: bytes, mime_type: str, language_hint: str = "") -> dict[str, str]:
    """Transcribe Arabic or English audio with Gemini; returns text + language."""
    if not settings.stt_enabled:
        raise LLMUnavailable("STT is disabled (STT_ENABLED=false).")
    if not settings.llm_enabled:
        raise LLMUnavailable("GEMINI_API_KEY is required for speech-to-text.")

    mime_type = (mime_type or "audio/webm").split(";")[0].strip().lower()
    if mime_type not in SUPPORTED_AUDIO:
        raise LLMUnavailable(
            f"Unsupported audio format '{mime_type}'. Supported: {', '.join(sorted(SUPPORTED_AUDIO))}"
        )

    hint = f"The speaker most likely uses {language_hint}. " if language_hint else ""
    prompt = (
        "You are a speech-to-text engine for a business analytics app. "
        f"{hint}Transcribe the audio exactly, keeping numbers, product names and region names. "
        'Return JSON: {"text": "<transcript>", "language": "ar" or "en"}. '
        "Never translate. Never add commentary."
    )
    body = {
        "contents": [
            {
                "role": "user",
                "parts": [
                    {"text": prompt},
                    {"inline_data": {"mime_type": mime_type, "data": base64.b64encode(audio_bytes).decode()}},
                ],
            }
        ],
        "generationConfig": {"temperature": 0.0, "responseMimeType": "application/json", "maxOutputTokens": 512},
    }
    try:
        with httpx.Client(timeout=settings.llm_timeout + 20) as client:
            resp = client.post(
                _endpoint(settings.gemini_model),
                params={"key": settings.gemini_api_key},
                json=body,
            )
        if resp.status_code >= 400:
            raise LLMUnavailable(f"Gemini STT HTTP {resp.status_code}: {resp.text[:200]}")
        parsed = _parse_json(_extract_text(resp.json()))
    except (httpx.HTTPError, ValueError) as exc:
        raise LLMUnavailable(f"Gemini STT failed: {exc}") from exc

    text = str(parsed.get("text", "")).strip()
    if not text:
        raise LLMUnavailable("Empty transcription.")
    return {"text": text, "language": str(parsed.get("language") or language_hint or "ar")}
