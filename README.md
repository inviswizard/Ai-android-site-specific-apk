# BrilliantPala — Android Autonomous AI Agent (NVIDIA-powered)

A genuine multi-agent platform: a native **Android app** (Kotlin / Jetpack Compose) acting as the
control plane, and a **Python/FastAPI backend** that runs the agent harness — planning/injecting specialists,
intelligent NVIDIA model routing, deep research, domain-scoped browser crawling, sandboxed code
execution, persistent memory, GitHub integration, MCP plugins, and benchmarking. The backend —
not the phone — does the heavy lifting, so long-running tasks survive the app being closed.

> Research first: [`ARCHITECTURE_RESEARCH.md`](ARCHITECTURE_RESEARCH.md) records the investigated
> patterns, the adopt/adapt/reject decisions, and the NVIDIA NIM / MCP contracts this code follows.

## Architecture at a glance

```
┌──────────────────────────── Android (Kotlin/Compose) ────────────────────────────┐
│  Chat · Agent activity · Browser · GitHub · Plugins · Memory · Models · Settings  │
│  Retrofit REST + OkHttp SSE streaming · DataStore (non-secret prefs only)         │
└───────────────────────────────────┬──────────────────────────────────────────────┘
                                    │ HTTPS (your backend)
┌───────────────────────────────────▼──────────── FastAPI backend ─────────────────┐
│  Agent loop (plan + ReAct, budgets, approval gate, persisted/resumable state)     │
│  Specialists: planner researcher browser coder repo_analyst reviewer verifier     │
│  Router: capability-based model selection over a daily-refreshed NVIDIA catalogue │
│  Tools: filesystem · web_search/fetch · python_exec · memory · GitHub · MCP       │
│  Deep research pipeline · domain crawler · secret store (credentials server-side) │
└───────────────────────────────────┬──────────────────────────────────────────────┘
                                    │ OpenAI-compatible HTTPS
                    https://integrate.api.nvidia.com/v1  (models discovered live)
```

**Security posture (by design):** provider keys never live in the app; tool egress is
SSRF-guarded (private/reserved hosts blocked) and robots.txt-aware; CAPTCHA/login walls stop
for human intervention instead of being bypassed; destructive/external actions (file writes,
code execution, GitHub push/PR, MCP calls) require explicit on-device approval; nothing is
hardcoded — models are discovered from `GET /v1/models` and merged with a curated capability map.

## Repository layout

| Path | What |
|---|---|
| `backend/` | FastAPI service (`app/`), tests, Dockerfile, compose |
| `android/` | Kotlin/Jetpack Compose app (8 screens) + Gradle project |
| `ARCHITECTURE_RESEARCH.md` | Stage-1 research: findings, decisions, trade-offs |
| `docs/` | Setup & operation guides (NVIDIA, GitHub App, MCP, deployment, benchmarks) |

## Backend quick start (tested offline with fakes — 42 tests, no key needed)

```bash
cd backend
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # fill NVIDIA_API_KEY (see docs/NVIDIA_SETUP.md)
python -m pytest tests -q   # offline suite: fakes injected, no network/keys required
uvicorn app.server:app --host 0.0.0.0 --port 8000
```

Point the Android app at the backend (Settings tab, or build-time `-PBACKEND_URL=…`).
Emulator default is `http://10.0.2.2:8000`; a physical phone needs your LAN IP or a public HTTPS URL.

### Docker

```bash
cd backend && cp .env.example .env   # set NVIDIA_API_KEY + APP_SECRET
docker compose up --build -d
curl http://localhost:8000/healthz
```

## Android build

Requires JDK 17 and the Android SDK (API 35). This sandbox has neither, so the APK is built on
your machine / CI — the source is complete (see `android/README` notes in `docs/DEPLOYMENT.md`):

```bash
cd android
./gradlew assembleDebug -PBACKEND_URL=http://192.168.1.50:8000
adb install app/build/outputs/apk/debug/app-debug.apk
```

Release: `./gradlew assembleRelease` (add your signing config; never commit keystores).

## API surface (summary)

REST + SSE under the backend origin; full list in `docs/API.md` once generated from the OpenAPI
schema at `GET /openapi.json` (FastAPI serves interactive docs at `/docs`).

Key endpoints:
- `GET /healthz`, `GET /models?refresh=true`
- `POST /chat` — SSE token streaming
- `POST /agent/run` → `GET /agent/{id}/events` (SSE: plan/step/tool_call/tool_result/
  approval_required/message/done), `GET /agent`, `GET /agent/{id}`,
  `POST /agent/{id}/cancel|pause|resume|approve`
- `POST /research` — cited deep-research report
- `POST /browser/crawl` — domain-scoped crawl, exports markdown/json/csv
- `POST /github/connect`, `GET /github/repositories|file|pull-requests`, branch/commit/PR (approval-gated)
- `GET /plugins`, `GET/POST /plugins/mcp`, `POST /plugins/mcp/{name}/disconnect`
- `GET/POST /memory`, `POST /memory/search`, `DELETE /memory/{id}`
- `POST /benchmark` — configs: `nvidia_baseline`, `nvidia_full_harness`, optional `opus_reference`

## Guides

- [NVIDIA setup](docs/NVIDIA_SETUP.md) — key, dynamic discovery, routing defaults
- [GitHub App setup](docs/GITHUB_APP_SETUP.md) — least-privilege app vs PAT
- [MCP plugin guide](docs/MCP_GUIDE.md) — connecting stdio/HTTP servers, writing tools
- [Deployment](docs/DEPLOYMENT.md) — Docker, env template, hardening, Android build
- [Benchmarks](docs/BENCHMARKS.md) — task suite, deterministic evaluators, how to produce the report

## Honest scope notes

- Orchestration does **not** make a small model equal to frontier models; the benchmark suite
  measures the harness honestly (deterministic evaluators — code must run, citations must come
  from actually-fetched pages) against a baseline and, optionally, an Opus reference you supply a key for.
- `python_exec` runs in an isolated temp workspace with timeout/output caps; for multi-tenant
  hosting, run the backend container itself under your platform isolation (see deployment guide).
- The Android attachments composer marks files by name in this build; vision models route by
  capability once image payloads are wired through.
