"""Web fetch tool with robots.txt respect, SSRF guard, readable extraction, and CAPTCHA /
auth-challenge detection (human-in-the-loop trigger).

All egress is routed through `is_safe_url`. We never fetch private/loopback hosts. When a
challenge is detected we return a structured flag instead of trying to bypass it.
"""
from __future__ import annotations

from typing import Any
from urllib.parse import urldefrag, urljoin, urlparse

import httpx
from bs4 import BeautifulSoup

from app.config import get_config
from app.schemas import ToolCategory
from app.security import is_safe_url
from app.tools.base import Tool, ToolContext, ToolResult

_CAPTCHA_MARKERS = [
    "captcha", "verify you are human", "are you a robot", "confirm you are human",
    "please enable javascript and cookies to continue", "checking your browser",
    "cloudflare", "just a moment", "security check", "unusual traffic",
    "enter the characters you see below", "i'm not a robot",
]


def _looks_like_challenge(html: str, status: int) -> bool:
    low = html.lower()
    if status in (401, 403, 407, 429):
        return True
    return any(m in low for m in _CAPTCHA_MARKERS)


def _extract_readable(html: str, url: str) -> str:
    soup = BeautifulSoup(html, "lxml")
    for tag in soup(["script", "style", "noscript", "header", "footer", "nav", "svg"]):
        tag.decompose()
    title = soup.title.get_text(strip=True) if soup.title else ""
    lines: list[str] = []
    if title:
        lines.append(f"# {title}\n")
    for elem in soup.find_all(["h1", "h2", "h3", "p", "li", "pre", "code", "a"]):
        if elem.name == "a":
            href = elem.get("href")
            if href:
                lines.append(f"- [{elem.get_text(strip=True)}]({href})")
        else:
            txt = elem.get_text(" ", strip=True)
            if txt:
                lines.append(txt)
    text = "\n".join(lines)
    # rough de-duplication of consecutive blank lines
    out = []
    prev_blank = False
    for ln in text.splitlines():
        blank = ln.strip() == ""
        if blank and prev_blank:
            continue
        out.append(ln)
        prev_blank = blank
    return "\n".join(out)[:40000]


class WebFetchTool(Tool):
    name = "web_fetch"
    description = (
        "Fetch a single web page, strip navigation/markup, and return readable Markdown-ish text. "
        "Detects CAPTCHA / login challenges (returns challenge=true) so the caller can pause for "
        "human intervention instead of attempting to bypass it. Respects robots.txt and blocks "
        "private hosts."
    )
    category = ToolCategory.RESEARCH
    input_schema = {
        "type": "object",
        "properties": {
            "url": {"type": "string", "description": "Absolute http(s) URL to fetch."},
            "max_chars": {"type": "integer", "description": "Truncate extracted text (default 8000)."},
        },
        "required": ["url"],
    }

    def __init__(self, client: httpx.AsyncClient | None = None) -> None:
        self._client = client

    @property
    def client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                follow_redirects=True, timeout=get_config().REQUEST_TIMEOUT, verify=True
            )
        return self._client

    async def run(self, arguments: dict[str, Any], ctx: ToolContext) -> ToolResult:
        url = arguments["url"]
        cfg = ctx.config
        safe, reason = is_safe_url(
            url,
            allowed_domains=cfg.ALLOWED_TOOL_DOMAINS or None,
            block_private=cfg.BLOCK_PRIVATE_EGRESS,
        )
        if not safe:
            return ToolResult(ok=False, output=f"Blocked: {reason}", is_error=True)
        # robots.txt respect (best effort)
        if not await self._robots_allows(url):
            return ToolResult(ok=False, output="Blocked by robots.txt for this path.", is_error=True)
        try:
            headers = {"User-Agent": "BrilliantPala-Agent/1.0 (+research; respectful crawler)"}
            resp = await self.client.get(url, headers=headers)
        except Exception as exc:
            return ToolResult(ok=False, output=f"Fetch failed: {exc}", is_error=True)
        html = resp.text
        if _looks_like_challenge(html, resp.status_code):
            return ToolResult(
                ok=False,
                is_error=False,
                output=(
                    f"ACCESS CHALLENGE detected at {url} (status {resp.status_code}). "
                    "This requires human intervention; the agent must pause, not bypass it."
                ),
                structured={"challenge": True, "status": resp.status_code, "url": url},
            )
        text = _extract_readable(html, url)
        max_chars = int(arguments.get("max_chars", 8000))
        if len(text) > max_chars:
            text = text[:max_chars] + "\n...[truncated]"
        return ToolResult(
            ok=True,
            output=text,
            structured={"url": url, "status": resp.status_code, "challenge": False, "len": len(text)},
        )

    async def _robots_allows(self, url: str) -> bool:
        try:
            parsed = urlparse(url)
            robots_url = f"{parsed.scheme}://{parsed.netloc}/robots.txt"
            r = await self.client.get(robots_url, timeout=8)
            if r.status_code != 200:
                return True
            # Minimal robots parser: find the longest matching Disallow for our (empty) agent.
            lines = r.text.splitlines()
            agent_match = False
            for line in lines:
                line = line.split("#", 1)[0].strip()
                if not line:
                    continue
                if line.lower().startswith("user-agent:"):
                    agent = line.split(":", 1)[1].strip().lower()
                    agent_match = agent in ("*", "brilliantpala-agent")
                    continue
                if agent_match and line.lower().startswith("disallow:"):
                    path = line.split(":", 1)[1].strip()
                    if path and parsed.path.startswith(path):
                        return False
        except Exception:
            return True
        return True


def register_research_tools(reg) -> None:
    reg.register(WebFetchTool())
