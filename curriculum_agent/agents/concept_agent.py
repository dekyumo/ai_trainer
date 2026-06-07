"""
Concept agent — phase 1.

Generates a structured list of Concepts from the learner profile alone.
No resource store is needed at this stage — the LLM derives concepts from
its knowledge of the course topic, grounded in the learner's domain context.

Retrieval (phase 0b) runs AFTER this agent, using the concept list as input
to drive targeted searches per concept.
"""

from __future__ import annotations

from curriculum_agent.llm import chat
from curriculum_agent.models import Concept, ConceptListResponse, LearnerProfile
from curriculum_agent.prompts.concept import CONCEPT_SYSTEM, CONCEPT_USER


async def run_concept_agent(
    profile: LearnerProfile,
    *,
    log_prefix: str = "",
    verbose: bool = True,
) -> list[Concept]:
    """Generate the concept list from the learner profile. No resource store needed."""
    _prefix = f"{log_prefix}-concept_agent" if log_prefix else "concept_agent"

    messages = [
        {"role": "system", "content": CONCEPT_SYSTEM.render()},
        {
            "role": "user",
            "content": CONCEPT_USER.render(
                name=profile.name,
                background=profile.background,
                domain=profile.domain,
                course_topic=profile.course_topic,
                language_prompt=profile.language_prompt,
            ),
        },
    ]

    response = await chat(
        messages,
        schema=ConceptListResponse,
        temperature=0.2,
        max_tokens=20000,
        log_prefix=_prefix,
    )

    if verbose:
        print(f"[concept_agent] Produced {len(response.concepts)} concepts.")
    return response.concepts
