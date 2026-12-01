"""Inspect an uploaded PDF with PyMuPDF (page count, encryption, text-layer presence)."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import pymupdf as fitz


class PdfError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass
class PdfInfo:
    page_count: int
    size_bytes: int
    title: str = ""
    pages_with_text_layer: list[int] = field(default_factory=list)
    scanned_pages: list[int] = field(default_factory=list)  # no embedded text -> likely scanned

    def to_dict(self) -> dict:
        kind = ("digital" if not self.scanned_pages else
                "scanned" if not self.pages_with_text_layer else "mixed")
        return {"page_count": self.page_count, "size_bytes": self.size_bytes, "title": self.title,
                "document_kind": kind, "pages_with_text_layer": len(self.pages_with_text_layer),
                "pages_without_text_layer": len(self.scanned_pages)}


def inspect_pdf(path: str | Path, max_pages: int | None = None) -> PdfInfo:
    path = Path(path)
    if not path.exists():
        raise PdfError("not_found", "The PDF file was not found.")
    with open(path, "rb") as f:
        if b"%PDF" not in f.read(1024):
            raise PdfError("invalid_pdf", "This file is not a valid PDF.")
    try:
        doc = fitz.open(path)
    except Exception as exc:
        raise PdfError("invalid_pdf", f"The PDF is corrupted or unreadable: {exc}") from exc
    try:
        if doc.needs_pass:
            raise PdfError("password_protected", "The PDF is password protected. Remove the password and upload it again.")
        if doc.page_count == 0:
            raise PdfError("invalid_pdf", "The PDF has no pages.")
        if max_pages and doc.page_count > max_pages:
            raise PdfError("too_many_pages", f"The PDF has {doc.page_count} pages; the limit is {max_pages}.")
        text_pages, scanned = [], []
        for i in range(doc.page_count):
            try:
                n = len(doc[i].get_text("text").strip())
            except Exception:
                n = 0
            (text_pages if n > 20 else scanned).append(i + 1)
        return PdfInfo(page_count=doc.page_count, size_bytes=path.stat().st_size,
                       title=(doc.metadata or {}).get("title") or "",
                       pages_with_text_layer=text_pages, scanned_pages=scanned)
    finally:
        doc.close()


def parse_page_range(spec: str | None, page_count: int) -> list[int]:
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
            raise PdfError("bad_page_range", f"Invalid page range '{part}'.") from exc
    valid = sorted(p for p in pages if 1 <= p <= page_count)
    if not valid:
        raise PdfError("bad_page_range", f"Page range '{spec}' has no pages inside 1-{page_count}.")
    return valid


def compress_ranges(pages: list[int]) -> str:
    if not pages:
        return ""
    pages = sorted(pages)
    out, start, prev = [], pages[0], pages[0]
    for p in pages[1:]:
        if p == prev + 1:
            prev = p
            continue
        out.append(f"{start}-{prev}" if start != prev else str(start))
        start = prev = p
    out.append(f"{start}-{prev}" if start != prev else str(start))
    return ",".join(out)
