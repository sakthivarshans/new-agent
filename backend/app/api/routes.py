"""REST + SSE API used by the frontend."""
from __future__ import annotations

import asyncio
import json
import logging
import uuid
from typing import Optional

from fastapi import APIRouter, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

from ..agents.csv_generation_agent import read_preview
from ..schemas.extraction import now_iso
from ..services.ocr_client import OcrError
from ..services.pdf_inspector import PdfError, inspect_pdf
from ..services.storage import StorageError, check_id, new_id

log = logging.getLogger("api")
router = APIRouter(prefix="/api")


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=8000)
    document_ids: list[str] = []


def _conv_or_404(request: Request, cid: str) -> dict:
    try:
        conv = request.app.state.storage.get_conversation(cid)
    except StorageError:
        raise HTTPException(404, "Conversation not found")
    if conv is None:
        raise HTTPException(404, "Conversation not found")
    return conv


# ------------------------------------------------------------------ health / settings
@router.get("/health")
async def health(request: Request):
    st = request.app.state
    ocr_info: dict
    try:
        h = await st.ocr.health()
        ocr_info = {"reachable": True, "status": h.get("status"), "model_loaded": h.get("model_loaded"),
                    "engine": f"{h.get('engine')} {h.get('engine_version')}"}
    except OcrError as exc:
        ocr_info = {"reachable": False, "error": exc.message}
    llm_info = {"configured": st.llm.configured, "model": st.settings.openrouter_model}
    if st.llm.configured:
        llm_info.update(await st.llm.check_tool_support())
    return {"status": "ok", "ocr": ocr_info, "llm": llm_info,
            "limits": {"max_file_size": st.settings.max_file_size, "max_pdf_pages": st.settings.max_pdf_pages},
            "retention_days": st.settings.retention_days}


# ------------------------------------------------------------------ conversations
@router.get("/conversations")
async def list_conversations(request: Request):
    return request.app.state.storage.list_conversations()


@router.post("/conversations", status_code=201)
async def create_conversation(request: Request):
    return request.app.state.storage.create_conversation()


@router.get("/conversations/{cid}")
async def get_conversation(request: Request, cid: str):
    return _conv_or_404(request, cid)


@router.delete("/conversations/{cid}", status_code=204)
async def delete_conversation(request: Request, cid: str):
    try:
        if not request.app.state.storage.delete_conversation(cid):
            raise HTTPException(404, "Conversation not found")
    except StorageError:
        raise HTTPException(404, "Conversation not found")


# ------------------------------------------------------------------ documents
@router.post("/conversations/{cid}/documents", status_code=201)
async def upload_document(request: Request, cid: str, file: UploadFile = File(...)):
    st = request.app.state
    _conv_or_404(request, cid)
    name = (file.filename or "document.pdf").replace("\\", "/").split("/")[-1]
    if not name.lower().endswith(".pdf"):
        raise HTTPException(415, "Only PDF files are supported. Please upload a .pdf file.")
    doc_id = new_id("doc")
    path = st.storage.document_path(cid, doc_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    size, too_big = 0, False
    with open(path, "wb") as out:
        while chunk := await file.read(1024 * 1024):
            size += len(chunk)
            if size > st.settings.max_file_size:
                too_big = True
                break
            out.write(chunk)
    if too_big:
        path.unlink(missing_ok=True)
        raise HTTPException(413, f"The PDF is larger than the {st.settings.max_file_size // (1024 * 1024)} MB limit.")
    try:
        info = inspect_pdf(path, st.settings.max_pdf_pages)
    except PdfError as exc:
        path.unlink(missing_ok=True)
        status = {"too_many_pages": 413, "password_protected": 422}.get(exc.code, 400)
        raise HTTPException(status, exc.message)
    doc = {"id": doc_id, "name": name, "size": size, "pages": info.page_count, "uploaded_at": now_iso(),
           **{k: v for k, v in info.to_dict().items() if k in ("document_kind",)}}
    st.storage.add_document(cid, doc)
    return doc


# ------------------------------------------------------------------ chat (SSE)
def _sse(ev: dict) -> str:
    return f"event: {ev.get('event', 'message')}\ndata: {json.dumps(ev, ensure_ascii=False)}\n\n"


@router.post("/conversations/{cid}/chat")
async def chat(request: Request, cid: str, body: ChatRequest):
    st = request.app.state
    conv = _conv_or_404(request, cid)
    lock = st.locks.setdefault(cid, asyncio.Lock())
    if lock.locked():
        raise HTTPException(409, "This conversation is still working on the previous message.")
    docs = {d["id"]: d for d in conv["documents"]}
    attached = [docs[i] for i in body.document_ids if i in docs]
    queue: asyncio.Queue = asyncio.Queue()

    async def emit(ev: dict) -> None:
        await queue.put(ev)

    async def run() -> None:
        async with lock:
            events: dict[str, dict] = {}
            notes: list[dict] = []

            async def record_emit(ev: dict) -> None:
                if ev.get("event") == "step":
                    events[ev["id"]] = ev
                elif ev.get("event") == "note":
                    notes.append(ev)
                await emit(ev)

            user_msg = {"id": new_id("m"), "role": "user", "content": body.message, "created_at": now_iso(),
                        "attachments": [{"id": d["id"], "name": d["name"], "size": d["size"], "pages": d["pages"]} for d in attached]}
            history = list(conv["messages"])
            conv["messages"].append(user_msg)
            if conv["title"] == "New chat":
                conv["title"] = (body.message.strip().splitlines()[0][:48] or "New chat")
            st.storage.save_conversation(conv)
            await emit({"event": "user_message", "message": user_msg})
            error: Optional[dict] = None
            try:
                final = await st.orchestrator.run_turn(cid, body.message, history, record_emit, attached)
                text, result = final.get("final_response", ""), final.get("result")
                if final.get("llm_error"):
                    error = final["llm_error"]
            except Exception as exc:  # last-resort guard: never leave the stream hanging
                log.exception("Chat turn crashed")
                text, result = f"Something went wrong while processing your request ({type(exc).__name__}).", None
                error = {"message": str(exc)[:300], "retryable": True}
            assistant = {"id": new_id("m"), "role": "assistant", "content": text, "created_at": now_iso(),
                         "events": list(events.values()), "notes": notes, "result": result,
                         "memo": st.orchestrator.memo_for(result), "error": error}
            fresh = st.storage.get_conversation(cid) or conv
            fresh["messages"].append(assistant)
            if fresh["title"] == "New chat":
                fresh["title"] = conv["title"]
            st.storage.save_conversation(fresh)
            await emit({"event": "final", "message": assistant})
            await queue.put(None)

    task = asyncio.create_task(run())
    st.tasks.add(task)
    task.add_done_callback(st.tasks.discard)

    async def stream():
        while True:
            ev = await queue.get()
            if ev is None:
                break
            yield _sse(ev)

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# ------------------------------------------------------------------ outputs
@router.get("/conversations/{cid}/files/{file_id}")
async def download(request: Request, cid: str, file_id: str):
    _conv_or_404(request, cid)
    found = request.app.state.storage.find_output(cid, file_id)
    if not found:
        raise HTTPException(404, "File not found")
    path, name = found
    return FileResponse(path, media_type="text/csv; charset=utf-8", filename=name)


@router.get("/conversations/{cid}/files/{file_id}/preview")
async def preview(request: Request, cid: str, file_id: str, limit: int = 100):
    _conv_or_404(request, cid)
    found = request.app.state.storage.find_output(cid, file_id)
    if not found:
        raise HTTPException(404, "File not found")
    return {"filename": found[1], **read_preview(found[0], max(1, min(limit, 500)))}


@router.get("/conversations/{cid}/extractions/{eid}/content")
async def extraction_content(request: Request, cid: str, eid: str):
    _conv_or_404(request, cid)
    try:
        ext = request.app.state.storage.load_extraction(cid, eid)
    except StorageError:
        ext = None
    if ext is None:
        raise HTTPException(404, "Extraction not found")
    return {"extraction_id": eid, "pages": [{"page": p.page_number, "status": p.status, "reason": p.reason, "text": p.text}
                                            for p in ext.pages]}
