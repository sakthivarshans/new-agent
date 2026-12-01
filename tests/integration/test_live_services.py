"""LIVE tests against the real PaddleOCR service and (optionally) the real OpenRouter model.

Run with the services started (see README):
    LIVE_PDF=/path/to/testing3.pdf PADDLEOCR_SERVICE_URL=http://localhost:8001 \\
    [OPENROUTER_API_KEY=sk-or-...] pytest tests/integration/test_live_services.py -s

Skipped automatically when the PDF variable or the services are not available."""
import csv
import os
import shutil
from pathlib import Path

import pytest

from conftest import load_helpers

H = load_helpers()
from app.agents.orchestrator import Orchestrator  # noqa: E402
from app.config import Settings  # noqa: E402
from app.services.llm_client import OpenRouterClient  # noqa: E402
from app.services.ocr_client import OcrClient, OcrError  # noqa: E402
from app.services.pdf_inspector import inspect_pdf  # noqa: E402
from app.services.storage import Storage  # noqa: E402

PDF = os.environ.get("LIVE_PDF")
pytestmark = pytest.mark.skipif(not PDF or not Path(PDF or "").exists(), reason="set LIVE_PDF to a real PDF to run live tests")


@pytest.fixture()
def live(tmp_path):
    s = Settings(data_directory=str(tmp_path / "d"), upload_directory=str(tmp_path / "d/u"), output_directory=str(tmp_path / "d/o"),
                 _env_file=None, openrouter_api_key=os.environ.get("OPENROUTER_API_KEY", ""),
                 openrouter_model=os.environ.get("OPENROUTER_MODEL", "anthropic/claude-haiku-5.5"),
                 paddleocr_service_url=os.environ.get("PADDLEOCR_SERVICE_URL", "http://localhost:8001"))
    return s, Storage(s)


async def test_live_ocr_service_returns_text_and_boxes(live):
    s, _ = live
    ocr = OcrClient(s)
    try:
        h = await ocr.health()
    except OcrError:
        pytest.skip("PaddleOCR service is not running")
    assert h["model_loaded"]
    res = await ocr.extract(Path(PDF), "live_doc", "1")
    page = res.pages[0]
    assert page.elements and all(len(e.bbox) == 4 and 0 <= e.confidence <= 1 for e in page.elements)


async def test_live_full_workflow_with_real_brain(live):
    s, storage = live
    if not s.openrouter_api_key:
        pytest.skip("OPENROUTER_API_KEY not set")
    llm = OpenRouterClient(s)
    support = await llm.check_tool_support()
    assert support["supports_tools"] is not False, f"model does not advertise tool calling: {support}"
    conv = storage.create_conversation()
    doc_id = "doc_cccccccccccc"
    dest = storage.document_path(conv["id"], doc_id)
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(PDF, dest)
    info = inspect_pdf(dest)
    storage.add_document(conv["id"], {"id": doc_id, "name": Path(PDF).name, "size": info.size_bytes, "pages": info.page_count})
    orch = Orchestrator(s, storage, llm, OcrClient(s))
    events = []

    async def emit(ev): events.append(ev)
    final = await orch.run_turn(conv["id"], "Extract all the content from this PDF and give me a CSV.", [], emit,
                                [storage.get_document(conv["id"], doc_id)])
    print("\nBRAIN SAYS:", final["final_response"])
    tools = [e["tool"] for e in events if e.get("tool") and e["status"] == "done"]
    assert tools[:3] == ["extract_pdf_content", "validate_extracted_records", "generate_csv"], tools
    path = storage.find_output(conv["id"], final["result"]["files"][0]["file_id"])[0]
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = list(csv.reader(f))
    assert len(rows) > 1
