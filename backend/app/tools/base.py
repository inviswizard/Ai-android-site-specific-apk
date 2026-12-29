"""Tool interface + result types. Every built-in tool and every MCP-exposed tool implements
this contract, so the agent loop and approval gating are uniform.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Optional

from app.config import get_config
from app.schemas import ToolCategory


@dataclass
class ToolResult:
    ok: bool
    output: str
    structured: Optional[dict[str, Any]] = None
    is_error: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {"ok": self.ok, "output": self.output, "is_error": self.is_error}


@dataclass
class ToolContext:
    """Everything a tool is allowed to touch. Tools never receive raw provider credentials."""

    workspace: Any  # pathlib.Path
    user_id: str = "default"
    require_approval: bool = True
    approval_fn: Optional[Callable[["ApprovalRequest"], Awaitable[bool]]] = None
    memory: Any = None  # MemoryStore
    config: Any = None
    extra: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.config is None:
            self.config = get_config()


@dataclass
class ApprovalRequest:
    tool_name: str
    arguments: dict[str, Any]
    reason: str = ""


class Tool(ABC):
    name: str = "tool"
    description: str = ""
    category: ToolCategory = ToolCategory.SYSTEM
    input_schema: dict = {"type": "object", "properties": {}}
    permission_required: bool = False  # set True for destructive / externally-visible actions

    @abstractmethod
    async def run(self, arguments: dict[str, Any], ctx: ToolContext) -> ToolResult:
        ...

    def to_openai(self) -> dict:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.input_schema,
            },
        }
