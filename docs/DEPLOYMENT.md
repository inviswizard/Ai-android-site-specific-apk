# Deployment guide

## Backend (Docker, recommended)

```bash
cd backend
cp .env.example .env
# REQUIRED: NVIDIA_API_KEY, APP_SECRET (long random). OPTIONAL: GitHub App creds, ALLOWED_TOOL_DOMAINS.
docker compose up --build -d
curl http://localhost:8000/healthz
```

- Image: `python:3.12-slim`, non-root user, healthcheck on `/healthz`.
- State: named volumes `agent_data` (task state, memory, model cache, secrets, benchmark history)
  and `agent_workspaces` (per-task sandboxes). Back these up; losing them loses resumable tasks.
- Limits in compose: 2 GB RAM / 2 CPU. Scale workers only after checking shared-state assumptions
  (task queues are in-process; run **one** instance per data volume, or externalise state).

### Environment reference (template: `backend/.env.example`)

| Variable | Purpose |
|---|---|
| `NVIDIA_API_KEY` | **Required.** Hosted NIM key; backend-only. |
| `NVIDIA_API_BASE` | Default `https://integrate.api.nvidia.com/v1` |
| `APP_SECRET` | Derives the at-rest secret-store key. Set a long random value; losing it loses stored PATs. |
| `BACKEND_HOST/PORT` | Bind values (container serves 8000) |
| `*_MODEL` (DEFAULT/PLANNER/CODER/RESEARCH/VISION/FAST) | Optional routing pins; blank = auto-route by capability |
| `MAX_ITERATIONS`, `MAX_TOKENS`, `MAX_PLAN_STEPS`, `REQUEST_TIMEOUT`, `MAX_TOOL_OUTPUT_CHARS` | Agent budgets |
| `MEMORY_RERANK`, `MEMORY_TOP_K` | Retrieval behaviour |
| `ALLOWED_TOOL_DOMAINS` | Optional egress allow-list for web tools (comma-separated suffixes) |
| `BLOCK_PRIVATE_EGRESS` | SSRF guard toggle (keep `true`) |
| `GITHUB_APP_ID`, `GITHUB_APP_PRIVATE_KEY`, `GITHUB_WEBHOOK_SECRET`, `GITHUB_ORG` | GitHub App auth |
| `ANTHROPIC_API_KEY` | Optional; only enables the benchmark's Opus reference config |
| `DATA_DIR`, `WORKSPACE_ROOT`, `SECRETS_DIR` | Storage paths (volumes in Docker) |
| `ALLOWED_ORIGINS` | CORS origins for the API (default `*`; tighten in production) |

### Hardening checklist

1. Terminate TLS in front (reverse proxy / platform ingress); point the app at `https://…`.
2. Set `ALLOWED_ORIGINS` to your real origins; keep `BLOCK_PRIVATE_EGRESS=true`.
3. Consider `ALLOWED_TOOL_DOMAINS` if web access should be scoped.
4. Mount a real secrets manager over `SECRETS_DIR` (Vault/AWS SM) — the built-in store is
   obfuscation-grade, documented as such in `app/security.py`.
5. `python_exec` is confined to per-task temp workdirs with timeouts/output caps and no injected
   credentials; container/platform isolation provides the outer boundary. Never run two tenants'
   tasks in one process without isolation review.

## Backend (bare metal / dev)

```bash
cd backend && python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
uvicorn app.server:app --host 0.0.0.0 --port 8000
```

Verify: `curl localhost:8000/healthz`, `/models`, `/docs` (OpenAPI UI). Run tests:
`python -m pytest tests -q` (offline; fakes injected).

## Android build (on a machine with JDK 17 + Android SDK 35)

```bash
cd android
./gradlew assembleDebug -PBACKEND_URL=http://192.168.1.50:8000
adb install app/build/outputs/apk/debug/app-debug.apk
./gradlew testDebugUnitTest      # DTO contract tests
```

- Emulator backend URL default: `http://10.0.2.2:8000` (host loopback from emulator).
- Physical device: LAN IP or your public HTTPS backend. Cleartext (http) is enabled in the
  manifest for LAN development — remove `usesCleartextTraffic` for store releases.
- Release: `./gradlew assembleRelease` with your signing config in `~/.gradle/gradle.properties`
  or CI secrets. **Never commit keystores, `local.properties`, or any API key.** The app contains
  no provider credentials by design; `BuildConfig.BACKEND_URL` is just an endpoint.

## GitHub Actions APK release (primary build path)

Workflow: **`.github/workflows/build-android-release.yml`** (“Build Android APK & Release”).

- **Push** to `main` or the working branch → compiles `assembleRelease` + runs `testDebugUnitTest`, uploads the APK as a workflow artifact.
- **Push a tag** like `v1.0.0` → same build, then creates/updates the **GitHub Release** with `BrilliantPalaAgent-<tag>.apk` attached.
- **Manual**: Actions tab → *Build Android APK & Release* → *Run workflow* (`create_release=true`, optional `release_tag` / `backend_url` inputs) → Release published with the APK.

The runner installs JDK 17 + Android SDK 35, generates the Gradle wrapper (8.9) if absent, and builds. Optional Play-ready signing via repo secrets `ANDROID_KEYSTORE_BASE64`, `ANDROID_STORE_PASSWORD`, `ANDROID_KEY_ALIAS`, `ANDROID_KEY_PASSWORD`; without them the published APK is debug-signed so it installs directly (sideload). Never commit keystores.

## Operations

- **Model catalogue**: refreshes daily from NVIDIA; force with `GET /models?refresh=true`.
- **Task state**: `data/tasks/<id>.json` after every step; `POST /agent/{id}/resume` continues
  interrupted work, and the app's Agent tab history reconnects to anything still running.
- **Memory**: `data/memory.jsonl` (typed records, key-upserts). Browse/delete in-app.
- **Benchmarks**: results append to `data/benchmark_history.jsonl` (see BENCHMARKS.md).
