"""OCR microservice tests with a TEST-ONLY engine (PDF text layer -> elements).
The real PaddleOCR model is covered by tests/integration/test_live_services.py."""
import time

import pymupdf
import pytest
from fastapi.testclient import TestClient

from ocr_service.config import Settings
from ocr_service.main import create_app
from ocr_service.ocr_engine import PaddleOcrEngine, polygon_to_bbox
from ocr_service.pdf_utils import parse_pages, PdfProblem
from ocr_service.schemas import OcrElement


class StubEngine:
    name, version, layout_supported = "StubOCR", "0.0", False

    def __init__(self, fail_on_call=None):
        self.calls, self.fail_on_call, self.loaded = 0, fail_on_call, 0

    def load(self): self.loaded += 1

    def recognize(self, img):
        self.calls += 1
        if self.fail_on_call == self.calls:
            raise RuntimeError("engine exploded")
        h, w = img.shape[:2]
        return [OcrElement(text=f"call{self.calls}", bbox=[10, 20, 110, 50], confidence=0.97)]


def _pdf(tmp_path, pages=3, name="t.pdf"):
    d = pymupdf.open()
    for i in range(pages):
        d.new_page(width=300, height=300).insert_text((20, 40), f"page {i + 1}")
    p = tmp_path / name
    d.save(p)
    return p


@pytest.fixture()
def env(tmp_path):
    eng = StubEngine()
    app = create_app(eng, Settings(ocr_work_dir=str(tmp_path / "jobs"), _env_file=None))
    with TestClient(app) as c:
        yield c, eng, tmp_path


def _post(c, pdf, **data):
    with open(pdf, "rb") as f:
        return c.post("/ocr/extract", files={"file": ("t.pdf", f, "application/pdf")}, data={"document_id": "doc_001", **data})


def _wait(c, job_id, timeout=10):
    t = time.time()
    while time.time() - t < timeout:
        s = c.get(f"/ocr/status/{job_id}").json()
        if s["status"] in ("completed", "failed"):
            return s
        time.sleep(0.02)
    raise AssertionError("job did not finish")


def test_model_loaded_once_and_health(env):
    c, eng, tmp = env
    h = c.get("/health").json()
    assert h["status"] == "ok" and h["model_loaded"] and eng.loaded == 1
    for _ in range(2):
        _wait(c, _post(c, _pdf(tmp)).json()["job_id"])
    assert eng.loaded == 1  # never reloaded per request


def test_async_job_returns_202_then_structured_pages(env):
    c, eng, tmp = env
    r = _post(c, _pdf(tmp, 3))
    assert r.status_code == 202 and r.json()["total_pages"] == 3
    s = _wait(c, r.json()["job_id"])
    assert s["status"] == "completed" and s["processed_pages"] == 3
    pages = s["result"]["pages"]
    assert [p["page_number"] for p in pages] == [1, 2, 3]
    el = pages[0]["elements"][0]
    assert el["text"] == "call1" and el["bbox"] == [10, 20, 110, 50] and el["confidence"] == 0.97
    assert pages[0]["width"] > 0 and pages[0]["render_dpi"] == 200 and s["result"]["document_id"] == "doc_001"


def test_page_range_and_dpi(env):
    c, eng, tmp = env
    s = _wait(c, _post(c, _pdf(tmp, 5), pages="2,4-5", dpi="100").json()["job_id"])
    assert [p["page_number"] for p in s["result"]["pages"]] == [2, 4, 5]
    assert s["result"]["pages"][0]["render_dpi"] == 100


def test_wait_mode_blocks_until_done(env):
    c, eng, tmp = env
    with open(_pdf(tmp, 2), "rb") as f:
        r = c.post("/ocr/extract?wait=true", files={"file": ("t.pdf", f, "application/pdf")}, data={"document_id": "d"})
    assert r.status_code == 200 and r.json()["status"] == "completed"


def test_invalid_pdf_password_and_bad_range(env):
    c, eng, tmp = env
    bad = tmp / "bad.pdf"; bad.write_bytes(b"not a pdf")
    r = _post(c, bad)
    assert r.status_code == 400 and r.json()["code"] == "invalid_pdf"
    enc = tmp / "enc.pdf"
    d = pymupdf.open(_pdf(tmp)); d.save(enc, encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="a", owner_pw="b")
    r = _post(c, enc)
    assert r.status_code == 422 and r.json()["code"] == "password_protected"
    assert _post(c, _pdf(tmp, 2), pages="9-12").status_code == 422
    assert _post(c, _pdf(tmp, 2), dpi="5").status_code == 422


def test_one_failing_page_does_not_lose_the_others(tmp_path):
    eng = StubEngine(fail_on_call=2)
    app = create_app(eng, Settings(ocr_work_dir=str(tmp_path / "j"), _env_file=None))
    with TestClient(app) as c:
        s = _wait(c, _post(c, _pdf(tmp_path, 3)).json()["job_id"])
    assert s["status"] == "completed" and s["result"]["failed_pages"] == [2]
    assert "engine exploded" in s["result"]["pages"][1]["error"] and s["result"]["pages"][2]["elements"]


def test_all_pages_failing_marks_job_failed(tmp_path):
    class Dead(StubEngine):
        def recognize(self, img): raise RuntimeError("dead")
    app = create_app(Dead(), Settings(ocr_work_dir=str(tmp_path / "j"), _env_file=None))
    with TestClient(app) as c:
        s = _wait(c, _post(c, _pdf(tmp_path, 2)).json()["job_id"])
    assert s["status"] == "failed" and "dead" in s["error"]


def test_unknown_job_and_model_not_loaded(tmp_path):
    class NoLoad(StubEngine):
        def load(self): raise RuntimeError("weights missing")
    app = create_app(NoLoad(), Settings(ocr_work_dir=str(tmp_path / "j"), _env_file=None))
    with TestClient(app) as c:
        assert c.get("/ocr/status/job_nope").status_code == 404
        assert c.get("/health").json()["status"] == "error"
        assert _post(c, _pdf(tmp_path)).status_code == 503


def test_size_limit(tmp_path):
    app = create_app(StubEngine(), Settings(ocr_work_dir=str(tmp_path / "j"), ocr_max_file_size=200, _env_file=None))
    with TestClient(app) as c:
        assert _post(c, _pdf(tmp_path)).status_code == 413


# ---- parsing of PaddleOCR's own result formats (no model needed) ----
def test_parse_paddleocr_v3_result_object():
    class R(dict):
        pass
    res = [R(res={"rec_texts": ["HELLO", "  ", "WORLD"], "rec_scores": [0.98, 0.5, 0.9],
                  "rec_polys": [[[10, 10], [60, 10], [60, 30], [10, 30]], [[0, 0], [1, 0], [1, 1], [0, 1]],
                                [[100, 12], [180, 12], [180, 32], [100, 32]]]})]
    els = PaddleOcrEngine._parse_v3(res)
    assert [e.text for e in els] == ["HELLO", "WORLD"] and els[0].bbox == [10.0, 10.0, 60.0, 30.0]


def test_parse_paddleocr_v2_result():
    out = [[[[[10, 10], [60, 10], [60, 30], [10, 30]], ("TEXT", 0.91)]]]
    els = PaddleOcrEngine._parse_v2(out)
    assert els[0].text == "TEXT" and els[0].confidence == 0.91
    assert PaddleOcrEngine._parse_v2([None]) == []


def test_bbox_and_page_helpers():
    assert polygon_to_bbox([[5, 9], [20, 3], [22, 15], [4, 16]]) == [4.0, 3.0, 22.0, 16.0]
    assert parse_pages("2-3", 5) == [2, 3]
    with pytest.raises(PdfProblem):
        parse_pages("x", 5)
