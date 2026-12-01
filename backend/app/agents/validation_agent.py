"""Validation Agent: deterministic quality control of extracted records.

It never edits cell values and never invents data. It only ANNOTATES records
(needs_review / review_reasons / verified_by) and produces a summary.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from typing import Optional

from ..config import Settings
from ..schemas.extraction import Extraction, Record, ValidationReport
from ..utils.events import Emit, step

AGENT = "Validation Agent"

_BARCODE_HDR = re.compile(r"\b(ean|gtin|upc|barcode|bar code)\b", re.I)
_BARCODE_VAL = re.compile(r"^\d[\d ]{6,16}\d$")
_PERCENT = re.compile(r"^-?\d+(\.\d+)?\s*%$")
_CURRENCY = re.compile(r"^[£$€]?\s*-?\d[\d,]*(\.\d+)?$")
_PERCENT_HDR = re.compile(r"%|\b(por|margin)\b", re.I)
_CURRENCY_HDR = re.compile(r"price|wsp|rsp|cost|amount|total|value|[£$€]", re.I)
_CODE_HDR = re.compile(r"\b(code|sku|ref|reference|id)\b", re.I)


def _frac(values: list[str], rx: re.Pattern) -> float:
    return sum(1 for v in values if rx.match(v.strip())) / len(values) if values else 0.0


def column_kind(name: str, values: list[str]) -> str:
    ne = [v for v in values if v.strip()]
    if _BARCODE_HDR.search(name) or (len(ne) >= 3 and _frac(ne, _BARCODE_VAL) >= 0.7):
        return "barcode"
    if _PERCENT_HDR.search(name) or (len(ne) >= 3 and _frac(ne, _PERCENT) >= 0.7):
        return "percent"
    if _CURRENCY_HDR.search(name) or (len(ne) >= 3 and _frac(ne, _CURRENCY) >= 0.7):
        return "currency"
    if _CODE_HDR.search(name):
        return "code"
    return "text"


def gtin_checksum_ok(digits: str) -> bool:
    if not digits.isdigit() or len(digits) not in (8, 12, 13, 14):
        return False
    body, check = digits[:-1], int(digits[-1])
    total = sum(int(d) * (3 if i % 2 == 0 else 1) for i, d in enumerate(reversed(body)))
    return (10 - total % 10) % 10 == check


def shape(v: str) -> str:
    return re.sub(r"[A-Za-z]", "A", re.sub(r"\d", "9", v.strip()))


class ValidationAgent:
    def __init__(self, settings: Settings):
        self.s = settings

    async def run(self, ext: Extraction, emit: Optional[Emit] = None) -> ValidationReport:
        await step(emit, "validate", AGENT, "Validating extracted records")
        report = self.validate(ext)
        await step(emit, "validate", AGENT,
                   f"Validation finished: {report.validated_ok} clean, {report.needs_review} need review", "done")
        return report

    def validate(self, ext: Extraction) -> ValidationReport:
        thr = self.s.low_confidence_threshold
        rules = self.s.validation_rule_map
        processed = {p.page_number for p in ext.pages if p.status == "processed"}
        by_table: dict[str, list[Record]] = defaultdict(list)
        for r in ext.records:
            by_table[r.table_id].append(r)
        reason_counter: Counter = Counter()
        table_reports, duplicates, sparse_total = [], 0, 0

        for table in ext.tables:
            recs = by_table.get(table.table_id, [])
            cols = table.columns
            kinds, fills = {}, {}
            for c in cols:
                vals = [r.values.get(c, "") for r in recs]
                kinds[c] = column_kind(c, vals)
                fills[c] = (sum(1 for v in vals if v.strip()) / len(vals)) if vals else 0.0
            dominant: dict[str, Optional[str]] = {}
            for c in cols:
                if kinds[c] == "code":
                    shapes = Counter(shape(r.values[c]) for r in recs if r.values.get(c, "").strip())
                    top, cnt = shapes.most_common(1)[0] if shapes else (None, 0)
                    dominant[c] = top if shapes and cnt / sum(shapes.values()) >= 0.7 and sum(shapes.values()) >= 3 else None
            seen: dict[tuple, str] = {}
            for r in recs:
                reasons: list[str] = []
                populated = [c for c in cols if r.values.get(c, "").strip()]
                low = [(c, r.cell_meta[c].confidence) for c in populated if c in r.cell_meta and r.cell_meta[c].confidence < thr]
                if low:
                    reasons.append("low OCR confidence: " + ", ".join(f"{c} ({v:.2f})" for c, v in low[:3]))
                for c in cols:
                    v = r.values.get(c, "")
                    k = kinds[c]
                    if not v.strip():
                        if len(recs) >= 3 and fills[c] >= 0.8:
                            reasons.append(f"missing value: {c}")
                        continue
                    if k == "barcode":
                        d = v.replace(" ", "")
                        if not d.isdigit():
                            reasons.append(f"barcode not numeric: {c}")
                        elif len(d) not in (8, 12, 13, 14):
                            reasons.append(f"unexpected barcode length ({len(d)}): {c}")
                        elif not gtin_checksum_ok(d):
                            reasons.append(f"barcode checksum failed (possible OCR error): {c}")
                    elif k == "percent" and not _PERCENT.match(v.strip()):
                        reasons.append(f"unexpected percentage format: {c}")
                    elif k == "currency" and not _CURRENCY.match(v.strip()):
                        reasons.append(f"unexpected price format: {c}")
                    elif k == "code":
                        dom = dominant.get(c)
                        if dom and shape(v) != dom:
                            reasons.append(f"code format differs from column pattern: {c}")
                    for key, rx in rules.items():
                        if key in c.lower() and not re.fullmatch(rx, v.strip()):
                            reasons.append(f"does not match configured format: {c}")
                if len(populated) == 1 and len(cols) >= 3:
                    reasons.append("row has only one populated cell (possible mis-split or wrapped text)")
                    sparse_total += 1
                if r.page not in processed:
                    reasons.append("page reference invalid")
                key = tuple(r.values.get(c, "") for c in cols)
                if any(key):
                    if key in seen:
                        reasons.append(f"possible duplicate of {seen[key]} (kept, not removed)")
                        duplicates += 1
                    else:
                        seen[key] = r.record_id
                r.needs_review = bool(reasons)
                r.review_reasons = reasons
                r.verified_by = "validation_agent"
                for reason in reasons:
                    reason_counter[reason.split(":")[0].split(" (")[0]] += 1
            table_reports.append({"table_id": table.table_id, "page": table.page, "records": len(recs),
                                  "needs_review": sum(1 for r in recs if r.needs_review),
                                  "columns": [{"name": c, "kind": kinds[c], "fill_rate": round(fills[c], 2)} for c in cols]})

        total = len(ext.records)
        review = sum(1 for r in ext.records if r.needs_review)
        low_conf = sum(1 for r in ext.records if any(x.startswith("low OCR confidence") for x in r.review_reasons))
        retry, hint = False, ""
        if ext.ocr_dpi < 300:
            if total == 0 and ext.processed_pages > 0:
                retry, hint = True, "No tables were reconstructed; re-running OCR at dpi=300 may help if the PDF has tables."
            elif total and low_conf / total > 0.4:
                retry, hint = True, "Many cells have low OCR confidence; re-running at dpi=300 may improve accuracy."
            elif total and sparse_total / total > 0.3:
                retry, hint = True, "Many rows have a single populated cell; re-running at dpi=300 may improve row/column separation."
        report = ValidationReport(total_records=total, validated_ok=total - review, needs_review=review,
                                  reason_counts=dict(reason_counter), tables=table_reports, duplicates=duplicates,
                                  retry_suggested=retry, retry_hint=hint, low_confidence_threshold=thr)
        ext.validation = report
        return report
