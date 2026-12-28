"""Tool registry. Built-in tools plus dynamically registered MCP tools. Produces the OpenAI
`tools` array for the provider and resolves tool calls by name.
"""
from __future__ import annotations

from typing import Optional

from app.logging_setup import get_logger
from app.schemas import ToolCategory
from app.tools.base import Tool

log = get_logger("registry")


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, Tool] = {}

    def register(self, tool: Tool) -> None:
        if tool.name in self._tools:
            log.warning("tool_overwrite", name=tool.name)
        self._tools[tool.name] = tool

    def get(self, name: str) -> Optional[Tool]:
        return self._tools.get(name)

    def all(self) -> list[Tool]:
        return list(self._tools.values())

    def by_category(self, cat: ToolCategory) -> list[Tool]:
        return [t for t in self._tools.values() if t.category == cat]

    def names(self) -> list[str]:
        return sorted(self._tools.keys())

    def openai_tools(self, allowed: Optional[list[str]] = None) -> list[dict]:
        out = []
        for name, tool in self._tools.items():
            if allowed and name not in allowed:
                continue
            out.append(tool.to_openai())
        return out

    def schemas(self) -> list[dict]:
        return [
            {
                "name": t.name,
                "description": t.description,
                "category": t.category.value,
                "permission_required": t.permission_required,
                "input_schema": t.input_schema,
            }
            for t in self._tools.values()
        ]


# Module-level registry populated at startup.
registry = ToolRegistry()
