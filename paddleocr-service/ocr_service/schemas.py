"""Request/response contracts of the OCR microservice."""
from __future__ import annotations

from typing import Literal, Optional
from pydantic import BaseModel, Field


class OcrElement(BaseModel):
    text: str
    bbox: list[float] = Field(min_length=4, max_length=4)  # [x0, y0, x1, y1] rendered-page pixels
    polygon: Optional[list[list[float]]] = None  # original 4-point polygon
    confidence: float = Field(ge=0.0, le=1.0)


class OcrTable(BaseModel):
    """Table structure reported by the OCR engine itself (only for pipelines that provide it,
    e.g. PP-StructureV3). Empty for plain PP-OCR."""
    bbox: Optional[list[float]] = None
    html: Optional[str] = None
    cells: list[OcrElement] = []


class OcrPage(BaseModel):
    page_number: int  # 1-based
    width: int
    height: int
    render_dpi: int
    elements: list[OcrElement] = []
    tables: list[OcrTable] = []
    mean_confidence: Optional[float] = None
    error: Optional[str] = None


class OcrResult(BaseModel):
    document_id: str
    engine: str
    engine_version: str
    layout_supported: bool = False
    pages: list[OcrPage]
    failed_pages: list[int] = []


JobState = Literal["queued", "running", "completed", "failed"]


class JobStatus(BaseModel):
    job_id: str
    document_id: str
    status: JobState
    total_pages: int
    processed_pages: int
    result: Optional[OcrResult] = None
    error: Optional[str] = None


class HealthResponse(BaseModel):
    status: Literal["ok", "loading", "error"]
    model_loaded: bool
    engine: str
    engine_version: str
    active_jobs: int
