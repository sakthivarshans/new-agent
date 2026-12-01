from __future__ import annotations

from fastapi import Request

from ..agents.orchestrator import Orchestrator
from ..config import Settings
from ..services.llm_client import OpenRouterClient
from ..services.ocr_client import OcrClient
from ..services.storage import Storage


def settings(request: Request) -> Settings:
    return request.app.state.settings


def storage(request: Request) -> Storage:
    return request.app.state.storage


def orchestrator(request: Request) -> Orchestrator:
    return request.app.state.orchestrator


def llm(request: Request) -> OpenRouterClient:
    return request.app.state.llm


def ocr(request: Request) -> OcrClient:
    return request.app.state.ocr
