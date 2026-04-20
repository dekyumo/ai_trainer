"""
Web search tool using DuckDuckGo (no API key required).
Fetches page text for the top results and returns structured snippets.
"""

from __future__ import annotations

import httpx
from duckduckgo_search import DDGS
from duckduckgo_search.exceptions import RatelimitException
import time
from bs4 import BeautifulSoup


_MAX_RESULTS = 8
_FETCH_TIMEOUT = 10
_MAX_CONTENT_CHARS = 8_000


def _fetch_text(url: str) -> str:
    try:
        resp = httpx.get(url, timeout=_FETCH_TIMEOUT, follow_redirects=True,
                         headers={"User-Agent": "Mozilla/5.0 (compatible; ai-trainer/1.0)"})
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")
        for tag in soup(["script", "style", "nav", "footer", "header"]):
            tag.decompose()
        text = soup.get_text(separator="\n", strip=True)
        return text[:_MAX_CONTENT_CHARS]
    except Exception:
        return ""


def web_search(query: str, max_results: int = _MAX_RESULTS) -> list[dict]:
    """
    Search the web for query and return a list of dicts with:
        url, title, snippet, content (page text, truncated)
    """
    
    with DDGS() as ddgs:
        try:
            results = []
            for r in ddgs.text(query, max_results=max_results):
                content = _fetch_text(r["href"])
                results.append(
                    {
                        "url": r["href"],
                        "title": r["title"],
                        "snippet": r.get("body", ""),
                        "content": content,
                    }
                )
        except RatelimitException as r:
            time.sleep(20)
    return results
