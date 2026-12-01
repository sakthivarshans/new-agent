import json

import httpx
import pytest

from app.services.llm_client import LlmError, OpenRouterClient

TOOLS = [{"type": "function", "function": {"name": "t", "description": "d", "parameters": {"type": "object", "properties": {}}}}]


def _c(settings, handler):
    return OpenRouterClient(settings, transport=httpx.MockTransport(handler))


async def test_request_shape_and_tool_calls_passthrough(settings):
    captured = {}

    def handler(req: httpx.Request):
        captured["body"] = json.loads(req.content)
        captured["auth"] = req.headers["authorization"]
        return httpx.Response(200, json={"choices": [{"message": {"role": "assistant", "content": None, "tool_calls": [
            {"id": "c1", "type": "function", "function": {"name": "t", "arguments": "{}"}}], "reasoning_details": [{"x": 1}]}}]})
    msg = await _c(settings, handler).chat([{"role": "user", "content": "hi"}], tools=TOOLS)
    assert captured["body"]["model"] == settings.openrouter_model == "anthropic/claude-haiku-5.5"
    assert captured["body"]["tools"] == TOOLS and captured["body"]["tool_choice"] == "auto"
    assert captured["auth"] == "Bearer test-key"
    assert msg["tool_calls"][0]["function"]["name"] == "t" and msg["reasoning_details"] == [{"x": 1}]


async def test_missing_key_is_explained(settings):
    settings.openrouter_api_key = ""
    with pytest.raises(LlmError) as e:
        await OpenRouterClient(settings).chat([{"role": "user", "content": "x"}])
    assert "OPENROUTER_API_KEY" in e.value.message


async def test_auth_and_credit_errors_not_retried(settings):
    calls = {"n": 0}

    def handler(req):
        calls["n"] += 1
        return httpx.Response(401, json={"error": {"message": "no"}})
    with pytest.raises(LlmError) as e:
        await _c(settings, handler).chat([{"role": "user", "content": "x"}])
    assert e.value.code == "auth" and calls["n"] == 1


async def test_transient_error_is_retried(settings, monkeypatch):
    async def fast(_): return None
    monkeypatch.setattr("app.services.llm_client.asyncio.sleep", fast)
    seq = [httpx.Response(503, json={}), httpx.Response(200, json={"choices": [{"message": {"role": "assistant", "content": "ok"}}]})]
    msg = await _c(settings, lambda r: seq.pop(0)).chat([{"role": "user", "content": "x"}])
    assert msg["content"] == "ok"


async def test_tool_support_check_reads_model_catalogue(settings):
    def handler(req):
        return httpx.Response(200, json={"data": [{"id": "anthropic/claude-haiku-5.5", "supported_parameters": ["tools", "tool_choice"]}]})
    assert (await _c(settings, handler).check_tool_support()) == {"model_found": True, "supports_tools": True}
    def handler2(req):
        return httpx.Response(200, json={"data": [{"id": "anthropic/claude-haiku-5.5", "supported_parameters": ["temperature"]}]})
    assert (await _c(settings, handler2).check_tool_support())["supports_tools"] is False
