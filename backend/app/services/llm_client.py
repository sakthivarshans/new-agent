"""OpenRouter chat-completions client with tool calling (OpenAI-compatible wire format)."""
from __future__ import annotations

import asyncio
from typing import Any, Optional

import httpx

from ..config import Settings


class LlmError(Exception):
    def __init__(self, message: str, retryable: bool = False, code: str = "llm_error"):
        super().__init__(message)
        self.message = message
        self.retryable = retryable
        self.code = code


class OpenRouterClient:
    def __init__(self, settings: Settings, transport: Optional[httpx.AsyncBaseTransport] = None):
        self.s = settings
        self._transport = transport
        self._tool_support: Optional[bool] = None

    @property
    def configured(self) -> bool:
        return bool(self.s.openrouter_api_key.strip())

    def _headers(self) -> dict:
        return {"Authorization": f"Bearer {self.s.openrouter_api_key}", "Content-Type": "application/json",
                "HTTP-Referer": self.s.frontend_url, "X-Title": "Agentic PDF Extractor"}

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(base_url=self.s.openrouter_base_url.rstrip("/"), headers=self._headers(),
                                 timeout=httpx.Timeout(max(self.s.request_timeout, 30) * 2, connect=10.0),
                                 transport=self._transport)

    async def check_tool_support(self) -> dict:
        """Ask OpenRouter's model catalogue whether the configured model advertises tool calling."""
        try:
            async with self._client() as c:
                r = await c.get("/models")
                r.raise_for_status()
                for m in r.json().get("data", []):
                    if m.get("id") == self.s.openrouter_model:
                        ok = "tools" in (m.get("supported_parameters") or [])
                        self._tool_support = ok
                        return {"model_found": True, "supports_tools": ok}
                return {"model_found": False, "supports_tools": None}
        except Exception as exc:
            return {"model_found": None, "supports_tools": None, "error": str(exc)[:200]}

    async def chat(self, messages: list[dict], tools: Optional[list[dict]] = None, tool_choice: str = "auto",
                   temperature: float = 0.0, max_tokens: Optional[int] = None, json_mode: bool = False) -> dict:
        """Return the raw assistant message dict (keeps provider extras such as reasoning_details)."""
        if not self.configured:
            raise LlmError("OPENROUTER_API_KEY is not set. Add it to the .env file and restart the backend.",
                           code="no_api_key")
        payload: dict[str, Any] = {"model": self.s.openrouter_model, "messages": messages, "temperature": temperature,
                                   "max_tokens": max_tokens or self.s.llm_max_tokens}
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = tool_choice
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        if self.s.openrouter_reasoning_effort:
            payload["reasoning"] = {"effort": self.s.openrouter_reasoning_effort}

        last_err: Optional[LlmError] = None
        for attempt in range(3):
            try:
                async with self._client() as c:
                    r = await c.post("/chat/completions", json=payload)
                if r.status_code == 200:
                    data = r.json()
                    if "error" in data:  # OpenRouter may return 200 with an error body
                        raise LlmError(_err_text(data), retryable=True, code="provider_error")
                    choice = (data.get("choices") or [{}])[0]
                    msg = choice.get("message")
                    if not msg:
                        raise LlmError("The model returned an empty response.", retryable=True, code="empty")
                    msg = {k: v for k, v in msg.items() if v is not None}
                    msg.setdefault("role", "assistant")
                    return msg
                if r.status_code == 401:
                    raise LlmError("OpenRouter rejected the API key (401). Check OPENROUTER_API_KEY.", code="auth")
                if r.status_code == 402:
                    raise LlmError("OpenRouter reports insufficient credits (402).", code="credits")
                if r.status_code == 404 or (r.status_code == 400 and "tool" in r.text.lower()):
                    raise LlmError(f"OpenRouter could not use model '{self.s.openrouter_model}' with tool calling: "
                                   f"{_err_text(_safe_json(r))}", code="model_or_tools")
                if r.status_code in (408, 429) or r.status_code >= 500:
                    last_err = LlmError(f"OpenRouter temporary error ({r.status_code}).", True, "temporary")
                else:
                    raise LlmError(f"OpenRouter error {r.status_code}: {_err_text(_safe_json(r))}", code="http")
            except LlmError as e:
                if not e.retryable:
                    raise
                last_err = e
            except (httpx.TimeoutException, httpx.ConnectError) as exc:
                last_err = LlmError("Could not reach OpenRouter (network timeout).", True, "network")
            await asyncio.sleep(1.5 * (attempt + 1))
        raise last_err or LlmError("Unknown LLM failure", True)


def _safe_json(r: httpx.Response) -> dict:
    try:
        return r.json()
    except Exception:
        return {"error": {"message": r.text[:300]}}


def _err_text(data: dict) -> str:
    e = data.get("error")
    if isinstance(e, dict):
        return str(e.get("message", e))[:300]
    return str(e or data)[:300]
