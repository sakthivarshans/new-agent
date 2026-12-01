"""Rebuild tables from OCR bounding boxes (no reliance on OCR reading order).

Pipeline per page:
  elements -> cells -> rows (vertical proximity) -> merge near-touching cells ->
  segment rows into table candidates (vertical gaps + column-structure changes) ->
  derive column bands from horizontal projection -> assign cells to bands.
Everything keeps the ORIGINAL OCR text; nothing is rewritten here.
"""
from __future__ import annotations

import statistics
from dataclasses import dataclass, field
from typing import Optional

from ..schemas.ocr import OcrElement


@dataclass
class Params:
    row_tol: float = 0.5  # cell joins a row when |dy| <= row_tol * min(height)
    merge_gap: float = 0.6  # merge horizontally adjacent cells closer than this * row height
    max_row_gap: float = 2.5  # vertical gap (x median height) that ends a table
    min_table_rows: int = 3  # rows with >=2 cells required
    min_fill: float = 0.4
    continuation_gap: float = 0.6  # wrapped-line gap (x row height) -> same record


@dataclass
class Cell:
    text: str
    conf: float
    x0: float
    y0: float
    x1: float
    y1: float

    @property
    def cx(self) -> float:
        return (self.x0 + self.x1) / 2

    @property
    def cy(self) -> float:
        return (self.y0 + self.y1) / 2

    @property
    def h(self) -> float:
        return max(self.y1 - self.y0, 1.0)


@dataclass
class Row:
    cells: list[Cell]

    @property
    def y0(self) -> float:
        return min(c.y0 for c in self.cells)

    @property
    def y1(self) -> float:
        return max(c.y1 for c in self.cells)

    @property
    def cy(self) -> float:
        return sum(c.cy for c in self.cells) / len(self.cells)

    @property
    def h(self) -> float:
        return statistics.median(c.h for c in self.cells)

    @property
    def text(self) -> str:
        return " ".join(c.text for c in self.cells)


@dataclass
class Group:  # text of one grid position (row x band)
    text: str
    conf: float
    bbox: list[float]


@dataclass
class Grid:
    page: int
    index: int
    rows: list[Row]
    bands: list[tuple[float, float]]
    matrix: list[list[Optional[Group]]]
    bbox: list[float] = field(default_factory=list)


@dataclass
class PageLayout:
    rows: list[Row]
    roles: list[Optional[int]]  # per row: grid index or None (plain text)
    grids: list[Grid]
    median_h: float


# ---------------------------------------------------------------------------- rows
def make_cells(elements: list[OcrElement]) -> list[Cell]:
    return [Cell(e.text.strip(), e.confidence, *e.bbox) for e in elements if e.text and e.text.strip()]


def group_rows(cells: list[Cell], p: Params) -> list[Row]:
    rows: list[list[Cell]] = []
    centers: list[float] = []
    heights: list[float] = []
    for c in sorted(cells, key=lambda c: c.cy):
        if rows and abs(c.cy - centers[-1]) <= p.row_tol * min(c.h, heights[-1]):
            rows[-1].append(c)
            centers[-1] = sum(x.cy for x in rows[-1]) / len(rows[-1])
            heights[-1] = statistics.median(x.h for x in rows[-1])
        else:
            rows.append([c])
            centers.append(c.cy)
            heights.append(c.h)
    out = []
    for r in rows:
        r.sort(key=lambda c: c.x0)
        out.append(Row(_merge_adjacent(r, p)))
    out.sort(key=lambda r: r.cy)
    return out


def _merge_adjacent(cells: list[Cell], p: Params) -> list[Cell]:
    if not cells:
        return cells
    h = statistics.median(c.h for c in cells)
    merged = [cells[0]]
    for c in cells[1:]:
        prev = merged[-1]
        if c.x0 - prev.x1 < p.merge_gap * h:
            merged[-1] = Cell(f"{prev.text} {c.text}", min(prev.conf, c.conf), min(prev.x0, c.x0),
                              min(prev.y0, c.y0), max(prev.x1, c.x1), max(prev.y1, c.y1))
        else:
            merged.append(c)
    return merged


# ---------------------------------------------------------------------------- structure
def _overlap(a: Cell, b: Cell) -> float:
    return max(0.0, min(a.x1, b.x1) - max(a.x0, b.x0))


def _frac(a: list[Cell], b: list[Cell]) -> float:
    hit = 0
    for ca in a:
        if any(_overlap(ca, cb) > 0.3 * min(ca.x1 - ca.x0, cb.x1 - cb.x0) for cb in b):
            hit += 1
    return hit / len(a)


def compat(r1: Row, r2: Row) -> float:
    if len(r1.cells) < 2 or len(r2.cells) < 2:
        return 1.0
    return max(_frac(r1.cells, r2.cells), _frac(r2.cells, r1.cells))


def _segments(rows: list[Row], med_h: float, p: Params) -> list[list[int]]:
    cand = [len(r.cells) >= 2 for r in rows]
    n = len(rows)
    segs: list[list[int]] = []
    i = 0
    while i < n:
        if not cand[i]:
            i += 1
            continue
        seg = [i]
        j = i + 1
        while j < n:
            if rows[j].y0 - rows[seg[-1]].y1 > p.max_row_gap * med_h:
                break
            if cand[j]:
                last_c = [k for k in seg if cand[k]]
                if (len(last_c) >= 2 and compat(rows[last_c[-1]], rows[j]) < 0.4
                        and compat(rows[last_c[-2]], rows[last_c[-1]]) >= 0.6
                        and j + 1 < n and cand[j + 1] and compat(rows[j], rows[j + 1]) >= 0.6):
                    break  # a different table starts at row j
                seg.append(j)
                j += 1
                continue
            # non-candidate row (wrapped text / sparse row): keep only if a candidate row follows soon
            nxt = next((k for k in (j + 1, j + 2) if k < n and cand[k]
                        and rows[k].y0 - rows[k - 1].y1 <= p.max_row_gap * med_h), None)
            if nxt is None:
                break
            seg.extend(range(j, nxt))
            j = nxt
        segs.append(seg)
        i = seg[-1] + 1
    return segs


def _bands(cell_rows: list[Row], med_h: float) -> list[tuple[float, float]]:
    ivs = sorted((c.x0, c.x1) for r in cell_rows for c in r.cells)
    tol = 0.3 * med_h
    bands: list[list[float]] = []
    for x0, x1 in ivs:
        if bands and x0 <= bands[-1][1] + tol:
            bands[-1][1] = max(bands[-1][1], x1)
        else:
            bands.append([x0, x1])
    return [(a, b) for a, b in bands]


def _assign(cell: Cell, bands: list[tuple[float, float]]) -> int:
    best, best_ov = -1, 0.0
    for i, (a, b) in enumerate(bands):
        ov = max(0.0, min(cell.x1, b) - max(cell.x0, a))
        if ov > best_ov:
            best, best_ov = i, ov
    if best >= 0:
        return best
    return min(range(len(bands)), key=lambda i: abs(cell.cx - (bands[i][0] + bands[i][1]) / 2))


def _build_grid(page: int, index: int, rows: list[Row], med_h: float, p: Params) -> Optional[Grid]:
    cand_rows = [r for r in rows if len(r.cells) >= 2]
    if len(cand_rows) < p.min_table_rows:
        return None
    basis = cand_rows[1:] if len(cand_rows) >= 4 else cand_rows  # header cells may span columns
    bands = _bands(basis, med_h)
    if len(bands) < 2:
        return None
    matrix: list[list[Optional[Group]]] = []
    for r in rows:
        slots: list[list[Cell]] = [[] for _ in bands]
        for c in r.cells:
            slots[_assign(c, bands)].append(c)
        matrix.append([
            Group(" ".join(c.text for c in s), min(c.conf for c in s),
                  [min(c.x0 for c in s), min(c.y0 for c in s), max(c.x1 for c in s), max(c.y1 for c in s)]) if s else None
            for s in slots])
    fill = sum(sum(1 for g in matrix[k] if g) / len(bands) for k, r in enumerate(rows) if len(r.cells) >= 2) / len(cand_rows)
    if fill < p.min_fill:
        return None
    return Grid(page=page, index=index, rows=rows, bands=bands, matrix=matrix,
                bbox=[min(r.cells[0].x0 for r in rows), rows[0].y0, max(r.cells[-1].x1 for r in rows), rows[-1].y1])


def layout_page(elements: list[OcrElement], page_number: int, p: Optional[Params] = None) -> PageLayout:
    p = p or Params()
    cells = make_cells(elements)
    if not cells:
        return PageLayout([], [], [], 0.0)
    rows = group_rows(cells, p)
    med_h = statistics.median(r.h for r in rows)
    roles: list[Optional[int]] = [None] * len(rows)
    grids: list[Grid] = []
    for seg in _segments(rows, med_h, p):
        g = _build_grid(page_number, len(grids), [rows[k] for k in seg], med_h, p)
        if g is None:
            continue
        for k in seg:
            roles[k] = g.index
        grids.append(g)
    return PageLayout(rows, roles, grids, med_h)


# ---------------------------------------------------------------------------- helpers
def digit_ratio(s: str) -> float:
    t = s.replace(" ", "")
    return sum(ch.isdigit() for ch in t) / max(len(t), 1)


def _header_like(group: Optional[Group]) -> bool:
    return bool(group) and any(ch.isalpha() for ch in group.text) and digit_ratio(group.text) < 0.3


def heuristic_header_rows(grid: Grid, p: Optional[Params] = None) -> int:
    p = p or Params()
    row0 = [g for g in grid.matrix[0] if g]
    if len(row0) >= 2 and sum(_header_like(g) for g in row0) / len(row0) >= 0.6:
        if len(grid.rows) > 2:
            r0, r1 = grid.rows[0], grid.rows[1]
            row1 = [g for g in grid.matrix[1] if g]
            if (r1.y0 - r0.y1 < 0.6 * r0.h and row1 and all(_header_like(g) for g in row1)):
                return 2
        return 1
    return 0


def column_names(grid: Grid, header_rows: int, supplied: Optional[list[str]] = None) -> list[str]:
    n = len(grid.bands)
    names: list[str] = []
    for i in range(n):
        if supplied and i < len(supplied) and header_rows > 0 and str(supplied[i]).strip():
            name = str(supplied[i]).strip()
        elif header_rows > 0:
            parts = [grid.matrix[r][i].text for r in range(header_rows) if grid.matrix[r][i]]
            name = " ".join(parts).strip()
        else:
            name = ""
        names.append(name or f"Column {i + 1}")
    seen: dict[str, int] = {}
    for i, nm in enumerate(names):
        seen[nm] = seen.get(nm, 0) + 1
        if seen[nm] > 1:
            names[i] = f"{nm} ({seen[nm]})"
    return names


@dataclass
class RawRecord:
    values: dict[str, str]
    conf: dict[str, float]
    bbox: dict[str, list[float]]
    repaired: bool = False


def build_records(grid: Grid, header_rows: int, columns: list[str], p: Optional[Params] = None) -> list[RawRecord]:
    p = p or Params()
    n = len(columns)
    text_like = [
        statistics.mean([digit_ratio(grid.matrix[r][i].text) for r in range(header_rows, len(grid.rows)) if grid.matrix[r][i]] or [0.0]) < 0.5
        for i in range(n)]
    records: list[RawRecord] = []
    last_y1: Optional[float] = None
    for r in range(header_rows, len(grid.rows)):
        row, groups = grid.rows[r], grid.matrix[r]
        filled = [i for i, g in enumerate(groups) if g]
        if (records and len(filled) == 1 and text_like[filled[0]] and last_y1 is not None
                and row.y0 - last_y1 < p.continuation_gap * row.h
                and records[-1].values[columns[filled[0]]]):
            i = filled[0]
            rec, g = records[-1], groups[i]
            col = columns[i]
            rec.values[col] = f"{rec.values[col]} {g.text}"
            rec.conf[col] = min(rec.conf[col], g.conf)
            b = rec.bbox[col]
            rec.bbox[col] = [min(b[0], g.bbox[0]), min(b[1], g.bbox[1]), max(b[2], g.bbox[2]), max(b[3], g.bbox[3])]
            rec.repaired = True
        else:
            records.append(RawRecord(
                values={columns[i]: (groups[i].text if groups[i] else "") for i in range(n)},
                conf={columns[i]: groups[i].conf for i in range(n) if groups[i]},
                bbox={columns[i]: groups[i].bbox for i in range(n) if groups[i]}))
        last_y1 = row.y1
    return records


def page_text(layout: PageLayout) -> str:
    lines = []
    for row, role in zip(layout.rows, layout.roles):
        lines.append(" | ".join(c.text for c in row.cells) if role is not None else "  ".join(c.text for c in row.cells))
    return "\n".join(lines)
