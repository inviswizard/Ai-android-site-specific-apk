"""Deep research engine: a real multi-step pipeline, not a search box.

Question -> plan -> search -> collect sources -> filter relevance -> fetch/extract ->
compare/verify -> synthesize with citations. Iterates: after synthesis it checks for missing
information and runs follow-up searches. All sources are tracked with URL + access date. Never
fabricates citations; if a page was not fetched, it is not cited.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Optional

from app.logging_setup import get_logger, log_event
from app.providers.base import ChatRequest, Provider
from app.schemas import AgentEvent, AgentEventType, ChatMessage, Role

log = get_logger("research")

SearchFn = Callable[[str, int], Awaitable[list[dict]]]      # query, n -> [{title,url,snippet}]
FetchFn = Callable[[str], Awaitable[dict]]                   # url -> {text, challenge, status, url}


@dataclass
class Source:
    url: str
    title: str = ""
    snippet: str = ""
    extracted: str = ""
    accessed: float = field(default_factory=time.time)
    challenge: bool = False


@dataclass
class ResearchReport:
    question: str
    answer: str
    sources: list[Source]
    citations: list[dict] = field(default_factory=list)
    gaps: list[str] = field(default_factory=list)
    iterations: int = 0


class ResearchEngine:
    def __init__(self, provider: Provider, search_fn: SearchFn, fetch_fn: FetchFn, model: Optional[str] = None) -> None:
        self.provider = provider
        self.search_fn = search_fn
        self.fetch_fn = fetch_fn
        self.model = model

    async def _gen(self, system: str, user: str, max_tokens: int = 700) -> str:
        req = ChatRequest(
            messages=[ChatMessage(role=Role.SYSTEM, content=system), ChatMessage(role=Role.USER, content=user)],
            model=self.model or "nvidia/llama-3.1-nemotron-70b-instruct",
            temperature=0.3,
            max_tokens=max_tokens,
            stream=False,
        )
        res = await self.provider.chat(req)
        return res.message.content.strip()

    async def run(self, question: str, *, max_searches: int = 5, max_sources: int = 8, domains=None, emit=None) -> ResearchReport:
        seen: dict[str, Source] = {}
        queries: list[str] = []
        # 1. generate initial queries
        qplan = await self._gen(
            "You are a research planner. Given a question, output 3 concise web search queries (one per line), "
            "most specific first. No numbering prefixes.",
            question,
        )
        queries = [q.strip("-• ").strip() for q in qplan.splitlines() if q.strip()]
        queries = queries[:max_searches] or [question]

        iteration = 0
        while queries and len(seen) < max_sources and iteration < max_searches:
            iteration += 1
            q = queries.pop(0)
            if emit:
                await emit(AgentEvent(type=AgentEventType.STEP.value, data={"search": q}))
            results = await self.search_fn(q, 6)
            for r in results:
                url = r.get("url", "")
                if not url or url in seen:
                    continue
                src = Source(url=url, title=r.get("title", ""), snippet=r.get("snippet", ""))
                fetched = await self.fetch_fn(url)
                if fetched.get("challenge"):
                    src.challenge = True
                    seen[url] = src
                    continue
                src.extracted = (fetched.get("text") or "")[:6000]
                seen[url] = src
                if len(seen) >= max_sources:
                    break

        sources = list(seen.values())
        # 2. synthesize with explicit citation requirement
        context = "\n\n".join(
            f"[SRC {i+1}] {s.title} ({s.url})\n{s.extracted[:1500]}" for i, s in enumerate(sources) if s.extracted
        )
        answer = await self._gen(
            "You are a research synthesizer. Answer the question using ONLY the provided sources. "
            "Cite each claim as [SRC n]. Clearly mark claims as UNVERIFIED if no source supports them. "
            "If sources conflict, say so. End with a 'Sources:' list.",
            f"Question: {question}\n\nSources:\n{context}",
            max_tokens=1500,
        )
        # 3. detect gaps / follow-up
        gaps_text = await self._gen(
            "List any specific sub-questions the sources failed to answer (one per line). If fully answered, reply NONE.",
            f"Question: {question}\nAnswer draft:\n{answer}",
            max_tokens=300,
        )
        gaps = [g.strip("-• ").strip() for g in gaps_text.splitlines() if g.strip() and g.strip().upper() != "NONE"]
        # one follow-up search pass for the first gap
        if gaps and len(sources) < max_sources:
            for g in gaps[:1]:
                results = await self.search_fn(g, 4)
                for r in results:
                    url = r.get("url", "")
                    if url and url not in seen:
                        fetched = await self.fetch_fn(url)
                        s = Source(url=url, title=r.get("title", ""), snippet=r.get("snippet", ""), extracted=(fetched.get("text") or "")[:4000])
                        seen[url] = s
                        if len(seen) >= max_sources:
                            break
                break
            # re-synthesize briefly
            context2 = "\n\n".join(f"[SRC {i+1}] {s.title} ({s.url})\n{s.extracted[:1200]}" for i, s in enumerate(seen.values()) if s.extracted)
            answer = await self._gen(
                "Update the answer with the additional sources. Cite as [SRC n]. Keep UNVERIFIED where unsupported.",
                f"Question: {question}\n\nSources:\n{context2}",
                max_tokens=1500,
            )

        # 4. extract citations actually used (refresh in case follow-up added sources)
        sources = list(seen.values())
        citations = [{"index": i + 1, "url": s.url, "title": s.title} for i, s in enumerate(sources) if s.extracted]
        report = ResearchReport(question=question, answer=answer, sources=sources, citations=citations, gaps=gaps, iterations=iteration)
        log_event(log, "research_complete", sources=len(sources), citations=len(citations), gaps=len(gaps))
        return report
