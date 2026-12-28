"""NVIDIA provider against a fake OpenAI-compatible SSE transport (offline)."""
from __future__ import annotations

import json

import httpx
import pytest

from app.providers.base import ChatRequest
from app.providers.nvidia import NvidiaProvider
from app.schemas import ChatMessage, Role


def _sse(lines: list[dict]) -> str:
    return "".join(f"data: {json.dumps(x)}\n\n" for x in lines) + "data: [DONE]\n\n"


def _transport(handler):
    return httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="https://fake.test")


@pytest.mark.asyncio
async def test_stream_text_and_usage():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/chat/completions")
        assert request.headers["authorization"] == "Bearer test-key"
        body = _sse([
            {"choices": [{"delta": {"content": "Hello "}, "finish_reason": None}]},
            {"choices": [{"delta": {"content": "world"}, "finish_reason": None}]},
            {"choices": [{"delta": {}, "finish_reason": "stop"}],
             "usage": {"prompt_tokens": 3, "completion_tokens": 2, "total_tokens": 5}},
        ])
        return httpx.Response(200, text=body, headers={"content-type": "text/event-stream"})

    provider = NvidiaProvider(api_key="test-key", base_url="https://fake.test/v1", client=_transport(handler))
    req = ChatRequest(messages=[ChatMessage(role=Role.USER, content="hi")], model="vendor/model-x")
    res = await provider.chat(req)
    assert res.message.content == "Hello world"
    assert res.usage.total_tokens == 5
    assert res.finish_reason == "stop"


@pytest.mark.asyncio
async def test_stream_tool_call_accumulated_once():
    def handler(request: httpx.Request) -> httpx.Response:
        body = _sse([
            {"choices": [{"delta": {"tool_calls": [
                {"index": 0, "id": "call_9", "function": {"name": "python_exec", "arguments": "{\"code\": \"print(1)\"}"}},
            ]}, "finish_reason": None}]},
            {"choices": [{"delta": {}, "finish_reason": "tool_calls"}],
             "usage": {"prompt_tokens": 4, "completion_tokens": 3, "total_tokens": 7}},
        ])
        return httpx.Response(200, text=body)

    provider = NvidiaProvider(api_key="k", base_url="https://fake.test/v1", client=_transport(handler))
    req = ChatRequest(messages=[ChatMessage(role=Role.USER, content="run")], model="m", tools=[{"type": "function"}])
    res = await provider.chat(req)
    assert res.message.tool_calls is not None
    assert len(res.message.tool_calls) == 1  # regression: must not be flushed twice
    tc = res.message.tool_calls[0]
    assert tc.name == "python_exec"
    assert tc.arguments == {"code": "print(1)"}


@pytest.mark.asyncio
async def test_list_models_and_embed():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "meta/llama-3.3-70b-instruct"}, {"id": "x"}]})
        return httpx.Response(200, json={"data": [{"embedding": [0.1, 0.2]}, {"embedding": [0.3, 0.4]}]})

    provider = NvidiaProvider(api_key="k", base_url="https://fake.test/v1", client=_transport(handler))
    models = await provider.list_models()
    assert [m.id for m in models] == ["meta/llama-3.3-70b-instruct", "x"]
    assert models[0].vendor == "meta"
    vecs = await provider.embed(["a", "b"])
    assert vecs == [[0.1, 0.2], [0.3, 0.4]]
