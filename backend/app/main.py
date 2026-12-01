"""FastAPI application entry point:  uvicorn app.main:app --port 8000"""
from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .agents.orchestrator import Orchestrator
from .api.routes import router
from .config import Settings, get_settings
from .services.llm_client import OpenRouterClient
from .services.ocr_client import OcrClient
from .services.storage import Storage

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("app")


def create_app(settings: Settings | None = None, llm=None, ocr=None) -> FastAPI:
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.settings = settings
        app.state.storage = Storage(settings)
        app.state.llm = llm or OpenRouterClient(settings)
        app.state.ocr = ocr or OcrClient(settings)
        app.state.orchestrator = Orchestrator(settings, app.state.storage, app.state.llm, app.state.ocr)
        app.state.locks = {}
        app.state.tasks = set()
        if not app.state.llm.configured:
            log.warning("OPENROUTER_API_KEY is not set - chat will return a configuration error.")

        async def retention_loop():
            while True:
                try:
                    n = app.state.storage.cleanup()
                    if n:
                        log.info("Retention cleanup removed %s conversation(s)", n)
                except Exception:
                    log.exception("Retention cleanup failed")
                await asyncio.sleep(6 * 3600)

        t = asyncio.create_task(retention_loop())
        yield
        t.cancel()

    app = FastAPI(title="Agentic PDF Extractor API", version="1.0.0", lifespan=lifespan)
    app.add_middleware(CORSMiddleware, allow_origins=[settings.frontend_url, "http://127.0.0.1:3000", "http://localhost:3000"],
                       allow_methods=["*"], allow_headers=["*"], expose_headers=["Content-Disposition"])
    app.include_router(router)
    return app


app = create_app()
