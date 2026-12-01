"""Environment-based configuration (see ../../.env.example)."""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Optional

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(str(ROOT / ".env"),), extra="ignore")

    # --- Brain LLM (OpenRouter) ---
    openrouter_api_key: str = ""
    openrouter_model: str = "anthropic/claude-haiku-5.5"
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    openrouter_reasoning_effort: str = ""  # "", "low", "medium", "high" (optional)
    llm_max_tokens: int = 4096

    # --- Server ---
    backend_host: str = "0.0.0.0"
    backend_port: int = 8000
    frontend_url: str = "http://localhost:3000"

    # --- OCR microservice ---
    paddleocr_service_url: str = "http://localhost:8001"
    ocr_model_configuration: str = ""  # informational here; the OCR service owns it
    ocr_render_dpi: int = 200
    ocr_job_timeout: int = 1800
    ocr_poll_interval: float = 1.5

    # --- Storage ---
    upload_directory: str = "data/uploads"
    output_directory: str = "data/outputs"
    data_directory: str = "data"
    retention_days: int = 7

    # --- Limits ---
    max_file_size: int = 52_428_800  # bytes
    max_pdf_pages: int = 200
    request_timeout: int = 60  # seconds for HTTP calls
    max_agent_steps: int = 14

    # --- Quality control ---
    low_confidence_threshold: float = 0.85
    # optional exact formats, e.g. {"midas code": "^[A-Z]{2}\\d{3}$"}  (header keyword -> regex)
    validation_rules: str = ""

    def _abs(self, p: str) -> Path:
        path = Path(p)
        return path if path.is_absolute() else ROOT / path

    @property
    def uploads_path(self) -> Path:
        return self._abs(self.upload_directory)

    @property
    def outputs_path(self) -> Path:
        return self._abs(self.output_directory)

    @property
    def conversations_path(self) -> Path:
        return self._abs(self.data_directory) / "conversations"

    @property
    def extractions_path(self) -> Path:
        return self._abs(self.data_directory) / "extractions"

    @property
    def validation_rule_map(self) -> dict[str, str]:
        if not self.validation_rules.strip():
            return {}
        try:
            data = json.loads(self.validation_rules)
            return {str(k).lower(): str(v) for k, v in data.items()}
        except Exception:
            return {}


@lru_cache
def get_settings() -> Settings:
    return Settings()
