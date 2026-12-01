"""CSV Generation Agent: writes real UTF-8 CSV files (csv module, every cell kept as a string)."""
from __future__ import annotations

import csv
import re
from pathlib import Path
from typing import Optional

from ..config import Settings
from ..schemas.extraction import Extraction, OutputFile, Record, now_iso
from ..services.storage import Storage, new_id
from ..utils.events import Emit, step

AGENT = "CSV Generation Agent"
META = ["source_table", "page", "verified_by", "repaired", "needs_review", "review_reason"]


class CsvError(Exception):
    pass


def _safe_stem(name: str) -> str:
    stem = re.sub(r"\.pdf$", "", name or "extraction", flags=re.I)
    return re.sub(r"[^A-Za-z0-9._-]+", "_", stem).strip("._") [:60] or "extraction"


def _meta_values(r: Record) -> list[str]:
    return [r.table_id, str(r.page), r.verified_by or "", "Yes" if r.repaired else "No",
            "Yes" if r.needs_review else "No", "; ".join(r.review_reasons)]


class CsvGenerationAgent:
    def __init__(self, settings: Settings, storage: Storage):
        self.s, self.storage = settings, storage

    async def run(self, ext: Extraction, emit: Optional[Emit] = None, **kw) -> list[OutputFile]:
        await step(emit, "csv", AGENT, "Generating CSV file")
        files = self.generate(ext, **kw)
        await step(emit, "csv", AGENT, f"CSV ready: {', '.join(f.filename for f in files)}", "done")
        return files

    def generate(self, ext: Extraction, mode: str = "combined", filename: Optional[str] = None,
                 columns: Optional[list[str]] = None, table_ids: Optional[list[str]] = None,
                 include_metadata: bool = True, source: str = "auto") -> list[OutputFile]:
        if mode not in ("combined", "per_table"):
            raise CsvError("mode must be 'combined' or 'per_table'")
        relevant = {t.table_id for t in ext.tables if t.relevant}
        wanted = set(table_ids) if table_ids else relevant
        unknown = wanted - {t.table_id for t in ext.tables}
        if unknown:
            raise CsvError(f"Unknown table_ids: {sorted(unknown)}")
        records = [r for r in ext.records if r.table_id in wanted]
        if source == "auto":
            source = "tables" if records else "text_lines"
        out_dir = self.storage.output_dir(ext.conversation_id)
        stem = _safe_stem(filename or ext.document_name)
        tag = ext.extraction_id[-6:]
        files: list[OutputFile] = []

        if source == "text_lines":
            rows = []
            for p in ext.pages:
                for ln in p.lines:
                    review = ln.confidence < self.s.low_confidence_threshold
                    rows.append([str(p.page_number), str(ln.line_no), ln.text, "text", "validation_agent" if ext.validation else "",
                                 "No", "Yes" if review else "No", f"low OCR confidence ({ln.confidence:.2f})" if review else ""])
            if not rows:
                raise CsvError("No tables or text were extracted, so there is nothing to export.")
            cols = ["page", "line_number", "text"] + META[0:1] + META[2:]
            files.append(self._write(out_dir / f"{stem}_{tag}_text.csv", cols, rows, "combined", "text_lines"))
        elif mode == "combined":
            if not records:
                raise CsvError("The selected tables contain no records.")
            all_cols: list[str] = []
            for t in ext.tables:
                if t.table_id in wanted:
                    all_cols += [c for c in t.columns if c not in all_cols]
            data_cols = self._pick_columns(all_cols, columns)
            rows = [[r.values.get(c, "") for c in data_cols] + (_meta_values(r) if include_metadata else []) for r in records]
            files.append(self._write(out_dir / f"{stem}_{tag}.csv", data_cols + (META if include_metadata else []), rows, mode, "tables"))
        else:
            for t in ext.tables:
                if t.table_id not in wanted:
                    continue
                recs = [r for r in records if r.table_id == t.table_id]
                if not recs:
                    continue
                data_cols = self._pick_columns(t.columns, columns, strict=False)
                rows = [[r.values.get(c, "") for c in data_cols] + (_meta_values(r) if include_metadata else []) for r in recs]
                files.append(self._write(out_dir / f"{stem}_{tag}_{t.table_id}.csv",
                                         data_cols + (META if include_metadata else []), rows, mode, "tables"))
            if not files:
                raise CsvError("The selected tables contain no records.")
        ext.outputs.extend(files)
        self.storage.save_extraction(ext)
        return files

    @staticmethod
    def _pick_columns(available: list[str], requested: Optional[list[str]], strict: bool = True) -> list[str]:
        if not requested:
            return available
        missing = [c for c in requested if c not in available]
        if missing and strict:
            raise CsvError(f"Unknown columns {missing}. Available columns: {available}")
        return [c for c in requested if c in available] or available

    def _write(self, path: Path, cols: list[str], rows: list[list[str]], mode: str, source: str) -> OutputFile:
        try:
            # utf-8-sig: BOM makes Microsoft Excel read UTF-8 correctly. Still a plain, valid CSV.
            with open(path, "w", newline="", encoding="utf-8-sig") as fh:
                w = csv.writer(fh, quoting=csv.QUOTE_MINIMAL)
                w.writerow(cols)
                w.writerows(rows)
        except OSError as exc:
            raise CsvError(f"Could not write the CSV file: {exc}") from exc
        return OutputFile(file_id=new_id("f"), filename=path.name, path=str(path), rows=len(rows), columns=cols,
                          mode=mode, source=source, created_at=now_iso())


def read_preview(path: str | Path, limit: int = 25) -> dict:
    with open(path, newline="", encoding="utf-8-sig") as fh:
        reader = csv.reader(fh)
        header = next(reader, [])
        rows, total = [], 0
        for row in reader:
            total += 1
            if len(rows) < limit:
                rows.append(row)
    return {"columns": header, "rows": rows, "total_rows": total}
