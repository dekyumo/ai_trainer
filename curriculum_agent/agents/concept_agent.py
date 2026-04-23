"""
Concept agent — phase 1.

Queries the research store semantically and uses an LLM to produce a
structured list of Concepts the learner needs to master.
"""

from __future__ import annotations

from curriculum_agent.llm import chat
from curriculum_agent.models import Concept, ConceptListResponse, LearnerProfile
from curriculum_agent.resource_store import ResourceStore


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
  - name: the technical concept name (e.g. "Retrieval-Augmented Generation")
  - description: a precise technical definition of the concept
  - domain_examples: 2–4 concrete illustrations of this concept expressed entirely
    in the learner's own professional domain — NOT generic AI examples.
    Each entry is a short sentence showing how this concept manifests in real work
    the learner already does.
    e.g. for RAG + HR specialist:
      "checking an employee's leave balance before answering a paternity leave query"
      "injecting an employee's contract terms into a prompt before answering a benefit question"
  - domain_exercises: 2–3 specific hands-on tasks the learner can complete using
    their domain context. Each exercise is actionable and scoped to one sitting.
    e.g. "write a prompt that chunks an employment contract into retrievable sections"
         "compare model answers with and without injected employee profile information"
  - tags: keyword list
  - prerequisite_concepts: names of other concepts this builds on
  - references: 1–3 most relevant URLs from the research material

Do NOT assign a Bloom level to concepts — Bloom levels are assigned to modules,
not to individual concepts. A concept can be taught at any cognitive level depending
on the module context.
"""


async def run_concept_agent(
    profile: LearnerProfile,
    store: ResourceStore,
    *,
    verbose: bool = True,
) -> list[Concept]:
    """Query resource store and return a curated concept list."""
    snippets: list[str] = []
    urls_seen: set[str] = set()

    for seed in _SEED_QUERIES:
        query = f"{profile.course_topic} {seed}"
        for _, r in store.search(query, top_k=4):
            if r.url not in urls_seen:
                urls_seen.add(r.url)
                snippets.append(
                    f"[{r.type}] {r.title}\nURL: {r.url}\n{r.full_text[:800]}"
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
                f"Produce a comprehensive list of concepts this learner "
                f"needs to master in '{profile.course_topic}'. "
                f"Include 10–20 concepts. Order them so foundational concepts come first "
                f"(prerequisite_concepts makes the dependencies explicit). "
                f"For references, pick the 1–3 most relevant URLs from the research material.\n\n"
                f"CRITICAL — domain grounding:\n"
                f"Every concept must have domain_examples and domain_exercises rooted "
                f"entirely in the learner's world: {profile.domain} / {profile.background}. "
                f"Domain examples show the concept as it appears in {profile.domain} work. "
                f"Domain exercises are concrete tasks a {profile.domain} professional can do "
                f"at their desk to practise this concept. "
                f"Do NOT use generic AI industry examples — always translate to {profile.domain}."
            ),
        },
    ]

    response = await chat(messages, schema=ConceptListResponse, temperature=0.2, max_tokens=6000)

    if verbose:
        print(f"[concept_agent] Produced {len(response.concepts)} concepts.")
    return response.concepts
