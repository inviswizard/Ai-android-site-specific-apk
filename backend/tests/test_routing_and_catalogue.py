"""Model catalogue merging and capability-based routing."""
from __future__ import annotations

import pytest

from app.providers.catalogue import ModelCatalogue, set_catalogue
from app.routing.router import TaskProfile, route
from app.schemas import ModelCard
from tests.conftest import ScriptedProvider


class _LiveProvider(ScriptedProvider):
    async def list_models(self):
        return [
            ModelCard(id="vendor/live-code-1", vendor="vendor", capabilities={"chat", "code", "tool_use"}, source="live"),
            ModelCard(id="vendor/live-vision-1", vendor="vendor", capabilities={"chat", "vision"}, source="live"),
        ]


@pytest.mark.asyncio
async def test_catalogue_merges_live_with_curated(tmp_path):
    cat = ModelCatalogue(_LiveProvider(), cache_path=tmp_path / "models.json")
    await cat.refresh(force=True)
    assert cat.is_available("vendor/live-code-1")
    # curated entries survive the merge (capability map retained) but stay unavailable until live
    curated = cat.get("mistralai/codestral-22b-instruct-v0.1")
    assert curated is not None and "code" in curated.capabilities
    assert cat.get("vendor/live-vision-1") is not None


def _catalogue_with_live(tmp_path):
    cat = ModelCatalogue(_LiveProvider(), cache_path=tmp_path / "models.json")
    # simulate completed discovery synchronously
    for mid, caps in {
        "vendor/live-code-1": {"chat", "code", "tool_use"},
        "vendor/live-vision-1": {"chat", "vision"},
        "vendor/live-chat-1": {"chat", "tool_use", "reasoning"},
    }.items():
        cat.models[mid] = ModelCard(id=mid, vendor="vendor", capabilities=caps, available=True, source="live")
    set_catalogue(cat)
    return cat


def test_route_prefers_explicit_available_model(tmp_path):
    _catalogue_with_live(tmp_path)
    d = route(TaskProfile(preferred="vendor/live-chat-1"), specialist="general")
    assert d.model == "vendor/live-chat-1"
    assert "explicit" in d.reason


def test_route_coder_picks_code_capable(tmp_path):
    _catalogue_with_live(tmp_path)
    d = route(TaskProfile(needs_code=True, complexity="medium"), specialist="coder")
    assert d.card is not None and "code" in d.card.capabilities


def test_route_browser_requires_vision(tmp_path):
    _catalogue_with_live(tmp_path)
    d = route(TaskProfile(needs_vision=True), specialist="browser")
    assert d.card is not None and "vision" in d.card.capabilities


def test_route_falls_back_to_curated_when_nothing_live(tmp_path):
    cat = ModelCatalogue(ScriptedProvider(), cache_path=tmp_path / "models.json")
    set_catalogue(cat)  # nothing marked available (no key / discovery pending)
    d = route(TaskProfile(complexity="medium"), specialist="general")
    assert d.model  # never an empty model id
    assert d.card is not None and "chat" in d.card.capabilities
