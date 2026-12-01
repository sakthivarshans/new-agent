"""Shared test helpers (also imported by tests/integration)."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Callable, Optional

import pymupdf

from app.schemas.ocr import OcrElement, OcrPage, OcrResult


def gtin13(base12: str) -> str:
    total = sum(int(d) * (3 if i % 2 else 1) for i, d in enumerate(base12))
    return base12 + str((10 - total % 10) % 10)


EAN_A, EAN_B, EAN_C = gtin13("501234567890"), gtin13("000123456789"), gtin13("500000000123")
HEADER = ["Product Description", "Case Size", "Midas Code", "EAN Barcode", "Prom WSP", "Std RSP"]
ROWS = [
    ["DOLMIO BOLOGNESE ORIG", "6", "PM219", EAN_A, "1.89", "2.50"],
    ["HEINZ BEANZ 415G", "12", "PM220", EAN_B, "0.99", "1.35"],       # EAN with leading zeros
    ["PRINGLES SOUR CREAM", "6", "PM221", EAN_C, "1.75", "2.20"],
    ["KELLOGGS CORN FLAKES", "10", "PM222", gtin13("501111111111"), "2.10", "2.99"],
]
COLS_X = [40, 230, 290, 360, 460, 520]


def make_pdf(path: Path, with_wrapped: bool = True) -> Path:
    """4 pages: (1) intro text + product table, (2) text only, (3) blank, (4) two small tables."""
    doc = pymupdf.open()
    p1 = doc.new_page(width=612, height=792)
    p1.insert_text((40, 50), "Spring promotion price list", fontsize=16)
    y = 100
    for x, h in zip(COLS_X, HEADER):
        p1.insert_text((x, y), h if len(h) < 14 else h.split(" ")[0], fontsize=10)
    # two-line header cells: second line for long names
    p1.insert_text((40, y + 11), "Description", fontsize=10)
    y = 135
    for i, row in enumerate(ROWS):
        for x, v in zip(COLS_X, row):
            p1.insert_text((x, y), v, fontsize=10)
        if with_wrapped and i == 0:
            p1.insert_text((40, y + 10), "500G JAR", fontsize=10)  # wrapped continuation of description
        y += 24
    p2 = doc.new_page(width=612, height=792)
    p2.insert_text((40, 80), "This page contains only a paragraph of plain text about terms and conditions.", fontsize=11)
    p2.insert_text((40, 100), "Prices are subject to change without notice.", fontsize=11)
    doc.new_page(width=612, height=792)  # blank
    p4 = doc.new_page(width=612, height=792)
    y = 80
    for r in [["Store", "Region", "Visits"], ["Leeds", "North", "120"], ["Hull", "North", "95"], ["Bath", "South", "77"]]:
        for x, v in zip([40, 200, 360], r):
            p4.insert_text((x, y), v, fontsize=10)
        y += 22
    y = 300
    for r in [["Item", "Qty", "Cost", "Notes"], ["Pen", "10", "5.00", "blue"], ["Ink", "2", "9.50", "black"], ["Pad", "4", "3.20", "A4"]]:
        for x, v in zip([40, 160, 260, 380], r):
            p4.insert_text((x, y), v, fontsize=10)
        y += 22
    doc.save(path)
    doc.close()
    return path


class TextLayerEngine:
    """TEST-ONLY stand-in for PaddleOCR: converts the PDF text layer to word-level OCR elements.
    It lets us test the whole pipeline (service, client, reconstruction, agents) without model weights.
    Real PaddleOCR is exercised by tests/integration/test_live_services.py."""
    name = "TextLayerStub"
    version = "test"
    layout_supported = False

    def __init__(self, pdf_path: Path, dpi: int = 200, conf: Optional[dict] = None, fail_pages: tuple = ()):
        self.pdf_path, self.dpi, self.conf, self.fail_pages = Path(pdf_path), dpi, conf or {}, set(fail_pages)
        self.calls = 0
        self.order: list[int] = []

    def load(self) -> None:
        doc = pymupdf.open(self.pdf_path)
        self.order = list(range(1, doc.page_count + 1))
        doc.close()

    def recognize(self, image_rgb):
        from ocr_service.schemas import OcrElement as SvcEl
        page_no = self.order[self.calls % len(self.order)]
        self.calls += 1
        if page_no in self.fail_pages:
            raise RuntimeError("simulated OCR crash")
        doc = pymupdf.open(self.pdf_path)
        words = doc[page_no - 1].get_text("words")
        doc.close()
        k = self.dpi / 72
        return [SvcEl(text=w[4], bbox=[w[0] * k, w[1] * k, w[2] * k, w[3] * k],
                      confidence=self.conf.get(w[4], 0.99)) for w in words]


def ocr_result_from_pdf(pdf_path: Path, document_id: str = "doc_x", dpi: int = 200, conf: Optional[dict] = None) -> OcrResult:
    eng = TextLayerEngine.__new__(TextLayerEngine)
    TextLayerEngine.__init__(eng, pdf_path, dpi, conf)
    eng.load()
    pages = []
    import numpy as np
    for _ in eng.order:
        els = eng.recognize(np.zeros((10, 10, 3), dtype=np.uint8))
        pages.append(OcrPage(page_number=len(pages) + 1, width=1700, height=2200, render_dpi=dpi,
                             elements=[OcrElement(text=e.text, bbox=e.bbox, confidence=e.confidence) for e in els],
                             mean_confidence=0.99 if els else None))
    return OcrResult(document_id=document_id, engine="TextLayerStub", engine_version="test", pages=pages)


class FakeOcr:
    """OcrClient replacement returning a prepared result (no HTTP)."""
    def __init__(self, result: Optional[OcrResult] = None, error: Optional[Exception] = None):
        self.result, self.error, self.calls = result, error, []

    async def health(self):
        if self.error:
            raise self.error
        return {"status": "ok", "model_loaded": True, "engine": "FakeOCR", "engine_version": "0"}

    async def extract(self, pdf_path, document_id, pages="all", dpi=None, on_progress=None):
        self.calls.append({"pages": pages, "dpi": dpi})
        if self.error:
            raise self.error
        if on_progress:
            await on_progress(0, len(self.result.pages))
            await on_progress(len(self.result.pages), len(self.result.pages))
        return self.result


def tool_call(name: str, args: dict, call_id: str) -> dict:
    return {"role": "assistant", "content": "", "tool_calls": [
        {"id": call_id, "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}]}


class ScriptedLlm:
    """TEST-ONLY brain: follows the standard workflow by looking at the message history, so the
    LangGraph loop, tool execution and state transitions can be tested without network access.
    Also answers the extraction agent's column-labelling calls (tools=None)."""
    configured = True

    def __init__(self, policy: Optional[Callable] = None):
        self.policy = policy
        self.calls: list[dict] = []

    async def check_tool_support(self):
        return {"model_found": True, "supports_tools": True}

    async def chat(self, messages, tools=None, **kw):
        self.calls.append({"tools": bool(tools), "n": len(messages)})
        if not tools:  # schema inference sub-call
            user = json.loads(messages[-1]["content"])
            rows = user["first_rows"]
            n = 0
            while n < min(3, len(rows) - 1) and all(not any(ch.isdigit() for ch in c) for c in rows[n]):
                n += 1  # leading rows without digits are header lines
            n = max(n, 1)
            cols = [" ".join(r[i] for r in rows[:n] if r[i]).strip() for i in range(len(rows[0]))]
            return {"role": "assistant", "content": json.dumps({
                "is_data_table": True, "header_row_count": n, "columns": cols, "relevant": True, "notes": ""})}
        if self.policy:
            return self.policy(messages)
        return default_policy(messages)


def default_policy(messages: list[dict]) -> dict:
    last = messages[-1]
    if last["role"] == "user":
        doc = re.findall(r"doc_[0-9a-f]{12}", messages[0]["content"])
        if not doc:
            return {"role": "assistant", "content": "Please attach a PDF first."}
        return tool_call("extract_pdf_content", {"document_id": doc[-1], "instructions": last["content"][:100]}, "call_1")
    if last["role"] == "tool":
        data = json.loads(last["content"])
        if not data.get("ok", True):
            return {"role": "assistant", "content": f"That failed: {data['error']}"}
        if "validated_ok" in data:
            return tool_call("generate_csv", {"extraction_id": data["extraction_id"]}, "call_3")
        if "files" in data:
            return {"role": "assistant", "content": f"Done. Exported {data['records_exported']} records; "
                                                    f"{data['records_needing_review']} need review."}
        if "total_records" in data and "extraction_id" in data:
            return tool_call("validate_extracted_records", {"extraction_id": data["extraction_id"]}, "call_2")
    return {"role": "assistant", "content": "Okay."}
