"""Skills system, glob/search/run_tests coding tools, memory injection, skill in the agent loop."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

from app.agents.loop import AgentEngine
from app.memory.store import MemoryStore
from app.schemas import AgentRunRequest
from app.skills import (
    delete_imported_skill,
    get_skill,
    import_skill_markdown,
    list_skills,
    parse_skill_markdown,
)
from app.tools.base import ToolContext
from app.tools.code_exec import RunTestsTool
from app.tools.filesystem import GlobFilesTool, SearchFilesTool, WriteFileTool
from app.tools.registry import ToolRegistry
from tests.conftest import ScriptedProvider, text_result


def _ctx(ws: Path, memory=None) -> ToolContext:
    return ToolContext(workspace=ws, user_id="test", require_approval=False, memory=memory)


@pytest.mark.asyncio
async def test_glob_and_search_tools(ws):
    ctx = _ctx(ws)
    await WriteFileTool().run({"path": "src/main.py", "content": "def main():\n    return 'TODO fix'\n"}, ctx)
    await WriteFileTool().run({"path": "src/util.py", "content": "def helper():\n    return 1\n"}, ctx)
    await WriteFileTool().run({"path": "notes.md", "content": "remember the todo item\n"}, ctx)

    globbed = await GlobFilesTool().run({"pattern": "*.py"}, ctx)
    assert globbed.ok and "src/main.py" in globbed.output and "src/util.py" in globbed.output

    found = await SearchFilesTool().run({"query": "todo"}, ctx)
    assert found.ok and "src/main.py:2" in found.output and "notes.md:1" in found.output

    bad_regex = await SearchFilesTool().run({"query": "[unclosed", "regex": True}, ctx)
    assert not bad_regex.ok


@pytest.mark.asyncio
async def test_run_tests_tool(ws):
    ctx = _ctx(ws)
    await WriteFileTool().run({"path": "calc.py", "content": "def add(a, b):\n    return a + b\n"}, ctx)
    await WriteFileTool().run(
        {"path": "test_calc.py", "content": "from calc import add\n\ndef test_add():\n    assert add(2, 3) == 5\n"}, ctx
    )
    tool = RunTestsTool()
    ok = await tool.run({"command": f"{sys.executable} -m pytest -q"}, ctx)
    assert ok.ok, ok.output
    # shell operators and non-allow-listed programs are refused before execution
    assert not (await tool.run({"command": "pytest -q; rm -rf /"}, ctx)).ok
    assert not (await tool.run({"command": "curl https://example.com"}, ctx)).ok


def test_skill_parsing_and_import_lifecycle(tmp_path, monkeypatch):
    md = """---
name: Morning Briefing
description: Daily summary workflow
specialist: researcher
tools: web_search, web_fetch
---
# Morning Briefing
Summarise the news every morning with citations.
"""
    skill = parse_skill_markdown(md)
    assert skill.id == "morning-briefing"
    assert skill.specialist == "researcher"
    assert skill.allow_tools == ["web_search", "web_fetch"]
    assert "Summarise the news" in skill.system_prompt

    imported = import_skill_markdown(md)
    assert get_skill("morning-briefing") is not None
    assert any(s.id == "coding-pro" for s in list_skills())  # built-ins always present
    assert delete_imported_skill(imported.id)
    assert get_skill("morning-briefing") is None
    assert not delete_imported_skill("coding-pro")  # built-ins cannot be deleted


@pytest.mark.asyncio
async def test_skill_and_memory_injected_into_agent_prompt(tmp_path):
    from app.providers.catalogue import ModelCatalogue, set_catalogue
    from app.tools.code_exec import PythonExecTool
    from app.tools.filesystem import ListFilesTool

    provider = ScriptedProvider([text_result("1. do it"), text_result("Done with skill.")])
    # planner response first (general specialist plans), then execution response
    provider2 = ScriptedProvider([text_result("Done with skill.")])
    set_catalogue(ModelCatalogue(provider2, cache_path=tmp_path / "models.json"))

    reg = ToolRegistry()
    reg.register(PythonExecTool())
    reg.register(ListFilesTool())
    mem = MemoryStore(path=tmp_path / "mem.jsonl")
    await mem.store("user", "The user's project uses pytest and uv for dependency management")

    engine = AgentEngine(provider2, reg, mem, workspace_root=tmp_path / "ws_root")
    await engine.execute_sync(
        AgentRunRequest(task="set up tests with pytest please", skill_id="coding-pro", require_approval=False),
        user_id="t",
    )
    first_system = provider2.requests[0].messages[0].content
    assert "Coding workflow (mandatory)" in first_system  # skill prompt applied
    assert "pytest and uv" in first_system  # relevant memory injected
    tool_names = {t["function"]["name"] for t in (provider2.requests[0].tools or [])}
    assert "python_exec" in tool_names and "list_files" in tool_names
    state = next(iter(engine.tasks.values()))["state"]
    assert state.skill_id == "coding-pro"
    assert state.allow_tools and "run_tests" in state.allow_tools or "python_exec" in (state.allow_tools or [])
