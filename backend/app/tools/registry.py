"""Tool registry: every capability the Brain LLM can call. New agents/tools are added by
registering a ToolSpec - nothing else in the orchestrator has to change."""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Optional, Type

from pydantic import BaseModel, ValidationError

from ..config import Settings
from ..services.csv_errors import KnownToolError
from ..utils.events import Emit

log = logging.getLogger("tools")


@dataclass
class ToolContext:
    conversation_id: str
    settings: Settings
    storage: Any
    ocr: Any
    llm: Any
    emit: Emit
    state: dict
    patch: dict = field(default_factory=dict)  # state updates produced by the running tool


Handler = Callable[[ToolContext, BaseModel], Awaitable[dict]]


@dataclass
class ToolSpec:
    name: str
    description: str
    args_model: Type[BaseModel]
    handler: Handler
    agent: str  # which specialised agent runs behind this tool
    label: str  # human-readable "Invoking ..." text for the UI


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, ToolSpec] = {}

    def register(self, spec: ToolSpec) -> None:
        if spec.name in self._tools:
            raise ValueError(f"Tool '{spec.name}' already registered")
        self._tools[spec.name] = spec

    def get(self, name: str) -> Optional[ToolSpec]:
        return self._tools.get(name)

    def names(self) -> list[str]:
        return list(self._tools)

    def openai_tools(self) -> list[dict]:
        out = []
        for t in self._tools.values():
            schema = t.args_model.model_json_schema()
            schema.pop("title", None)
            out.append({"type": "function", "function": {"name": t.name, "description": t.description,
                                                         "parameters": schema}})
        return out

    async def execute(self, name: str, raw_args: Any, ctx: ToolContext) -> dict:
        spec = self._tools.get(name)
        if spec is None:
            return {"ok": False, "error": f"Unknown tool '{name}'. Available: {self.names()}", "retryable": False}
        try:
            args = json.loads(raw_args) if isinstance(raw_args, str) and raw_args.strip() else (raw_args or {})
        except json.JSONDecodeError as exc:
            return {"ok": False, "error": f"Tool arguments were not valid JSON: {exc}", "retryable": True}
        try:
            parsed = spec.args_model.model_validate(args)
        except ValidationError as exc:
            msgs = "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors())
            return {"ok": False, "error": f"Invalid arguments: {msgs}", "retryable": True}
        try:
            result = await spec.handler(ctx, parsed)
            result.setdefault("ok", True)
            return result
        except KnownToolError as exc:
            return {"ok": False, "error": exc.message, "code": exc.code, "retryable": exc.retryable}
        except Exception as exc:
            from ..services.pdf_inspector import PdfError
            from ..services.ocr_client import OcrError
            from ..services.llm_client import LlmError
            from ..services.storage import StorageError
            from ..agents.csv_generation_agent import CsvError
            if isinstance(exc, (PdfError, OcrError)):
                return {"ok": False, "error": exc.message, "code": exc.code, "retryable": getattr(exc, "retryable", False)}
            if isinstance(exc, (CsvError, StorageError, LlmError)):
                return {"ok": False, "error": getattr(exc, "message", str(exc)), "retryable": False}
            log.exception("Tool %s crashed", name)
            return {"ok": False, "error": f"Internal error in {name}: {type(exc).__name__}", "retryable": False}
