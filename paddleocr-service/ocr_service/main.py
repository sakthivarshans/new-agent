"""PaddleOCR microservice (independent FastAPI app).

POST /ocr/extract            multipart: file, document_id, pages, dpi   -> 202 {job_id,...}
GET  /ocr/status/{job_id}    progress and (when done) the full result
GET  /health                 liveness + model state
"""
from __future__ import annotations

import asyncio
import logging
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import JSONResponse

from .config import Settings, get_settings
from .ocr_engine import OcrEngine, PaddleOcrEngine
from .pdf_utils import PdfProblem, open_pdf, parse_pages, render_page
from .schemas import HealthResponse, JobStatus, OcrPage, OcrResult

log = logging.getLogger("ocr.service")
logging.basicConfig(level=logging.INFO)


class Job:
    def __init__(self, job_id: str, document_id: str, total: int):
        self.job_id = job_id
        self.document_id = document_id
        self.total = total
        self.processed = 0
        self.status = "queued"
        self.pages: list[OcrPage] = []
        self.error: Optional[str] = None
        self.finished_at: Optional[float] = None
        self.result: Optional[OcrResult] = None

    def to_status(self, include_result: bool = True) -> JobStatus:
        return JobStatus(
            job_id=self.job_id, document_id=self.document_id,
            status=self.status,  # type: ignore[arg-type]
            total_pages=self.total, processed_pages=self.processed,
            result=self.result if include_result else None, error=self.error,
        )


def create_app(engine: Optional[OcrEngine] = None, settings: Optional[Settings] = None) -> FastAPI:
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.settings = settings
        app.state.engine = engine or PaddleOcrEngine(settings.ocr_model_configuration)
        app.state.model_loaded = False
        app.state.load_error = None
        app.state.jobs = {}
        # One worker thread: Paddle inference is not thread-safe; model is loaded once.
        app.state.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="ocr")
        Path(settings.ocr_work_dir).mkdir(parents=True, exist_ok=True)
        loop = asyncio.get_running_loop()
        try:
            await loop.run_in_executor(app.state.executor, app.state.engine.load)
            app.state.model_loaded = True
        except Exception as exc:  # keep serving /health so the problem is visible
            log.exception("OCR model failed to load")
            app.state.load_error = str(exc)
        reaper = asyncio.create_task(_reap_jobs(app, settings))
        yield
        reaper.cancel()
        app.state.executor.shutdown(wait=False, cancel_futures=True)

    app = FastAPI(title="PaddleOCR Service", version="1.0.0", lifespan=lifespan)

    @app.get("/health", response_model=HealthResponse)
    async def health():
        st = app.state
        status = "ok" if st.model_loaded else ("error" if st.load_error else "loading")
        active = sum(1 for j in st.jobs.values() if j.status in ("queued", "running"))
        return HealthResponse(status=status, model_loaded=st.model_loaded, engine=st.engine.name,
                              engine_version=st.engine.version, active_jobs=active)

    @app.post("/ocr/extract")
    async def extract(
        file: UploadFile = File(...),
        document_id: str = Form(...),
        pages: str = Form("all"),
        dpi: Optional[int] = Form(None),
        wait: bool = Query(False, description="Block until finished (small documents only)"),
    ):
        st = app.state
        if not st.model_loaded:
            raise HTTPException(503, st.load_error or "OCR model is still loading")
        dpi = dpi or settings.ocr_render_dpi
        if not 72 <= dpi <= 400:
            raise HTTPException(422, "dpi must be between 72 and 400")

        job_id = f"job_{uuid.uuid4().hex[:12]}"
        pdf_path = Path(settings.ocr_work_dir) / f"{job_id}.pdf"
        size = 0
        too_big = False
        with open(pdf_path, "wb") as out:
            while chunk := await file.read(1024 * 1024):
                size += len(chunk)
                if size > settings.ocr_max_file_size:
                    too_big = True
                    break
                out.write(chunk)
        if too_big:
            pdf_path.unlink(missing_ok=True)
            raise HTTPException(413, "PDF exceeds the maximum allowed size")
        try:
            doc = open_pdf(str(pdf_path))
            page_list = parse_pages(pages, doc.page_count)
            doc.close()
            if len(page_list) > settings.ocr_max_pages:
                raise PdfProblem("too_many_pages", f"At most {settings.ocr_max_pages} pages per request.")
        except PdfProblem as p:
            pdf_path.unlink(missing_ok=True)
            code = 422 if p.code in ("password_protected", "bad_page_range") else (413 if p.code == "too_many_pages" else 400)
            return JSONResponse(status_code=code, content={"detail": p.message, "code": p.code})

        job = Job(job_id, document_id, len(page_list))
        st.jobs[job_id] = job
        task = asyncio.create_task(_run_job(app, job, pdf_path, page_list, dpi))
        if wait:
            await task
            return JSONResponse(status_code=200, content=job.to_status().model_dump(mode="json"))
        return JSONResponse(status_code=202, content=job.to_status(False).model_dump(mode="json"))

    @app.get("/ocr/status/{job_id}", response_model=JobStatus)
    async def status(job_id: str):
        job = app.state.jobs.get(job_id)
        if not job:
            raise HTTPException(404, "Unknown or expired job_id")
        return job.to_status()

    return app


async def _reap_jobs(app: FastAPI, settings: Settings):
    while True:
        await asyncio.sleep(60)
        now = time.time()
        for jid in [j for j, job in app.state.jobs.items()
                    if job.finished_at and now - job.finished_at > settings.ocr_job_ttl]:
            app.state.jobs.pop(jid, None)


async def _run_job(app: FastAPI, job: Job, pdf_path: Path, pages: list[int], dpi: int) -> None:
    st = app.state
    loop = asyncio.get_running_loop()
    job.status = "running"
    started = time.time()

    def work(page_no: int) -> OcrPage:
        doc = open_pdf(str(pdf_path))
        try:
            img = render_page(doc, page_no, dpi)
            elements = st.engine.recognize(img)
            confs = [e.confidence for e in elements]
            return OcrPage(
                page_number=page_no, width=img.shape[1], height=img.shape[0], render_dpi=dpi,
                elements=elements, tables=[],
                mean_confidence=round(sum(confs) / len(confs), 4) if confs else None,
            )
        finally:
            doc.close()

    try:
        for page_no in pages:
            if time.time() - started > st.settings.ocr_job_timeout:
                raise TimeoutError(f"OCR job exceeded {st.settings.ocr_job_timeout}s")
            try:
                page = await loop.run_in_executor(st.executor, work, page_no)
            except Exception as exc:  # one bad page must not lose the others
                log.exception("OCR failed on page %s", page_no)
                page = OcrPage(page_number=page_no, width=0, height=0, render_dpi=dpi, error=str(exc))
            job.pages.append(page)
            job.processed += 1
        failed = [p.page_number for p in job.pages if p.error]
        if len(failed) == len(job.pages):
            job.status, job.error = "failed", "OCR failed on every requested page: " + (job.pages[0].error or "")
        else:
            job.result = OcrResult(
                document_id=job.document_id, engine=st.engine.name, engine_version=st.engine.version,
                layout_supported=st.engine.layout_supported, pages=job.pages, failed_pages=failed,
            )
            job.status = "completed"
    except Exception as exc:
        job.status, job.error = "failed", str(exc)
    finally:
        job.finished_at = time.time()
        pdf_path.unlink(missing_ok=True)


app = create_app()
