"""End-to-end through REAL HTTP contracts between services (in-process ASGI transport):

  chat API -> LangGraph Brain -> tools -> PDF Extraction Agent -> OcrClient --HTTP--> OCR service app
  -> table reconstruction -> Validation Agent -> CSV Generation Agent -> downloadable CSV

The OCR *engine* is the test stand-in (PDF text layer); the LLM is the scripted test brain.
For real PaddleOCR / real OpenRouter see test_live_services.py."""
import csv
import json

import httpx
import pytest

from conftest import load_helpers

H = load_helpers()

from app.agents.orchestrator import Orchestrator  # noqa: E402
from app.config import Settings  # noqa: E402
from app.services.ocr_client import OcrClient, OcrUnavailable  # noqa: E402
from app.services.pdf_inspector import inspect_pdf  # noqa: E402
from app.services.storage import Storage  # noqa: E402
from ocr_service.config import Settings as OcrSettings  # noqa: E402
from ocr_service.main import create_app as create_ocr_app  # noqa: E402


@pytest.fixture()
async def stack(tmp_path):
    pdf = H.make_pdf(tmp_path / "e2e.pdf")
    engine = H.TextLayerEngine(pdf)
    ocr_app = create_ocr_app(engine, OcrSettings(ocr_work_dir=str(tmp_path / "ocrjobs"), _env_file=None))
    settings = Settings(openrouter_api_key="k", data_directory=str(tmp_path / "d"), upload_directory=str(tmp_path / "d/u"),
                        output_directory=str(tmp_path / "d/o"), ocr_poll_interval=0.02, _env_file=None)
    storage = Storage(settings)
    async with ocr_app.router.lifespan_context(ocr_app):
        transport = httpx.ASGITransport(app=ocr_app)
        client = OcrClient(settings, transport=transport)
        yield settings, storage, client, pdf, engine


def _add_doc(storage, pdf):
    import shutil
    conv = storage.create_conversation()
    doc_id = "doc_bbbbbbbbbbbb"
    dest = storage.document_path(conv["id"], doc_id)
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(pdf, dest)
    info = inspect_pdf(dest)
    storage.add_document(conv["id"], {"id": doc_id, "name": "e2e.pdf", "size": info.size_bytes, "pages": info.page_count})
    return conv["id"], doc_id


async def test_full_pdf_to_csv_workflow(stack):
    settings, storage, ocr, pdf, engine = stack
    cid, doc_id = _add_doc(storage, pdf)
    orch = Orchestrator(settings, storage, H.ScriptedLlm(), ocr)
    events = []

    async def emit(ev): events.append(ev)
    final = await orch.run_turn(cid, "Extract all product information from this PDF and convert it into a CSV file.",
                                [], emit, [storage.get_document(cid, doc_id)])
    assert engine.calls == 4, "the OCR service engine must have processed all four pages"
    res = final["result"]
    assert res["pages_total"] == 4 and res["pages_processed"] == 3 and res["records_extracted"] == 10
    assert res["records_validated"] + res["records_needing_review"] == 10
    path = storage.find_output(cid, res["files"][0]["file_id"])[0]
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 10
    dolmio = rows[0]
    assert dolmio["Product Description"] == "DOLMIO BOLOGNESE ORIG 500G JAR" and dolmio["Midas Code"] == "PM219"
    assert dolmio["repaired"] == "Yes" and dolmio["source_table"] == "p1_t1" and dolmio["page"] == "1"
    heinz = rows[1]
    assert heinz["EAN Barcode"] == H.EAN_B and heinz["EAN Barcode"].startswith("000")
    assert {r["source_table"] for r in rows} == {"p1_t1", "p4_t1", "p4_t2"}
    # progress events came from the real OCR job polling
    prog = [e for e in events if e.get("progress")]
    assert prog and prog[-1]["progress"] == {"done": 4, "total": 4}


async def test_ocr_service_unreachable_gives_retryable_failure(tmp_path):
    settings = Settings(openrouter_api_key="k", data_directory=str(tmp_path / "d"), upload_directory=str(tmp_path / "d/u"),
                        output_directory=str(tmp_path / "d/o"), paddleocr_service_url="http://127.0.0.1:9", _env_file=None)
    with pytest.raises(OcrUnavailable) as e:
        await OcrClient(settings).health()
    assert e.value.retryable
