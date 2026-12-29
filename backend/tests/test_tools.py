"""Built-in tools: filesystem safety, sandboxed execution, memory, web fetch/search (fake HTTP)."""
from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from app.memory.store import MemoryStore
from app.tools.base import ToolContext
from app.tools.code_exec import PythonExecTool
from app.tools.filesystem import EditFileTool, ListFilesTool, ReadFileTool, WriteFileTool
from app.tools.web_fetch import WebFetchTool
from app.tools.web_search import WebSearchTool


def _ctx(ws: Path, memory=None) -> ToolContext:
    return ToolContext(workspace=ws, user_id="test", require_approval=False, memory=memory)


@pytest.mark.asyncio
async def test_filesystem_roundtrip_and_edit_once(ws):
    ctx = _ctx(ws)
    assert (await WriteFileTool().run({"path": "a/b.txt", "content": "hello world"}, ctx)).ok
    res = await ReadFileTool().run({"path": "a/b.txt"}, ctx)
    assert res.ok and "hello world" in res.output
    # ambiguous edit is refused, unique edit applies
    assert (await WriteFileTool().run({"path": "dup.txt", "content": "x x"}, ctx)).ok
    bad = await EditFileTool().run({"path": "dup.txt", "old_text": "x", "new_text": "y"}, ctx)
    assert not bad.ok
    good = await EditFileTool().run({"path": "a/b.txt", "old_text": "world", "new_text": "there"}, ctx)
    assert good.ok
    listing = await ListFilesTool().run({}, ctx)
    assert "a/b.txt" in listing.output
    # traversal refused
    esc = await ReadFileTool().run({"path": "../../etc/passwd"}, ctx)
    assert not esc.ok


@pytest.mark.asyncio
async def test_python_exec_runs_and_times_out(ws):
    ctx = _ctx(ws)
    tool = PythonExecTool()
    ok = await tool.run({"code": "print(6*7)"}, ctx)
    assert ok.ok and "42" in ok.output
    bad = await tool.run({"code": "raise SystemExit(3)"}, ctx)
    assert not bad.ok
    slow = await tool.run({"code": "import time; time.sleep(10)", "timeout": 1}, ctx)
    assert not slow.ok and "timed out" in slow.output


@pytest.mark.asyncio
async def test_memory_store_search_upsert_delete(tmp_path):
    mem = MemoryStore(path=tmp_path / "mem.jsonl")
    await mem.store("user", "Prefers dark mode and Pune weather updates")
    await mem.store("project", "Backend is FastAPI on port 8000")
    hits = await mem.search("dark mode preference")
    assert hits and "dark mode" in hits[0]["content"]
    # upsert by key replaces instead of duplicating
    await mem.store("user", "Prefers light mode", key="ui:theme")
    await mem.store("user", "Prefers dark mode again", key="ui:theme")
    reloaded = MemoryStore(path=tmp_path / "mem.jsonl")
    themed = [r for r in reloaded.list_all("user") if r.get("key") == "ui:theme"]
    assert len(themed) == 1 and themed[0]["content"] == "Prefers dark mode again"
    assert reloaded.delete(themed[0]["id"])
    assert not reloaded.delete("mem_missing")


@pytest.mark.asyncio
async def test_web_fetch_extracts_and_detects_challenge(ws):
    page = "<html><head><title>Example Domain</title></head><body><h1>Example</h1><p>Reusable content.</p></body></html>"

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nAllow: /\n")
        if "captcha" in request.url.path:
            return httpx.Response(403, text="Please verify you are human - captcha")
        return httpx.Response(200, text=page)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler), follow_redirects=True)
    tool = WebFetchTool(client=client)
    res = await tool.run({"url": "https://example.com/page"}, _ctx(ws))
    assert res.ok and "Reusable content" in res.output
    chal = await tool.run({"url": "https://example.com/captcha"}, _ctx(ws))
    assert chal.structured and chal.structured.get("challenge") is True
    await client.aclose()


@pytest.mark.asyncio
async def test_web_fetch_blocks_private_host(ws):
    tool = WebFetchTool(client=httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(200, text="x"))))
    res = await tool.run({"url": "http://127.0.0.1/admin"}, _ctx(ws))
    assert not res.ok and "Blocked" in res.output


@pytest.mark.asyncio
async def test_web_search_ddg_parsing():
    html = """
    <html><body>
      <div class="result"><a class="result__a" href="https://example.com/a?uddg=https%3A%2F%2Freal.example%2Fpage">Title A</a><a class="result__snippet">Snippet A</a></div>
      <div class="result"><a class="result__a" href="https://example.org/b">Title B</a></div>
    </body></html>"""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=html)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler), follow_redirects=True)
    tool = WebSearchTool(client=client)
    res = await tool.run({"query": "anything", "max_results": 2}, ToolContext(workspace=Path("/tmp")))
    assert res.ok
    results = res.structured["results"]
    assert results[0]["title"] == "Title A"
    assert results[0]["url"] == "https://real.example/page"
    assert results[1]["url"] == "https://example.org/b"
    await client.aclose()
