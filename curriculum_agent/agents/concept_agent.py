"""
Concept agent — phase 1.

Queries the research store semantically and uses an LLM to produce a
structured list of Concepts the learner needs to master.
"""

from __future__ import annotations

from curriculum_agent.llm import chat_structured
from curriculum_agent.models import Concept, ConceptListResponse, LearnerProfile
from curriculum_agent.research_store import ResearchStore


_SEED_QUERIES = [
    "key concepts fundamentals",
    "important terminology",
    "core ideas and mental models",
    "common tools and software",
    "real-world applications",
]

_SYSTEM = """\
You are an expert curriculum designer and instructional technologist.
Analyse the provided research material and produce a structured list of
learning concepts for the specific learner profile.

For each concept provide:
  - name and clear description anchored to the learner's domain
  - tags (keywords)
  - prerequisite_concepts (names of other concepts this builds on)
  - bloom_level: one of remember | understand | apply | analyse | evaluate | create
  - references: 1–3 most relevant URLs from the research material, each with type (webpage | youtube | image), url, title, description
"""


async def run_concept_agent(
    profile: LearnerProfile,
    store: ResearchStore,
    *,
    verbose: bool = True,
) -> list[Concept]:
    """Query research store and return a curated concept list."""
    snippets: list[str] = []
    urls_seen: set[str] = set()

    for seed in _SEED_QUERIES:
        query = f"{profile.course_topic} {seed}"
        results = store.query(query, top_k=4)
        for r in results:
            if r["url"] not in urls_seen:
                urls_seen.add(r["url"])
                snippets.append(
                    f"[{r['source_type']}] {r['title']}\nURL: {r['url']}\n{r['content'][:800]}"
                )

    research_block = "\n\n---\n\n".join(snippets[:20])

    messages = [
        {"role": "system", "content": _SYSTEM},
        {
            "role": "user",
            "content": (
                f"Learner profile:\n"
                f"- Name: {profile.name}\n"
                f"- Background: {profile.background}\n"
                f"- Domain: {profile.domain}\n"
                f"- Course topic: {profile.course_topic}\n"
                f"- Language context: {profile.language_prompt}\n\n"
                f"Research material (excerpts):\n{research_block}\n\n"
                f"Produce a comprehensive, well-sequenced list of concepts this learner "
                f"needs to master in '{profile.course_topic}'. "
                f"Anchor every concept to their {profile.domain} background. "
                f"Include 10–20 concepts. "
                f"Assign bloom_level appropriately, sequence simpler before complex. "
                f"For references, pick the 1–3 most relevant URLs from the research material."
            ),
        },
    ]

    response = await chat_structured(messages, ConceptListResponse, temperature=0.2, max_tokens=6000)

    if verbose:
        print(f"[concept_agent] Produced {len(response.concepts)} concepts.")
    return response.concepts
