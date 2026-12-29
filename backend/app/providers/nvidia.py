"""NVIDIA NIM provider (default). Implements the OpenAI-compatible surface exposed by
`integrate.api.nvidia.com/v1`: chat/completions (stream + tool calls), /v1/models,
and /v1/embeddings.

The HTTP client is injectable so tests can run fully offline against a fake transport.
"""
from __future__ import annotations

import json
from typing import AsyncIterator, Optional

import httpx

from app.config import get_config
from app.logging_setup import get_logger
from app.providers.base import ChatRequest, Provider
from app.schemas import (
    ChatMessage,
    ChatResult,
    ModelCard,
    Role,
    StreamChunk,
    ToolCall,
    Usage,
)

log = get_logger("nvidia")


def _to_openai_messages(messages: list[ChatMessage]) -> list[dict]:
    out = []
    for m in messages:
        if m.role == Role.SYSTEM:
            out.append({"role": "system", "content": m.content})
        elif m.role == Role.USER:
            out.append({"role": "user", "content": m.content})
        elif m.role == Role.ASSISTANT:
            msg: dict = {"role": "assistant", "content": m.content or None}
            if m.tool_calls:
                msg["tool_calls"] = [
                    {
                        "id": tc.id,
                        "type": "function",
                        "function": {"name": tc.name, "arguments": json.dumps(tc.arguments)},
                    }
                    for tc in m.tool_calls
                ]
            out.append(msg)
        elif m.role == Role.TOOL:
            out.append(
                {
                    "role": "tool",
                    "tool_call_id": m.tool_call_id,
                    "name": m.name or "",
                    "content": m.content,
                }
            )
    return out


class NvidiaProvider(Provider):
    name = "nvidia"

    def __init__(
        self,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        *,
        client: Optional[httpx.AsyncClient] = None,
        timeout: Optional[float] = None,
    ) -> None:
        cfg = get_config()
        self.api_key = api_key if api_key is not None else cfg.NVIDIA_API_KEY
        self.base_url = (base_url or cfg.NVIDIA_API_BASE).rstrip("/")
        self.timeout = timeout or cfg.REQUEST_TIMEOUT
        self._client = client  # injected in tests

    @property
    def client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                timeout=self.timeout, headers={"Authorization": f"Bearer {self.api_key}"}
            )
        return self._client

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.aclose()

    # ---- chat (non-streaming) ----
    async def chat(self, req: ChatRequest) -> ChatResult:
        chunks = [c async for c in self.stream_chat(req)]
        content_parts = [c.content_delta for c in chunks if c.kind == "content"]
        tool_calls: list[ToolCall] = []
        usage = Usage()
        finish_reason = None
        for c in chunks:
            if c.kind == "tool_call" and c.tool_call:
                tool_calls.append(c.tool_call)
            elif c.kind == "usage" and c.usage:
                usage = c.usage
            elif c.kind == "done":
                finish_reason = c.finish_reason
        return ChatResult(
            message=ChatMessage(
                role=Role.ASSISTANT,
                content="".join(content_parts),
                tool_calls=tool_calls or None,
            ),
            usage=usage,
            finish_reason=finish_reason,
        )

    # ---- chat (streaming) ----
    async def stream_chat(self, req: ChatRequest) -> AsyncIterator[StreamChunk]:
        payload: dict = {
            "model": req.model,
            "messages": _to_openai_messages(req.messages),
            "temperature": req.temperature,
            "max_tokens": req.max_tokens,
            "stream": True,
        }
        if req.tools:
            payload["tools"] = req.tools
            payload["tool_choice"] = req.tool_choice
        if req.stop:
            payload["stop"] = req.stop
        if req.reasoning_effort:
            payload["reasoning_effort"] = req.reasoning_effort
        payload.update(req.extra)

        headers = {"Authorization": f"Bearer {self.api_key}", "Accept": "text/event-stream"}
        async with self.client.stream(
            "POST", f"{self.base_url}/chat/completions", json=payload, headers=headers
        ) as resp:
            resp.raise_for_status()
            # accumulate tool calls across deltas
            acc: dict[int, dict] = {}
            flushed = False
            async for line in resp.aiter_lines():
                line = line.strip()
                if not line or not line.startswith("data:"):
                    continue
                data = line[len("data:") :].strip()
                if data == "[DONE]":
                    break
                try:
                    obj = json.loads(data)
                except json.JSONDecodeError:
                    continue
                choice = (obj.get("choices") or [{}])[0]
                delta = choice.get("delta") or {}
                # content
                if delta.get("content"):
                    yield StreamChunk(kind="content", content_delta=delta["content"])
                # tool calls (streamed as partial function args)
                for tc in delta.get("tool_calls") or []:
                    idx = tc.get("index", 0)
                    slot = acc.setdefault(idx, {"id": "", "name": "", "arguments": ""})
                    if tc.get("id"):
                        slot["id"] = tc["id"]
                    if tc.get("function"):
                        fn = tc["function"]
                        if fn.get("name"):
                            slot["name"] = fn["name"]
                        if fn.get("arguments"):
                            slot["arguments"] += fn["arguments"]
                # finish reason / usage
                if choice.get("finish_reason"):
                    # flush accumulated tool calls (once)
                    flushed = True
                    for fidx, slot in sorted(acc.items()):
                        if not slot["name"]:
                            continue
                        try:
                            args = json.loads(slot["arguments"] or "{}")
                        except json.JSONDecodeError:
                            args = {"_raw": slot["arguments"]}
                        yield StreamChunk(
                            kind="tool_call",
                            tool_call=ToolCall(
                                id=slot["id"] or f"call_{fidx}",
                                name=slot["name"],
                                arguments=args,
                            ),
                        )
                    usage_obj = obj.get("usage") or {}
                    yield StreamChunk(
                        kind="usage",
                        usage=Usage(
                            prompt_tokens=usage_obj.get("prompt_tokens", 0),
                            completion_tokens=usage_obj.get("completion_tokens", 0),
                            total_tokens=usage_obj.get("total_tokens", 0),
                        ),
                    )
                    yield StreamChunk(kind="done", finish_reason=choice["finish_reason"])
            # ensure tool calls flushed even if finish_reason not seen in same chunk
            finished = flushed
            if flushed:
                acc = {}
            for idx, slot in acc.items():
                if slot["name"]:
                    try:
                        args = json.loads(slot["arguments"] or "{}")
                    except json.JSONDecodeError:
                        args = {"_raw": slot["arguments"]}
                    yield StreamChunk(
                        kind="tool_call",
                        tool_call=ToolCall(
                            id=slot["id"] or f"call_{idx}", name=slot["name"], arguments=args
                        ),
                    )
            # Only emit a synthetic done if the stream never carried a real finish_reason;
            # otherwise consumers would see a second done overwriting the true reason.
            if not finished:
                yield StreamChunk(kind="done", finish_reason=None)

    # ---- model discovery ----
    async def list_models(self) -> list[ModelCard]:
        try:
            resp = await self.client.get(
                f"{self.base_url}/models",
                headers={"Authorization": f"Bearer {self.api_key}"},
            )
            if resp.status_code != 200:
                return []
            data = resp.json()
        except Exception as exc:  # pragma: no cover - network dependent
            log.warning("nvidia.list_models failed", error=str(exc))
            return []
        cards: list[ModelCard] = []
        for m in data.get("data", []):
            mid = m.get("id", "")
            if not mid:
                continue
            vendor = mid.split("/")[0] if "/" in mid else ""
            cards.append(
                ModelCard(
                    id=mid,
                    vendor=vendor,
                    display_name=m.get("display_name") or m.get("name") or mid,
                    description=(m.get("description") or "")[:500],
                    capabilities={"chat"},
                    source="live",
                )
            )
        return cards

    # ---- embeddings ----
    async def embed(self, texts: list[str], model: Optional[str] = None) -> list[list[float]]:
        cfg = get_config()
        model = model or cfg.NVIDIA_EMBED_MODEL
        if not model:
            return []
        payload = {"model": model, "input": texts, "encoding_format": "float"}
        try:
            resp = await self.client.post(
                f"{self.base_url}/embeddings",
                json=payload,
                headers={"Authorization": f"Bearer {self.api_key}"},
            )
            resp.raise_for_status()
            data = resp.json()
        except Exception as exc:  # pragma: no cover
            log.warning("nvidia.embed failed", error=str(exc))
            return []
        return [d["embedding"] for d in data.get("data", [])]
