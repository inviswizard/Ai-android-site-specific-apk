"""Shared data schemas (internal + API). Pydantic models are used for API contracts;
lightweight dataclasses are used for internal streaming objects."""
from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Optional

from pydantic import BaseModel, Field


# ---------------------------------------------------------------------------
# Provider-facing internal types
# ---------------------------------------------------------------------------
class Role(str, Enum):
    SYSTEM = "system"
    USER = "user"
    ASSISTANT = "assistant"
    TOOL = "tool"


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any]
    # for streaming accumulation
    _raw: str = ""


@dataclass
class ChatMessage:
    role: Role
    content: str = ""
    tool_calls: Optional[list[ToolCall]] = None
    tool_call_id: Optional[str] = None
    name: Optional[str] = None


@dataclass
class Usage:
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0


@dataclass
class ChatResult:
    message: ChatMessage
    usage: Usage = field(default_factory=Usage)
    finish_reason: Optional[str] = None
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass
class StreamChunk:
    kind: str  # "content" | "tool_call" | "usage" | "done"
    content_delta: str = ""
    tool_call: Optional[ToolCall] = None
    usage: Optional[Usage] = None
    finish_reason: Optional[str] = None


@dataclass
class ModelCard:
    id: str
    vendor: str = ""
    display_name: str = ""
    description: str = ""
    context_window: int = 0
    capabilities: set[str] = field(default_factory=set)  # chat, vision, embed, rerank, reasoning, code, long_context, tool_use, fast
    available: bool = True
    source: str = "curated"  # curated | live


# ---------------------------------------------------------------------------
# Tool / capability descriptors
# ---------------------------------------------------------------------------
class ToolCategory(str, Enum):
    RESEARCH = "research"
    BROWSER = "browser"
    CODE = "code"
    FILESYSTEM = "filesystem"
    GITHUB = "github"
    MEMORY = "memory"
    MCP = "mcp"
    SYSTEM = "system"


# ---------------------------------------------------------------------------
# Agent events (streamed to the client over SSE)
# ---------------------------------------------------------------------------
class AgentEventType(str, Enum):
    STATUS = "status"
    PLAN = "plan"
    STEP = "step"
    TOOL_CALL = "tool_call"
    TOOL_RESULT = "tool_result"
    MESSAGE = "message"
    APPROVAL_REQUIRED = "approval_required"
    ERROR = "error"
    DONE = "done"


class AgentEvent(BaseModel):
    type: str
    data: dict[str, Any] = Field(default_factory=dict)
    ts: float = Field(default_factory=time.time)


# ---------------------------------------------------------------------------
# API request/response models
# ---------------------------------------------------------------------------
class ChatRequest(BaseModel):
    messages: list[dict[str, Any]]
    model: Optional[str] = None
    stream: bool = True
    temperature: float = 0.5
    max_tokens: int = 4096
    tools: Optional[list[dict[str, Any]]] = None
    reasoning_effort: Optional[str] = None


class ChatMessageOut(BaseModel):
    role: str
    content: str
    tool_calls: Optional[list[dict[str, Any]]] = None


class ChatResponse(BaseModel):
    model: str
    message: ChatMessageOut
    usage: dict[str, int] = {}


class ModelInfoOut(BaseModel):
    id: str
    vendor: str = ""
    display_name: str = ""
    description: str = ""
    context_window: int = 0
    capabilities: list[str] = []
    available: bool = True
    source: str = ""


class AgentRunRequest(BaseModel):
    task: str
    task_id: Optional[str] = None
    model: Optional[str] = None
    specialist: Optional[str] = None  # planner, researcher, coder, reviewer, verifier, repo_analyst, browser, summarizer
    max_iterations: Optional[int] = None
    budget_tokens: Optional[int] = None
    require_approval: bool = True
    allow_tools: Optional[list[str]] = None
    skill_id: Optional[str] = None  # built-in or imported skill (see GET /skills)
    workspace: Optional[str] = None
    context: dict[str, Any] = Field(default_factory=dict)


class SkillImportRequest(BaseModel):
    name: Optional[str] = None
    content: Optional[str] = None  # raw SKILL.md markdown
    github_url: Optional[str] = None  # public GitHub blob/repo/raw URL containing SKILL.md


class ToolCallRequest(BaseModel):
    tool_call_id: Optional[str] = None
    approval_id: Optional[str] = None  # alias accepted from clients; either id resolves the gate
    approve: bool
    override_arguments: Optional[dict[str, Any]] = None


class ResearchRequest(BaseModel):
    question: str
    max_sources: int = 8
    max_searches: int = 5
    domains: Optional[list[str]] = None
    model: Optional[str] = None
    stream: bool = True


class CrawlRequest(BaseModel):
    start_url: str
    allowed_domain: Optional[str] = None
    max_pages: int = 50
    max_depth: int = 3
    include_paths: list[str] = Field(default_factory=list)
    exclude_paths: list[str] = Field(default_factory=list)
    concurrency: int = 4
    delay_seconds: float = 0.5
    content_types: list[str] = Field(default_factory=lambda: ["text/html"])
    export: str = "markdown"  # markdown | json | csv


class GitHubConnectRequest(BaseModel):
    auth_kind: str = "pat"  # pat | app
    token: Optional[str] = None  # for PAT; backend stores encrypted, never returns it


class McpConnectRequest(BaseModel):
    name: str
    transport: str = "stdio"  # stdio | http
    command: Optional[str] = None
    args: list[str] = Field(default_factory=list)
    env: dict[str, str] = Field(default_factory=dict)
    url: Optional[str] = None
    headers: dict[str, str] = Field(default_factory=dict)


class BenchmarkRunRequest(BaseModel):
    suite: Optional[str] = "default"
    configs: list[str] = Field(default_factory=lambda: ["nvidia_baseline", "nvidia_full_harness"])
    include_opus: bool = False
    max_tasks: Optional[int] = None


def new_id(prefix: str = "id") -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"
