import csv

from app.agents.csv_generation_agent import CsvError, CsvGenerationAgent, META, read_preview
from app.agents.validation_agent import ValidationAgent
from app.schemas.extraction import CellMeta, Extraction, PageResult, Record, Table, TextLine
import pytest


def _ext(conv="c_test"):
    ext = Extraction(extraction_id="ex_abcdef123456", conversation_id=conv, document_id="d", document_name="My File.pdf",
                     total_pages=2, processed_pages=2, pages=[PageResult(page_number=1), PageResult(page_number=2)])
    ext.tables = [Table(table_id="p1_t1", page=1, columns=["Name", "EAN"], record_count=2),
                  Table(table_id="p2_t1", page=2, columns=["Store", "Visits"], record_count=1)]
    mk = lambda rid, t, p, v: Record(record_id=rid, table_id=t, page=p, row_index=1, values=v,
                                     cell_meta={k: CellMeta(confidence=0.99) for k, x in v.items() if x})
    ext.records = [mk("a", "p1_t1", 1, {"Name": 'Sauce, "hot"\nXL', "EAN": "0001234567895"}),
                   mk("b", "p1_t1", 1, {"Name": "Beans", "EAN": ""}),
                   mk("c", "p2_t1", 2, {"Store": "Leeds", "Visits": "120"})]
    return ext


@pytest.fixture()
def agent(settings, storage):
    return CsvGenerationAgent(settings, storage)


def _rows(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        return list(csv.reader(f))


def test_combined_csv_strings_quotes_and_blanks(agent, storage, settings):
    ext = _ext(); storage.create_conversation  # noqa
    storage.output_dir("c_test")
    ValidationAgent(settings).validate(ext)
    f = agent.generate(ext)[0]
    rows = _rows(f.path)
    assert rows[0] == ["Name", "EAN", "Store", "Visits"] + META
    assert rows[1][0] == 'Sauce, "hot"\nXL'  # commas, quotes, newline round-trip
    assert rows[1][1] == "0001234567895"      # leading zeros kept
    assert rows[2][1] == ""                   # blank preserved
    assert rows[3][2] == "Leeds" and rows[3][0] == ""
    assert f.rows == 3
    raw = open(f.path, "rb").read()
    assert raw.startswith(b"\xef\xbb\xbf")    # UTF-8 BOM for Excel


def test_metadata_columns_values(agent, storage, settings):
    ext = _ext(); ValidationAgent(settings).validate(ext)
    rows = _rows(agent.generate(ext)[0].path)
    head = rows[0]
    r = dict(zip(head, rows[1]))
    assert r["source_table"] == "p1_t1" and r["page"] == "1" and r["verified_by"] == "validation_agent"
    assert r["repaired"] == "No" and r["needs_review"] in ("Yes", "No")


def test_per_table_mode_and_column_subset(agent, settings):
    ext = _ext(); ValidationAgent(settings).validate(ext)
    files = agent.generate(ext, mode="per_table")
    assert len(files) == 2 and {f.rows for f in files} == {2, 1}
    one = agent.generate(_ext(), mode="combined", columns=["Name"], include_metadata=False, table_ids=["p1_t1"])[0]
    assert _rows(one.path)[0] == ["Name"]


def test_unknown_column_or_table_is_an_error(agent):
    with pytest.raises(CsvError):
        agent.generate(_ext(), columns=["Nope"])
    with pytest.raises(CsvError):
        agent.generate(_ext(), table_ids=["p9_t9"])


def test_text_lines_fallback_when_no_tables(agent):
    ext = _ext(); ext.tables, ext.records = [], []
    ext.pages[0].lines = [TextLine(line_no=1, text="Hello world", confidence=0.99),
                          TextLine(line_no=2, text="Fuzzy", confidence=0.4)]
    f = agent.generate(ext)[0]
    rows = _rows(f.path)
    assert f.source == "text_lines" and rows[0][:3] == ["page", "line_number", "text"]
    assert rows[2][-2] == "Yes"  # low-confidence line flagged


def test_nothing_to_export_raises(agent):
    ext = _ext(); ext.tables, ext.records = [], []
    with pytest.raises(CsvError):
        agent.generate(ext)


def test_preview_reads_the_real_file(agent, settings):
    ext = _ext(); ValidationAgent(settings).validate(ext)
    f = agent.generate(ext)[0]
    pv = read_preview(f.path, limit=2)
    assert pv["total_rows"] == 3 and len(pv["rows"]) == 2 and pv["columns"][0] == "Name"
