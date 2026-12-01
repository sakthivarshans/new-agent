"""PDF Extraction Agent: specialised worker that turns a PDF into structured records.

It never loads an OCR model itself - it calls the PaddleOCR microservice over HTTP, then rebuilds
tables from the returned bounding boxes. An LLM (optional) is used ONLY to label columns / decide
which rows are headers; all cell values always come verbatim from OCR.
"""
from __future__ import annotations

import asyncio
import json
import re
from typing import Optional

from ..config import Settings
from ..schemas.extraction import Extraction, CellMeta, PageResult, Record, Table, TextLine, new_extraction_id
from ..schemas.ocr import OcrPage
from ..services.llm_client import LlmError, OpenRouterClient
from ..services.ocr_client import OcrClient
from ..services.pdf_inspector import PdfError, compress_ranges, inspect_pdf, parse_page_range
from ..services.storage import Storage
from ..services import table_reconstruction as tr
from ..utils.events import Emit, step

AGENT = "PDF Extraction Agent"

SCHEMA_SYSTEM = """You label the columns of a table that was reconstructed from OCR output.
Rules: NEVER change, correct or invent cell text. Only decide (a) whether this is a real data table,
(b) how many top rows are header rows, (c) a name for each column taken from the header text as printed
(join wrapped header lines with a space), (d) whether the table is relevant to the user's goal.
If there is no header row, header_row_count is 0 and column names are ignored.
Reply with ONLY a JSON object:
{"is_data_table": true|false, "header_row_count": 0-3, "columns": ["name per column, in order"], "relevant": true|false, "notes": "short"}"""


class PdfExtractionAgent:
    def __init__(self, settings: Settings, storage: Storage, ocr: OcrClient, llm: Optional[OpenRouterClient] = None):
        self.s, self.storage, self.ocr, self.llm = settings, storage, ocr, llm

    # ------------------------------------------------------------------ main entry
    async def run(self, conversation_id: str, document_id: str, instructions: str = "", page_range: str = "all",
                  dpi: Optional[int] = None, emit: Optional[Emit] = None) -> Extraction:
        doc = self.storage.get_document(conversation_id, document_id)
        if not doc:
            raise PdfError("not_found", f"Document '{document_id}' does not exist in this conversation.")
        path = self.storage.document_path(conversation_id, document_id)

        await step(emit, "inspect", AGENT, "Inspecting the PDF", tool="extract_pdf_content")
        info = inspect_pdf(path, self.s.max_pdf_pages)
        requested = parse_page_range(page_range, info.page_count)
        await step(emit, "inspect", AGENT, f"PDF inspected: {info.page_count} pages, {len(requested)} to process",
                   "done", detail=f"{len(info.pages_with_text_layer)} pages have a text layer, "
                                  f"{len(info.scanned_pages)} look scanned")

        ext = Extraction(extraction_id=new_extraction_id(), conversation_id=conversation_id, document_id=document_id,
                         document_name=doc.get("name", ""), instructions=instructions, total_pages=info.page_count,
                         requested_pages=requested, ocr_dpi=dpi or self.s.ocr_render_dpi)
        self.storage.save_extraction(ext)

        await step(emit, "ocr_connect", AGENT, "Connecting to the PaddleOCR service")
        health = await self.ocr.health()
        if not health.get("model_loaded"):
            from ..services.ocr_client import OcrUnavailable
            raise OcrUnavailable("The PaddleOCR service is running but its model is not loaded yet. Retry in a moment.")
        await step(emit, "ocr_connect", AGENT, "Connected to PaddleOCR", "done",
                   detail=f"{health.get('engine')} {health.get('engine_version')}")

        async def progress(done: int, total: int) -> None:
            await step(emit, "ocr", AGENT, f"Running OCR on PDF pages ({done}/{total})",
                       "running" if done < total else "done", progress=(done, total))

        await step(emit, "ocr", AGENT, "Running OCR on PDF pages", progress=(0, len(requested)))
        try:
            result = await self.ocr.extract(path, document_id, compress_ranges(requested), dpi, progress)
        except Exception as exc:
            ext.status, ext.errors = "failed", [str(exc)]
            self.storage.save_extraction(ext)
            await step(emit, "ocr", AGENT, "OCR failed", "error", detail=str(exc))
            raise
        ext.ocr_engine = f"{result.engine} {result.engine_version}".strip()
        await step(emit, "ocr", AGENT, f"OCR finished for {len(result.pages)} pages", "done")

        await step(emit, "tables", AGENT, "Reconstructing tables and records from text positions")
        by_page = {p.page_number: p for p in result.pages}
        pending: list[tuple[PageResult, tr.PageLayout, OcrPage]] = []
        for n in range(1, info.page_count + 1):
            if n not in requested:
                ext.pages.append(PageResult(page_number=n, status="skipped", reason="Outside the requested page range"))
                continue
            op = by_page.get(n)
            if op is None or op.error:
                reason = (op.error if op else "OCR returned no result for this page")
                ext.pages.append(PageResult(page_number=n, status="error", reason=f"OCR failed: {reason}"))
                ext.errors.append(f"Page {n}: OCR failed ({reason})")
                continue
            if not op.elements:
                ext.pages.append(PageResult(page_number=n, status="skipped",
                                            reason="No text detected (blank or image-only page)",
                                            mean_confidence=op.mean_confidence))
                continue
            layout = tr.layout_page(op.elements, n)
            pr = PageResult(page_number=n, status="processed", element_count=len(op.elements),
                            mean_confidence=op.mean_confidence, text=tr.page_text(layout))
            ext.pages.append(pr)
            pending.append((pr, layout, op))

        # schema inference for every candidate table (LLM-assisted, heuristic fallback)
        jobs = [(pr, layout, g) for pr, layout, _ in pending for g in layout.grids]
        sem = asyncio.Semaphore(4)

        async def infer(g: tr.Grid) -> dict:
            async with sem:
                return await self._infer_schema(g, instructions)

        schemas = await asyncio.gather(*(infer(g) for _, _, g in jobs)) if jobs else []
        schema_for = {(pr.page_number, g.index): s for (pr, _, g), s in zip(jobs, schemas)}

        for pr, layout, op in pending:
            rejected: set[int] = set()
            t_no = 0
            for g in layout.grids:
                sch = schema_for[(pr.page_number, g.index)]
                if not sch["is_data_table"]:
                    rejected.add(g.index)
                    continue
                t_no += 1
                table_id = f"p{pr.page_number}_t{t_no}"
                hdr = sch["header_rows"]
                cols = tr.column_names(g, hdr, sch.get("columns"))
                raw = tr.build_records(g, hdr, cols)
                table = Table(table_id=table_id, page=pr.page_number, columns=cols, header_rows=hdr,
                              header_source=sch["source"], bbox=[round(v, 1) for v in g.bbox],
                              record_count=len(raw), relevant=sch.get("relevant", True), notes=sch.get("notes", ""))
                ext.tables.append(table)
                pr.table_ids.append(table_id)
                for i, rr in enumerate(raw, 1):
                    vals = {c: rr.values.get(c, "") for c in cols}
                    ext.records.append(Record(
                        record_id=f"{table_id}_r{i}", table_id=table_id, page=pr.page_number, row_index=i,
                        values=vals,
                        cell_meta={c: CellMeta(confidence=round(rr.conf[c], 4), bbox=[round(v, 1) for v in rr.bbox[c]])
                                   for c in rr.conf},
                        confidence=round(min(rr.conf.values()), 4) if rr.conf else None, repaired=rr.repaired))
            # plain-text lines = rows that are not part of an accepted table
            ln = 0
            for row, role in zip(layout.rows, layout.roles):
                if role is None or role in rejected:
                    ln += 1
                    pr.lines.append(TextLine(line_no=ln, text="  ".join(c.text for c in row.cells),
                                             confidence=round(min(c.conf for c in row.cells), 4),
                                             bbox=[round(min(c.x0 for c in row.cells), 1), round(row.y0, 1),
                                                   round(max(c.x1 for c in row.cells), 1), round(row.y1, 1)]))
            if not pr.table_ids:
                pr.reason = "Text only: no tabular structure detected on this page"

        ext.processed_pages = sum(1 for p in ext.pages if p.status == "processed")
        ext.status = "completed"
        self.storage.save_extraction(ext)
        await step(emit, "tables", AGENT,
                   f"Reconstructed {len(ext.tables)} table(s) with {len(ext.records)} records", "done",
                   detail=f"{ext.processed_pages} pages processed")
        return ext

    # ------------------------------------------------------------------ schema inference
    async def _infer_schema(self, g: tr.Grid, instructions: str) -> dict:
        heur_hdr = tr.heuristic_header_rows(g)
        fallback = {"is_data_table": True, "header_rows": heur_hdr, "columns": None, "source": "heuristic" if heur_hdr else "none",
                    "relevant": True, "notes": ""}
        if self.llm is None or not self.llm.configured:
            return fallback
        preview = [[(grp.text if grp else "") for grp in row] for row in g.matrix[:7]]
        user = json.dumps({"user_goal": instructions or "extract everything", "column_count": len(g.bands),
                           "first_rows": preview, "total_rows": len(g.rows)}, ensure_ascii=False)
        try:
            msg = await self.llm.chat([{"role": "system", "content": SCHEMA_SYSTEM}, {"role": "user", "content": user}],
                                      temperature=0.0, max_tokens=600)
            parsed = parse_schema_reply(msg.get("content") or "", len(g.bands), len(g.rows))
        except (LlmError, Exception):
            return fallback
        if parsed is None:
            return fallback
        return {"is_data_table": parsed["is_data_table"], "header_rows": parsed["header_row_count"],
                "columns": parsed["columns"], "source": "llm" if parsed["header_row_count"] else "none",
                "relevant": parsed["relevant"], "notes": parsed["notes"]}


def parse_schema_reply(raw: str, n_cols: int, n_rows: int) -> Optional[dict]:
    raw = re.sub(r"^```(?:json)?|```$", "", raw.strip(), flags=re.M).strip()
    a, b = raw.find("{"), raw.rfind("}")
    if a < 0 or b < a:
        return None
    try:
        d = json.loads(raw[a:b + 1])
        cols = d.get("columns") or []
        hdr = int(d.get("header_row_count", 0))
    except Exception:
        return None
    if not isinstance(cols, list) or (hdr > 0 and len(cols) != n_cols):
        return None
    hdr = max(0, min(hdr, 3, n_rows - 1))
    return {"is_data_table": bool(d.get("is_data_table", True)), "header_row_count": hdr,
            "columns": [str(c) for c in cols], "relevant": bool(d.get("relevant", True)),
            "notes": str(d.get("notes", ""))[:200]}
