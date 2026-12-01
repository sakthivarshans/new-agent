import json

from app.tools.pdf_tools import build_registry
from app.tools.registry import ToolContext


def _ctx(settings, storage, cid):
    async def emit(ev): pass
    return ToolContext(conversation_id=cid, settings=settings, storage=storage, ocr=None, llm=None, emit=emit, state={})


def test_registry_exposes_required_tools_in_openai_format():
    reg = build_registry()
    names = {t["function"]["name"] for t in reg.openai_tools()}
    assert {"extract_pdf_content", "validate_extracted_records", "generate_csv", "get_extraction_status"} <= names
    t = next(t for t in reg.openai_tools() if t["function"]["name"] == "extract_pdf_content")
    assert t["function"]["parameters"]["required"] == ["document_id"]


async def test_unknown_tool_and_bad_arguments(settings, storage, conversation):
    cid, _ = conversation
    reg, ctx = build_registry(), _ctx(settings, storage, cid)
    assert (await reg.execute("nope", {}, ctx))["ok"] is False
    r = await reg.execute("extract_pdf_content", {"dpi": 5}, ctx)
    assert r["ok"] is False and "document_id" in r["error"]
    r = await reg.execute("extract_pdf_content", "{not json", ctx)
    assert r["ok"] is False and r["retryable"]


async def test_inspect_and_list_run_real_code(settings, storage, conversation):
    cid, doc_id = conversation
    reg, ctx = build_registry(), _ctx(settings, storage, cid)
    r = await reg.execute("inspect_document", {"document_id": doc_id}, ctx)
    assert r["ok"] and r["page_count"] == 4
    r = await reg.execute("list_documents", {}, ctx)
    assert r["documents"][0]["document_id"] == doc_id
    r = await reg.execute("inspect_document", {"document_id": "doc_missing000000"}, ctx)
    assert r["ok"] is False


async def test_csv_requires_validation_first(settings, storage, conversation):
    from app.schemas.extraction import Extraction
    cid, doc_id = conversation
    ext = Extraction(extraction_id="ex_000000000001", conversation_id=cid, document_id=doc_id)
    storage.save_extraction(ext)
    r = await build_registry().execute("generate_csv", {"extraction_id": ext.extraction_id}, _ctx(settings, storage, cid))
    assert r["ok"] is False and r["code"] == "not_validated"


async def test_extraction_of_other_conversation_is_invisible(settings, storage, conversation):
    from app.schemas.extraction import Extraction
    cid, doc_id = conversation
    other = storage.create_conversation()["id"]
    ext = Extraction(extraction_id="ex_000000000002", conversation_id=other, document_id="x")
    storage.save_extraction(ext)
    r = await build_registry().execute("get_extraction_status", {"extraction_id": ext.extraction_id}, _ctx(settings, storage, cid))
    assert r["ok"] is False and r["code"] == "not_found"
