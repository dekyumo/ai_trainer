"""
Search agent — phase 0.

Runs web, YouTube and image searches for each topic in the learner profile
and pushes all results into the research store.  Does not return content
directly; downstream agents query the store semantically.
"""

from __future__ import annotations

import asyncio
from typing import Sequence

from curriculum_agent.models import LearnerProfile
from curriculum_agent.research_store import ResearchStore
from curriculum_agent.tools.web_search import web_search
from curriculum_agent.tools.youtube_search import youtube_search
from curriculum_agent.tools.image_search import image_search


_TOPIC_QUERIES = [
    "{course_topic} fundamentals",
    "{course_topic} for {background}",
    "{course_topic} key concepts",
    "{course_topic} applications {domain}",
    "important tools {course_topic}",
    "best resources learn {course_topic}",
]

_YT_QUERIES = [
    "{course_topic} explained",
    "{course_topic} tutorial {domain}",
    "{course_topic} for beginners",
]

_IMG_QUERIES = [
    "{course_topic} diagram",
    "{course_topic} architecture overview",
]


def _fmt(template: str, profile: LearnerProfile) -> str:
    return template.format(
        course_topic=profile.course_topic,
        domain=profile.domain,
        background=profile.background,
    )


async def _ingest_web(store: ResearchStore, query: str, tags: list[str]) -> int:
    loop = asyncio.get_event_loop()
    results = await loop.run_in_executor(None, web_search, query)
    count = 0
    for r in results:
        if r["content"]:
            store.add(
                url=r["url"],
                title=r["title"],
                content=r["snippet"] + "\n\n" + r["content"],
                source_type="webpage",
                concept_tags=tags,
            )
            count += 1
    return count


async def _ingest_youtube(
    store: ResearchStore,
    query: str,
    tags: list[str],
    languages: list[str],
) -> int:
    loop = asyncio.get_event_loop()
    results = await loop.run_in_executor(None, youtube_search, query, 6, languages)
    count = 0
    for r in results:
        text = r["title"] + "\n\n" + (r["transcript"] or "(no transcript available)")
        store.add(
            url=r["url"],
            title=r["title"],
            content=text,
            source_type="youtube",
            concept_tags=tags,
        )
        count += 1
    return count


async def _ingest_images(store: ResearchStore, query: str, tags: list[str]) -> int:
    loop = asyncio.get_event_loop()
    results = await loop.run_in_executor(None, image_search, query)
    count = 0
    for r in results:
        if r["url"]:
            store.add(
                url=r["url"],
                title=r["title"],
                content=f"Image: {r['title']}\nSource: {r['source']}",
                source_type="image",
                concept_tags=tags,
            )
            count += 1
    return count


async def run_search_agent(
    profile: LearnerProfile,
    store: ResearchStore,
    *,
    verbose: bool = True,
) -> int:
    """
    Run all searches for the learner profile and ingest results into the store.
    Returns total number of documents ingested.
    """
    tags = [profile.course_topic, profile.domain]
    tasks = []

    for template in _TOPIC_QUERIES:
        query = _fmt(template, profile)
        tasks.append(_ingest_web(store, query, tags))

    for template in _YT_QUERIES:
        query = _fmt(template, profile)
        # Extract language codes from language_prompt heuristically
        langs = _extract_lang_codes(profile.language_prompt)
        tasks.append(_ingest_youtube(store, query, tags, langs))

    for template in _IMG_QUERIES:
        query = _fmt(template, profile)
        tasks.append(_ingest_images(store, query, tags))

    counts = await asyncio.gather(*tasks)
    total = sum(counts)
    if verbose:
        print(f"[search_agent] Ingested {total} documents into research store.")
    return total


def _extract_lang_codes(language_prompt: str) -> list[str]:
    """Heuristically extract ISO 639-1 language codes from a language prompt string."""
    mapping = {
        "thai": "th", "english": "en", "japanese": "ja",
        "korean": "ko", "french": "fr", "spanish": "es",
        "chinese": "zh", "german": "de", "arabic": "ar",
    }
    prompt_lower = language_prompt.lower()
    return [code for lang, code in mapping.items() if lang in prompt_lower] or ["en"]
