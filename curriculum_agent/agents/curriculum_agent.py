"""
Curriculum agent — phase 2.

Takes a concept list and produces a full CurriculumPlan:
  - A sequence of Modules, each covering a cluster of concepts
  - A constructive alignment table (concept × means × action × outcome × process)
  - A required materials list (PDFs, fake docs, tool specs, agent specs)

Can be re-run with a judge critique to revise the plan.
"""

from __future__ import annotations

from curriculum_agent.llm import chat_structured
from curriculum_agent.models import (
    Concept,
    CurriculumPlan,
    LearnerProfile,
)


_SYSTEM = """\
You are a senior instructional designer specialised in constructive alignment
(Biggs), experiential learning (Kolb), and scaffolded curriculum design.

TEACHING ENVIRONMENT
The learner has access to an interactive AI playground where they can:
  - Chat with specialised domain AI agents (e.g. a sensor agent, a contract agent, a QC agent)
  - Use list_files and read_file tools to browse virtual domain data files (sensor logs,
    supplier contracts, QC reports, …)
  - Experiment freely with AI-powered tools in a safe, realistic domain context

Design the curriculum to leverage the playground actively: include playground-based
exercises wherever hands-on experimentation with AI agents will deepen understanding.

ALIGNMENT TABLE GUIDANCE
  means        : A list of teaching activities for this concept, ordered to move the learner
                 up Bloom's hierarchy step by step. A concept should have multiple activities,
                 not just one. Examples:
                   ["introductory video", "concept reading", "playground exercise with sensor_agent"]
                   ["short lecture", "worked example", "reflection discussion", "mini-project"]
                 Use "playground exercise with <agent_id>" when an agent activity is appropriate.

  learner_action: What the learner concretely does at the culmination of these activities.

  outcome      : The measurable learning outcome (action verb + object, Bloom-aligned).

  process      : A free-text, learner-centric description of the learner's experience with
                 this concept — what they encounter, how they reflect, what they build or
                 discover. Write it from the learner's perspective. It is not a closed label;
                 describe the actual journey.

MATERIALS
  required_materials must include one PDF per module, plus fake_doc / tool_spec / agent_spec
  entries matching the playground domain assets and agent specs in the profile.
"""


def _concepts_block(concepts: list[Concept]) -> str:
    lines = []
    for c in concepts:
        lines.append(
            f"- {c.name} [{c.bloom_level}]: {c.description}"
            + (f" (requires: {', '.join(c.prerequisite_concepts)})" if c.prerequisite_concepts else "")
        )
    return "\n".join(lines)


async def run_curriculum_agent(
    profile: LearnerProfile,
    concepts: list[Concept],
    *,
    critique: str | None = None,
    verbose: bool = True,
) -> CurriculumPlan:
    """
    Produce or revise a CurriculumPlan.
    Pass critique from a previous judge run to trigger revision.
    """
    agent_descriptions = "\n".join(
        f"  - {a.id}: {a.description} (tools: {', '.join(a.tools)})"
        for a in profile.domain_agents
    )

    user_content = (
        f"Learner profile:\n"
        f"- Name: {profile.name}\n"
        f"- Background: {profile.background}\n"
        f"- Domain: {profile.domain}\n"
        f"- Course topic: {profile.course_topic}\n"
        f"- Language context: {profile.language_prompt}\n\n"
        f"Playground domain assets (VFS paths): {', '.join(profile.vfs_domain_assets)}\n"
        f"Playground domain agents:\n{agent_descriptions}\n\n"
        f"Concepts to cover:\n{_concepts_block(concepts)}\n\n"
    )

    if critique:
        user_content += (
            f"PREVIOUS JUDGE CRITIQUE — you MUST address all points:\n{critique}\n\n"
        )

    user_content += (
        "Design a complete curriculum plan. "
        "Group related concepts into 4–8 modules with clear sequencing. "
        "Every concept must appear in exactly one module and one alignment row. "
        "Use the playground agents and VFS data in the means lists where relevant — "
        "the playground is a first-class teaching tool, not an afterthought."
    )

    plan = await chat_structured(
        [
            {"role": "system", "content": _SYSTEM},
            {"role": "user", "content": user_content},
        ],
        CurriculumPlan,
        temperature=0.3,
        max_tokens=8000,
    )

    if verbose:
        print(
            f"[curriculum_agent] Plan: {len(plan.modules)} modules, "
            f"{len(plan.alignment_table)} alignment rows, "
            f"{len(plan.required_materials)} materials."
        )
    return plan
