"""Deep-research pipeline and the domain-scoped crawler, with fake search/fetch functions."""
from __future__ import annotations

import pytest

from app.browser.crawler import export, run_crawl
from app.research.engine import ResearchEngine
from tests.conftest import ScriptedProvider, text_result


@pytest.mark.asyncio
async def test_research_pipeline_cites_only_fetched_sources():
    provider = ScriptedProvider([
        text_result("capital of Australia\nCanberra official site"),      # query plan
        text_result("The capital is Canberra [SRC 1]."),                  # synthesis
        text_result("NONE"),                                              # gap check
    ])
    pages = {
        "https://example.com/canberra": {"text": "Canberra is the capital of Australia.", "status": 200},
        "https://example.com/blocked": {"challenge": True, "status": 403},
    }

    async def search_fn(q, n):
        return [
            {"title": "Canberra", "url": "https://example.com/canberra", "snippet": "capital"},
            {"title": "Blocked", "url": "https://example.com/blocked", "snippet": "blocked"},
        ]

    async def fetch_fn(url):
        return {**pages[url], "url": url, "title": ""}

    engine = ResearchEngine(provider, search_fn, fetch_fn, model="fake/model")
    report = await engine.run("What is the capital of Australia?")
    assert "Canberra" in report.answer
    cited_urls = [c["url"] for c in report.citations]
    assert cited_urls == ["https://example.com/canberra"]  # challenged page is never cited
    assert any(s.challenge for s in report.sources)
    assert report.gaps == []


@pytest.mark.asyncio
async def test_crawler_confined_to_domain_and_exports():
    site = {
        "https://example.com/": {"text": '<a href="/a">A</a> <a href="https://other.com/x">X</a> [B](/b)', "status": 200, "title": "Home"},
        "https://example.com/a": {"text": "Page A [home](/)", "status": 200, "title": "A"},
        "https://example.com/b": {"text": "Page B", "status": 200, "title": "B"},
    }

    async def fetch_fn(url):
        return site[url]

    result = await run_crawl("https://example.com/", fetch_fn, max_depth=2, delay_seconds=0)
    urls = {p.url for p in result.pages}
    assert urls == {"https://example.com/", "https://example.com/a", "https://example.com/b"}
    assert "other.com" not in str(urls)
    assert "Page A" in export(result, "markdown")
    assert '"url": "https://example.com/a"' in export(result, "json")
    assert "https://example.com/b" in export(result, "csv")


@pytest.mark.asyncio
async def test_crawler_stops_on_challenge():
    async def fetch_fn(url):
        if url.endswith("/login"):
            return {"challenge": True, "status": 403, "text": "", "title": ""}
        return {"text": '<a href="/login">Login</a>', "status": 200, "title": "Home"}

    result = await run_crawl("https://example.com/", fetch_fn, max_depth=3, delay_seconds=0)
    assert result.stopped_for_challenge is True
    assert result.challenge_pages == ["https://example.com/login"]
