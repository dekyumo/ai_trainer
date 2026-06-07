"""
Retrieval agent — phase 0b (runs AFTER concept_agent).

Driven by the concept list produced in phase 1, this agent runs two search
passes per concept and stores all gated resources in the ResourceStore.

Pass A — Technical learning resources (Tavily pages + YouTube):
  Targets tutorials, explanations, and lecture videos for each AI concept,
  in the learner's native language.

Pass B — Domain/authentic documents (Tavily pages only):
  Targets real-world domain documents relevant to each concept
  (e.g. a Thai FDA regulation text, a flour-mill QC standard).
  Failures are silent — not every concept has a matching document.

Plus one general course-level search at the start.

Per resource type:
  pages  — Tavily search → extract content → LLM: gate + summarise
  images — Tavily image results (pre-captioned) → stored directly
  videos — YouTube Data API v3 → transcript → LLM: gate + summarise
"""

from __future__ import annotations

import asyncio

from curriculum_agent.llm import chat
from curriculum_agent.models import (
    Concept,
    LearnerProfile,
    ResourceAnalysis,
    RetrievedResource,
)
from curriculum_agent.prompts.retrieval import (
    PAGE_GATE_SYSTEM,
    PAGE_GATE_USER,
    VIDEO_GATE_SYSTEM,
    VIDEO_GATE_USER,
)
from curriculum_agent.resource_store import ResourceStore
from curriculum_agent.tools.fetcher import fetch_page_text
from curriculum_agent.tools.tavily_search import tavily_search
from curriculum_agent.tools.youtube_search import youtube_search

# Concurrency guards
_PAGE_SEM = asyncio.Semaphore(5)
_LLM_SEM = asyncio.Semaphore(5)

# ---------------------------------------------------------------------------
# Language helpers
# ---------------------------------------------------------------------------

# Native-language translation of the word "tutorial" for search queries
_TUTORIAL_WORD = {
    "th": "บทเรียน",
    "ja": "チュートリアル",
    "ko": "튜토리얼",
    "fr": "tutoriel",
    "es": "tutorial",
    "de": "Tutorial",
    "ar": "درس تعليمي",
    "zh": "教程",
    "en": "tutorial",
}



def _q(*parts: str) -> str:
    """Join non-empty parts into a single query string."""
    return " ".join(p for p in parts if p.strip())


# ---------------------------------------------------------------------------
# Query builders
# ---------------------------------------------------------------------------

def _build_queries(
    profile: LearnerProfile,
    concepts: list[Concept],
) -> list[tuple[str, str]]:
    """
    Return list of (search_type, query_string) pairs.
    search_type is one of: 'page_tutorial', 'page_domain', 'video'.

    Query shapes (all in the learner's native language):
      Tutorial : "{search_qualifier} {name_native} {tutorial_word}"
      Video    : "{search_qualifier} {name_native}"
      Domain   : "{search_qualifier} {name_native} {domain_qualifier}"

    search_qualifier anchors generic concept names (chunking, hallucination…)
    to the correct subject area (e.g. "生成AI").
    domain_qualifier is a short native-language phrase replacing the full
    domain string in Pass-B searches (e.g. "人事管理 HR").
    No language-script suffix is appended: native-script terms already steer
    search engines to native-language results.
    """
    lang_code = profile.native_language_code
    tutorial_word = _TUTORIAL_WORD.get(lang_code, "tutorial")
    sq = profile.search_qualifier   # e.g. "生成AI"
    dq = profile.domain_qualifier   # e.g. "人事管理 HR"

    queries: list[tuple[str, str]] = []

    # General course-level search
    queries.append(("page_tutorial", _q(sq, profile.course_topic, tutorial_word)))

    for concept in concepts:
        name = concept.name_native or concept.name

        # Pass A: tutorial/explanation (Tavily)
        queries.append(("page_tutorial", _q(sq, name, tutorial_word)))

        # Pass A: YouTube
        #queries.append(("video", _q(sq, name)))

        # Pass B: domain authentic document (Tavily)
        queries.append(("page_domain", _q(sq, name, dq)))

    return queries


# ---------------------------------------------------------------------------
# Page processing
# ---------------------------------------------------------------------------

async def _process_page(
    hit: dict,
    profile: LearnerProfile,
    log_prefix: str,
) -> RetrievedResource | None:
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
                        "content": PAGE_GATE_SYSTEM.render(
                            course_topic=profile.course_topic,
                            domain=profile.domain,
                            language_prompt=profile.language_prompt,
                        ),
                    },
                    {
                        "role": "user",
                        "content": PAGE_GATE_USER.render(
                            url=url,
                            title=title,
                            content=content[:4000],
                        ),
                    },
                ],
                schema=ResourceAnalysis,
                temperature=0.1,
                max_tokens=600,
                log_prefix=log_prefix,
                cheaper_model=True,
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
        url=url, type="page", title=title,
        one_liner=analysis.one_liner,
        summary_200=analysis.summary_200,
        full_text=content[:8000],
        passed=True,
    )


# ---------------------------------------------------------------------------
# Image processing — Tavily provides captions, no vision gate needed
# ---------------------------------------------------------------------------

_IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".svg"}


def _process_tavily_image(hit: dict) -> RetrievedResource | None:
    url = hit.get("url") or ""
    description = (hit.get("description") or "").strip()

    if not url or not description:
        return None

    lower_url = url.lower().split("?")[0]
    if not any(lower_url.endswith(ext) for ext in _IMAGE_EXTENSIONS):
        if len(description) < 20:
            return None

    return RetrievedResource(
        url=url,
        type="image",
        title=description[:800],
        one_liner=description[:1200],
        summary_200=description,
        full_text=description,
        passed=True,
    )


# ---------------------------------------------------------------------------
# Video processing
# ---------------------------------------------------------------------------

async def _process_video(
    hit: dict,
    profile: LearnerProfile,
    log_prefix: str,
) -> RetrievedResource | None:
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
                        "content": VIDEO_GATE_SYSTEM.render(
                            course_topic=profile.course_topic,
                            domain=profile.domain,
                        ),
                    },
                    {
                        "role": "user",
                        "content": VIDEO_GATE_USER.render(
                            url=url,
                            title=title,
                            transcript=transcript[:4000],
                        ),
                    },
                ],
                schema=ResourceAnalysis,
                temperature=0.1,
                max_tokens=6000,
                log_prefix=log_prefix,
                cheaper_model=True,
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
        url=url, type="video", title=title,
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
    concepts: list[Concept],
    store: ResourceStore,
    *,
    log_prefix: str = "",
    verbose: bool = True,
) -> list[RetrievedResource]:
    """
    Run concept-driven searches, gate results, and ingest into the resource store.

    Two passes per concept:
      A) Tutorial/learning resources — Tavily pages + YouTube, in the learner's language
      B) Domain/authentic documents  — Tavily pages, concept × domain in native language

    Returns all RetrievedResource objects (passed and failed) for inspection.
    """
    _prefix = f"{log_prefix}-retrieval_agent" if log_prefix else "retrieval_agent"
    loop = asyncio.get_event_loop()

    lang_code = profile.native_language_code
    langs = [lang_code] if lang_code != "en" else ["en"]  # passed to youtube_search for transcript language preference

    queries = _build_queries(profile, concepts)

    print(f"[retrieval_agent] lang={lang_code}, {len(queries)} queries")

    page_hits: list[dict] = []
    image_hits: list[dict] = []
    video_hits: list[dict] = []
    seen_page_urls: set[str] = set()
    seen_image_urls: set[str] = set()

    for search_type, query in queries:
        print(f"[retrieval_agent] {search_type}: {query}")
        if search_type in ("page_tutorial", "page_domain"):
            pages, images = await loop.run_in_executor(
                None, tavily_search, query, 30
            )
            for h in pages:
                if h["url"] not in seen_page_urls:
                    seen_page_urls.add(h["url"])
                    page_hits.append(h)
            for img in images:
                if img["url"] not in seen_image_urls:
                    seen_image_urls.add(img["url"])
                    image_hits.append(img)
        elif search_type == "video":
            hits = await loop.run_in_executor(
                None, youtube_search, query, 5, langs
            )
            video_hits.extend(hits)

    if verbose:
        print(
            f"[retrieval_agent] Raw hits: {len(page_hits)} pages, "
            f"{len(image_hits)} images, {len(video_hits)} videos"
        )
    print(f"[retrieval_agent] Processing {len(page_hits)} pages and {len(video_hits)} videos")

    # Process pages + videos in parallel; images are instant
    async_tasks = (
        [_process_page(h, profile, _prefix) for h in page_hits]
        + [_process_video(h, profile, _prefix) for h in video_hits]
    )
    raw_results = await asyncio.gather(*async_tasks, return_exceptions=True)

    resources: list[RetrievedResource] = [
        r for r in raw_results if isinstance(r, RetrievedResource)
    ]

    for img_hit in image_hits:
        result = _process_tavily_image(img_hit)
        if result:
            resources.append(result)

    stored = 0
    for r in resources:
        if r.passed:
            store.save(r)
            stored += 1

    passed = [r for r in resources if r.passed]
    failed = [r for r in resources if not r.passed]

    if verbose:
        img_stored = sum(1 for r in passed if r.type == "image")
        print(
            f"[retrieval_agent] {stored} stored "
            f"({len(passed)} passed, {len(failed)} rejected) — "
            f"{img_stored} images."
        )

    return resources
