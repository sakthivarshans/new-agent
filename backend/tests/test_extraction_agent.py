import pytest

from app.agents.pdf_extraction_agent import PdfExtractionAgent, parse_schema_reply
from app.services.ocr_client import OcrUnavailable
from tests.helpers import EAN_B, FakeOcr, ScriptedLlm, ocr_result_from_pdf


async def _run(settings, storage, conv, sample_pdf, llm=None, ocr=None, **kw):
    cid, doc_id = conv
    ocr = ocr or FakeOcr(ocr_result_from_pdf(sample_pdf, doc_id))
    events = []

    async def emit(ev): events.append(ev)
    agent = PdfExtractionAgent(settings, storage, ocr, llm)
    ext = await agent.run(cid, doc_id, emit=emit, **kw)
    return ext, ocr, events


async def test_agent_calls_ocr_and_builds_structured_records(settings, storage, conversation, sample_pdf):
    ext, ocr, events = await _run(settings, storage, conversation, sample_pdf)
    assert len(ocr.calls) == 1                      # the OCR service was called (once, all pages)
    assert ext.total_pages == 4 and ext.processed_pages == 3
    assert [t.table_id for t in ext.tables] == ["p1_t1", "p4_t1", "p4_t2"]
    p1 = [r for r in ext.records if r.table_id == "p1_t1"]
    assert len(p1) == 4 and p1[1].values["EAN Barcode"] == EAN_B
    assert p1[0].page == 1 and p1[0].cell_meta["Midas Code"].bbox[2] > 0     # page + bbox traceability
    assert storage.load_extraction(conversation[0], ext.extraction_id).records[0].values == p1[0].values


async def test_every_page_is_accounted_for_with_a_reason(settings, storage, conversation, sample_pdf):
    ext, *_ = await _run(settings, storage, conversation, sample_pdf)
    by = {p.page_number: p for p in ext.pages}
    assert by[2].status == "processed" and "Text only" in by[2].reason and by[2].text
    assert by[3].status == "skipped" and "No text detected" in by[3].reason
    assert "Spring promotion" in by[1].text


async def test_page_range_marks_other_pages_skipped(settings, storage, conversation, sample_pdf):
    cid, doc_id = conversation
    res = ocr_result_from_pdf(sample_pdf, doc_id)
    res.pages = [p for p in res.pages if p.page_number == 1]
    ext, ocr, _ = await _run(settings, storage, conversation, sample_pdf, ocr=FakeOcr(res), page_range="1")
    assert ocr.calls[0]["pages"] == "1"
    assert [p.reason for p in ext.pages if p.page_number == 4] == ["Outside the requested page range"]


async def test_llm_labels_columns_but_values_come_from_ocr(settings, storage, conversation, sample_pdf):
    llm = ScriptedLlm()
    ext, *_ = await _run(settings, storage, conversation, sample_pdf, llm=llm)
    assert llm.calls and not llm.calls[0]["tools"]
    assert all(t.header_source == "llm" for t in ext.tables)


async def test_low_confidence_is_carried_into_cells(settings, storage, conversation, sample_pdf):
    cid, doc_id = conversation
    res = ocr_result_from_pdf(sample_pdf, doc_id, conf={"PM220": 0.41})
    ext, *_ = await _run(settings, storage, conversation, sample_pdf, ocr=FakeOcr(res))
    rec = next(r for r in ext.records if r.values.get("Midas Code") == "PM220")
    assert rec.cell_meta["Midas Code"].confidence == 0.41 and rec.confidence == 0.41


async def test_ocr_page_error_is_reported_not_hidden(settings, storage, conversation, sample_pdf):
    cid, doc_id = conversation
    res = ocr_result_from_pdf(sample_pdf, doc_id)
    res.pages[3].elements, res.pages[3].error = [], "simulated crash"
    ext, *_ = await _run(settings, storage, conversation, sample_pdf, ocr=FakeOcr(res))
    p4 = next(p for p in ext.pages if p.page_number == 4)
    assert p4.status == "error" and "simulated crash" in p4.reason and any("Page 4" in e for e in ext.errors)


async def test_ocr_service_down_marks_extraction_failed(settings, storage, conversation, sample_pdf):
    cid, doc_id = conversation
    ocr = FakeOcr(error=OcrUnavailable("not reachable"))
    with pytest.raises(OcrUnavailable):
        await _run(settings, storage, conversation, sample_pdf, ocr=ocr)


def test_schema_reply_parser_is_strict():
    ok = '```json\n{"is_data_table": true, "header_row_count": 1, "columns": ["A","B"], "relevant": true}\n```'
    assert parse_schema_reply(ok, 2, 5)["columns"] == ["A", "B"]
    assert parse_schema_reply('{"header_row_count": 1, "columns": ["A"]}', 2, 5) is None   # wrong column count
    assert parse_schema_reply("not json", 2, 5) is None
    assert parse_schema_reply('{"header_row_count": 9, "columns": ["A","B"]}', 2, 3)["header_row_count"] == 2
