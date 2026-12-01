import httpx
import pytest

from app.services.ocr_client import OcrClient, OcrFailed, OcrRejected, OcrUnavailable


def _client(settings, handler):
    return OcrClient(settings, transport=httpx.MockTransport(handler))


async def test_submit_poll_and_parse(settings, sample_pdf):
    polls = {"n": 0}
    result = {"document_id": "d", "engine": "PaddleOCR", "engine_version": "3.0", "pages": [
        {"page_number": 1, "width": 100, "height": 100, "render_dpi": 200, "mean_confidence": 0.98,
         "elements": [{"text": "DOLMIO BOLOGNESE ORIG PM219", "bbox": [100, 200, 300, 230], "confidence": 0.98}]}]}

    def handler(req: httpx.Request):
        if req.url.path == "/ocr/extract":
            assert b"document_id" in req.content and b"%PDF" in req.content
            return httpx.Response(202, json={"job_id": "job_1", "total_pages": 1, "processed_pages": 0, "status": "queued", "document_id": "d"})
        polls["n"] += 1
        if polls["n"] < 3:
            return httpx.Response(200, json={"job_id": "job_1", "status": "running", "total_pages": 1, "processed_pages": 0, "document_id": "d"})
        return httpx.Response(200, json={"job_id": "job_1", "status": "completed", "total_pages": 1, "processed_pages": 1,
                                         "document_id": "d", "result": result})
    seen = []

    async def prog(done, total):
        seen.append((done, total))
    res = await _client(settings, handler).extract(sample_pdf, "d", "1", None, prog)
    assert res.pages[0].elements[0].text == "DOLMIO BOLOGNESE ORIG PM219"
    assert res.pages[0].elements[0].bbox == [100, 200, 300, 230]
    assert seen[0] == (0, 1) and seen[-1] == (1, 1)


async def test_service_down_is_reported_as_unavailable(settings, sample_pdf):
    def handler(req):
        raise httpx.ConnectError("refused")
    with pytest.raises(OcrUnavailable) as e:
        await _client(settings, handler).extract(sample_pdf, "d")
    assert e.value.retryable
    with pytest.raises(OcrUnavailable):
        await _client(settings, handler).health()


async def test_rejected_pdf_and_failed_job(settings, sample_pdf):
    with pytest.raises(OcrRejected):
        await _client(settings, lambda r: httpx.Response(400, json={"detail": "bad pdf"})).extract(sample_pdf, "d")

    def handler(req):
        if req.url.path == "/ocr/extract":
            return httpx.Response(202, json={"job_id": "j", "total_pages": 1})
        return httpx.Response(200, json={"status": "failed", "error": "boom", "total_pages": 1, "processed_pages": 1})
    with pytest.raises(OcrFailed) as e:
        await _client(settings, handler).extract(sample_pdf, "d")
    assert "boom" in e.value.message


async def test_model_still_loading_503(settings, sample_pdf):
    with pytest.raises(OcrUnavailable):
        await _client(settings, lambda r: httpx.Response(503, json={"detail": "loading"})).extract(sample_pdf, "d")
