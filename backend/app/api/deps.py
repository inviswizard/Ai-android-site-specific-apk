"""Thin dependency layer exposing runtime singletons to the API routes."""
from __future__ import annotations

from typing import Optional

from app.runtime import (
    Runtime,
    build_runtime,
    get_catalogue,
    get_engine,
    get_memory,
    get_provider,
    get_registry,
    get_runtime,
    make_tool_context,
)

__all__ = [
    "Runtime", "build_runtime", "get_catalogue", "get_engine", "get_memory",
    "get_provider", "get_registry", "get_runtime", "make_tool_context",
]

# Re-export for convenience.
_runtime: Optional[Runtime] = None


def init() -> Runtime:
    global _runtime
    _runtime = build_runtime()
    return _runtime
