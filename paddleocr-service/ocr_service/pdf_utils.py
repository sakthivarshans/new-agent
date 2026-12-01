"""PDF validation, page-range parsing and page rendering (PyMuPDF)."""
from __future__ import annotations

import pymupdf as fitz  # PyMuPDF
import numpy as np


class PdfProblem(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def open_pdf(path: str) -> fitz.Document:
    with open(path, "rb") as f:
        head = f.read(1024)
    if b"%PDF" not in head:
        raise PdfProblem("invalid_pdf", "The file is not a PDF document.")
    try:
        doc = fitz.open(path)
    except Exception as exc:
        raise PdfProblem("invalid_pdf", f"The PDF could not be opened: {exc}") from exc
    if doc.needs_pass:
        doc.close()
        raise PdfProblem("password_protected", "The PDF is password protected.")
    if doc.page_count == 0:
        doc.close()
        raise PdfProblem("invalid_pdf", "The PDF has no pages.")
    return doc


def parse_pages(spec: str | None, page_count: int) -> list[int]:
    """'all' | '1-3,5' -> sorted unique 1-based page numbers inside the document."""
    if not spec or spec.strip().lower() in {"all", "*"}:
        return list(range(1, page_count + 1))
    pages: set[int] = set()
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        try:
            if "-" in part:
                a, b = part.split("-", 1)
                lo, hi = sorted((int(a), int(b)))
                pages.update(range(lo, hi + 1))
            else:
                pages.add(int(part))
        except ValueError as exc:
            raise PdfProblem("bad_page_range", f"Invalid page range '{part}'.") from exc
    valid = sorted(p for p in pages if 1 <= p <= page_count)
    if not valid:
        raise PdfProblem("bad_page_range", f"Page range '{spec}' has no pages inside 1-{page_count}.")
    return valid


def render_page(doc: fitz.Document, page_number: int, dpi: int) -> np.ndarray:
    pix = doc[page_number - 1].get_pixmap(dpi=dpi, alpha=False)
    arr = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
    if pix.n == 1:
        arr = np.repeat(arr, 3, axis=2)
    return arr[:, :, :3]
