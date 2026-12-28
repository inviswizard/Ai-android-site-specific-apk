# Architecture Research & Decisions — BrilliantPala Autonomous AI Agent

> Stage 1 deliverable (mandated by the prompt). This document records what was investigated,
> which architectural ideas were **adopted**, **adapted**, or **rejected**, and the major trade-offs.

## 1. Investigations performed

### NVIDIA NIM (primary inference provider)
Sources studied: `docs.nvidia.com/nim/large-language-models`, `docs.api.nvidia.com/nim`,
`build.nvidia.com/models`, plus third-party setup write-ups (Dec 2026 snapshots).

Key, verified facts that drove the design:
- **Hosted base URL:** `https://integrate.api.nvidia.com/v1`
- **Auth:** `Authorization: Bearer $NVIDIA_API_KEY` (OpenAI-compatible).
- **Endpoints:** `/v1/chat/completions`, `/v1/completions`, `/v1/responses`, `/v1/messages`,
  `/v1/models`, `/v1/embeddings`. Features depend on the model *and* the inference engine
  (vLLM vs SGLang); never assume every model implements every endpoint.
- **Streaming:** SSE, terminated by `data: [DONE]`. OpenAI delta format.
- **Tool calling:** OpenAI `tools` / `tool_choice` format. Enabled for Llama 3.1/3.2/3.3,
  Mistral, and (with detailed-thinking off) Llama Nemotron Nano/Super/Ultra.
- **Model IDs:** `vendor/model` form (e.g. `meta/llama-3.1-8b-instruct`,
  `mistralai/codestral-22b-instruct-v0.1`, `nvidia/nemotron-3-super-120b-a12b`). The catalogue
  changes continuously — **must be discovered at runtime, never hardcoded.**
- **Embeddings/rerank:** models such as `nvidia/nv-embedqa-e5-v5` (embed) and Nemotron rerank
  models exist; capability must be discovered, not assumed.
- **NeMo Agent Toolkit is EOL.** NeMo Fabric / Relay / Helix are newer but heavyweight and
  oriented to training/orchestration, not a lightweight Android-facing agent runtime.

### Anthropic / Claude (reference behaviour, not infrastructure)
Studied tool-use, MCP connector, web-search, code-execution, and computer-use docs. We **reproduce
functionality through public specs and our own tools** — we do not claim access to Anthropic's
private infra. MCP spec (2025-06-18 / 2025-11-25): JSON-RPC 2.0 over stdio or Streamable HTTP;
`tools/list` + `tools/call`; results carry `isError`; newer revisions dropped the `initialize`
handshake but the ecosystem still widely uses it, so our client performs it defensively.

### Open-source harnesses (ideas, not code copying)
- **OpenHands** — *adopted:* controller loop, delegate-to-specialist (subagent) pattern,
  human-in-the-loop approvals, action/observation event stream. *rejected:* their full
  container/UI stack (we keep workspaces minimal and backend-driven).
- **Aider** — *adopted:* SEARCH/REPLACE file-edit tool, repo map, test-driven modification loop.
  *adapted:* we use it as a *tool* inside our loop rather than a standalone CLI.
- **LangGraph** — *adopted:* explicit state graph + checkpointing for **resumable** tasks.
  *rejected:* pulling langgraph as a dependency; we implement a small, dependency-free state
  machine that persists to disk and resumes.
- **SWE-agent** — *adopted:* history-to-window context compaction, `submit`/verification step.
- **software-agent-sdk** — *adapted:* the idea of a typed tool interface + permission gating.

## 2. Adoption / adaptation / rejection summary

| Idea | Source | Decision |
|------|--------|----------|
| Plan-and-execute + ReAct hybrid loop | OpenHands/LangGraph | **Adopt** (core `agents/loop.py`) |
| Specialist agents (planner/coder/reviewer/verifier…) | OpenHands | **Adopt** (`agents/specialists.py`) |
| Disk-persisted, resumable task state | LangGraph/SWE-agent | **Adopt** (`agents/state.py`) |
| SEARCH/REPLACE file editing + repo map | Aider | **Adapt** into `tools/filesystem.py` + `github_tool.py` |
| MCP stdio/HTTP client | MCP spec | **Adopt** (`tools/mcp_client.py`) |
| Externalised tool execution on backend | All | **Adopt** (Android = control plane only) |
| Heavyweight container orchestration | OpenHands | **Reject**; use lightweight per-task sandbox + documented Docker option |
| NeMo Agent Toolkit | NVIDIA | **Reject** (EOL) |
| Claiming Opus-equivalence automatically | — | **Reject**; benchmark with real metrics instead |

## 3. Major trade-offs

1. **Android as control plane, Python/FastAPI backend for execution.** Running browser/coding/
   multi-agent workloads inside an Android process is infeasible and insecure. The backend keeps
   long-running tasks alive when the app is closed; the app reconnects via SSE/REST.
2. **Dependency-free orchestration.** We implement the agent loop, router, and state machine
   ourselves instead of vendoring LangGraph, keeping the runtime small and auditable.
3. **Provider abstraction with NVIDIA default.** All model access goes through `providers/base.py`
   so additional providers (OpenAI, local NIM, Anthropic-for-benchmark) slot in without touching
   the agent core.
4. **Discovered, never hardcoded, model IDs.** A `ModelCatalogue` refreshes daily (and manually),
   tags capabilities, and the `Router` picks models per-task — so a discontinued model never breaks
   the app.
5. **Testability via injection.** Provider and tools receive an injectable HTTP client / fakes, so
   the full agent loop is unit-tested offline (no API key, no network).
6. **Security built in.** No secrets in code; SSRF guard on all tool HTTP; path-traversal guard on
   filesystem; approval gate on destructive/externally-visible actions.
