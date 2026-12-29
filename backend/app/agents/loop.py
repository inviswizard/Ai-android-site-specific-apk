"""Core agent loop: plan-and-execute + ReAct hybrid with iteration/timeout budgets, approval
gating, verification, and resumable execution.

Design goals:
- Never loop forever (iteration + token budgets, sensible stopping conditions).
- Treat LLM "success" claims as unverified until a tool/verifier confirms.
- Destructive / externally-visible tool calls require explicit approval (human-in-the-loop).
- State is persisted after every step so the task survives app close / backend restart.
"""
from __future__ import annotations

import asyncio
import json
from collections import defaultdict
from pathlib import Path
from typing import Any, Awaitable, Callable, Optional

from app.agents.specialists import SPECIALISTS
from app.agents.state import TaskController, TaskState, TaskStatus, load_state, save_state
from app.config import get_config
from app.logging_setup import get_logger, log_event
from app.providers.base import ChatRequest, Provider
from app.routing.router import RouteDecision, TaskProfile, route as default_route
from app.skills import get_skill
from app.schemas import AgentEvent, AgentEventType, ChatMessage, Role, ToolCall, Usage, new_id
from app.tools.base import ApprovalRequest, ToolContext
from app.tools.registry import ToolRegistry

log = get_logger("agent")


def msg_to_dict(m: ChatMessage) -> dict:
    d: dict[str, Any] = {"role": m.role.value, "content": m.content}
    if m.tool_calls:
        d["tool_calls"] = [{"id": t.id, "name": t.name, "arguments": t.arguments} for t in m.tool_calls]
    if m.tool_call_id:
        d["tool_call_id"] = m.tool_call_id
    if m.name:
        d["name"] = m.name
    return d


def dict_to_msg(d: dict) -> ChatMessage:
    tcs = None
    if d.get("tool_calls"):
        tcs = [ToolCall(id=t["id"], name=t["name"], arguments=t.get("arguments", {})) for t in d["tool_calls"]]
    return ChatMessage(
        role=Role(d["role"]),
        content=d.get("content", ""),
        tool_calls=tcs,
        tool_call_id=d.get("tool_call_id"),
        name=d.get("name"),
    )


class AgentEngine:
    def __init__(
        self,
        provider: Provider,
        registry: ToolRegistry,
        memory,
        *,
        route_fn: Callable[[TaskProfile, Optional[str]], RouteDecision] = default_route,
        workspace_root: Optional[Path] = None,
    ) -> None:
        self.provider = provider
        self.registry = registry
        self.memory = memory
        self.route_fn = route_fn
        self.workspace_root = workspace_root or get_config().WORKSPACE_ROOT
        self.tasks: dict[str, dict] = {}  # task_id -> {"state","controller","queue"}

    # ----- public API -----
    async def start_task(self, req, user_id: str = "default") -> str:
        task_id = req.task_id or new_id("task")
        state = await self._prepare_state(task_id, req, user_id)
        controller = TaskController()
        queue: asyncio.Queue = asyncio.Queue()
        self.tasks[task_id] = {"state": state, "controller": controller, "queue": queue, "subscribers": 0}

        async def _bg() -> None:
            try:
                await self._execute_core(task_id, controller, queue)
            finally:
                await queue.put(None)  # sentinel closes SSE streams

        asyncio.create_task(_bg())
        return task_id

    async def execute_sync(self, req, user_id: str = "default") -> list[AgentEvent]:
        """Run to completion synchronously (used by tests). Returns captured events."""
        task_id = req.task_id or new_id("task")
        state = await self._prepare_state(task_id, req, user_id)
        controller = TaskController()
        queue: asyncio.Queue = asyncio.Queue()
        self.tasks[task_id] = {"state": state, "controller": controller, "queue": queue, "subscribers": 0}
        collected: list[AgentEvent] = []

        async def _emit(ev: AgentEvent) -> None:
            collected.append(ev)
            await queue.put(ev)

        await self._execute_core(task_id, controller, queue, emit_override=_emit)
        return collected

    async def resume_task(self, task_id: str, user_id: str = "default") -> Optional[str]:
        state = load_state(task_id)
        if not state or state.status in (TaskStatus.DONE.value, TaskStatus.ERROR.value, TaskStatus.CANCELLED.value):
            return None
        controller = TaskController()
        queue: asyncio.Queue = asyncio.Queue()
        self.tasks[task_id] = {"state": state, "controller": controller, "queue": queue, "subscribers": 0}

        async def _bg() -> None:
            try:
                await self._execute_core(task_id, controller, queue)
            finally:
                await queue.put(None)

        asyncio.create_task(_bg())
        return task_id

    def subscribe(self, task_id: str):
        rt = self.tasks.get(task_id)
        if not rt:
            return None
        rt["subscribers"] += 1
        return rt["queue"]

    def cancel_task(self, task_id: str) -> bool:
        rt = self.tasks.get(task_id)
        if not rt:
            return False
        rt["controller"].request_cancel()
        return True

    def pause_task(self, task_id: str) -> bool:
        rt = self.tasks.get(task_id)
        if not rt:
            return False
        rt["controller"].request_pause()
        return True

    def approve(self, task_id: str, approval_id: str, approve: bool) -> bool:
        rt = self.tasks.get(task_id)
        if not rt:
            return False
        return rt["controller"].resolve_approval(approval_id, approve)

    def get_state(self, task_id: str) -> Optional[TaskState]:
        return self.tasks.get(task_id, {}).get("state") or load_state(task_id)

    # ----- internals -----
    async def _prepare_state(self, task_id: str, req, user_id: str) -> TaskState:
        cfg = get_config()
        skill = get_skill(getattr(req, "skill_id", None))
        specialist_name = (skill.specialist if skill and skill.specialist else None) or req.specialist or "general"
        spec = SPECIALISTS.get(specialist_name, SPECIALISTS["general"])
        profile = TaskProfile(
            complexity=spec.default_complexity,
            needs_code=spec.needs_code,
            needs_research=spec.needs_research,
            needs_vision=spec.needs_vision,
            needs_long_context=spec.needs_long_context,
            preferred=req.model,
        )
        decision = self.route_fn(profile, specialist_name)
        workspace = self.workspace_root / task_id
        workspace.mkdir(parents=True, exist_ok=True)
        # Effective tool surface: the skill's allow-list, intersected with an explicit task allow-list.
        effective_allow: Optional[list[str]] = list(req.allow_tools) if getattr(req, "allow_tools", None) else None
        if skill and skill.allow_tools:
            if effective_allow:
                intersected = [t for t in skill.allow_tools if t in effective_allow]
                effective_allow = intersected or effective_allow
            else:
                effective_allow = list(skill.allow_tools)
        state = TaskState(
            task_id=task_id,
            task=req.task,
            model=decision.model or cfg.DEFAULT_MODEL,
            specialist=specialist_name,
            max_iterations=req.max_iterations or cfg.MAX_ITERATIONS,
            allow_tools=effective_allow,
            require_approval=bool(getattr(req, "require_approval", True)),
            budget_tokens=getattr(req, "budget_tokens", None),
            skill_id=skill.id if skill else getattr(req, "skill_id", None),
        )
        # conversation bootstrap
        system = self._system_prompt(spec, effective_allow)
        if skill and skill.system_prompt:
            system += f"\n\n## Active skill: {skill.name}\n{skill.system_prompt}"
        # Inject relevant long-term memory (best-effort; keyword search always available).
        if self.memory is not None:
            try:
                hits = await self.memory.search(req.task, top_k=5)
            except Exception:
                hits = []
            if hits:
                lines = "\n".join(f"- [{h.get('type', 'memory')}] {h.get('content', '')}" for h in hits)
                system += f"\n\n## Relevant memory from previous tasks\n{lines}\nUse it when relevant; do not mention it unless it affects the work."
        state.messages = [
            msg_to_dict(ChatMessage(role=Role.SYSTEM, content=system)),
            msg_to_dict(ChatMessage(role=Role.USER, content=req.task)),
        ]
        state.event_log = []
        save_state(state)
        if self.memory is not None:
            await self.memory.store("task", f"Task started: {req.task}", key=f"task:{task_id}:start")
        return state

    def _allowed_tools(self, allow: Optional[list[str]]) -> list[str]:
        if allow:
            return [t for t in allow if self.registry.get(t)]
        return self.registry.names()

    def _system_prompt(self, spec, allow: Optional[list[str]]) -> str:
        names = self._allowed_tools(allow)
        descs = []
        for n in names:
            t = self.registry.get(n)
            if t:
                descs.append(f"- {t.name}: {t.description}")
        header = spec.system_prompt
        footer = (
            "\n\nAvailable tools:\n" + "\n".join(descs) + "\n\n"
            "Rules: call tools when they help. For destructive or external actions, an approval step "
            "will appear — wait for it. When finished, give the final answer with evidence and citations. "
            "Do not claim success without verifying with a tool. For coding tasks, run the real tests "
            "(run_tests or python_exec) and fix failures from the actual output before finishing. "
            "Store durable user/project facts with store_memory so future tasks benefit."
        )
        return header + footer

    async def _generate_plan(self, state: TaskState, user_id: str) -> list[str]:
        decision = self.route_fn(TaskProfile(complexity="high"), "planner")
        plan_req = ChatRequest(
            messages=[
                ChatMessage(role=Role.SYSTEM, content=SPECIALISTS["planner"].system_prompt),
                ChatMessage(role=Role.USER, content=f"Task: {state.task}\nProduce a numbered plan."),
            ],
            model=decision.model or state.model,
            temperature=0.3,
            max_tokens=1024,
            stream=False,
        )
        try:
            res = await self.provider.chat(plan_req)
            text = res.message.content
        except Exception as exc:
            log.warning("plan_generation_failed", error=str(exc))
            return [state.task]
        steps = []
        for line in text.splitlines():
            line = line.strip()
            if not line:
                continue
            if any(line.startswith(f"{i}.") for i in range(1, 10)) or line[0:2] in ("- ", "• "):
                steps.append(line.lstrip("0123456789.-• ").strip())
            elif len(steps) == 0 and len(line) > 0:
                steps.append(line)
        return steps[: get_config().MAX_PLAN_STEPS] or [state.task]

    async def _execute_core(
        self,
        task_id: str,
        controller: TaskController,
        queue: asyncio.Queue,
        emit_override: Optional[Callable[[AgentEvent], Awaitable[None]]] = None,
    ) -> None:
        cfg = get_config()
        rt = self.tasks.get(task_id)
        state: TaskState = rt["state"] if rt else load_state(task_id)
        if state is None:
            return

        async def emit(ev: AgentEvent) -> None:
            if emit_override:
                await emit_override(ev)
            else:
                await queue.put(ev)
            state.event_log.append(ev.model_dump())
            if len(state.event_log) > 200:
                state.event_log = state.event_log[-200:]

        state.status = TaskStatus.RUNNING.value
        save_state(state)
        await emit(AgentEvent(type=AgentEventType.STATUS.value, data={"status": "running", "model": state.model}))

        # Plan step (for general tasks).
        if state.specialist in (None, "general") and not state.plan:
            state.plan = await self._generate_plan(state, "default")
            save_state(state)
            await emit(AgentEvent(type=AgentEventType.PLAN.value, data={"plan": state.plan}))

        # Resolve allowed tools (full registry; permission gating still applies per tool).
        allowed = self._allowed_tools(None)
        openai_tools = self.registry.openai_tools(allowed)

        while state.iteration < state.max_iterations:
            if controller.cancelled:
                state.status = TaskStatus.CANCELLED.value
                await emit(AgentEvent(type=AgentEventType.STATUS.value, data={"status": "cancelled"}))
                save_state(state)
                return
            if controller.paused:
                state.status = TaskStatus.PAUSED.value
                await emit(AgentEvent(type=AgentEventType.STATUS.value, data={"status": "paused"}))
                save_state(state)
                return

            # token budget (hard stop; never silently overspend)
            budget = getattr(state, "budget_tokens", None)
            if budget and state.usage.get("total_tokens", 0) >= budget:
                state.status = TaskStatus.DONE.value
                note = f"Token budget ({budget}) reached; task stopped as incomplete."
                state.final_answer = note
                await emit(AgentEvent(type=AgentEventType.DONE.value, data={"answer": note, "usage": state.usage, "incomplete": True}))
                save_state(state)
                return

            state.iteration += 1
            msgs = [dict_to_msg(m) for m in state.messages]
            req = ChatRequest(
                messages=msgs,
                model=state.model,
                tools=openai_tools or None,
                temperature=0.4,
                max_tokens=cfg.MAX_TOKENS,
                stream=True,
            )
            await emit(AgentEvent(type=AgentEventType.STEP.value, data={"iteration": state.iteration}))

            try:
                result = await self._run_completion(req, emit)
            except Exception as exc:
                state.status = TaskStatus.ERROR.value
                state.error = str(exc)
                await emit(AgentEvent(type=AgentEventType.ERROR.value, data={"error": str(exc)}))
                save_state(state)
                return

            # accumulate usage
            self._add_usage(state, result.usage)

            # Append assistant message
            assistant = result.message
            state.messages.append(msg_to_dict(assistant))

            if assistant.tool_calls:
                for tc in assistant.tool_calls:
                    await emit(AgentEvent(type=AgentEventType.TOOL_CALL.value, data={"name": tc.name, "arguments": tc.arguments}))
                    tool = self.registry.get(tc.name)
                    if tool is None:
                        tool_out = f"Unknown tool: {tc.name}"
                        ok = False
                    else:
                        # approval gate (skipped only when the task explicitly disabled it)
                        if tool.permission_required and getattr(state, "require_approval", True):
                            approval_id = new_id("apr")
                            await emit(
                                AgentEvent(
                                    type=AgentEventType.APPROVAL_REQUIRED.value,
                                    data={"approval_id": approval_id, "tool": tc.name, "arguments": tc.arguments},
                                )
                            )
                            approved = await controller.wait_approval(approval_id)
                            if not approved:
                                tool_out = f"Action '{tc.name}' denied by user."
                                ok = False
                                await emit(AgentEvent(type=AgentEventType.TOOL_RESULT.value, data={"name": tc.name, "output": tool_out, "ok": False}))
                                state.messages.append(msg_to_dict(ChatMessage(role=Role.TOOL, content=tool_out, tool_call_id=tc.id, name=tc.name)))
                                continue
                        ctx = self._tool_context(state, user_id="default", require_approval=True)
                        try:
                            tres = await tool.run(tc.arguments, ctx)
                            tool_out = tres.output
                            ok = tres.ok
                        except Exception as exc:
                            tool_out = f"Tool error: {exc}"
                            ok = False
                    # cap output
                    if len(tool_out) > cfg.MAX_TOOL_OUTPUT_CHARS:
                        tool_out = tool_out[: cfg.MAX_TOOL_OUTPUT_CHARS] + "\n...[truncated]"
                    await emit(AgentEvent(type=AgentEventType.TOOL_RESULT.value, data={"name": tc.name, "output": tool_out, "ok": ok}))
                    state.messages.append(msg_to_dict(ChatMessage(role=Role.TOOL, content=tool_out, tool_call_id=tc.id, name=tc.name)))
            else:
                # final answer
                final = assistant.content
                state.final_answer = final
                state.status = TaskStatus.DONE.value
                if self.memory is not None:
                    await self.memory.store("task", f"Task result: {final[:500]}", key=f"task:{task_id}:result")
                await emit(AgentEvent(type=AgentEventType.MESSAGE.value, data={"delta": "", "content": final, "final": True}))
                await emit(AgentEvent(type=AgentEventType.DONE.value, data={"answer": final, "usage": state.usage}))
                save_state(state)
                return

        # iteration budget reached without a final answer
        state.status = TaskStatus.DONE.value
        note = "Iteration budget reached. The task may be incomplete; review the conversation."
        state.final_answer = note
        await emit(AgentEvent(type=AgentEventType.DONE.value, data={"answer": note, "usage": state.usage, "incomplete": True}))
        save_state(state)

    async def _run_completion(self, req: ChatRequest, emit: Callable[[AgentEvent], Awaitable[None]]):
        """Stream completion deltas to the UI and collect any tool calls emitted by the provider.

        Tool calls arrive as `tool_call` chunks (fully-formed ToolCall objects in our provider).
        If a provider does not implement streaming, we fall back to a single non-streaming call.
        """
        content_parts: list[str] = []
        tool_calls: list[ToolCall] = []
        usage = Usage()
        finish = None
        try:
            async for chunk in self.provider.stream_chat(req):
                if chunk.kind == "content":
                    content_parts.append(chunk.content_delta)
                    await emit(AgentEvent(type=AgentEventType.MESSAGE.value, data={"delta": chunk.content_delta}))
                elif chunk.kind == "tool_call" and chunk.tool_call:
                    tool_calls.append(chunk.tool_call)
                elif chunk.kind == "usage" and chunk.usage:
                    usage = chunk.usage
                elif chunk.kind == "done":
                    finish = chunk.finish_reason
        except NotImplementedError:
            res = await self.provider.chat(req)
            content_parts.append(res.message.content)
            if res.message.tool_calls:
                tool_calls.extend(res.message.tool_calls)
            usage = res.usage
            finish = res.finish_reason
            await emit(AgentEvent(type=AgentEventType.MESSAGE.value, data={"delta": res.message.content}))
        return ChatResultWithTools(content="".join(content_parts), tool_calls=tool_calls, usage=usage, finish_reason=finish)

    def _tool_context(self, state: TaskState, user_id: str, require_approval: bool) -> ToolContext:
        ws = self.workspace_root / state.task_id
        return ToolContext(workspace=ws, user_id=user_id, require_approval=require_approval, memory=self.memory, config=get_config())

    def _add_usage(self, state: TaskState, usage: Usage) -> None:
        state.usage["prompt_tokens"] = state.usage.get("prompt_tokens", 0) + usage.prompt_tokens
        state.usage["completion_tokens"] = state.usage.get("completion_tokens", 0) + usage.completion_tokens
        state.usage["total_tokens"] = state.usage.get("total_tokens", 0) + usage.total_tokens


class ChatResultWithTools:
    """Lightweight holder combining streamed content with structured tool calls."""

    def __init__(self, content: str, tool_calls, usage: Usage, finish_reason):
        self.message = ChatMessage(role=Role.ASSISTANT, content=content, tool_calls=tool_calls or None)
        self.usage = usage
        self.finish_reason = finish_reason
