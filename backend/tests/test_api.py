import json

import pymupdf
import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from tests.helpers import FakeOcr, ScriptedLlm, make_pdf, ocr_result_from_pdf


@pytest.fixture()
def client(settings, tmp_path):
    pdf = make_pdf(tmp_path / "api.pdf")
    app = create_app(settings, llm=ScriptedLlm(), ocr=FakeOcr(ocr_result_from_pdf(pdf, "d")))
    with TestClient(app) as c:
        c.pdf = pdf
        yield c


def _new(client):
    return client.post("/api/conversations").json()["id"]


def _upload(client, cid, path=None, name="api.pdf", data=None):
    data = data if data is not None else open(path or client.pdf, "rb").read()
    return client.post(f"/api/conversations/{cid}/documents", files={"file": (name, data, "application/pdf")})


def test_upload_returns_name_size_and_page_count(client):
    cid = _new(client)
    r = _upload(client, cid)
    assert r.status_code == 201
    d = r.json()
    assert d["name"] == "api.pdf" and d["pages"] == 4 and d["size"] > 0 and d["id"].startswith("doc_")
    assert client.get(f"/api/conversations/{cid}").json()["documents"][0]["id"] == d["id"]


def test_upload_rejects_non_pdf_extension_fake_pdf_and_password(client, tmp_path):
    cid = _new(client)
    assert _upload(client, cid, name="notes.txt", data=b"hello").status_code == 415
    assert _upload(client, cid, data=b"not a pdf at all").status_code == 400
    enc = tmp_path / "enc.pdf"
    d = pymupdf.open(client.pdf); d.save(enc, encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="x", owner_pw="y")
    r = _upload(client, cid, path=enc)
    assert r.status_code == 422 and "password" in r.json()["detail"].lower()
    assert client.get(f"/api/conversations/{cid}").json()["documents"] == []   # nothing stored


def test_upload_size_limit(client, settings):
    settings.max_file_size = 100
    cid = _new(client)
    assert _upload(client, cid).status_code == 413


def _chat(client, cid, message, doc_ids=()):
    with client.stream("POST", f"/api/conversations/{cid}/chat", json={"message": message, "document_ids": list(doc_ids)}) as r:
        assert r.status_code == 200
        events, cur = [], {}
        for line in r.iter_lines():
            if line.startswith("event:"):
                cur = {"event": line.split(":", 1)[1].strip()}
            elif line.startswith("data:"):
                cur["data"] = json.loads(line.split(":", 1)[1])
                events.append(cur)
    return events


def test_chat_streams_steps_and_final_message_with_csv_download(client):
    cid = _new(client)
    doc = _upload(client, cid).json()
    events = _chat(client, cid, "Extract all the data from this PDF into a CSV", [doc["id"]])
    kinds = [e["event"] for e in events]
    assert kinds[0] == "user_message" and kinds[-1] == "final" and "step" in kinds
    final = events[-1]["data"]["message"]
    assert final["role"] == "assistant" and final["result"]["records_extracted"] == 10
    f = final["result"]["files"][0]
    r = client.get(f["download_url"])
    assert r.status_code == 200 and r.headers["content-disposition"].startswith("attachment")
    assert r.content.startswith(b"\xef\xbb\xbf") and b"Product Description" in r.content
    # persisted history
    conv = client.get(f"/api/conversations/{cid}").json()
    assert [m["role"] for m in conv["messages"]] == ["user", "assistant"] and conv["title"].startswith("Extract all")
    assert conv["messages"][0]["attachments"][0]["name"] == "api.pdf"
    assert client.get(f"/api/conversations/{cid}/files/{f['file_id']}/preview").json()["total_rows"] == 10
    assert client.get(f"/api/conversations/{cid}/extractions/{final['result']['extraction_id']}/content").json()["pages"][0]["page"] == 1


def test_conversations_are_isolated(client):
    a, b = _new(client), _new(client)
    doc = _upload(client, a).json()
    final = _chat(client, a, "extract", [doc["id"]])[-1]["data"]["message"]
    fid = final["result"]["files"][0]["file_id"]
    assert client.get(f"/api/conversations/{a}/files/{fid}").status_code == 200
    assert client.get(f"/api/conversations/{b}/files/{fid}").status_code == 404        # other conversation can't download it
    # b has no documents: the brain is told so and cannot use a's document
    ev = _chat(client, b, "extract this", [doc["id"]])
    assert "attach a PDF" in ev[-1]["data"]["message"]["content"]


def test_path_traversal_ids_are_rejected(client):
    assert client.get("/api/conversations/..%2F..%2Fetc").status_code == 404
    cid = _new(client)
    assert client.get(f"/api/conversations/{cid}/files/..%2F..%2Fsecret").status_code in (404, 422)


def test_conversation_list_and_delete(client):
    cid = _new(client)
    _upload(client, cid)
    assert any(c["id"] == cid for c in client.get("/api/conversations").json())
    assert client.delete(f"/api/conversations/{cid}").status_code == 204
    assert client.get(f"/api/conversations/{cid}").status_code == 404
    assert client.delete(f"/api/conversations/{cid}").status_code == 404


def test_llm_error_is_returned_with_retryable_flag(settings, tmp_path):
    from app.services.llm_client import LlmError

    class Boom(ScriptedLlm):
        async def chat(self, messages, tools=None, **kw):
            raise LlmError("Could not reach OpenRouter (network timeout).", True, "network")
    app = create_app(settings, llm=Boom(), ocr=FakeOcr())
    with TestClient(app) as c:
        cid = c.post("/api/conversations").json()["id"]
        with c.stream("POST", f"/api/conversations/{cid}/chat", json={"message": "hi"}) as r:
            body = "".join(r.iter_text())
        final = [json.loads(l[5:]) for l in body.splitlines() if l.startswith("data:")][-1]["message"]
        assert final["error"]["retryable"] is True and "OpenRouter" in final["content"]


def test_health_reports_ocr_and_llm_state(client):
    h = client.get("/api/health").json()
    assert h["ocr"]["reachable"] is True and h["llm"]["supports_tools"] is True and h["llm"]["model"]
