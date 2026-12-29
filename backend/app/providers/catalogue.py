"""Model catalogue: dynamic discovery + curated fallbacks, capability tagging, daily refresh.

We never hardcode a single model in the application. Discovery merges the live `/v1/models`
response (when a key is present) with a curated capability map of known-good NVIDIA-hosted
models. Discontinued/unknown models are still kept (so the UI can show them as unavailable)
but routing prefers available, capability-matched models.
"""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Optional

from app.config import get_config
from app.logging_setup import get_logger, log_event
from app.schemas import ModelCard

log = get_logger("catalogue")

# Curated capability map. IDs are illustrative of the vendor/model form NVIDIA uses; the
# live catalogue is the source of truth and these are merged/validated at runtime.
CURATED: list[dict] = [
    {"id": "nvidia/llama-3.1-nemotron-70b-instruct", "caps": ["chat", "tool_use", "reasoning", "long_context"]},
    {"id": "nvidia/nemotron-3-super-120b-a12b", "caps": ["chat", "reasoning", "tool_use", "agentic"]},
    {"id": "nvidia/nemotron-3-ultra-550b-a55b", "caps": ["chat", "reasoning", "tool_use", "agentic"]},
    {"id": "nvidia/nemotron-3-nano-30b-a3b", "caps": ["chat", "fast", "tool_use"]},
    {"id": "meta/llama-3.3-70b-instruct", "caps": ["chat", "tool_use", "reasoning"]},
    {"id": "meta/llama-3.1-8b-instruct", "caps": ["chat", "fast", "tool_use"]},
    {"id": "meta/llama-3.2-90b-vision-instruct", "caps": ["chat", "vision"]},
    {"id": "microsoft/phi-3-vision-128k-instruct", "caps": ["chat", "vision", "fast"]},
    {"id": "mistralai/mistral-large-4-1t-a52b", "caps": ["chat", "reasoning", "tool_use", "long_context"]},
    {"id": "mistralai/codestral-22b-instruct-v0.1", "caps": ["chat", "code", "fast", "tool_use"]},
    {"id": "ibm/granite-34b-code-instruct", "caps": ["chat", "code", "tool_use"]},
    {"id": "deepseek-ai/deepseek-v4-pro", "caps": ["chat", "reasoning", "code", "tool_use"]},
    {"id": "openai/gpt-oss-120b", "caps": ["chat", "reasoning", "tool_use", "long_context"]},
    {"id": "moonshotai/kimi-k3.1-pro", "caps": ["chat", "code", "long_context", "tool_use"]},
    {"id": "nvidia/nv-embedqa-e5-v5", "caps": ["embed"]},
    {"id": "nvidia/nv-rerankqa-mistral-4b-v3", "caps": ["rerank"]},
]

CAP_DISPLAY = {
    "chat": "Chat",
    "vision": "Vision / image input",
    "embed": "Embeddings",
    "rerank": "Reranking",
    "reasoning": "Reasoning",
    "code": "Code generation",
    "long_context": "Long context (>=128k)",
    "tool_use": "Tool / function calling",
    "fast": "Low latency / small",
    "agentic": "Agentic / multi-step",
}


class ModelCatalogue:
    def __init__(self, provider, cache_path: Optional[Path] = None) -> None:
        self.provider = provider
        self.cache_path = cache_path or get_config().MODELS_CACHE
        self.models: dict[str, ModelCard] = {}
        self.last_refresh: float = 0.0
        self._load_cache()

    def _seed_curated(self) -> None:
        for entry in CURATED:
            mid = entry["id"]
            vendor = mid.split("/")[0] if "/" in mid else ""
            self.models.setdefault(
                mid,
                ModelCard(
                    id=mid,
                    vendor=vendor,
                    display_name=mid,
                    capabilities=set(entry["caps"]),
                    available=False,
                    source="curated",
                ),
            )

    def _load_cache(self) -> None:
        self._seed_curated()
        if self.cache_path.exists():
            try:
                data = json.loads(self.cache_path.read_text())
                self.last_refresh = data.get("last_refresh", 0.0)
                for m in data.get("models", []):
                    caps = set(m.get("capabilities", []))
                    existing = self.models.get(m["id"])
                    if existing:
                        existing.capabilities |= caps
                        existing.available = m.get("available", existing.available)
                        existing.display_name = m.get("display_name") or existing.display_name
                        existing.description = m.get("description") or existing.description
                        existing.context_window = m.get("context_window") or existing.context_window
                        existing.source = m.get("source", existing.source)
                    else:
                        self.models[m["id"]] = ModelCard(
                            id=m["id"],
                            vendor=m.get("vendor", ""),
                            display_name=m.get("display_name", m["id"]),
                            description=m.get("description", ""),
                            context_window=m.get("context_window", 0),
                            capabilities=caps,
                            available=m.get("available", False),
                            source=m.get("source", "cache"),
                        )
            except Exception as exc:  # pragma: no cover
                log.warning("catalogue cache load failed", error=str(exc))

    async def refresh(self, force: bool = False) -> dict:
        now = time.time()
        if not force and self.last_refresh and (now - self.last_refresh) < 24 * 3600:
            return {"refreshed": False, "count": len(self.models), "reason": "within 24h"}
        live = []
        try:
            live = await self.provider.list_models()
        except Exception as exc:  # pragma: no cover
            log.warning("catalogue live refresh failed", error=str(exc))
        for card in live:
            existing = self.models.get(card.id)
            if existing:
                existing.available = True
                existing.source = "live"
                existing.capabilities |= card.capabilities
                if card.display_name:
                    existing.display_name = card.display_name
                if card.description:
                    existing.description = card.description
            else:
                card.available = True
                self.models[card.id] = card
        self.last_refresh = now
        self._persist()
        log_event(log, "catalogue_refreshed", count=len(self.models), live=len(live))
        return {"refreshed": True, "count": len(self.models), "live": len(live)}

    def _persist(self) -> None:
        data = {
            "last_refresh": self.last_refresh,
            "models": [
                {
                    "id": m.id,
                    "vendor": m.vendor,
                    "display_name": m.display_name,
                    "description": m.description,
                    "context_window": m.context_window,
                    "capabilities": sorted(m.capabilities),
                    "available": m.available,
                    "source": m.source,
                }
                for m in self.models.values()
            ],
        }
        try:
            self.cache_path.write_text(json.dumps(data, indent=2))
        except Exception as exc:  # pragma: no cover
            log.warning("catalogue persist failed", error=str(exc))

    def all(self) -> list[ModelCard]:
        return list(self.models.values())

    def available(self) -> list[ModelCard]:
        return [m for m in self.models.values() if m.available and "chat" in m.capabilities]

    def get(self, model_id: str) -> Optional[ModelCard]:
        return self.models.get(model_id)

    def is_available(self, model_id: str) -> bool:
        m = self.models.get(model_id)
        return bool(m and m.available)

    def by_capability(self, cap: str) -> list[ModelCard]:
        return [m for m in self.available() if cap in m.capabilities]

    def capability_display(self, caps: set[str]) -> list[str]:
        return [CAP_DISPLAY.get(c, c) for c in sorted(caps)]


# Module-level singleton (set during app startup).
_catalogue: Optional[ModelCatalogue] = None


def set_catalogue(c: ModelCatalogue) -> None:
    global _catalogue
    _catalogue = c


def get_catalogue() -> ModelCatalogue:
    if _catalogue is None:  # pragma: no cover
        raise RuntimeError("catalogue not initialised")
    return _catalogue
