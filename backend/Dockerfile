# BrilliantPala agent backend — production image.
# Runs as a non-root user; code execution is additionally confined by the app itself.
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# System deps for lxml/bs4 wheels are covered by the slim image + wheels; git is useful for MCP stdio servers.
RUN apt-get update && apt-get install -y --no-install-recommends git curl \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY main.py ./main.py

# Unprivileged runtime user; data/workspaces are volumes in compose.
RUN useradd --create-home --uid 10001 agent \
    && mkdir -p /data /workspaces \
    && chown -R agent:agent /app /data /workspaces
USER agent

ENV DATA_DIR=/data WORKSPACE_ROOT=/workspaces BACKEND_HOST=0.0.0.0 BACKEND_PORT=8000

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
    CMD curl -fsS http://127.0.0.1:8000/healthz || exit 1

CMD ["uvicorn", "app.server:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
