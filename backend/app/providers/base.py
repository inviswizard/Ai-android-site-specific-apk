"""Provider abstraction. NVIDIA is the default; others (local NIM, OpenAI-compatible,
Anthropic-for-benchmark) can be added without touching the agent core.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import AsyncIterator, Optional

from app.schemas import ChatMessage, ChatResult, ModelCard, StreamChunk, Usage


class ChatRequest:
    """Transport-agnostic chat request passed to providers."""

    def __init__(
        self,
        messages: list[ChatMessage],
        model: str,
        *,
        tools: Optional[list[dict]] = None,
        tool_choice: str = "auto",
        temperature: float = 0.5,
        max_tokens: int = 4096,
        stream: bool = False,
        stop: Optional[list[str]] = None,
        reasoning_effort: Optional[str] = None,
        extra: Optional[dict] = None,
    ) -> None:
        self.messages = messages
        self.model = model
        self.tools = tools
        self.tool_choice = tool_choice
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.stream = stream
        self.stop = stop
        self.reasoning_effort = reasoning_effort
        self.extra = extra or {}


class Provider(ABC):
    name: str = "base"

    @abstractmethod
    async def chat(self, req: ChatRequest) -> ChatResult:
        """Non-streaming completion."""

    @abstractmethod
    async def stream_chat(self, req: ChatRequest) -> AsyncIterator[StreamChunk]:
        """Streaming completion yielding content / tool_call / usage chunks."""

    @abstractmethod
    async def list_models(self) -> list[ModelCard]:
        """Live model discovery."""

    @abstractmethod
    async def embed(self, texts: list[str], model: Optional[str] = None) -> list[list[float]]:
        """Return an embedding vector per input text."""
