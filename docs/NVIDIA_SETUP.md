# NVIDIA NIM setup

The backend talks to NVIDIA's hosted, OpenAI-compatible API. **No model is hardcoded** — the
catalogue is discovered live and merged with a curated capability map.

## 1. Get a key

1. Create an account at [build.nvidia.com](https://build.nvidia.com) (free tier available).
2. Go to **Settings → API Keys** and create a key (`NVIDIA_API_KEY`, starts with `nvapi-`).
3. Put it **only** in the backend environment (never in the Android app, never in git):

```bash
cd backend
cp .env.example .env
# edit .env:  NVIDIA_API_KEY=nvapi-...
```

## 2. What the backend calls

| Purpose | Endpoint |
|---|---|
| Chat + tool calling (streaming SSE) | `POST https://integrate.api.nvidia.com/v1/chat/completions` |
| Model discovery | `GET https://integrate.api.nvidia.com/v1/models` |
| Embeddings (memory retrieval) | `POST https://integrate.api.nvidia.com/v1/embeddings` |

Auth is `Authorization: Bearer $NVIDIA_API_KEY`. Tool calls use the OpenAI `tools` format;
`reasoning_effort` is passed through when a request sets it. Model availability/features vary
by model and engine — the catalogue refresh (daily, cached in `data/models.json`) marks live
models available and keeps curated capability tags (code, vision, long_context, tool_use, …).

## 3. Verify discovery

```bash
curl http://localhost:8000/models | head -c 600
curl 'http://localhost:8000/models?refresh=true'
```

Each entry carries `available`, `source` (`live`/`curated`) and capability labels shown in the
app's **Models** tab. With no key, curated models are listed but marked unavailable and routing
falls back to a curated chat model (calls will then fail auth — set the key).

## 4. Routing defaults (all optional)

Routing is capability-based per specialist: planner→reasoning, coder→code, browser→vision,
researcher/repo_analyst/summarizer→long context, verifier→reasoning+tools. You may pin models:

```ini
# backend/.env — leave blank for auto-routing
DEFAULT_MODEL=
PLANNER_MODEL=
CODER_MODEL=
RESEARCH_MODEL=
VISION_MODEL=
FAST_MODEL=
```

Per-task overrides: `model` on `POST /agent/run` / `POST /chat`, or pin one in the app (**Models**
tab radio, or **Settings → Pinned model**).

## 5. Embeddings / rerank for memory

`NVIDIA_EMBED_MODEL` defaults to `nvidia/nv-embedqa-e5-v5`. Memory retrieval is hybrid:
BM25-lite keyword search always works; when embeddings are reachable it reranks semantically.
Set `MEMORY_RERANK=false` to force keyword-only.
