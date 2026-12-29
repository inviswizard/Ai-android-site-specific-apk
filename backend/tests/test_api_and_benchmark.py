"""HTTP API surface (TestClient, fake provider injected) and benchmark evaluators/runner."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.benchmark.runner import run_benchmark
from app.benchmark.suite import _eval_citations, _eval_code, all_tasks
from app.server import create_app
from tests.conftest import ScriptedProvider, text_result


@pytest.fixture(scope="module")
def client():
    app = create_app()
    with TestClient(app) as c:
        yield c


def test_health_and_models(client):
    assert client.get("/healthz").json() == {"status": "ok"}
    models = client.get("/models").json()
    assert isinstance(models, list) and len(models) > 0
    assert all({"id", "capabilities"} <= set(m) for m in models)


def test_plugins_and_memory_roundtrip(client):
    tools = client.get("/plugins").json()["tools"]
    names = {t["name"] for t in tools}
    assert {"web_search", "web_fetch", "python_exec", "read_file"} <= names
    assert client.post("/memory", json={"type": "user", "content": "Likes Kotlin", "key": "pref:lang"}).status_code == 200
    res = client.post("/memory/search", json={"query": "Kotlin preference", "top_k": 3}).json()
    assert res["results"] and "Kotlin" in res["results"][0]["content"]
    items = client.get("/memory", params={"type": "user"}).json()["items"]
    rec = [i for i in items if i.get("key") == "pref:lang"][0]
    assert client.delete(f"/memory/{rec['id']}").json()["deleted"] is True


def test_agent_run_sse_with_fake_provider(client):
    import app.runtime as runtime_mod

    rt = runtime_mod.get_runtime()
    fake = ScriptedProvider([text_result("1. think\n2. answer"), text_result("Final from API test.")])
    rt.provider = fake
    rt.engine.provider = fake

    run = client.post("/agent/run", json={"task": "say something", "require_approval": False})
    assert run.status_code == 200
    task_id = run.json()["task_id"]
    events = client.get(f"/agent/{task_id}/events")
    assert events.status_code == 200
    body = events.text
    assert "Final from API test." in body
    state = client.get(f"/agent/{task_id}").json()
    assert state["status"] == "done"
    assert state["final_answer"] == "Final from API test."


def test_benchmark_evaluators_are_deterministic():
    good = "```python\ndef fib(n):\n    a,b=0,1\n    for _ in range(n): a,b=b,a+b\n    return a\nprint(fib(10))\n```"
    passed, _ = _eval_code("write fib", good, [])
    assert passed
    passed, detail = _eval_code("write fib", "no code here", [])
    assert not passed
    passed, _ = _eval_citations("q", "See https://example.com/x", ["web_search"])
    assert passed
    passed, _ = _eval_citations("q", "See https://example.com/x", [])  # cites without searching
    assert not passed
    assert len(all_tasks()) >= 4


@pytest.mark.asyncio
async def test_benchmark_runner_with_fake_providers(tmp_path):
    fib_code = "```python\ndef fib(n):\n    a,b=0,1\n    for _ in range(n): a,b=b,a+b\n    return a\nprint(fib(10))\n```"
    provider = ScriptedProvider([text_result(fib_code)])
    summary = await run_benchmark(
        engine=None, provider=provider, configs=["nvidia_baseline"],
        suite=[all_tasks()[0]], include_opus=False,
    )
    cfg = summary["configs"]["nvidia_baseline"]
    assert cfg["tasks"][0]["passed"] is True
    assert cfg["pass_rate"] == 1.0
