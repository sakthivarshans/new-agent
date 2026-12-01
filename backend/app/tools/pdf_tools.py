"""The Brain's tools. Each one runs a REAL specialised agent / service; results are kept compact
so the LLM never receives full OCR text or the whole table."""
from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field

from ..agents.csv_generation_agent import CsvGenerationAgent
from ..agents.pdf_extraction_agent import PdfExtractionAgent
from ..agents.validation_agent import ValidationAgent
from ..services.csv_errors import KnownToolError
from ..services.pdf_inspector import inspect_pdf
from .registry import ToolContext, ToolRegistry, ToolSpec


# ----------------------------------------------------------------------------- argument models
class NoArgs(BaseModel):
    pass


class InspectArgs(BaseModel):
    document_id: str = Field(description="Document id, e.g. doc_ab12cd34ef56")


class ExtractArgs(BaseModel):
    document_id: str = Field(description="Document id of an uploaded PDF in this conversation")
    instructions: str = Field("", description="The user's goal in their own words (used to judge table relevance)")
    page_range: str = Field("all", description="'all' or e.g. '1-3,7'")
    dpi: Optional[int] = Field(None, ge=100, le=400, description="OCR render DPI. Default 200; use 300 for a retry.")


class ExtractionIdArgs(BaseModel):
    extraction_id: str = Field(description="Id returned by extract_pdf_content, e.g. ex_ab12cd34ef56")


class CsvArgs(BaseModel):
    extraction_id: str
    mode: Literal["combined", "per_table"] = Field("combined", description="one CSV for all tables, or one CSV per table")
    filename: Optional[str] = Field(None, description="Base file name without extension")
    columns: Optional[list[str]] = Field(None, description="Subset of data columns to export (exact names)")
    table_ids: Optional[list[str]] = Field(None, description="Only these tables (default: all relevant tables)")
    include_metadata: bool = Field(True, description="Include source_table, page, verified_by, repaired, needs_review, review_reason")
    source: Literal["auto", "tables", "text_lines"] = Field("auto", description="'text_lines' exports plain page text lines")


class TextArgs(BaseModel):
    extraction_id: str
    pages: Optional[list[int]] = Field(None, description="Page numbers; default all")
    max_chars: int = Field(6000, ge=500, le=20000)


# ----------------------------------------------------------------------------- helpers
def _load(ctx: ToolContext, extraction_id: str):
    ext = ctx.storage.load_extraction(ctx.conversation_id, extraction_id)
    if ext is None:
        raise KnownToolError(f"Extraction '{extraction_id}' not found in this conversation.", "not_found")
    return ext


def _doc_dict(d: dict) -> dict:
    return {"document_id": d["id"], "name": d["name"], "pages": d.get("pages"), "size_bytes": d.get("size")}


# ----------------------------------------------------------------------------- handlers
async def list_documents(ctx: ToolContext, _: NoArgs) -> dict:
    conv = ctx.storage.get_conversation(ctx.conversation_id)
    return {"documents": [_doc_dict(d) for d in (conv or {}).get("documents", [])]}


async def inspect_document(ctx: ToolContext, a: InspectArgs) -> dict:
    doc = ctx.storage.get_document(ctx.conversation_id, a.document_id)
    if not doc:
        raise KnownToolError(f"Document '{a.document_id}' does not exist in this conversation.", "not_found")
    info = inspect_pdf(ctx.storage.document_path(ctx.conversation_id, a.document_id), ctx.settings.max_pdf_pages)
    ctx.patch.update({"document_id": a.document_id, "total_pages": info.page_count})
    return {"document": _doc_dict(doc), **info.to_dict()}


async def extract_pdf_content(ctx: ToolContext, a: ExtractArgs) -> dict:
    agent = PdfExtractionAgent(ctx.settings, ctx.storage, ctx.ocr, ctx.llm)
    ctx.patch.update({"current_agent": "pdf_extraction_agent", "task_type": "pdf_extraction"})
    ext = await agent.run(ctx.conversation_id, a.document_id, a.instructions, a.page_range, a.dpi, ctx.emit)
    ctx.patch.update({
        "document_id": a.document_id, "document_path": str(ctx.storage.document_path(ctx.conversation_id, a.document_id)),
        "extraction_id": ext.extraction_id, "total_pages": ext.total_pages, "processed_pages": ext.processed_pages,
        "extracted_records": [r.model_dump() for r in ext.records], "validation_results": None, "output_file": None})
    first = next((t for t in ext.tables), None)
    sample = [r.values for r in ext.records if first and r.table_id == first.table_id][:3]
    return {
        "extraction_id": ext.extraction_id, "document": ext.document_name, "ocr_engine": ext.ocr_engine, "ocr_dpi": ext.ocr_dpi,
        "total_pages": ext.total_pages, "pages_processed": ext.processed_pages,
        "pages_without_tables": [p.page_number for p in ext.pages if p.status == "processed" and not p.table_ids],
        "skipped_or_failed_pages": [{"page": p.page_number, "status": p.status, "reason": p.reason}
                                    for p in ext.pages if p.status != "processed"][:40],
        "tables": [{"table_id": t.table_id, "page": t.page, "columns": t.columns, "records": t.record_count,
                    "header": t.header_source, "relevant": t.relevant} for t in ext.tables[:40]],
        "total_tables": len(ext.tables), "total_records": len(ext.records),
        "text_characters": sum(len(p.text) for p in ext.pages), "sample_rows_first_table": sample,
        "errors": ext.errors, "next_step": "Call validate_extracted_records with this extraction_id.",
    }


async def validate_extracted_records(ctx: ToolContext, a: ExtractionIdArgs) -> dict:
    ext = _load(ctx, a.extraction_id)
    ctx.patch["current_agent"] = "validation_agent"
    rep = await ValidationAgent(ctx.settings).run(ext, ctx.emit)
    ctx.storage.save_extraction(ext)
    ctx.patch["validation_results"] = rep.model_dump()
    top = sorted(rep.reason_counts.items(), key=lambda kv: -kv[1])[:6]
    return {"extraction_id": ext.extraction_id, "total_records": rep.total_records, "validated_ok": rep.validated_ok,
            "needs_review": rep.needs_review, "top_review_reasons": [{"reason": k, "records": v} for k, v in top],
            "possible_duplicates": rep.duplicates, "retry_suggested": rep.retry_suggested, "retry_hint": rep.retry_hint,
            "tables": [{"table_id": t["table_id"], "records": t["records"], "needs_review": t["needs_review"],
                        "column_kinds": {c["name"]: c["kind"] for c in t["columns"]}} for t in rep.tables[:40]],
            "next_step": "Call generate_csv (or retry extraction once at dpi=300 if retry_suggested)."}


async def generate_csv(ctx: ToolContext, a: CsvArgs) -> dict:
    ext = _load(ctx, a.extraction_id)
    if ext.validation is None:
        raise KnownToolError("Records have not been validated yet. Call validate_extracted_records first.", "not_validated")
    ctx.patch["current_agent"] = "csv_generation_agent"
    files = await CsvGenerationAgent(ctx.settings, ctx.storage).run(
        ext, ctx.emit, mode=a.mode, filename=a.filename, columns=a.columns, table_ids=a.table_ids,
        include_metadata=a.include_metadata, source=a.source)
    exported = sum(f.rows for f in files)
    review = ext.validation.needs_review if files[0].source == "tables" else None
    excluded = [t.table_id for t in ext.tables if not t.relevant and not a.table_ids]
    ctx.patch["output_file"] = {"file_ids": [f.file_id for f in files], "filenames": [f.filename for f in files]}
    ctx.patch["execution_status"] = "csv_generated"
    return {"files": [{"file_id": f.file_id, "filename": f.filename, "rows": f.rows, "columns": f.columns} for f in files],
            "records_exported": exported, "records_needing_review": review, "source": files[0].source,
            "excluded_irrelevant_tables": excluded,
            "note": "The UI shows the download button, CSV preview and extracted content; do not repeat them."}


async def get_extraction_status(ctx: ToolContext, a: ExtractionIdArgs) -> dict:
    ext = _load(ctx, a.extraction_id)
    return {"extraction_id": ext.extraction_id, "status": ext.status, "document": ext.document_name,
            "pages_processed": ext.processed_pages, "total_pages": ext.total_pages, "tables": len(ext.tables),
            "records": len(ext.records), "validated": ext.validation is not None,
            "csv_files": [{"file_id": o.file_id, "filename": o.filename, "rows": o.rows} for o in ext.outputs],
            "errors": ext.errors}


async def get_document_text(ctx: ToolContext, a: TextArgs) -> dict:
    ext = _load(ctx, a.extraction_id)
    want = set(a.pages) if a.pages else None
    parts, used = [], 0
    for p in ext.pages:
        if p.status != "processed" or (want and p.page_number not in want):
            continue
        chunk = f"--- page {p.page_number} ---\n{p.text}\n"
        if used + len(chunk) > a.max_chars:
            parts.append(chunk[: max(0, a.max_chars - used)] + "\n[truncated]")
            break
        parts.append(chunk)
        used += len(chunk)
    return {"extraction_id": ext.extraction_id, "text": "".join(parts), "truncated": used >= a.max_chars}


def build_registry() -> ToolRegistry:
    r = ToolRegistry()
    r.register(ToolSpec("list_documents", "List the PDF documents uploaded in this conversation.", NoArgs, list_documents,
                        "Brain Agent", "Checking uploaded documents"))
    r.register(ToolSpec("inspect_document", "Get page count, size and whether the PDF is digital or scanned. Optional before extraction.",
                        InspectArgs, inspect_document, "PDF Extraction Agent", "Inspecting the PDF"))
    r.register(ToolSpec("extract_pdf_content",
                        "Invoke the PDF Extraction Agent: runs PaddleOCR on the PDF pages, rebuilds every table and text line from "
                        "OCR positions (any PDF layout; structure is auto-detected) and stores the result. Returns an extraction_id "
                        "and a compact summary.", ExtractArgs, extract_pdf_content, "PDF Extraction Agent",
                        "Invoking PDF Extraction Agent"))
    r.register(ToolSpec("validate_extracted_records",
                        "Invoke the Validation Agent on an extraction: checks missing values, barcodes, formats, OCR confidence, "
                        "duplicates and flags records for human review. Required before generate_csv.",
                        ExtractionIdArgs, validate_extracted_records, "Validation Agent", "Invoking Validation Agent"))
    r.register(ToolSpec("generate_csv", "Invoke the CSV Generation Agent: writes the validated records to a real CSV file for download.",
                        CsvArgs, generate_csv, "CSV Generation Agent", "Invoking CSV Generation Agent"))
    r.register(ToolSpec("get_extraction_status", "Status and counts of an earlier extraction (progress, validation, CSV files).",
                        ExtractionIdArgs, get_extraction_status, "Brain Agent", "Checking extraction status"))
    r.register(ToolSpec("get_document_text", "Read (a limited amount of) the extracted page text, only when you need it to answer a "
                        "question about the content. The UI already shows the content to the user.",
                        TextArgs, get_document_text, "Brain Agent", "Reading extracted content"))
    return r
