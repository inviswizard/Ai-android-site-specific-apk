"""Web search tool (key-free by default via DuckDuckGo HTML; optional Serper/Brave/SEARX).

Returns a list of {title, url, snippet}. No API key required for the default path, so the agent
has real search capability out of the box. All result URLs are still filtered through the SSRF
guard at fetch time.
"""
from __future__ import annotations

from typing import Any

import httpx
from bs4 import BeautifulSoup

from app.config import get_config
from app.schemas import ToolCategory
from app.tools.base import Tool, ToolContext, ToolResult

_DDG_URL = "https://html.duckduckgo.com/html/"


class WebSearchTool(Tool):
    name = "web_search"
    description = (
        "Search the web for a query and return up to N result links with titles and snippets. "
        "Default provider is key-free (DuckDuckGo HTML). Use before web_fetch to find sources."
    )
    category = ToolCategory.RESEARCH
    input_schema = {
        "type": "object",
        "properties": {
            "query": {"type": "string"},
            "max_results": {"type": "integer", "description": "Default 8."},
            "provider": {"type": "string", "enum": ["ddg", "serper", "brave", "searx"], "description": "Default ddg."},
            "api_key": {"type": "string", "description": "Only for serper/brave providers."},
            "searx_url": {"type": "string", "description": "Only for searx provider."},
        },
        "required": ["query"],
    }

    def __init__(self, client: httpx.AsyncClient | None = None) -> None:
        self._client = client

    @property
    def client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(follow_redirects=True, timeout=get_config().REQUEST_TIMEOUT)
        return self._client

    async def run(self, arguments: dict[str, Any], ctx: ToolContext) -> ToolResult:
        query = arguments["query"]
        max_results = int(arguments.get("max_results", 8))
        provider = arguments.get("provider", "ddg")
        try:
            if provider == "ddg":
                results = await self._ddg(query, max_results)
            elif provider in ("serper", "brave"):
                results = await self._serper_brave(query, max_results, provider, arguments.get("api_key", ""))
            elif provider == "searx":
                results = await self._searx(query, max_results, arguments.get("searx_url", ""))
            else:
                return ToolResult(ok=False, output=f"unknown provider {provider}", is_error=True)
        except Exception as exc:
            return ToolResult(ok=False, output=f"Search failed: {exc}", is_error=True)
        if not results:
            return ToolResult(ok=True, output="(no results)", structured={"results": []})
        lines = [f"{i+1}. {r['title']}\n   {r['url']}\n   {r['snippet']}" for i, r in enumerate(results)]
        return ToolResult(ok=True, output="\n".join(lines), structured={"results": results})

    async def _ddg(self, query: str, n: int) -> list[dict]:
        resp = await self.client.post(_DDG_URL, data={"q": query}, headers={"User-Agent": "Mozilla/5.0"})
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "lxml")
        results = []
        for row in soup.select(".result")[: n * 2]:
            a = row.select_one("a.result__a")
            snippet = row.select_one(".result__snippet")
            if not a:
                continue
            url = a.get("href", "")
            # DDG wraps links; extract the real uddg param if present.
            if "uddg=" in url:
                from urllib.parse import parse_qs, urlparse

                url = parse_qs(urlparse(url).query).get("uddg", [url])[0]
            results.append(
                {"title": a.get_text(strip=True), "url": url, "snippet": snippet.get_text(strip=True) if snippet else ""}
            )
            if len(results) >= n:
                break
        return results

    async def _serper_brave(self, query: str, n: int, provider: str, api_key: str) -> list[dict]:
        if not api_key:
            return []
        url = "https://google.serper.dev/search" if provider == "serper" else "https://api.search.brave.com/res/v1/web/search"
        headers = {"X-API-KEY": api_key, "Content-Type": "application/json"} if provider == "serper" else {
            "X-Subscription-Token": api_key, "Accept": "application/json"}
        body = {"q": query} if provider == "serper" else {"q": query, "count": n}
        resp = await self.client.post(url, json=body, headers=headers)
        resp.raise_for_status()
        data = resp.json()
        out = []
        if provider == "serper":
            for r in (data.get("organic") or [])[:n]:
                out.append({"title": r.get("title", ""), "url": r.get("link", ""), "snippet": r.get("snippet", "")})
        else:
            for r in (data.get("web", {}).get("results") or [])[:n]:
                out.append({"title": r.get("title", ""), "url": r.get("url", ""), "snippet": r.get("description", "")})
        return out

    async def _searx(self, query: str, n: int, searx_url: str) -> list[dict]:
        if not searx_url:
            return []
        resp = await self.client.get(searx_url, params={"q": query, "format": "json"})
        resp.raise_for_status()
        data = resp.json()
        return [
            {"title": r.get("title", ""), "url": r.get("url", ""), "snippet": r.get("content", "")}
            for r in (data.get("results") or [])[:n]
        ]


def register_search_tool(reg) -> None:
    reg.register(WebSearchTool())
