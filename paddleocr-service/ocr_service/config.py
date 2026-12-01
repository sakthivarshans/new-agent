"""Environment-based configuration for the PaddleOCR microservice."""
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(str(ROOT / ".env"),), extra="ignore")

    ocr_host: str = "0.0.0.0"
    ocr_port: int = 8001
    # JSON string passed straight to the PaddleOCR constructor. Empty = defaults for the
    # installed PaddleOCR major version (see ocr_engine.default_config).
    ocr_model_configuration: str = ""
    ocr_render_dpi: int = 200
    ocr_max_pages: int = 300
    ocr_max_file_size: int = 52_428_800  # bytes
    ocr_job_timeout: int = 1800  # seconds for a whole job
    ocr_job_ttl: int = 3600  # seconds finished jobs stay pollable
    ocr_work_dir: str = str(ROOT / "data" / "ocr_jobs")


def get_settings() -> Settings:
    return Settings()
