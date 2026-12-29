"""REST + SSE API surface for the Android client (control plane) and external integrations."""
from __future__ import annotations

import asyncio
import json
from typing import Optional

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse

from app.agents.state import list_tasks, load_state
from app.api import deps
from app.benchmark.runner import run_benchmark
from app.browser.crawler import export, run_crawl
from app.config import get_config
from app.providers.base import ChatRequest
from app.research.engine import ResearchEngine
from app.schemas import (
    AgentRunRequest,
    BenchmarkRunRequest,
    ChatRequest as ApiChatRequest,
    CrawlRequest,
    GitHubConnectRequest,
    McpConnectRequest,
    ModelInfoOut,
    ResearchRequest,
    Role,
    ToolCallRequest,
)
from app.tools.github_tool import get_connector
from app.tools.mcp_client import mcp_manager

router = APIRouter()


def _sse(event_dict: dict) -> str:
    return f"data: {json.dumps(event_dict, default=str)}\n\n"


# ------------------------------------------------------------------ health
@router.get("/healthz")
async def healthz():
    return {"status": "ok"}


# ------------------------------------------------------------------ models
@router.get("/models", response_model=list[ModelInfoOut])
async def list_models(refresh: bool = False):
    cat = deps.get_catalogue()
    if refresh:
        await cat.refresh(force=True)
    else:
        await cat.refresh(force=False)
    return [
        ModelInfoOut(
            id=m.id, vendor=m.vendor, display_name=m.display_name, description=m.description,
            context_window=m.context_window, capabilities=sorted(m.capabilities),
            available=m.available, source=m.source,
        )
        for m in cat.all()
    ]


# ------------------------------------------------------------------ chat (streaming)
@router.post("/chat")
async def chat(req: ApiChatRequest):
    provider = deps.get_provider()
    cfg = get_config()
    model = req.model or cfg.DEFAULT_MODEL
    if not model:
        raise HTTPException(400, "No model selected and DEFAULT_MODEL not configured")
    from app.schemas import ChatMessage

    messages = [ChatMessage(role=Role(m["role"]), content=m.get("content", "")) for m in req.messages]

    async def gen():
        stream_req = ChatRequest(
            messages=messages, model=model, temperature=req.temperature,
            max_tokens=req.max_tokens, stream=True, tools=req.tools,
            reasoning_effort=req.reasoning_effort,
        )
        try:
            async for chunk in provider.stream_chat(stream_req):
                if chunk.kind == "content":
                    yield _sse({"type": "delta", "content": chunk.content_delta})
                elif chunk.kind == "tool_call" and chunk.tool_call:
                    yield _sse({"type": "tool_call", "tool": chunk.tool_call.name, "arguments": chunk.tool_call.arguments})
                elif chunk.kind == "done":
                    yield _sse({"type": "done", "finish_reason": chunk.finish_reason})
        except NotImplementedError:
            res = await provider.chat(stream_req)
            yield _sse({"type": "delta", "content": res.message.content})
            yield _sse({"type": "done"})

    return StreamingResponse(gen(), media_type="text/event-stream")


# ------------------------------------------------------------------ agent
@router.post("/agent/run")
async def agent_run(req: AgentRunRequest):
    engine = deps.get_engine()
    task_id = await engine.start_task(req, user_id="default")
    return {"task_id": task_id, "status": "running"}


@router.get("/agent")
async def agent_list():
    return [{"task_id": t.task_id, "status": t.status, "specialist": t.specialist, "model": t.model} for t in list_tasks()]


@router.get("/agent/{task_id}")
async def agent_state(task_id: str):
    st = deps.get_engine().get_state(task_id)
    if not st:
        raise HTTPException(404, "task not found")
    return st.to_dict()


@router.get("/agent/{task_id}/events")
async def agent_events(task_id: str):
    engine = deps.get_engine()
    queue = engine.subscribe(task_id)
    if queue is None:
        raise HTTPException(404, "task not found")

    async def gen():
        # replay recent persisted events for late joiners
        st = engine.get_state(task_id)
        if st and st.event_log:
            for ev in st.event_log:
                yield _sse(ev)
        while True:
            ev = await queue.get()
            if ev is None:
                yield _sse({"type": "stream_end"})
                break
            yield _sse(ev.model_dump())

    return StreamingResponse(gen(), media_type="text/event-stream")


@router.post("/agent/{task_id}/cancel")
async def agent_cancel(task_id: str):
    ok = deps.get_engine().cancel_task(task_id)
    return {"ok": ok}


@router.post("/agent/{task_id}/pause")
async def agent_pause(task_id: str):
    return {"ok": deps.get_engine().pause_task(task_id)}


@router.post("/agent/{task_id}/resume")
async def agent_resume(task_id: str):
    task_id2 = await deps.get_engine().resume_task(task_id)
    return {"ok": bool(task_id2)}


@router.post("/agent/{task_id}/approve")
async def agent_approve(task_id: str, body: ToolCallRequest):
    approval_id = body.approval_id or body.tool_call_id or ""
    ok = deps.get_engine().approve(task_id, approval_id, body.approve)
    if not ok:
        raise HTTPException(404, "approval not pending")
    return {"ok": True}


# ------------------------------------------------------------------ research
@router.post("/research")
async def research(req: ResearchRequest):
    engine = deps.get_engine()
    registry = deps.get_registry()
    cfg = get_config()
    ctx = deps.make_tool_context(require_approval=False)

    async def search_fn(q, n):
        tool = registry.get("web_search")
        if not tool:
            return []
        res = await tool.run({"query": q, "max_results": n}, ctx)
        return res.structured.get("results", []) if res.ok else []

    async def fetch_fn(u):
        tool = registry.get("web_fetch")
        if not tool:
            return {"text": "", "status": 0, "url": u}
        res = await tool.run({"url": u}, ctx)
        if res.structured and res.structured.get("challenge"):
            return {"challenge": True, "status": res.structured.get("status"), "url": u}
        return {"text": res.output, "status": res.structured.get("status", 200) if res.structured else 200, "url": u, "title": ""}

    rengine = ResearchEngine(engine.provider, search_fn, fetch_fn, model=req.model or cfg.DEFAULT_MODEL)

    if req.stream:
        q: asyncio.Queue = asyncio.Queue()

        async def emit(ev):
            await q.put(ev.model_dump())

        async def gen():
            task = asyncio.create_task(
                rengine.run(req.question, max_searches=req.max_searches, max_sources=req.max_sources, emit=emit)
            )
            # Drain step events while the engine runs, then emit the final report and close.
            while not task.done():
                try:
                    item = await asyncio.wait_for(q.get(), timeout=0.25)
                    yield _sse(item)
                except asyncio.TimeoutError:
                    continue
            while not q.empty():
                yield _sse(q.get_nowait())
            report = task.result()
            yield _sse({
                "type": "research_done",
                "answer": report.answer,
                "citations": report.citations,
                "gaps": report.gaps,
                "sources": [{"url": s.url, "title": s.title, "challenge": s.challenge} for s in report.sources],
            })

        return StreamingResponse(gen(), media_type="text/event-stream")

    report = await rengine.run(req.question, max_searches=req.max_searches, max_sources=req.max_sources)
    return {
        "question": report.question,
        "answer": report.answer,
        "citations": report.citations,
        "gaps": report.gaps,
        "sources": [{"url": s.url, "title": s.title, "challenge": s.challenge} for s in report.sources],
    }


# ------------------------------------------------------------------ browser crawler
@router.post("/browser/crawl")
async def browser_crawl(req: CrawlRequest):
    registry = deps.get_registry()
    ctx = deps.make_tool_context(require_approval=False)
    events: list[dict] = []

    async def fetch_fn(u):
        tool = registry.get("web_fetch")
        res = await tool.run({"url": u}, ctx)
        if res.structured and res.structured.get("challenge"):
            return {"challenge": True, "status": res.structured.get("status"), "url": u, "text": ""}
        return {"text": res.output, "status": res.structured.get("status", 200) if res.structured else 200, "url": u, "title": ""}

    async def emit(ev):
        events.append(ev.model_dump())

    result = await run_crawl(
        req.start_url, fetch_fn,
        allowed_domain=req.allowed_domain, max_pages=req.max_pages, max_depth=req.max_depth,
        include_paths=req.include_paths, exclude_paths=req.exclude_paths,
        concurrency=req.concurrency, delay_seconds=req.delay_seconds, emit=emit,
    )
    content = export(result, req.export)
    return {
        "format": req.export,
        "export": content,
        "pages": [{"url": p.url, "title": p.title, "status": p.status, "challenge": p.challenge, "depth": p.depth} for p in result.pages],
        "challenge_pages": result.challenge_pages,
        "stopped_for_challenge": result.stopped_for_challenge,
    }


# ------------------------------------------------------------------ github
@router.post("/github/connect")
async def github_connect(req: GitHubConnectRequest):
    from app.github.service import github_service

    try:
        if req.auth_kind == "pat":
            if not req.token:
                raise HTTPException(400, "token required for PAT auth")
            return await github_service.connect_pat("default", req.token)
        return await github_service.connect_app("default")
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(502, f"GitHub connect failed: {exc}")


@router.get("/github/repositories")
async def github_repositories(limit: int = 30):
    from app.github.service import github_service

    if not github_service.is_connected("default"):
        raise HTTPException(400, "GitHub not connected")
    return github_service.list_repositories("default", limit)


@router.get("/github/file")
async def github_file(repo: str, path: str, ref: Optional[str] = None):
    from app.github.service import github_service

    return github_service.read_file("default", repo, path, ref)


@router.post("/github/branch")
async def github_branch(repo: str, branch: str, base: Optional[str] = None, approved: bool = False):
    from app.github.service import github_service

    return github_service.create_branch("default", repo, branch, base, approved)


@router.post("/github/commit")
async def github_commit(repo: str, path: str, content: str, message: str, branch: str, approved: bool = False):
    from app.github.service import github_service

    return github_service.commit_file("default", repo, path, content, message, branch, approved)


@router.post("/github/pull-request")
async def github_pr(repo: str, title: str, head: str, body: str = "", base: Optional[str] = None, approved: bool = False):
    from app.github.service import github_service

    return github_service.create_pull_request("default", repo, title, body, head, base, approved)


@router.get("/github/pull-requests")
async def github_prs(repo: str, state: str = "open"):
    from app.github.service import github_service

    return github_service.list_pull_requests("default", repo, state)


# ------------------------------------------------------------------ skills
@router.get("/skills")
async def list_skills_endpoint():
    return {"skills": [s.to_dict() for s in list_skills()]}


@router.post("/skills/import")
async def import_skill(req: SkillImportRequest):
    content = req.content
    if req.github_url:
        try:
            content = await fetch_skill_from_github(req.github_url)
        except ValueError as exc:
            raise HTTPException(502, str(exc))
    if not content or not content.strip():
        raise HTTPException(400, "Provide either content (SKILL.md markdown) or github_url")
    skill = import_skill_markdown(content, fallback_name=req.name)
    return skill.to_dict()


@router.delete("/skills/{skill_id}")
async def delete_skill(skill_id: str):
    if not delete_imported_skill(skill_id):
        raise HTTPException(404, "Imported skill not found (built-in skills cannot be deleted)")
    return {"deleted": True}


# ------------------------------------------------------------------ plugins / MCP
@router.get("/plugins")
async def list_plugins():
    return {"tools": deps.get_registry().schemas()}


@router.get("/plugins/mcp")
async def list_mcp():
    return {"connections": mcp_manager.status()}


@router.post("/plugins/mcp/connect")
async def connect_mcp(req: McpConnectRequest):
    result = await mcp_manager.connect(req, deps.get_registry())
    return result


@router.post("/plugins/mcp/{name}/disconnect")
async def disconnect_mcp(name: str):
    await mcp_manager.disconnect(name)
    return {"ok": True}


# ------------------------------------------------------------------ memory
@router.get("/memory")
async def memory_list(mtype: Optional[str] = None, limit: int = 100):
    items = deps.get_memory().list_all(mtype)[:limit]
    return {"items": items}


@router.post("/memory")
async def memory_store(body: dict):
    mtype = body.get("type")
    content = body.get("content")
    if not mtype or not content:
        raise HTTPException(400, "type and content required")
    rec = await deps.get_memory().store(mtype, content, key=body.get("key"), tags=body.get("tags", []))
    return rec


@router.post("/memory/search")
async def memory_search(body: dict):
    results = await deps.get_memory().search(body.get("query", ""), mtype=body.get("type"), top_k=body.get("top_k", 5))
    return {"results": results}


@router.delete("/memory/{mem_id}")
async def memory_delete(mem_id: str):
    return {"deleted": deps.get_memory().delete(mem_id)}


# ------------------------------------------------------------------ benchmark
@router.post("/benchmark")
async def benchmark(req: BenchmarkRunRequest):
    engine = deps.get_engine()
    provider = deps.get_provider()
    summary = await run_benchmark(
        engine, provider, configs=req.configs or None, include_opus=req.include_opus, max_tasks=req.max_tasks,
    )
    return summary
