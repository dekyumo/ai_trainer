"""
YouTube search + transcript fetching.

Discovers videos via the YouTube Data API v3 (requires YOUTUBE_API_KEY),
then fetches transcripts using YouTubeTranscriptApi with optional Webshare
proxy support.

Environment variables (loaded from .env):
    YOUTUBE_API_KEY           required — YouTube Data API v3 key
    WEBSHARE_PROXY_USERNAME   optional — enables proxy when set
    WEBSHARE_PROXY_PASSWORD   optional
"""

from __future__ import annotations

import os
import re
import threading

import httpx
from dotenv import load_dotenv
from youtube_transcript_api import (
    YouTubeTranscriptApi,
    TranscriptsDisabled,
    NoTranscriptFound,
)
from youtube_transcript_api.proxies import WebshareProxyConfig

load_dotenv()

_MAX_RESULTS = 6
_MAX_TRANSCRIPT_CHARS = 12_000
_YT_SEARCH_URL = "https://www.googleapis.com/youtube/v3/search"

# ---------------------------------------------------------------------------
# Proxy-aware transcript API (shared, thread-safe construction)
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
        available = api.list(video_id)
        available_codes = [t.language_code for t in available]

        try_langs = [l for l in languages if l in available_codes]
        if not try_langs:
            try_langs = available_codes[:3]

        transcript = api.fetch(video_id, languages=try_langs)
        language_code = getattr(transcript, "language_code", try_langs[0] if try_langs else "unknown")

        lines = [f"{entry.start:.1f}s: {entry.text}" for entry in transcript]
        text = "\n".join(lines)
        return text[:_MAX_TRANSCRIPT_CHARS], language_code

    except (TranscriptsDisabled, NoTranscriptFound):
        return "", ""
    except Exception:
        return "", ""


def _search_video_ids(query: str, max_results: int, api_key: str) -> list[dict]:
    """Call YouTube Data API v3 search.list; return list of {video_id, title, url}."""
    try:
        response = httpx.get(
            _YT_SEARCH_URL,
            params={
                "part": "snippet",
                "q": query,
                "type": "video",
                "maxResults": max_results,
                "key": api_key,
            },
            timeout=15,
        )
        response.raise_for_status()
        return [
            {
                "video_id": item["id"]["videoId"],
                "title": item["snippet"]["title"],
                "url": f"https://www.youtube.com/watch?v={item['id']['videoId']}",
            }
            for item in response.json().get("items", [])
            if item.get("id", {}).get("videoId")
        ]
    except Exception:
        return []


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def youtube_search(
    query: str,
    max_results: int = _MAX_RESULTS,
    languages: list[str] | None = None,
) -> list[dict]:
    """
    Search YouTube via the Data API v3 and return a list of dicts:
        url, title, video_id, transcript, language

    transcript may be empty if no transcript is available.
    languages is a priority list of ISO 639-1 codes; falls back to any available.
    Returns [] if YOUTUBE_API_KEY is not set.
    """
    api_key = os.environ.get("YOUTUBE_API_KEY", "")
    if not api_key:
        return []

    preferred_langs = (languages or []) + ["en"]
    hits = _search_video_ids(query, max_results * 2, api_key)

    results: list[dict] = []
    for hit in hits:
        transcript_text, language_code = _fetch_transcript(hit["video_id"], preferred_langs)
        results.append(
            {
                "url": hit["url"],
                "title": hit["title"],
                "video_id": hit["video_id"],
                "transcript": transcript_text,
                "language": language_code,
            }
        )
        if len(results) >= max_results:
            break

    return results
