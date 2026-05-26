"""
Curriculum agent — phase 2.

Takes a concept list and produces a CurriculumPlan header plus two flat lists:
  - Modules     (one per concept, sequenced by logical dependency)
  - AlignmentRows (constructive alignment table — one row per concept)

These are stored individually in the WorkspaceStore.
Can be re-run with a judge critique to revise the plan.
"""

from __future__ import annotations

from pydantic import BaseModel

from curriculum_agent.llm import chat
from curriculum_agent.models import (
    AlignmentRow,
    Concept,
    CurriculumPlan,
    LearnerProfile,
    Module,
)
from curriculum_agent.prompts.curriculum import CURRICULUM_SYSTEM, CURRICULUM_USER


# ---------------------------------------------------------------------------
# Internal LLM response model
# ---------------------------------------------------------------------------

class _FullCurriculumResponse(BaseModel):
    """Internal model used only for LLM structured output. Not stored directly."""
    title: str
    description: str
    modules: list[Module]
    alignment_table: list[AlignmentRow]


def _concepts_block(concepts: list[Concept]) -> str:
    lines = []
    for c in concepts:
        line = f"- {c.name}: {c.description}"
        if c.prerequisite_concepts:
            line += f" (requires: {', '.join(c.prerequisite_concepts)})"
        lines.append(line)
    return "\n".join(lines)


async def run_curriculum_agent(
    profile: LearnerProfile,
    concepts: list[Concept],
    *,
    critique: str | None = None,
    log_prefix: str = "",
    verbose: bool = True,
) -> tuple[CurriculumPlan, list[Module], list[AlignmentRow]]:
    """
    Produce or revise the curriculum.
    Returns a flat tuple: (plan_header, modules, alignment_rows).
    One module is created per concept, sequenced by logical dependency.
    Pass critique from a previous judge run to trigger revision.
    """
    _prefix = f"{log_prefix}-curriculum_agent" if log_prefix else "curriculum_agent"

    agent_descriptions = "\n".join(
        f"  - {a.id}: {a.description} (tools: {', '.join(a.tools)})"
        for a in profile.domain_agents
    ) or "  (none defined)"

    critique_section = (
        f"PREVIOUS JUDGE CRITIQUE — address all points:\n{critique}\n\n"
        if critique else ""
    )

    response = await chat(
        [
            {"role": "system", "content": CURRICULUM_SYSTEM.render()},
            {
                "role": "user",
                "content": CURRICULUM_USER.render(
                    name=profile.name,
                    background=profile.background,
                    domain=profile.domain,
                    course_topic=profile.course_topic,
                    language_prompt=profile.language_prompt,
                    agent_descriptions=agent_descriptions,
                    concepts_block=_concepts_block(concepts),
                    critique_section=critique_section,
                ),
            },
        ],
        schema=_FullCurriculumResponse,
        temperature=0.3,
        max_tokens=8000,
        log_prefix=_prefix,
    )

    plan = CurriculumPlan(title=response.title, description=response.description)

    if verbose:
        print(
            f"[curriculum_agent] Plan: {len(response.modules)} modules, "
            f"{len(response.alignment_table)} alignment rows."
        )

    return plan, response.modules, response.alignment_table
