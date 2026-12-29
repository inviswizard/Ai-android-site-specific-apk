"""Optional Anthropic provider, used ONLY for the benchmark's reference comparison.

It is disabled unless ANTHROPIC_API_KEY is provided by the user (per the spec: "users must provide
their own authorized API credentials"). We implement the public Messages API surface we need; we do
NOT claim access to any Anthropic-exclusive infrastructure, and this provider is never used for the
app's normal operation. Supports non-streaming chat; streaming falls back to chat.
"""
from __future__ import annotations

from typing import AsyncIterator

import httpx

from app.config import get_config
from app.logging_setup import get_logger
from app.providers.base import ChatRequest, Provider
from app.schemas import ChatMessage, ChatResult, ModelCard, Role, Usage

log = get_logger("anthropic")


class AnthropicProvider(Provider):
    name = "anthropic"

    def __init__(self, api_key: str | None = None, base_url: str | None = None, client: httpx.AsyncClient | None = None) -> None:
        cfg = get_config()
        self.api_key = api_key or cfg.ANTHROPIC_API_KEY
        self.base_url = (base_url or cfg.ANTHROPIC_BASE_URL).rstrip("/")
        self._client = client

    @property
    def client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=get_config().REQUEST_TIMEOUT)
        return self._client

    async def aclose(self) -> None:
        if self._client:
            await self._client.aclose()

    def _to_anthropic(self, messages: list[ChatMessage]):
        sys = ""
        conv = []
        for m in messages:
            if m.role == Role.SYSTEM:
                sys += m.content + "\n"
            elif m.role == Role.USER:
                conv.append({"role": "user", "content": m.content})
            elif m.role == Role.ASSISTANT:
                conv.append({"role": "assistant", "content": m.content})
            elif m.role == Role.TOOL:
                conv.append({"role": "user", "content": f"[tool result] {m.content}"})
        return sys.strip(), conv

    async def chat(self, req: ChatRequest) -> ChatResult:
        system, conv = self._to_anthropic(req.messages)
        payload = {
            "model": req.model or "claude-opus-5-6",
            "max_tokens": req.max_tokens,
            "messages": conv,
        }
        if system:
            payload["system"] = system
        headers = {
            "x-api-key": self.api_key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        }
        resp = await self.client.post(f"{self.base_url}/messages", json=payload, headers=headers)
        resp.raise_for_status()
        data = resp.json()
        text = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
        usage = data.get("usage", {})
        return ChatResult(
            message=ChatMessage(role=Role.ASSISTANT, content=text),
            usage=Usage(
                prompt_tokens=usage.get("input_tokens", 0),
                completion_tokens=usage.get("output_tokens", 0),
                total_tokens=usage.get("input_tokens", 0) + usage.get("output_tokens", 0),
            ),
            finish_reason=data.get("stop_reason"),
        )

    async def stream_chat(self, req: ChatRequest) -> AsyncIterator:
        # Not implemented; engine falls back to chat().
        raise NotImplementedError()

    async def list_models(self) -> list[ModelCard]:
        return [ModelCard(id="claude-opus-5-6", vendor="anthropic", display_name="Claude Opus 5.6", capabilities={"chat", "reasoning", "tool_use"})]

    async def embed(self, texts, model=None):
        return []
