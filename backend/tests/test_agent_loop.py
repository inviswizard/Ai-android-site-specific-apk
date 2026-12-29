"""Agent loop: tool execution, approval gating, budgets, persistence, cancellation."""
from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from app.agents.loop import AgentEngine
from app.agents.state import load_state
from app.memory.store import MemoryStore
from app.schemas import AgentEventType, AgentRunRequest
from app.tools.base import ToolContext
from app.tools.code_exec import PythonExecTool
from app.tools.filesystem import WriteFileTool
from app.tools.registry import ToolRegistry
from tests.conftest import ScriptedProvider, text_result, tool_result


def _engine(provider, tmp_path: Path) -> AgentEngine:
    from app.providers.catalogue import ModelCatalogue, set_catalogue

    set_catalogue(ModelCatalogue(provider, cache_path=tmp_path / "models.json"))  # router needs the singleton
    reg = ToolRegistry()
    reg.register(PythonExecTool())
    reg.register(WriteFileTool())
    mem = MemoryStore(path=tmp_path / "mem.jsonl")
    return AgentEngine(provider, reg, mem, workspace_root=tmp_path / "ws_root")


@pytest.mark.asyncio
async def test_tool_then_final_answer(tmp_path):
    provider = ScriptedProvider([
        tool_result("python_exec", {"code": "print(6*7)"}),
        text_result("The answer is 42."),
    ])
    engine = _engine(provider, tmp_path)
    events = await engine.execute_sync(
        AgentRunRequest(task="compute 6*7", specialist="coder", require_approval=False), user_id="t"
    )
    types = [e.type for e in events]
    assert AgentEventType.TOOL_CALL.value in types
    tool_results = [e for e in events if e.type == AgentEventType.TOOL_RESULT.value]
    assert tool_results and "42" in tool_results[0].data["output"]
    dones = [e for e in events if e.type == AgentEventType.DONE.value]
    assert dones and dones[0].data["answer"] == "The answer is 42."
    # state persisted to disk (survives restart / app close)
    state = engine.get_state(events and provider.requests[0] and _task_id(engine))
    assert state is not None and state.status == "done"


def _task_id(engine: AgentEngine) -> str:
    return next(iter(engine.tasks.keys()))


@pytest.mark.asyncio
async def test_iteration_budget_stops_never_ending_tool_loop(tmp_path):
    provider = ScriptedProvider([
        tool_result("python_exec", {"code": "print(1)"}, call_id=f"c{i}") for i in range(10)
    ])
    engine = _engine(provider, tmp_path)
    events = await engine.execute_sync(
        AgentRunRequest(task="loop forever please", specialist="coder", max_iterations=3, require_approval=False),
        user_id="t",
    )
    dones = [e for e in events if e.type == AgentEventType.DONE.value]
    assert dones and dones[0].data.get("incomplete") is True
    steps = [e for e in events if e.type == AgentEventType.STEP.value]
    assert len(steps) == 3


@pytest.mark.asyncio
async def test_general_specialist_plans_first(tmp_path):
    provider = ScriptedProvider([
        text_result("1. compute the value\n2. report it"),   # planner response (chat)
        text_result("Done: 42"),                              # execution response (stream)
    ])
    engine = _engine(provider, tmp_path)
    events = await engine.execute_sync(AgentRunRequest(task="compute", require_approval=False), user_id="t")
    plans = [e for e in events if e.type == AgentEventType.PLAN.value]
    assert plans and plans[0].data["plan"] == ["compute the value", "report it"]


@pytest.mark.asyncio
async def test_approval_gate_denial_and_persistence(tmp_path):
    provider = ScriptedProvider([
        tool_result("write_file", {"path": "note.txt", "content": "secret attempt"}),
        text_result("Understood, I will not write the file."),
    ])
    engine = _engine(provider, tmp_path)
    task_id = await engine.start_task(
        AgentRunRequest(task="write a note", specialist="coder", require_approval=True), user_id="t"
    )
    queue = engine.subscribe(task_id)
    assert queue is not None
    approval_id = None
    deadline = asyncio.get_event_loop().time() + 10
    while asyncio.get_event_loop().time() < deadline and not approval_id:
        ev = await asyncio.wait_for(queue.get(), timeout=10)
        if ev is None:
            break
        if ev.type == AgentEventType.APPROVAL_REQUIRED.value:
            approval_id = ev.data["approval_id"]
    assert approval_id, "approval gate never fired"
    assert engine.approve(task_id, approval_id, approve=False)
    # drain until done
    saw_done = False
    while asyncio.get_event_loop().time() < deadline:
        ev = await asyncio.wait_for(queue.get(), timeout=10)
        if ev is None:
            break
        if ev.type == AgentEventType.DONE.value:
            saw_done = True
            break
    assert saw_done
    written = tmp_path / "ws_root" / task_id / "note.txt"
    assert not written.exists(), "denied write must not happen"
    persisted = load_state(task_id)
    assert persisted is not None and persisted.status == "done"
    assert persisted.require_approval is True


class _SlowProvider(ScriptedProvider):
    async def stream_chat(self, req):
        await asyncio.sleep(0.3)
        async for chunk in super().stream_chat(req):
            yield chunk


@pytest.mark.asyncio
async def test_cancel_stops_task(tmp_path):
    provider = _SlowProvider([
        tool_result("python_exec", {"code": "print(1)"}),
        text_result("should not reach here"),
    ])
    engine = _engine(provider, tmp_path)
    task_id = await engine.start_task(
        AgentRunRequest(task="run something", specialist="coder", require_approval=False), user_id="t"
    )
    assert engine.cancel_task(task_id)
    for _ in range(50):
        await asyncio.sleep(0.1)
        st = engine.get_state(task_id)
        if st and st.status in ("cancelled", "done", "error"):
            break
    assert st is not None and st.status == "cancelled"
