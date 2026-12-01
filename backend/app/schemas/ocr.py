"""Backend-side mirror of the OCR service response contract."""
from __future__ import annotations

from typing import Optional
from pydantic import BaseModel, Field


class OcrElement(BaseModel):
    text: str
    bbox: list[float] = Field(min_length=4, max_length=4)
    polygon: Optional[list[list[float]]] = None
    confidence: float = 0.0


class OcrPage(BaseModel):
    page_number: int
    width: int = 0
    height: int = 0
    render_dpi: int = 0
    elements: list[OcrElement] = []
    tables: list[dict] = []
    mean_confidence: Optional[float] = None
    error: Optional[str] = None


class OcrResult(BaseModel):
    document_id: str
    engine: str = "PaddleOCR"
    engine_version: str = ""
    layout_supported: bool = False
    pages: list[OcrPage] = []
    failed_pages: list[int] = []
