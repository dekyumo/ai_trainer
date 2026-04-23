"""
Retrieval agent — phase 0 (replaces search_agent).

Sits above the search tools and produces a fully processed, gated, and
summarised set of resources stored in the research store.

Per resource type:
  pages  — Tavily search → extract content → LLM: gate + summarise (one_liner + summary_200)
  images — Tavily image results (pre-captioned) → stored directly, no vision gate needed
  videos — YouTube search → transcript → LLM: gate + summarise

What the research store contains after this phase:
  • Embedding of full_text (for semantic retrieval)
  • one_liner  — surfaced as a card in materials_agent prompts
  • summary_200 — second disclosure tier

Only resources that pass the gate are stored.
"""

from __future__ import annotations

import asyncio

from curriculum_agent.llm import chat
from curriculum_agent.models import (
    LearnerProfile,
    ResourceAnalysis,
    RetrievedResource,
)
from curriculum_agent.resource_store import ResourceStore
from curriculum_agent.tools.fetcher import fetch_page_text
from curriculum_agent.tools.tavily_search import tavily_search
from curriculum_agent.tools.youtube_search import youtube_search

# Concurrency guards
_PAGE_SEM = asyncio.Semaphore(5)
_LLM_SEM = asyncio.Semaphore(5)

_PAGE_QUERIES = [
    "{course_topic} fundamentals explained",
    "{course_topic} for {background}",
    "{course_topic} key concepts guide",
    "{course_topic} applications {domain}",
    "{course_topic} practical examples tutorial",
    "introduction to {course_topic} beginners",
]

_VID_QUERIES = [
    "{course_topic} explained",
    "{course_topic} tutorial {domain}",
    "{course_topic} for beginners",
]

_PAGE_SYSTEM = """\
You are helping build a curriculum on {course_topic} for a {domain} professional.
Evaluate this web page: is it a substantive, relevant educational resource?
If it is, summarise it for a curriculum designer.
Reject pages that are: paywalled, mostly navigation/links, SEO spam, or off-topic.
"""

_VIDEO_SYSTEM = """\
You are helping build a curriculum on {course_topic} for a {domain} professional.
Evaluate this video transcript: is it a relevant, high-quality educational resource?
If it is, summarise it for a curriculum designer.
Reject videos that are: promotional, off-topic, too shallow, or without useful content.
"""


def _fmt(template: str, profile: LearnerProfile) -> str:
    return template.format(
        course_topic=profile.course_topic,
        domain=profile.domain,
        background=profile.background,
    )


# ---------------------------------------------------------------------------
# Page processing
# ---------------------------------------------------------------------------

async def _process_page(hit: dict, profile: LearnerProfile) -> RetrievedResource | None:
    url = hit["url"]
    title = hit.get("title", "")
    tavily_content = hit.get("content", "")

    async with _PAGE_SEM:
        if len(tavily_content) < 200:
            fetched = await fetch_page_text(url)
            content = fetched or tavily_content
        else:
            content = tavily_content

    if len(content) < 100:
        return None

    async with _LLM_SEM:
        try:
            analysis = await chat(
                [
                    {
                        "role": "system",
                        "content": _PAGE_SYSTEM.format(
                            course_topic=profile.course_topic,
                            domain=profile.domain,
                        ),
                    },
                    {
                        "role": "user",
                        "content": (
                            f"URL: {url}\nTitle: {title}\n\n"
                            f"Content:\n{content[:4000]}"
                        ),
                    },
                ],
                schema=ResourceAnalysis,
                temperature=0.1,
                max_tokens=600,
            )
        except Exception:
            return None

    if not analysis.passed:
        return RetrievedResource(
            url=url, type="page", title=title,
            one_liner="", summary_200="", full_text="",
            passed=False, gate_reason=analysis.gate_reason,
        )

    return RetrievedResource(
        url=url,
        type="page",
        title=title,
        one_liner=analysis.one_liner,
        summary_200=analysis.summary_200,
        full_text=content[:8000],
        passed=True,
    )


# ---------------------------------------------------------------------------
# Image processing — Tavily provides captions, no vision gate needed
# ---------------------------------------------------------------------------

_IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".svg"}


def _process_tavily_image(hit: dict, profile: LearnerProfile) -> RetrievedResource | None:
    url = hit.get("url") or ""
    # description may be None even when the key exists (Tavily returns null for uncaptioned images)
    description = (hit.get("description") or "").strip()

    if not url:
        return None

    # Require a meaningful caption — images without descriptions add no value
    if not description:
        return None

    # Light URL sanity check — prefer images that look like image files
    lower_url = url.lower().split("?")[0]
    if not any(lower_url.endswith(ext) for ext in _IMAGE_EXTENSIONS):
        # Still accept if description is substantial (Tavily may serve non-extension URLs)
        if len(description) < 20:
            return None

    return RetrievedResource(
        url=url,
        type="image",
        title=description[:80],
        one_liner=description[:120],
        summary_200=description,
        full_text=description,
        passed=True,
    )


# ---------------------------------------------------------------------------
# Video processing
# ---------------------------------------------------------------------------

async def _process_video(hit: dict, profile: LearnerProfile) -> RetrievedResource | None:
    url = hit.get("url", "")
    title = hit.get("title", "")
    transcript = hit.get("transcript") or ""

    if len(transcript) < 150:
        return None

    async with _LLM_SEM:
        try:
            analysis = await chat(
                [
                    {
                        "role": "system",
                        "content": _VIDEO_SYSTEM.format(
                            course_topic=profile.course_topic,
                            domain=profile.domain,
                        ),
                    },
                    {
                        "role": "user",
                        "content": (
                            f"Title: {title}\nURL: {url}\n\n"
                            f"Transcript:\n{transcript[:4000]}"
                        ),
                    },
                ],
                schema=ResourceAnalysis,
                temperature=0.1,
                max_tokens=600,
            )
        except Exception:
            return None

    if not analysis.passed:
        return RetrievedResource(
            url=url, type="video", title=title,
            one_liner="", summary_200="", full_text="",
            passed=False, gate_reason=analysis.gate_reason,
        )

    return RetrievedResource(
        url=url,
        type="video",
        title=title,
        one_liner=analysis.one_liner,
        summary_200=analysis.summary_200,
        full_text=transcript[:8000],
        passed=True,
    )


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------

async def run_retrieval_agent(
    profile: LearnerProfile,
    store: ResourceStore,
    *,
    custom_queries: list[str] | None = None,
    verbose: bool = True,
) -> list[RetrievedResource]:
    """
    Run all searches, process + gate results, and ingest into the resource store.
    Returns all RetrievedResource objects (passed and failed) for inspection.

    custom_queries: if provided, these strings are used as Tavily page queries
                    instead of the built-in profile-based templates.
    """
    loop = asyncio.get_event_loop()

    # ── Tavily: pages + images ────────────────────────────────────────────────
    page_query_strings = (
        custom_queries if custom_queries
        else [_fmt(t, profile) for t in _PAGE_QUERIES]
    )

    page_hits: list[dict] = []
    image_hits: list[dict] = []
    seen_page_urls: set[str] = set()
    seen_image_urls: set[str] = set()

    for query in page_query_strings:
        pages, images = await loop.run_in_executor(None, tavily_search, query, 5)
        for h in pages:
            if h["url"] not in seen_page_urls:
                seen_page_urls.add(h["url"])
                page_hits.append(h)
        for img in images:
            if img["url"] not in seen_image_urls:
                seen_image_urls.add(img["url"])
                image_hits.append(img)

    # ── YouTube: videos ───────────────────────────────────────────────────────
    langs = _extract_lang_codes(profile.language_prompt)
    video_hits: list[dict] = []
    for template in _VID_QUERIES:
        hits = await loop.run_in_executor(
            None, youtube_search, _fmt(template, profile), 5, langs
        )
        video_hits.extend(hits)

    if verbose:
        print(
            f"[retrieval_agent] Raw hits: {len(page_hits)} pages, "
            f"{len(image_hits)} images (Tavily), {len(video_hits)} videos"
        )

    # ── Process pages + videos in parallel (images are sync/instant) ──────────
    async_tasks = (
        [_process_page(h, profile) for h in page_hits]
        + [_process_video(h, profile) for h in video_hits]
    )
    raw_results = await asyncio.gather(*async_tasks, return_exceptions=True)

    resources: list[RetrievedResource] = [
        r for r in raw_results if isinstance(r, RetrievedResource)
    ]

    # Images are processed synchronously (no I/O, no LLM)
    for img_hit in image_hits:
        result = _process_tavily_image(img_hit, profile)
        if result:
            resources.append(result)

    # ── Store accepted resources ──────────────────────────────────────────────
    stored = 0
    for r in resources:
        if not r.passed:
            continue
        store.save(r)
        stored += 1

    passed = [r for r in resources if r.passed]
    failed = [r for r in resources if not r.passed]

    if verbose:
        img_stored = sum(1 for r in passed if r.type == "image")
        print(
            f"[retrieval_agent] {stored} resources stored "
            f"({len(passed)} passed, {len(failed)} rejected) — "
            f"{img_stored} images."
        )

    return resources


def _extract_lang_codes(language_prompt: str) -> list[str]:
    mapping = {
        "thai": "th", "english": "en", "japanese": "ja",
        "korean": "ko", "french": "fr", "spanish": "es",
        "chinese": "zh", "german": "de", "arabic": "ar",
    }
    prompt_lower = language_prompt.lower()
    return [code for lang, code in mapping.items() if lang in prompt_lower] or ["en"]
