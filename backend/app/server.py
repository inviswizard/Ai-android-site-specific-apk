"""FastAPI application factory. Wires CORS, the API router, and startup runtime initialisation
(model catalogue refresh, tool registration) via a lifespan handler.
"""
from __future__ import annotations

import os
from contextlib import asynccontextmanager
from typing import AsyncIterator

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import deps
from app.api.routes import router
from app.config import get_config
from app.logging_setup import get_logger

log = get_logger("server")


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    rt = deps.init()
    # Refresh model catalogue (best-effort; works without a key via curated fallback).
    try:
        await rt.catalogue.refresh(force=False)
    except Exception as exc:  # pragma: no cover
        log.warning("catalogue_refresh_failed", error=str(exc))
    log.info("backend_started", models=len(rt.catalogue.all()), tools=len(rt.registry.names()))
    yield
    provider = getattr(rt, "provider", None)
    aclose = getattr(provider, "aclose", None)
    if aclose is not None:
        try:
            await aclose()
        except Exception:  # pragma: no cover
            pass


def create_app() -> FastAPI:
    cfg = get_config()
    app = FastAPI(
        title="BrilliantPala Autonomous AI Agent — Backend",
        version="1.0.0",
        description="NVIDIA-powered autonomous agent backend: planning, tools, memory, research, "
        "browser automation, GitHub, MCP plugins, and benchmarking.",
        lifespan=lifespan,
    )
    allowed = os.environ.get("ALLOWED_ORIGINS", "*").split(",")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=allowed,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.include_router(router)
    return app


app = create_app()
