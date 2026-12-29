"""Application configuration, loaded from environment / .env.

Nothing here is hardcoded as a usable secret. API keys are read from the environment or a
backend-side secrets store; the Android client never sees provider keys.
"""
from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

BACKEND_DIR = Path(__file__).resolve().parent.parent
ROOT_DIR = BACKEND_DIR.parent


def _resolve(env_name: str, default: Path) -> Path:
    val = os.environ.get(env_name)
    if not val:
        return default
    p = Path(val).expanduser()
    return p if p.is_absolute() else (BACKEND_DIR / p).resolve()


class Config:
    def __init__(self) -> None:
        # ---- NVIDIA (default provider) ----
        self.NVIDIA_API_BASE: str = os.environ.get(
            "NVIDIA_API_BASE", "https://integrate.api.nvidia.com/v1"
        )
        self.NVIDIA_API_KEY: str = os.environ.get("NVIDIA_API_KEY", "")
        self.NVIDIA_EMBED_MODEL: str = os.environ.get(
            "NVIDIA_EMBED_MODEL", "nvidia/nv-embedqa-e5-v5"
        )
        self.NVIDIA_RERANK_MODEL: str = os.environ.get(
            "NVIDIA_RERANK_MODEL", "nvidia/nv-rerankqa-mistral-4b-v3"
        )

        # ---- Backend ----
        self.BACKEND_HOST: str = os.environ.get("BACKEND_HOST", "0.0.0.0")
        self.BACKEND_PORT: int = int(os.environ.get("BACKEND_PORT", "8000"))
        self.APP_SECRET: str = os.environ.get("APP_SECRET", "")
        self.CLIENT_AUTH_REQUIRED: bool = (
            os.environ.get("CLIENT_AUTH_REQUIRED", "false").lower() == "true"
        )

        # ---- Storage ----
        self.DATA_DIR: Path = _resolve("DATA_DIR", BACKEND_DIR / "data")
        self.WORKSPACE_ROOT: Path = _resolve("WORKSPACE_ROOT", BACKEND_DIR / "workspaces")
        self.SECRETS_DIR: Path = _resolve("SECRETS_DIR", self.DATA_DIR / "secrets")
        self.MODELS_CACHE: Path = self.DATA_DIR / "models.json"
        for d in (self.DATA_DIR, self.WORKSPACE_ROOT, self.SECRETS_DIR):
            d.mkdir(parents=True, exist_ok=True)

        # ---- Model routing defaults (overridable per-task; discovered if empty) ----
        self.DEFAULT_MODEL: str = os.environ.get("DEFAULT_MODEL", "")
        self.PLANNER_MODEL: str = os.environ.get("PLANNER_MODEL", "")
        self.CODER_MODEL: str = os.environ.get("CODER_MODEL", "")
        self.RESEARCH_MODEL: str = os.environ.get("RESEARCH_MODEL", "")
        self.VISION_MODEL: str = os.environ.get("VISION_MODEL", "")
        self.FAST_MODEL: str = os.environ.get("FAST_MODEL", "")

        # ---- Agent limits ----
        self.MAX_ITERATIONS: int = int(os.environ.get("MAX_ITERATIONS", "25"))
        self.MAX_TOKENS: int = int(os.environ.get("MAX_TOKENS", "4096"))
        self.MAX_PLAN_STEPS: int = int(os.environ.get("MAX_PLAN_STEPS", "12"))
        self.REQUEST_TIMEOUT: float = float(os.environ.get("REQUEST_TIMEOUT", "120"))
        self.MAX_TOOL_OUTPUT_CHARS: int = int(os.environ.get("MAX_TOOL_OUTPUT_CHARS", "12000"))

        # ---- Memory ----
        self.MEMORY_RERANK: bool = os.environ.get("MEMORY_RERANK", "true").lower() == "true"
        self.MEMORY_TOP_K: int = int(os.environ.get("MEMORY_TOP_K", "12"))

        # ---- Network / security ----
        # If non-empty, tool HTTP is restricted to these domains (suffix match).
        allowed = os.environ.get("ALLOWED_TOOL_DOMAINS", "")
        self.ALLOWED_TOOL_DOMAINS: set[str] = {
            d.strip().lower() for d in allowed.split(",") if d.strip()
        }
        self.TOOL_HTTP_PROXY: str = os.environ.get("TOOL_HTTP_PROXY", "")
        self.TOOL_HTTPS_PROXY: str = os.environ.get("TOOL_HTTPS_PROXY", "")
        # Block egress to these CIDRs/subnets for tool fetches (SSRF protection).
        self.BLOCK_PRIVATE_EGRESS: bool = (
            os.environ.get("BLOCK_PRIVATE_EGRESS", "true").lower() == "true"
        )

        # ---- GitHub ----
        self.GITHUB_APP_ID: str = os.environ.get("GITHUB_APP_ID", "")
        self.GITHUB_APP_PRIVATE_KEY: str = os.environ.get("GITHUB_APP_PRIVATE_KEY", "")
        self.GITHUB_WEBHOOK_SECRET: str = os.environ.get("GITHUB_WEBHOOK_SECRET", "")
        self.GITHUB_ORG: str = os.environ.get("GITHUB_ORG", "")

        # ---- Benchmark (optional Anthropic reference) ----
        self.ANTHROPIC_API_KEY: str = os.environ.get("ANTHROPIC_API_KEY", "")
        self.ANTHROPIC_BASE_URL: str = os.environ.get(
            "ANTHROPIC_BASE_URL", "https://api.anthropic.com/v1"
        )

        # ---- Provider plug-ins (comma separated module specs) ----
        self.EXTRA_PROVIDERS: list[str] = [
            p.strip() for p in os.environ.get("EXTRA_PROVIDERS", "").split(",") if p.strip()
        ]


@lru_cache(maxsize=1)
def get_config() -> Config:
    return Config()
