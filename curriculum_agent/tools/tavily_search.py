"""
Tavily search — primary web search backend.

Returns page hits with pre-extracted content (no need to re-fetch most pages).
Also returns captioned image hits via include_images + include_image_descriptions.
Falls back gracefully if TAVILY_API_KEY is missing.
"""

from __future__ import annotations

import os
import time

from dotenv import load_dotenv

load_dotenv()


def tavily_search(
    query: str,
    max_results: int = 6,
) -> tuple[list[dict], list[dict]]:
    """
    Search via Tavily. Returns (page_hits, image_hits).

    page_hits:  list of { url, title, content, score }
    image_hits: list of { url, description } — images with Tavily-provided captions.

    Uses search_depth="advanced" so Tavily returns full page content (~2000 chars)
    rather than a short snippet — avoids silently dropping pages whose snippets are
    too short to pass the 200-char threshold in _process_page.

    Falls back to ([], []) if the API key is absent.
    """
    api_key = os.environ.get("TAVILY_API_KEY", "")
    if not api_key:
        return [], []

    from tavily import TavilyClient  # lazy import — only needed when key is present

    client = TavilyClient(api_key=api_key)
    kwargs: dict = dict(
        max_results=max_results,
        search_depth="advanced",
        include_images=True,
        include_image_descriptions=True,
    )
    try:
        response = client.search(query, **kwargs)
    except Exception:
        time.sleep(5)
        try:
            response = client.search(query, **kwargs)
        except Exception:
            return [], []

    page_hits = [
        {
            "url": r.get("url", ""),
            "title": r.get("title", ""),
            "content": r.get("content", ""),
            "score": r.get("score", 0.0),
        }
        for r in response.get("results", [])
        if r.get("url")
    ]

    # Tavily returns images as either URL strings or {url, description} dicts
    # depending on API version / plan level — handle both.
    # description may be present but null — normalise to "" at parse time.
    raw_images = response.get("images", [])
    image_hits: list[dict] = []
    for img in raw_images:
        if isinstance(img, str):
            if img:
                image_hits.append({"url": img, "description": ""})
        elif isinstance(img, dict) and img.get("url"):
            image_hits.append({
                "url": img["url"],
                "description": img.get("description") or "",
            })

    return page_hits, image_hits
