"""Intelligent model routing.

Selects a model per-task based on the task profile rather than always using the largest model.
Routing is data-driven from the catalogue capabilities and the operator's configured role models;
it falls back gracefully when a preferred model is unavailable.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from app.config import get_config
from app.logging_setup import get_logger, log_event
from app.providers.catalogue import get_catalogue
from app.schemas import ModelCard

log = get_logger("router")


@dataclass
class TaskProfile:
    complexity: str = "medium"  # low | medium | high
    needs_code: bool = False
    needs_research: bool = False
    needs_vision: bool = False
    needs_long_context: bool = False
    needs_tool_use: bool = True
    latency_sensitive: bool = False
    cost_limit: Optional[float] = None
    preferred: Optional[str] = None


# Profiles map to capability requirements and (optionally) a configured role model.
_ROLE_DEFAULTS = {
    "planner": ["reasoning", "tool_use"],
    "coder": ["code", "tool_use"],
    "researcher": ["long_context", "tool_use"],
    "reviewer": ["reasoning"],
    "verifier": ["reasoning", "tool_use"],
    "repo_analyst": ["long_context"],
    "browser": ["vision", "tool_use"],
    "summarizer": ["long_context"],
    "fast": ["fast"],
}


@dataclass
class RouteDecision:
    model: str
    reason: str
    card: Optional[ModelCard] = None


def _score(card: ModelCard, profile: TaskProfile) -> tuple[int, str]:
    caps = card.capabilities
    score = 0
    notes = []
    if profile.needs_code and "code" in caps:
        score += 40
        notes.append("code")
    if profile.needs_vision and "vision" in caps:
        score += 40
        notes.append("vision")
    if profile.needs_long_context and "long_context" in caps:
        score += 20
        notes.append("long_context")
    if profile.needs_research and ("long_context" in caps or "reasoning" in caps):
        score += 15
    if profile.needs_tool_use and "tool_use" in caps:
        score += 25
        notes.append("tool_use")
    if profile.complexity == "high" and "reasoning" in caps:
        score += 30
        notes.append("reasoning")
    if profile.latency_sensitive and "fast" in caps:
        score += 25
        notes.append("fast")
    if "chat" not in caps:
        score -= 1000  # not a chat model
    return score, "+".join(notes)


def route(profile: TaskProfile, specialist: Optional[str] = None) -> RouteDecision:
    cfg = get_config()
    cat = get_catalogue()

    # 1. Explicit override.
    if profile.preferred and cat.is_available(profile.preferred):
        card = cat.get(profile.preferred)
        return RouteDecision(model=profile.preferred, reason="explicit override", card=card)

    # 2. Configured role model.
    role_model = ""
    if specialist and hasattr(cfg, f"{specialist.upper()}_MODEL"):
        role_model = getattr(cfg, f"{specialist.upper()}_MODEL", "")
    if not role_model:
        role_model = cfg.DEFAULT_MODEL
    if role_model and cat.is_available(role_model):
        return RouteDecision(model=role_model, reason=f"configured {specialist or 'default'} model", card=cat.get(role_model))

    # 3. Capability-based selection.
    required = set(_ROLE_DEFAULTS.get(specialist or "", []))
    if profile.needs_code:
        required.add("code")
    if profile.needs_vision:
        required.add("vision")
    if profile.needs_long_context:
        required.add("long_context")
    if profile.complexity == "high":
        required.add("reasoning")
    if profile.needs_tool_use:
        required.add("tool_use")

    candidates = cat.available()
    scored = []
    for c in candidates:
        # specialist-driven hard requirement: vision for browser etc.
        if specialist == "browser" and "vision" not in c.capabilities:
            continue
        if specialist == "coder" and "code" not in c.capabilities:
            continue
        s, notes = _score(c, profile)
        if s <= -1000:
            continue
        # penalty for missing hard requirements
        missing = required - c.capabilities
        s -= 50 * len(missing)
        scored.append((s, c, notes))
    scored.sort(key=lambda x: x[0], reverse=True)
    if scored:
        best = scored[0][1]
        reason = f"capability match ({scored[0][2]})" + (
            f"; missing {sorted(required - best.capabilities)}" if (required - best.capabilities) else ""
        )
        log_event(log, "route_decision", model=best.id, reason=reason)
        return RouteDecision(model=best.id, reason=reason, card=best)

    # 4. Last resort: any available chat model.
    any_chat = [c for c in cat.available() if "chat" in c.capabilities]
    if any_chat:
        return RouteDecision(model=any_chat[0].id, reason="fallback to any chat model", card=any_chat[0])
    # 5. Discovery has not (yet) marked anything available (e.g. no API key configured):
    # fall back to the best curated chat card so callers get a sane model id and a clear
    # failure from the provider rather than an empty-model request.
    curated_chat = [c for c in cat.all() if "chat" in c.capabilities]
    if curated_chat:
        best = max(curated_chat, key=lambda c: len(c.capabilities))
        log_event(log, "route_decision", model=best.id, reason="curated fallback (discovery pending)")
        return RouteDecision(model=best.id, reason="curated fallback (no live-discovered model)", card=best)
    return RouteDecision(model="", reason="no available model", card=None)
