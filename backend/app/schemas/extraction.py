"""Structured extraction data shared by the agents (persisted as JSON per extraction)."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal, Optional
from pydantic import BaseModel, Field


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new_extraction_id() -> str:
    import uuid
    return f"ex_{uuid.uuid4().hex[:12]}"


class CellMeta(BaseModel):
    confidence: float = 0.0
    bbox: list[float] = []


class Record(BaseModel):
    record_id: str
    table_id: str  # also exported as `source_table`
    page: int
    row_index: int
    values: dict[str, str] = {}  # column -> ORIGINAL OCR text ("" if blank)
    cell_meta: dict[str, CellMeta] = {}
    confidence: Optional[float] = None  # min over populated cells
    repaired: bool = False  # e.g. wrapped text lines merged into one cell
    # --- filled by the Validation Agent ---
    needs_review: bool = False
    review_reasons: list[str] = []
    verified_by: str = ""


class Table(BaseModel):
    table_id: str
    page: int
    columns: list[str]
    header_rows: int = 0
    header_source: Literal["llm", "heuristic", "none"] = "heuristic"
    bbox: list[float] = []
    record_count: int = 0
    relevant: bool = True
    notes: str = ""


class TextLine(BaseModel):
    line_no: int
    text: str
    confidence: float = 0.0
    bbox: list[float] = []


class PageResult(BaseModel):
    page_number: int
    status: Literal["processed", "skipped", "error"] = "processed"
    reason: str = ""  # always filled for skipped/error and for "no table" notes
    text: str = ""  # reading-order text of the whole page
    lines: list[TextLine] = []  # lines that are NOT part of a detected table
    element_count: int = 0
    mean_confidence: Optional[float] = None
    table_ids: list[str] = []


class ColumnInfo(BaseModel):
    name: str
    kind: str = "text"
    fill_rate: float = 0.0


class ValidationReport(BaseModel):
    total_records: int = 0
    validated_ok: int = 0
    needs_review: int = 0
    reason_counts: dict[str, int] = {}
    tables: list[dict] = []
    duplicates: int = 0
    retry_suggested: bool = False
    retry_hint: str = ""
    low_confidence_threshold: float = 0.85


class OutputFile(BaseModel):
    file_id: str
    filename: str
    path: str
    rows: int
    columns: list[str]
    mode: str
    source: str = "tables"
    created_at: str = Field(default_factory=now_iso)


class Extraction(BaseModel):
    extraction_id: str
    conversation_id: str
    document_id: str
    document_name: str = ""
    instructions: str = ""
    status: Literal["running", "completed", "failed"] = "running"
    created_at: str = Field(default_factory=now_iso)
    ocr_engine: str = ""
    ocr_dpi: int = 0
    total_pages: int = 0
    requested_pages: list[int] = []
    processed_pages: int = 0
    pages: list[PageResult] = []
    tables: list[Table] = []
    records: list[Record] = []
    errors: list[str] = []
    validation: Optional[ValidationReport] = None
    outputs: list[OutputFile] = []
