"""
DATA INSIGHT AI — configuration.

All runtime configuration comes from environment variables (.env at the project
root). Nothing secret is ever sent to the frontend: the browser only talks to
this backend (see backend/app.py).
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def _load_env() -> None:
    for candidate in (BASE_DIR / ".env", BASE_DIR / "backend" / ".env"):
        if not candidate.exists():
            continue
        for raw in candidate.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_env()


def _bool(name: str, default: bool = False) -> bool:
    return os.environ.get(name, str(default)).strip().lower() in {"1", "true", "yes", "on"}


@dataclass
class Settings:
    # ---------------------------------------------------------------- database
    database_url: str = os.environ.get("DATABASE_URL", "").strip()
    sqlite_path: Path = Path(
        os.environ.get("SQLITE_PATH", str(BASE_DIR / "backend" / "data" / "data_insight.db"))
    )
    query_row_limit: int = int(os.environ.get("QUERY_ROW_LIMIT", "5000"))

    # --------------------------------------------------------------------- llm
    gemini_api_key: str = os.environ.get("GEMINI_API_KEY", "").strip()
    gemini_model: str = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash").strip()
    llm_timeout: int = int(os.environ.get("LLM_TIMEOUT_SECONDS", "45"))

    # ----------------------------------------------------------- speech-to-text
    stt_enabled: bool = _bool("STT_ENABLED", True)
    stt_max_mb: int = int(os.environ.get("STT_MAX_MB", "15"))

    # --------------------------------------------------------------- execution
    # "local"  -> the four agents run inside this Python backend (default, works offline)
    # "n8n"    -> the backend proxies the question to the n8n Cloud webhook
    agent_mode: str = os.environ.get("AGENT_MODE", "local").strip().lower()
    n8n_webhook_url: str = os.environ.get("N8N_WEBHOOK_URL", "").strip()
    n8n_webhook_token: str = os.environ.get("N8N_WEBHOOK_TOKEN", "").strip()
    n8n_timeout: int = int(os.environ.get("N8N_TIMEOUT_SECONDS", "120"))

    # ---------------------------------------------------------------- branding
    currency: str = os.environ.get("CURRENCY", "SAR")
    company_name_ar: str = os.environ.get("COMPANY_NAME_AR", "شركة الأفق للتجارة")
    company_name_en: str = os.environ.get("COMPANY_NAME_EN", "Alofoq Trading Co.")

    # -------------------------------------------------------------------- misc
    api_token: str = os.environ.get("API_TOKEN", "").strip()  # optional simple auth
    log_level: str = os.environ.get("LOG_LEVEL", "INFO")

    @property
    def dialect(self) -> str:
        return "postgres" if self.database_url.startswith(("postgres://", "postgresql://")) else "sqlite"

    @property
    def llm_enabled(self) -> bool:
        return bool(self.gemini_api_key)

    @property
    def reports_dir(self) -> Path:
        p = BASE_DIR / "backend" / "data"
        p.mkdir(parents=True, exist_ok=True)
        return p


settings = Settings()
