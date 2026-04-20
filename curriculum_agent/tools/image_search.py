"""
Image search using DuckDuckGo (no API key required).
Returns image metadata (url, title, source page) — not binary content.
"""

from __future__ import annotations

from duckduckgo_search import DDGS
from duckduckgo_search.exceptions import RatelimitException
import time


_MAX_RESULTS = 6


def image_search(query: str, max_results: int = _MAX_RESULTS) -> list[dict]:
    """
    Search for images related to query.
    Returns a list of dicts: url, title, source, thumbnail.
    """
    
    with DDGS() as ddgs:
        try:
            results = []
            for r in ddgs.images(query, max_results=max_results):
                results.append(
                    {
                        "url": r.get("url", ""),
                        "title": r.get("title", ""),
                        "source": r.get("source", ""),
                        "thumbnail": r.get("thumbnail", ""),
                    }
                )
        except RatelimitException as r:
            time.sleep(20)
    return results
