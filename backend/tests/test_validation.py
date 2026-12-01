from app.agents.validation_agent import ValidationAgent, column_kind, gtin_checksum_ok
from app.schemas.extraction import CellMeta, Extraction, PageResult, Record, Table
from tests.helpers import EAN_A


def _ext(rows, cols=("Name", "Midas Code", "EAN Barcode", "Price"), conf=0.99):
    cols = list(cols)
    ext = Extraction(extraction_id="ex_test", conversation_id="c_test", document_id="d", total_pages=1,
                     pages=[PageResult(page_number=1)], processed_pages=1)
    ext.tables = [Table(table_id="p1_t1", page=1, columns=cols, record_count=len(rows))]
    for i, r in enumerate(rows, 1):
        vals = dict(zip(cols, r))
        ext.records.append(Record(record_id=f"p1_t1_r{i}", table_id="p1_t1", page=1, row_index=i, values=vals,
                                  cell_meta={c: CellMeta(confidence=conf) for c, v in vals.items() if v}))
    return ext


def test_checksum_and_kinds():
    assert gtin_checksum_ok(EAN_A) and not gtin_checksum_ok(EAN_A[:-1] + "0" if EAN_A[-1] != "0" else EAN_A[:-1] + "1")
    assert column_kind("EAN Barcode", ["5012345678900"]) == "barcode"
    assert column_kind("Std RSP", ["2.50"]) == "currency"
    assert column_kind("Promo POR", ["12.5%"]) == "percent"
    assert column_kind("Midas Code", ["PM219"]) == "code"


def test_clean_records_pass_and_values_are_untouched(settings):
    rows = [[f"ITEM {i}", f"PM{200 + i}", EAN_A, "1.99"] for i in range(5)]
    ext = _ext(rows)
    rep = ValidationAgent(settings).validate(ext)
    assert rep.needs_review == 0 and rep.validated_ok == 5
    assert all(r.verified_by == "validation_agent" for r in ext.records)
    assert ext.records[0].values["EAN Barcode"] == EAN_A


def test_missing_value_flagged_not_filled(settings):
    rows = [[f"ITEM {i}", f"PM{200 + i}", EAN_A, "1.99"] for i in range(5)]
    rows[2][1] = ""
    ext = _ext(rows)
    ValidationAgent(settings).validate(ext)
    r = ext.records[2]
    assert r.needs_review and any("missing value: Midas Code" in x for x in r.review_reasons)
    assert r.values["Midas Code"] == ""  # never invented


def test_bad_barcode_checksum_and_non_numeric_flagged(settings):
    rows = [[f"ITEM {i}", f"PM{200 + i}", EAN_A, "1.99"] for i in range(5)]
    rows[1][2] = EAN_A[:-1] + ("0" if EAN_A[-1] != "0" else "1")
    rows[3][2] = "50123O5678900"  # letter O
    ext = _ext(rows)
    ValidationAgent(settings).validate(ext)
    assert any("checksum" in x for x in ext.records[1].review_reasons)
    assert any("not numeric" in x for x in ext.records[3].review_reasons)
    assert ext.records[1].values["EAN Barcode"].isdigit()  # ambiguous value kept as-is


def test_code_format_deviation_flagged(settings):
    rows = [[f"ITEM {i}", f"PM{200 + i}", EAN_A, "1.99"] for i in range(5)]
    rows[4][1] = "PMZ99"
    ext = _ext(rows)
    ValidationAgent(settings).validate(ext)
    assert any("code format differs" in x for x in ext.records[4].review_reasons)


def test_configured_rule_regex(settings):
    settings.validation_rules = '{"midas code": "^PM\\\\d{3}$"}'
    rows = [[f"ITEM {i}", f"PM{200 + i}", EAN_A, "1.99"] for i in range(4)]
    rows[0][1] = "PM2199"
    ext = _ext(rows)
    ValidationAgent(settings).validate(ext)
    assert any("configured format" in x for x in ext.records[0].review_reasons)


def test_low_confidence_flagged(settings):
    ext = _ext([["A", "PM100", EAN_A, "1.00"]] * 3)
    ext.records[1].cell_meta["Price"] = CellMeta(confidence=0.5)
    ValidationAgent(settings).validate(ext)
    assert any("low OCR confidence" in x for x in ext.records[1].review_reasons)
    assert not ext.records[0].needs_review or all("low OCR" not in x for x in ext.records[0].review_reasons)


def test_duplicates_flagged_but_kept(settings):
    row = ["SAME", "PM100", EAN_A, "1.00"]
    ext = _ext([row, ["OTHER", "PM101", EAN_A, "1.10"], row, ["X", "PM102", EAN_A, "2.00"]])
    rep = ValidationAgent(settings).validate(ext)
    assert len(ext.records) == 4 and rep.duplicates == 1
    assert any("possible duplicate" in x for x in ext.records[2].review_reasons)
    assert not any("duplicate" in x for x in ext.records[0].review_reasons)


def test_sparse_row_and_retry_hint(settings):
    rows = [["ONLY NAME", "", "", ""]] * 4
    ext = _ext(rows)
    ext.ocr_dpi = 200
    rep = ValidationAgent(settings).validate(ext)
    assert all(any("one populated cell" in x for x in r.review_reasons) for r in ext.records)
    assert rep.retry_suggested


def test_empty_extraction_suggests_retry(settings):
    ext = _ext([])
    rep = ValidationAgent(settings).validate(ext)
    assert rep.total_records == 0 and rep.retry_suggested
