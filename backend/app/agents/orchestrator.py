"""Brain Agent / main orchestrator. The LLM decides which tool (agent) to call; this module
only provides the graph nodes that run the LLM, execute its tool calls and build the final result."""
from __future__ import annotations

import json
import logging
from typing import Any, Optional

from ..config import Settings
from ..services.llm_client import LlmError, OpenRouterClient
from ..services.storage import Storage
from ..tools.pdf_tools import build_registry
from ..tools.registry import ToolContext, ToolRegistry
from ..utils.events import Emit, step
from ..workflows.pdf_workflow import AgentState, build_graph
from .csv_generation_agent import read_preview
from .prompts import SYSTEM_PROMPT, build_context_block

log = logging.getLogger("orchestrator")
BRAIN = "Brain Agent"
MAX_TOOL_JSON = 12000


def _text_of(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(p.get("text", "") for p in content if isinstance(p, dict) and p.get("type") in (None, "text"))
    return ""


class Orchestrator:
    def __init__(self, settings: Settings, storage: Storage, llm: OpenRouterClient, ocr: Any,
                 registry: Optional[ToolRegistry] = None):
        self.s, self.storage, self.llm, self.ocr = settings, storage, llm, ocr
        self.registry = registry or build_registry()
        self.graph = build_graph(self._brain, self._tools, self._finalize, settings.max_agent_steps)

    # ------------------------------------------------------------------ context for the LLM
    def system_prompt(self, conversation_id: str) -> str:
        conv = self.storage.get_conversation(conversation_id) or {"documents": []}
        exts = [{"extraction_id": e.extraction_id, "document_id": e.document_id, "tables": len(e.tables),
                 "records": len(e.records), "validated": e.validation is not None,
                 "csv_files": [o.filename for o in e.outputs]} for e in self.storage.list_extractions(conversation_id)]
        return SYSTEM_PROMPT + build_context_block(conv["documents"], exts)

    @staticmethod
    def history_messages(history: list[dict]) -> list[dict]:
        out = []
        for m in history[-20:]:
            if m["role"] == "user":
                out.append({"role": "user", "content": m["content"]})
            elif m["role"] == "assistant" and (m.get("content") or m.get("memo")):
                memo = f"\n[context for you: {m['memo']}]" if m.get("memo") else ""
                out.append({"role": "assistant", "content": (m.get("content") or "") + memo})
        return out

    # ------------------------------------------------------------------ public entry point
    async def run_turn(self, conversation_id: str, user_message: str, history: list[dict], emit: Emit,
                       attached: Optional[list[dict]] = None) -> dict:
        note = ""
        if attached:
            note = "\n\n[Attached this turn: " + ", ".join(f"{d['id']} ({d['name']})" for d in attached) + "]"
        last_doc = (attached or [None])[-1]
        state: AgentState = {
            "conversation_id": conversation_id, "user_message": user_message, "task_type": "chat",
            "document_id": last_doc["id"] if last_doc else None, "execution_status": "running", "current_agent": "brain",
            "document_path": None, "extraction_id": None, "validation_results": None, "output_file": None,
            "result": None, "llm_error": None, "final_response": "",
            "errors": [], "extracted_records": [], "steps": 0, "halt": False, "processed_pages": 0, "total_pages": 0,
            "messages": self.history_messages(history) + [{"role": "user", "content": user_message + note}],
        }
        ctx = ToolContext(conversation_id=conversation_id, settings=self.s, storage=self.storage, ocr=self.ocr,
                          llm=self.llm, emit=emit, state=state)
        final = await self.graph.ainvoke(state, config={"configurable": {"ctx": ctx}, "recursion_limit": 80})
        return final

    # ------------------------------------------------------------------ graph nodes
    async def _brain(self, state: AgentState, config) -> dict:
        ctx: ToolContext = config["configurable"]["ctx"]
        n = state.get("steps", 0) + 1
        sid = f"brain_{n}"
        await step(ctx.emit, sid, BRAIN, "Understanding your request" if n == 1 else "Reviewing results and deciding the next step")
        try:
            msg = await self.llm.chat([{"role": "system", "content": self.system_prompt(state["conversation_id"])}]
                                      + state["messages"], tools=self.registry.openai_tools())
        except LlmError as exc:
            await step(ctx.emit, sid, BRAIN, "The language model request failed", "error", detail=exc.message)
            return {"halt": True, "steps": n, "errors": [exc.message], "execution_status": "failed",
                    "llm_error": {"message": exc.message, "retryable": exc.retryable, "code": exc.code},
                    "final_response": f"I couldn't complete this request: {exc.message}"}
        content = _text_of(msg.get("content"))
        calls = msg.get("tool_calls") or []
        if not calls:
            msg["content"] = content
        await step(ctx.emit, sid, BRAIN, "Planned next step" if calls else "Prepared the answer", "done")
        if calls and content.strip() and ctx.emit:
            await ctx.emit({"event": "note", "id": f"note_{n}", "agent": BRAIN, "text": content.strip()})
        update: dict = {"messages": [msg], "steps": n, "current_agent": "brain"}
        if not calls:
            update["final_response"] = content.strip()
        return update

    async def _tools(self, state: AgentState, config) -> dict:
        ctx: ToolContext = config["configurable"]["ctx"]
        last = state["messages"][-1]
        out_msgs: list[dict] = []
        update: dict = {}
        errors: list[str] = []
        for tc in last.get("tool_calls", []):
            name = tc["function"]["name"]
            spec = self.registry.get(name)
            sid = f"tool_{tc['id']}"
            await step(ctx.emit, sid, BRAIN, spec.label if spec else f"Calling {name}", tool=name)
            ctx.patch = {}
            result = await self.registry.execute(name, tc["function"].get("arguments"), ctx)
            if result.get("ok", True):
                await step(ctx.emit, sid, BRAIN, (spec.label if spec else name) + " - done", "done", tool=name)
            else:
                errors.append(f"{name}: {result.get('error')}")
                await step(ctx.emit, sid, BRAIN, (spec.label if spec else name) + " - failed", "error",
                           detail=str(result.get("error")), tool=name)
            for k, v in ctx.patch.items():
                update[k] = v
            ctx.state.update(ctx.patch)
            payload = json.dumps(result, ensure_ascii=False, default=str)
            if len(payload) > MAX_TOOL_JSON:
                payload = payload[:MAX_TOOL_JSON] + '..."truncated"}'
            out_msgs.append({"role": "tool", "tool_call_id": tc["id"], "content": payload})
        update["messages"] = out_msgs
        if errors:
            update["errors"] = errors
        return update

    async def _finalize(self, state: AgentState, config) -> dict:
        ctx: ToolContext = config["configurable"]["ctx"]
        final = state.get("final_response", "")
        errors = list(state.get("errors") or [])
        status = "failed" if state.get("halt") else state.get("execution_status", "completed")
        last = state["messages"][-1] if state.get("messages") else {}
        if last.get("tool_calls") and not state.get("halt"):  # step cap reached
            final = ("I stopped because this request needed more steps than allowed. "
                     "Whatever finished is shown below; ask me to continue if needed.")
            status = "incomplete"
        if not final:
            final = "Done."
        result = self.build_result(state)
        if status == "running" or status == "csv_generated":
            status = "completed_with_errors" if errors else "completed"
        await step(ctx.emit, "done", BRAIN, "Extraction completed" if result and result.get("files") else "Finished",
                   "done" if status != "failed" else "error")
        return {"final_response": final, "execution_status": status, "result": result}

    # ------------------------------------------------------------------ result payload for the UI
    def build_result(self, state: AgentState) -> Optional[dict]:
        eid = state.get("extraction_id")
        if not eid:
            return None
        ext = self.storage.load_extraction(state["conversation_id"], eid)
        if ext is None:
            return None
        out_ids = ((state.get("output_file") or {}).get("file_ids")) or []
        outs = [o for o in ext.outputs if o.file_id in out_ids]
        files = [{"file_id": o.file_id, "filename": o.filename, "rows": o.rows, "columns": o.columns,
                  "download_url": f"/api/conversations/{ext.conversation_id}/files/{o.file_id}"} for o in outs]
        preview = None
        if outs:
            try:
                preview = {"file_id": outs[0].file_id, "filename": outs[0].filename, **read_preview(outs[0].path)}
            except Exception:
                preview = None
        v = ext.validation
        from_tables = bool(outs) and outs[0].source == "tables" or not outs
        exported = sum(o.rows for o in outs)
        content_pages, budget = [], 80_000
        for p in ext.pages:
            if p.status == "processed" and budget > 0:
                t = p.text[:budget]
                budget -= len(t)
                content_pages.append({"page": p.page_number, "text": t, "tables": p.table_ids,
                                      "truncated": len(t) < len(p.text)})
        warnings = [f"Page {p.page_number}: {p.reason}" for p in ext.pages if p.status in ("skipped", "error")
                    and p.reason != "Outside the requested page range"]
        warnings += [f"Page {p.page_number}: {p.reason}" for p in ext.pages if p.status == "processed" and p.reason]
        warnings += [f"Table {t.table_id} was judged not relevant and left out of the CSV" for t in ext.tables
                     if not t.relevant]
        return {
            "kind": "extraction", "extraction_id": ext.extraction_id, "document_name": ext.document_name,
            "ocr_engine": ext.ocr_engine, "pages_total": ext.total_pages, "pages_processed": ext.processed_pages,
            "tables": len(ext.tables), "records_extracted": len(ext.records) if from_tables else exported,
            "records_validated": (v.validated_ok if v and from_tables else None),
            "records_needing_review": (v.needs_review if v and from_tables else None),
            "review_reasons": dict(sorted((v.reason_counts if v else {}).items(), key=lambda kv: -kv[1])[:6]),
            "files": files, "preview": preview, "content": content_pages, "warnings": warnings[:30],
            "source": outs[0].source if outs else None,
        }

    @staticmethod
    def memo_for(result: Optional[dict]) -> str:
        if not result:
            return ""
        files = ", ".join(f["filename"] for f in result.get("files", [])) or "none"
        return (f"extraction_id={result['extraction_id']}; document={result['document_name']}; "
                f"records={result['records_extracted']}; needs_review={result['records_needing_review']}; csv={files}")
