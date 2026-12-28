"""Memory tools: let the agent store and retrieve persistent, categorised memory.

Memory types: conversation, user, project, knowledge, task. Retrieval is keyword + (optional)
semantic via the provider embeddings + rerank.
"""
from __future__ import annotations

from typing import Any

from app.schemas import ToolCategory
from app.tools.base import Tool, ToolContext, ToolResult

_VALID_TYPES = {"conversation", "user", "project", "knowledge", "task"}


class StoreMemoryTool(Tool):
    name = "store_memory"
    description = "Persist a fact, decision, preference, or note into a typed memory store."
    category = ToolCategory.MEMORY
    input_schema = {
        "type": "object",
        "properties": {
            "type": {"type": "string", "enum": sorted(_VALID_TYPES)},
            "content": {"type": "string"},
            "key": {"type": "string", "description": "Optional stable key for upsert/replace."},
            "tags": {"type": "array", "items": {"type": "string"}},
        },
        "required": ["type", "content"],
    }

    async def run(self, arguments: dict[str, Any], ctx: ToolContext) -> ToolResult:
        if ctx.memory is None:
            return ToolResult(ok=False, output="Memory not available.", is_error=True)
        mtype = arguments["type"]
        if mtype not in _VALID_TYPES:
            return ToolResult(ok=False, output=f"invalid memory type {mtype}", is_error=True)
        rec = await ctx.memory.store(
            mtype, arguments["content"], key=arguments.get("key"), tags=arguments.get("tags", [])
        )
        return ToolResult(ok=True, output=f"Stored {mtype} memory id={rec['id']}", structured=rec)


class SearchMemoryTool(Tool):
    name = "search_memory"
    description = "Search stored memory by semantic/keyword query and return the most relevant items."
    category = ToolCategory.MEMORY
    input_schema = {
        "type": "object",
        "properties": {
            "query": {"type": "string"},
            "type": {"type": "string", "enum": sorted(_VALID_TYPES) + ["all"]},
            "top_k": {"type": "integer", "description": "Default 5."},
        },
        "required": ["query"],
    }

    async def run(self, arguments: dict[str, Any], ctx: ToolContext) -> ToolResult:
        if ctx.memory is None:
            return ToolResult(ok=False, output="Memory not available.", is_error=True)
        mtype = arguments.get("type", "all")
        results = await ctx.memory.search(
            arguments["query"], mtype=mtype if mtype != "all" else None, top_k=int(arguments.get("top_k", 5))
        )
        lines = []
        for r in results:
            lines.append(f"[{r['type']}] {r['content']}")
        return ToolResult(
            ok=True, output="\n---\n".join(lines) or "(no matches)", structured={"results": results}
        )


def register_memory_tools(reg) -> None:
    reg.register(StoreMemoryTool())
    reg.register(SearchMemoryTool())
