from app.services import table_reconstruction as tr
from tests.helpers import EAN_B, ocr_result_from_pdf


def _layouts(sample_pdf):
    res = ocr_result_from_pdf(sample_pdf)
    return {p.page_number: tr.layout_page(p.elements, p.page_number) for p in res.pages}


def test_product_table_rows_and_columns(sample_pdf):
    g = _layouts(sample_pdf)[1].grids[0]
    hdr = tr.heuristic_header_rows(g)
    cols = tr.column_names(g, hdr)
    assert cols == ["Product Description", "Case Size", "Midas Code", "EAN Barcode", "Prom WSP", "Std RSP"]
    recs = tr.build_records(g, hdr, cols)
    assert len(recs) == 4
    assert recs[1].values["Product Description"] == "HEINZ BEANZ 415G"
    assert recs[1].values["Midas Code"] == "PM220"


def test_values_stay_on_their_own_row(sample_pdf):
    g = _layouts(sample_pdf)[1].grids[0]
    cols = tr.column_names(g, 2)
    recs = tr.build_records(g, 2, cols)
    assert [r.values["Midas Code"] for r in recs] == ["PM219", "PM220", "PM221", "PM222"]
    assert recs[2].values["Std RSP"] == "2.20"


def test_barcode_leading_zeros_preserved_as_string(sample_pdf):
    g = _layouts(sample_pdf)[1].grids[0]
    recs = tr.build_records(g, 2, tr.column_names(g, 2))
    assert recs[1].values["EAN Barcode"] == EAN_B
    assert EAN_B.startswith("000") and isinstance(recs[1].values["EAN Barcode"], str)


def test_wrapped_line_is_merged_and_flagged_repaired(sample_pdf):
    g = _layouts(sample_pdf)[1].grids[0]
    recs = tr.build_records(g, 2, tr.column_names(g, 2))
    assert recs[0].values["Product Description"] == "DOLMIO BOLOGNESE ORIG 500G JAR"
    assert recs[0].repaired and not recs[1].repaired
    assert len(recs) == 4  # the wrapped line did not become a fifth record


def test_two_tables_on_one_page_are_separated(sample_pdf):
    lay = _layouts(sample_pdf)[4]
    assert len(lay.grids) == 2
    names = [tr.column_names(g, tr.heuristic_header_rows(g)) for g in lay.grids]
    assert names[0] == ["Store", "Region", "Visits"]
    assert names[1] == ["Item", "Qty", "Cost", "Notes"]


def test_text_only_and_blank_pages_have_no_table(sample_pdf):
    lays = _layouts(sample_pdf)
    assert lays[2].grids == [] and lays[2].rows
    assert lays[3].rows == []


def test_bounding_boxes_are_kept(sample_pdf):
    g = _layouts(sample_pdf)[1].grids[0]
    recs = tr.build_records(g, 2, tr.column_names(g, 2))
    x0, y0, x1, y1 = recs[0].bbox["Midas Code"]
    assert x1 > x0 and y1 > y0
