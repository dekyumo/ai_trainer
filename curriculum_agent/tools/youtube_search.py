"""
YouTube search + transcript fetching.

Searches YouTube via DuckDuckGo (no API key), then fetches transcripts
using YouTubeTranscriptApi with optional Webshare proxy support.

Environment variables (loaded from .env):
    WEBSHARE_PROXY_USERNAME   optional — enables proxy when set
    WEBSHARE_PROXY_PASSWORD   optional
"""

from __future__ import annotations

import os
import re
import threading

from dotenv import load_dotenv
from duckduckgo_search import DDGS
from duckduckgo_search.exceptions import RatelimitException
import time
from youtube_transcript_api import (
    YouTubeTranscriptApi,
    TranscriptsDisabled,
    NoTranscriptFound,
)
from youtube_transcript_api.proxies import WebshareProxyConfig

load_dotenv()

_MAX_RESULTS = 6
_MAX_TRANSCRIPT_CHARS = 12_000

# ---------------------------------------------------------------------------
# Proxy-aware API instance (shared, thread-safe construction)
# ---------------------------------------------------------------------------

_api_lock = threading.Lock()
_api: YouTubeTranscriptApi | None = None


def _get_api() -> YouTubeTranscriptApi:
    global _api
    with _api_lock:
        if _api is None:
            username = os.environ.get("WEBSHARE_PROXY_USERNAME", "")
            password = os.environ.get("WEBSHARE_PROXY_PASSWORD", "")
            if username and password:
                _api = YouTubeTranscriptApi(
                    proxy_config=WebshareProxyConfig(
                        proxy_username=username,
                        proxy_password=password,
                    )
                )
            else:
                _api = YouTubeTranscriptApi()
    return _api


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _extract_video_id(url: str) -> str | None:
    patterns = [
        r"(?:v=|youtu\.be/)([A-Za-z0-9_-]{11})",
        r"embed/([A-Za-z0-9_-]{11})",
    ]
    for p in patterns:
        m = re.search(p, url)
        if m:
            return m.group(1)
    return None


def _fetch_transcript(video_id: str, languages: list[str]) -> tuple[str, str]:
    """
    Returns (transcript_text, language_code).
    transcript_text is formatted as 'timestamp: text' lines.
    Returns ("", "") on any failure.
    """
    api = _get_api()
    try:
        # Log available transcripts
        available = api.list(video_id)
        available_codes = [t.language_code for t in available]

        # Try requested languages first, then fall back to whatever is available
        try_langs = [l for l in languages if l in available_codes]
        if not try_langs:
            try_langs = available_codes[:3]  # take up to 3 available

        transcript = api.fetch(video_id, languages=try_langs)
        language_code = getattr(transcript, "language_code", try_langs[0] if try_langs else "unknown")

        lines = [f"{entry.start:.1f}s: {entry.text}" for entry in transcript]
        text = "\n".join(lines)
        return text[:_MAX_TRANSCRIPT_CHARS], language_code

    except (TranscriptsDisabled, NoTranscriptFound):
        return "", ""
    except Exception:
        return "", ""


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def youtube_search(
    query: str,
    max_results: int = _MAX_RESULTS,
    languages: list[str] | None = None,
) -> list[dict]:
    """
    Search YouTube for query and return a list of dicts:
        url, title, video_id, transcript, language

    transcript may be empty if no transcript is available.
    languages is a priority list of ISO 639-1 codes; falls back to any available.
    """
    preferred_langs = (languages or []) + ["en"]
    

    yt_query = f"site:youtube.com {query}"
    with DDGS() as ddgs:
        try:
            results: list[dict] = []
            for r in ddgs.text(yt_query, max_results=max_results * 2):
                url = r["href"]
                video_id = _extract_video_id(url)
                if not video_id:
                    continue

                canonical_url = f"https://www.youtube.com/watch?v={video_id}"
                transcript_text, language_code = _fetch_transcript(video_id, preferred_langs)

                results.append(
                    {
                        "url": canonical_url,
                        "title": r["title"],
                        "video_id": video_id,
                        "transcript": transcript_text,
                        "language": language_code,
                    }
                )
                if len(results) >= max_results:
                    break
        except RatelimitException as r:
            time.sleep(20)

    return results
