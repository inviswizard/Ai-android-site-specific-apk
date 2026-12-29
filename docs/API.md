# Backend API reference

Base URL is your backend origin (e.g. `https://host:8000`). Interactive OpenAPI UI: `GET /docs`;
machine schema: `GET /openapi.json`. All payloads are JSON. SSE streams use
`Content-Type: text/event-stream` with `data: {json}` frames.

## Health & models

| Method & path | Description |
|---|---|
| `GET /healthz` | `{"status":"ok"}` |
| `GET /models?refresh=` | NVIDIA catalogue: live discovery merged with curated capabilities (`id`, `vendor`, `capabilities`, `available`, `source`) |

## Chat (streaming)

`POST /chat` `{messages:[{role,content}], model?, temperature?, max_tokens?, tools?, reasoning_effort?}`
→ SSE events: `{"type":"delta","content":…}`, `{"type":"tool_call","tool":…,"arguments":…}`, `{"type":"done","finish_reason":…}`.

## Agent tasks

| Endpoint | Description |
|---|---|
| `POST /agent/run` | `{task, specialist?, model?, max_iterations?, budget_tokens?, require_approval?=true, allow_tools?}` → `{task_id, status}`. Runs in background; state persisted after every step. |
| `GET /agent` | Task list (id/status/specialist/model) — used for reconnect history. |
| `GET /agent/{id}` | Full persisted state (plan, messages, usage, final answer). |
| `GET /agent/{id}/events` | SSE: replay + live `status/plan/step/tool_call/tool_result/message/approval_required/error/done`, ends with `stream_end`. |
| `POST /agent/{id}/cancel` · `/pause` · `/resume` | Lifecycle control; resume continues from persisted state. |
| `POST /agent/{id}/approve` | `{approval_id, approve}` — resolves the human-in-the-loop gate for destructive/external tools. |

Specialists: `general` (plans first), `planner`, `researcher`, `browser`, `coder`,
`repo_analyst`, `reviewer`, `verifier`, `summarizer`.

## Research & browser

| Endpoint | Description |
|---|---|
| `POST /research` | `{question, max_sources=8, max_searches=5, stream, model?}` → cited report (`answer`, `citations[]`, `gaps[]`, `sources[]`). Citations only for successfully fetched pages; challenged pages are flagged, never cited. |
| `POST /browser/crawl` | `{start_url, allowed_domain?, max_pages, max_depth, include_paths[], exclude_paths[], concurrency, delay_seconds, export}` → pages + export (`markdown`/`json`/`csv`); stops with `stopped_for_challenge=true` on CAPTCHA walls. Robots.txt respected; private hosts blocked. |

## GitHub (credentials server-side only)

`POST /github/connect` `{auth_kind:"pat"|"app", token?}` · `GET /github/repositories` ·
`GET /github/file?repo=&path=&ref=` · `POST /github/branch|commit|pull-request` (require
`approved=true` after the in-app approval) · `GET /github/pull-requests`.

## Plugins / MCP

`GET /plugins` (all tools incl. namespaced `mcp.<server>.<tool>`, with `permission_required` flags) ·
`GET /plugins/mcp` (connections) · `POST /plugins/mcp/connect`
`{name, transport:"stdio"|"http", command?, args?, env?, url?, headers?}` ·
`POST /plugins/mcp/{name}/disconnect`.

## Memory

`GET /memory?type=` · `POST /memory` `{type: conversation|user|project|knowledge|task, content, key?, tags?}`
(stable `key` upserts) · `POST /memory/search` `{query, type?, top_k?}` (keyword + optional semantic rerank) ·
`DELETE /memory/{id}`.

## Benchmarks

`POST /benchmark` `{configs:["nvidia_baseline","nvidia_full_harness"], include_opus, max_tasks?}`
→ per-config pass rate / avg tokens / avg seconds / per-task detail. See [BENCHMARKS.md](BENCHMARKS.md).
