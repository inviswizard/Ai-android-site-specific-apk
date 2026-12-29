"""Shared test fixtures. Everything runs offline: providers and HTTP transports are faked,
storage lives in a per-session temp directory, and no NVIDIA/GitHub credentials are needed.
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_DIR))

# Isolated storage must be set before app.config is first imported.
_TMP = Path(tempfile.mkdtemp(prefix="agent-tests-"))
os.environ.setdefault("DATA_DIR", str(_TMP / "data"))
os.environ.setdefault("WORKSPACE_ROOT", str(_TMP / "workspaces"))
os.environ.setdefault("SECRETS_DIR", str(_TMP / "data" / "secrets"))
os.environ.setdefault("APP_SECRET", "test-secret-do-not-use-in-prod")
os.environ.pop("NVIDIA_API_KEY", None)
os.environ.pop("ANTHROPIC_API_KEY", None)

import pytest  # noqa: E402

from app.providers.base import ChatRequest, Provider  # noqa: E402
from app.schemas import ChatMessage, ChatResult, ModelCard, Role, StreamChunk, ToolCall, Usage  # noqa: E402


def text_result(text: str, total_tokens: int = 10) -> ChatResult:
    return ChatResult(
        message=ChatMessage(role=Role.ASSISTANT, content=text),
        usage=Usage(prompt_tokens=total_tokens // 2, completion_tokens=total_tokens // 2, total_tokens=total_tokens),
        finish_reason="stop",
    )


def tool_result(name: str, arguments: dict, call_id: str = "call_1") -> ChatResult:
    return ChatResult(
        message=ChatMessage(
            role=Role.ASSISTANT,
            content="",
            tool_calls=[ToolCall(id=call_id, name=name, arguments=arguments)],
        ),
        usage=Usage(prompt_tokens=5, completion_tokens=5, total_tokens=10),
        finish_reason="tool_calls",
    )


class ScriptedProvider(Provider):
    """Fake provider that plays back a scripted list of ChatResults, in order.

    Used for both chat() (planning/research) and stream_chat() (agent loop). When the script is
    exhausted it answers with a harmless final message instead of hanging a test.
    """

    name = "fake"

    def __init__(self, script: list[ChatResult] | None = None) -> None:
        self.script = list(script or [])
        self.requests: list[ChatRequest] = []

    def _next(self) -> ChatResult:
        if self.script:
            return self.script.pop(0)
        return text_result("(script exhausted)")

    async def chat(self, req: ChatRequest) -> ChatResult:
        self.requests.append(req)
        return self._next()

    async def stream_chat(self, req: ChatRequest):
        self.requests.append(req)
        res = self._next()
        if res.message.content:
            yield StreamChunk(kind="content", content_delta=res.message.content)
        for tc in res.message.tool_calls or []:
            yield StreamChunk(kind="tool_call", tool_call=tc)
        yield StreamChunk(kind="usage", usage=res.usage)
        yield StreamChunk(kind="done", finish_reason=res.finish_reason)

    async def list_models(self) -> list[ModelCard]:
        return []

    async def embed(self, texts, model=None):
        return [[0.1 * (i + 1)] * 4 for i in range(len(texts))]


@pytest.fixture()
def fake_provider() -> ScriptedProvider:
    return ScriptedProvider()


@pytest.fixture()
def ws(tmp_path: Path) -> Path:
    d = tmp_path / "ws"
    d.mkdir(parents=True, exist_ok=True)
    return d
