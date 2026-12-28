"""Domain-scoped crawler / extractor.

Confined to an approved domain with explicit depth/page/concurrency controls. Respects robots.txt
(via the fetch layer), rate limits (delay), and detects CAPTCHA / auth challenges so the caller can
pause for human intervention instead of bypassing them. Exports to Markdown, JSON, or CSV.
"""
from __future__ import annotations

import asyncio
import csv
import io
import json
import re
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Optional
from urllib.parse import urldefrag, urljoin, urlparse

from app.logging_setup import get_logger, log_event
from app.schemas import AgentEvent, AgentEventType

log = get_logger("crawler")

FetchFn = Callable[[str], Awaitable[dict]]  # url -> {text, challenge, status, url, title?}

_LINK_RE = re.compile(r'href=["\']([^"\']+)["\']', re.IGNORECASE)


@dataclass
class CrawlPage:
    url: str
    title: str = ""
    text: str = ""
    status: int = 0
    challenge: bool = False
    depth: int = 0
    error: Optional[str] = None


@dataclass
class CrawlResult:
    start_url: str
    pages: list[CrawlPage] = field(default_factory=list)
    challenge_pages: list[str] = field(default_factory=list)
    stopped_for_challenge: bool = False


def _same_domain(url: str, allowed: str) -> bool:
    host = urlparse(url).netloc.lower()
    allowed = allowed.lower()
    return host == allowed or host.endswith("." + allowed)


def _normalize(base: str, link: str) -> Optional[str]:
    abs_url = urljoin(base, link)
    parsed = urlparse(abs_url)
    if parsed.scheme not in ("http", "https"):
        return None
    abs_url, _ = urldefrag(abs_url)
    return abs_url


_MD_LINK_RE = re.compile(r"\]\(([^)\s]+)\)")  # markdown links produced by web_fetch readable extraction


def _extract_links(html: str, base: str) -> list[str]:
    links = []
    text = html or ""
    hrefs = [m.group(1) for m in _LINK_RE.finditer(text)] + [m.group(1) for m in _MD_LINK_RE.finditer(text)]
    for href in hrefs:
        href = href.strip()
        if href.startswith(("javascript:", "mailto:", "tel:", "#", "data:")):
            continue
        norm = _normalize(base, href)
        if norm:
            links.append(norm)
    return links


def export(result: CrawlResult, fmt: str) -> str:
    if fmt == "json":
        return json.dumps(
            [
                {"url": p.url, "title": p.title, "text": p.text, "status": p.status, "challenge": p.challenge, "depth": p.depth}
                for p in result.pages
            ],
            indent=2,
        )
    if fmt == "csv":
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["url", "title", "status", "challenge", "depth", "text"])
        for p in result.pages:
            w.writerow([p.url, p.title, p.status, p.challenge, p.depth, p.text[:5000]])
        return buf.getvalue()
    # markdown
    out = [f"# Crawl of {result.start_url}\n"]
    for p in result.pages:
        out.append(f"\n## {p.title or p.url}\n")
        out.append(f"URL: {p.url}  (depth {p.depth}, status {p.status})\n")
        out.append(p.text[:8000])
    if result.challenge_pages:
        out.append("\n## Challenge pages (require human intervention)\n")
        out.extend(f"- {u}" for u in result.challenge_pages)
    return "\n".join(out)


async def run_crawl(
    start_url: str,
    fetch_fn: FetchFn,
    *,
    allowed_domain: Optional[str] = None,
    max_pages: int = 50,
    max_depth: int = 3,
    include_paths: Optional[list[str]] = None,
    exclude_paths: Optional[list[str]] = None,
    concurrency: int = 4,
    delay_seconds: float = 0.5,
    emit: Optional[Callable[[AgentEvent], Any]] = None,
) -> CrawlResult:
    allowed = allowed_domain or urlparse(start_url).netloc
    result = CrawlResult(start_url=start_url)
    visited: set[str] = set()
    queue: list[tuple[str, int]] = [(start_url, 0)]
    sem = asyncio.Semaphore(max(1, concurrency))

    async def visit(url: str, depth: int) -> None:
        async with sem:
            if url in visited:
                return
            visited.add(url)
            if delay_seconds:
                await asyncio.sleep(delay_seconds)
            try:
                data = await fetch_fn(url)
            except Exception as exc:
                result.pages.append(CrawlPage(url=url, depth=depth, error=str(exc)))
                return
            if data.get("challenge"):
                result.challenge_pages.append(url)
                result.pages.append(CrawlPage(url=url, depth=depth, challenge=True, status=data.get("status", 0)))
                result.stopped_for_challenge = True
                if emit:
                    await emit(AgentEvent(type=AgentEventType.APPROVAL_REQUIRED.value, data={"reason": "captcha", "url": url}))
                return
            html = data.get("text", "")
            page = CrawlPage(
                url=url, title=data.get("title", ""), text=html, status=data.get("status", 200), depth=depth
            )
            result.pages.append(page)
            if emit:
                await emit(AgentEvent(type=AgentEventType.STEP.value, data={"crawled": url, "depth": depth, "pages": len(result.pages)}))
            if depth >= max_depth:
                return
            for link in _extract_links(html, url):
                parsed = urlparse(link)
                path = parsed.path or "/"
                if include_paths and not any(path.startswith(p) for p in include_paths):
                    continue
                if exclude_paths and any(p in path for p in exclude_paths):
                    continue
                if not _same_domain(link, allowed):
                    continue
                if link not in visited:
                    queue.append((link, depth + 1))

    # BFS with bounded parallelism.
    while queue and len(result.pages) < max_pages and not result.stopped_for_challenge:
        # take a wave respecting max_pages
        batch = []
        while queue and len(batch) < concurrency and len(result.pages) + len(batch) < max_pages:
            batch.append(queue.pop(0))
        if not batch:
            break
        await asyncio.gather(*(visit(u, d) for u, d in batch))

    log_event(log, "crawl_complete", pages=len(result.pages), challenges=len(result.challenge_pages))
    return result
