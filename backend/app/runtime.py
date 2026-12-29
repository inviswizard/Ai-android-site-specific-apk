"""Runtime wiring: builds the provider, catalogue, tool registry, memory store, and agent engine.

Called once at startup. Everything is a singleton so the API layer and background tasks share state.
"""
from __future__ import annotations

import asyncio
import math
from typing import Optional

from app.agents.loop import AgentEngine
from app.config import get_config
from app.logging_setup import get_logger, log_event
from app.memory.store import MemoryStore
from app.providers.base import Provider
from app.providers.catalogue import ModelCatalogue, set_catalogue
from app.providers.nvidia import NvidiaProvider
from app.tools.base import ToolContext
from app.tools.registry import ToolRegistry, registry as global_registry
from app.tools import filesystem, web_fetch, web_search, code_exec, memory_tool, github_tool

log = get_logger("runtime")


class Runtime:
    def __init__(
        self,
        provider: Provider,
        registry: ToolRegistry,
        memory: MemoryStore,
        catalogue: ModelCatalogue,
        engine: AgentEngine,
    ) -> None:
        self.provider = provider
        self.registry = registry
        self.memory = memory
        self.catalogue = catalogue
        self.engine = engine


_RUNTIME: Optional[Runtime] = None


def _build_memory(provider: Provider) -> MemoryStore:
    cfg = get_config()

    async def embed_fn(texts):
        try:
            return await provider.embed(texts)
        except Exception:
            return []

    async def rerank_fn(query: str, docs: list[str]):
        try:
            vecs = await provider.embed([query] + docs)
            if not vecs or len(vecs) != len(docs) + 1:
                return [0.0] * len(docs)
            q = vecs[0]

            def cos(a, b):
                dot = sum(x * y for x, y in zip(a, b))
                na = math.sqrt(sum(x * x for x in a)) or 1e-9
                nb = math.sqrt(sum(x * x for x in b)) or 1e-9
                return dot / (na * nb)

            return [cos(q, d) for d in vecs[1:]]
        except Exception:
            return [0.0] * len(docs)

    return MemoryStore(embed_fn=embed_fn if cfg.NVIDIA_EMBED_MODEL else None, rerank_fn=rerank_fn if cfg.MEMORY_RERANK else None)


def build_runtime() -> Runtime:
    global _RUNTIME
    cfg = get_config()
    provider = NvidiaProvider()
    catalogue = ModelCatalogue(provider)
    set_catalogue(catalogue)

    registry = global_registry
    filesystem.register_filesystem_tools(registry)
    web_search.register_search_tool(registry)
    web_fetch.register_research_tools(registry)
    code_exec.register_code_tool(registry)
    memory_tool.register_memory_tools(registry)
    github_tool.register_github_tools(registry)

    memory = _build_memory(provider)
    engine = AgentEngine(provider, registry, memory)

    _RUNTIME = Runtime(provider, registry, memory, catalogue, engine)
    return _RUNTIME


def get_runtime() -> Runtime:
    if _RUNTIME is None:  # pragma: no cover
        return build_runtime()
    return _RUNTIME


def get_engine() -> AgentEngine:
    return get_runtime().engine


def get_registry() -> ToolRegistry:
    return get_runtime().registry


def get_memory() -> MemoryStore:
    return get_runtime().memory


def get_catalogue() -> ModelCatalogue:
    return get_runtime().catalogue


def get_provider() -> Provider:
    return get_runtime().provider


def make_tool_context(workspace=None, user_id: str = "default", require_approval: bool = False) -> ToolContext:
    cfg = get_config()
    return ToolContext(
        workspace=workspace or (cfg.WORKSPACE_ROOT / "adhoc"),
        user_id=user_id,
        require_approval=require_approval,
        memory=get_memory(),
        config=cfg,
    )
