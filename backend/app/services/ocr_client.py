"""HTTP client for the independent PaddleOCR microservice (async job + status polling)."""
from __future__ import annotations

import asyncio
import time
from pathlib import Path
from typing import Awaitable, Callable, Optional

import httpx

from ..config import Settings
from ..schemas.ocr import OcrResult

ProgressCb = Callable[[int, int], Awaitable[None]]


class OcrError(Exception):
    retryable = False

    def __init__(self, message: str, code: str = "ocr_error"):
        super().__init__(message)
        self.message = message
        self.code = code


class OcrUnavailable(OcrError):
    retryable = True

    def __init__(self, message: str):
        super().__init__(message, "ocr_unavailable")


class OcrRejected(OcrError):  # 4xx: bad PDF / bad page range
    pass


class OcrFailed(OcrError):
    pass


class OcrTimeout(OcrError):
    retryable = True

    def __init__(self, message: str):
        super().__init__(message, "ocr_timeout")


class OcrClient:
    def __init__(self, settings: Settings, transport: Optional[httpx.AsyncBaseTransport] = None):
        self.s = settings
        self.base = settings.paddleocr_service_url.rstrip("/")
        self._transport = transport

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(base_url=self.base, timeout=httpx.Timeout(self.s.request_timeout, connect=5.0),
                                 transport=self._transport)

    async def health(self) -> dict:
        try:
            async with self._client() as c:
                r = await c.get("/health")
                r.raise_for_status()
                return r.json()
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.ReadTimeout) as exc:
            raise OcrUnavailable(f"The PaddleOCR service is not reachable at {self.base}.") from exc
        except httpx.HTTPError as exc:
            raise OcrUnavailable(f"The PaddleOCR service returned an error: {exc}") from exc

    async def extract(self, pdf_path: Path, document_id: str, pages: str = "all", dpi: Optional[int] = None,
                      on_progress: Optional[ProgressCb] = None) -> OcrResult:
        job_id, total = await self._submit(pdf_path, document_id, pages, dpi)
        if on_progress:
            await on_progress(0, total)
        deadline = time.monotonic() + self.s.ocr_job_timeout
        last = -1
        async with self._client() as c:
            while True:
                try:
                    r = await c.get(f"/ocr/status/{job_id}")
                except (httpx.ConnectError, httpx.ConnectTimeout, httpx.ReadTimeout) as exc:
                    raise OcrUnavailable("Lost connection to the PaddleOCR service while OCR was running.") from exc
                if r.status_code == 404:
                    raise OcrFailed("The OCR job disappeared (service restarted?). Please retry.", "ocr_job_lost")
                r.raise_for_status()
                data = r.json()
                if on_progress and data["processed_pages"] != last:
                    last = data["processed_pages"]
                    await on_progress(last, data["total_pages"])
                if data["status"] == "completed":
                    return OcrResult.model_validate(data["result"])
                if data["status"] == "failed":
                    raise OcrFailed(data.get("error") or "OCR failed")
                if time.monotonic() > deadline:
                    raise OcrTimeout(f"OCR did not finish within {self.s.ocr_job_timeout}s.")
                await asyncio.sleep(self.s.ocr_poll_interval)

    async def _submit(self, pdf_path: Path, document_id: str, pages: str, dpi: Optional[int]) -> tuple[str, int]:
        data = {"document_id": document_id, "pages": pages}
        if dpi:
            data["dpi"] = str(dpi)
        try:
            async with self._client() as c:
                with open(pdf_path, "rb") as fh:
                    r = await c.post("/ocr/extract", data=data, files={"file": (pdf_path.name, fh, "application/pdf")})
        except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
            raise OcrUnavailable(f"The PaddleOCR service is not reachable at {self.base}.") from exc
        except httpx.TimeoutException as exc:
            raise OcrTimeout("Uploading the PDF to the OCR service timed out.") from exc
        if r.status_code == 503:
            raise OcrUnavailable("The PaddleOCR model is still loading or failed to load. " + _detail(r))
        if 400 <= r.status_code < 500:
            raise OcrRejected(_detail(r) or f"OCR service rejected the request ({r.status_code})")
        if r.status_code >= 500:
            raise OcrUnavailable(f"The PaddleOCR service failed ({r.status_code}). {_detail(r)}")
        j = r.json()
        return j["job_id"], j["total_pages"]


def _detail(r: httpx.Response) -> str:
    try:
        return str(r.json().get("detail", ""))
    except Exception:
        return r.text[:200]
