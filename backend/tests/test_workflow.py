import json

from app.agents.orchestrator import Orchestrator
from tests.helpers import FakeOcr, ScriptedLlm, ocr_result_from_pdf, tool_call


async def _turn(settings, storage, cid, doc_id, text, llm, ocr, attached=True, history=None):
    orch = Orchestrator(settings, storage, llm, ocr)
    events = []

    async def emit(ev): events.append(ev)
    docs = [storage.get_document(cid, doc_id)] if attached else []
    final = await orch.run_turn(cid, text, history or [], emit, docs)
    return final, events, orch


async def test_langgraph_runs_brain_tools_validation_csv(settings, storage, conversation, sample_pdf):
    cid, doc_id = conversation
    llm, ocr = ScriptedLlm(), FakeOcr(ocr_result_from_pdf(sample_pdf, doc_id))
    final, events, _ = await _turn(settings, storage, cid, doc_id, "Extract everything into a CSV", llm, ocr)
    # shared state transitions
    assert final["task_type"] == "pdf_extraction" and final["execution_status"] in ("completed", "completed_with_errors")
    assert final["document_id"] == doc_id and final["total_pages"] == 4 and final["processed_pages"] == 3
    assert final["extraction_id"] and len(final["extracted_records"]) == 10
    assert final["validation_results"]["total_records"] == 10
    assert final["output_file"]["filenames"][0].endswith(".csv")
    assert final["steps"] == 4  # brain->extract, brain->validate, brain->csv, brain->answer
    # tool order really decided by the (scripted) brain and executed by the registry
    tools_called = [e["tool"] for e in events if e.get("event") == "step" and e.get("tool") and e["status"] == "done"]
    assert tools_called == ["extract_pdf_content", "validate_extracted_records", "generate_csv"]
    assert "Exported 10 records" in final["final_response"]
    # UI result payload
    r = final["result"]
    assert r["pages_processed"] == 3 and r["records_extracted"] == 10 and r["files"][0]["download_url"].startswith("/api/conversations/")
    assert r["preview"]["columns"][0] == "Product Description" and r["preview"]["total_rows"] == 10
    assert any("No text detected" in w for w in r["warnings"]) and r["content"][0]["page"] == 1


async def test_agent_events_are_streamed_with_names(settings, storage, conversation, sample_pdf):
    cid, doc_id = conversation
    _, events, _ = await _turn(settings, storage, cid, doc_id, "extract", ScriptedLlm(), FakeOcr(ocr_result_from_pdf(sample_pdf, doc_id)))
    msgs = [e["message"] for e in events if e.get("event") == "step"]
    agents = {e["agent"] for e in events if e.get("event") == "step"}
    assert {"Brain Agent", "PDF Extraction Agent", "Validation Agent", "CSV Generation Agent"} <= agents
    assert any("Connecting to the PaddleOCR service" in m for m in msgs)
    assert any("Validating extracted records" in m for m in msgs)


async def test_no_tool_for_plain_chat(settings, storage, conversation):
    cid, doc_id = conversation
    llm = ScriptedLlm(lambda m: {"role": "assistant", "content": "I convert PDFs into CSV files."})
    final, events, _ = await _turn(settings, storage, cid, doc_id, "what can you do?", llm, FakeOcr(), attached=False)
    assert final["task_type"] == "chat" and final["result"] is None and final["steps"] == 1
    assert not [e for e in events if e.get("tool")]


async def test_ocr_down_surfaces_error_to_brain_and_user(settings, storage, conversation):
    from app.services.ocr_client import OcrUnavailable
    cid, doc_id = conversation
    final, events, _ = await _turn(settings, storage, cid, doc_id, "extract", ScriptedLlm(),
                                   FakeOcr(error=OcrUnavailable("The PaddleOCR service is not reachable at http://x.")))
    assert "not reachable" in final["final_response"]
    assert final["errors"] and final["output_file"] is None
    assert any(e.get("status") == "error" for e in events if e.get("event") == "step")


async def test_llm_failure_halts_gracefully(settings, storage, conversation):
    from app.services.llm_client import LlmError
    cid, doc_id = conversation

    class Boom(ScriptedLlm):
        async def chat(self, messages, tools=None, **kw):
            raise LlmError("OpenRouter rejected the API key (401).", False, "auth")
    final, *_ = await _turn(settings, storage, cid, doc_id, "extract", Boom(), FakeOcr())
    assert final["execution_status"] == "failed" and final["llm_error"]["code"] == "auth"
    assert "API key" in final["final_response"]


async def test_step_limit_prevents_infinite_tool_loops(settings, storage, conversation):
    cid, doc_id = conversation
    settings.max_agent_steps = 3
    llm = ScriptedLlm(lambda m: tool_call("list_documents", {}, f"c{len(m)}"))
    final, *_ = await _turn(settings, storage, cid, doc_id, "loop", llm, FakeOcr())
    assert final["execution_status"] == "incomplete" and "more steps than allowed" in final["final_response"]


async def test_bad_tool_arguments_are_returned_to_the_model(settings, storage, conversation):
    cid, doc_id = conversation
    seen = []

    def policy(messages):
        last = messages[-1]
        if last["role"] == "user":
            return tool_call("extract_pdf_content", {"document_id": doc_id, "dpi": 9999}, "c1")
        seen.append(json.loads(last["content"]))
        return {"role": "assistant", "content": "fixing"}
    await _turn(settings, storage, cid, doc_id, "x", ScriptedLlm(policy), FakeOcr())
    assert seen[0]["ok"] is False and "dpi" in seen[0]["error"] and seen[0]["retryable"] is True


async def test_followup_reuses_extraction_without_new_ocr(settings, storage, conversation, sample_pdf):
    cid, doc_id = conversation
    ocr = FakeOcr(ocr_result_from_pdf(sample_pdf, doc_id))
    final, *_ = await _turn(settings, storage, cid, doc_id, "extract", ScriptedLlm(), ocr)
    eid = final["extraction_id"]
    assert eid in Orchestrator(settings, storage, ScriptedLlm(), ocr).system_prompt(cid)   # context for follow-ups

    def policy(messages):
        last = messages[-1]
        if last["role"] == "user":
            return tool_call("generate_csv", {"extraction_id": eid, "columns": ["Product Description", "Std RSP"],
                                              "table_ids": ["p1_t1"], "include_metadata": False}, "c9")
        d = json.loads(last["content"])
        return {"role": "assistant", "content": f"rows={d['records_exported']}"}
    f2, *_ = await _turn(settings, storage, cid, doc_id, "only description and price", ScriptedLlm(policy), ocr, attached=False)
    assert len(ocr.calls) == 1 and f2["final_response"] == "rows=4"
