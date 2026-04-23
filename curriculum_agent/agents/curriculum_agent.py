"""
Curriculum agent — phase 2.

Takes a concept list and produces a CurriculumPlan header plus three flat lists:
  - Modules (each covering a cluster of concepts)
  - AlignmentRows (constructive alignment table — one row per concept)
  - MaterialSpecs (PDFs, fake docs, tool specs, agent specs)

These four artefacts are stored individually in the WorkspaceStore by the harness;
CurriculumPlan no longer embeds them as nested fields.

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
    MaterialSpec,
    Module,
)


# ---------------------------------------------------------------------------
# Internal LLM response model — unpacked by the agent before returning
# ---------------------------------------------------------------------------

class _FullCurriculumResponse(BaseModel):
    """Internal model used only for LLM structured output. Not stored directly."""
    title: str
    description: str
    modules: list[Module]
    alignment_table: list[AlignmentRow]
    required_materials: list[MaterialSpec]


_SYSTEM = """\
You are a senior instructional designer specialised in constructive alignment
(Biggs), experiential learning (Kolb), and scaffolded curriculum design.

TEACHING ENVIRONMENT
The learner has access to an interactive AI playground where they can:
  - Chat with specialised domain AI agents (e.g. a sensor agent, a contract agent)
  - Use list_files and read_file tools to browse virtual domain data files
  - Experiment freely with AI-powered tools in a safe, realistic domain context

Design the curriculum to leverage the playground actively.

BLOOM PROGRESSION — REQUIRED
Each module carries a single bloom_level representing its culminating cognitive demand.
Modules must form a strict ascending arc across the course sequence:

  Early modules  (seq 1–2) → remember, understand
  Mid modules    (seq 3–4) → apply, analyse
  Late modules   (seq 5+)  → evaluate, create

The final module must reach "create" — the learner constructs something new
(e.g. designing a prompt pipeline, writing an agent specification, building a
domain-specific AI workflow from scratch).

ALIGNMENT TABLE GUIDANCE
  means        : Ordered teaching activities for this concept, moving from exposure
                 toward the module's bloom_level. Multiple activities per concept.
                 Example: ["introductory video", "concept reading", "playground exercise with sensor_agent"]

  learner_action: What the learner concretely does at the culmination of these activities.

  outcome      : Measurable learning outcome — action verb must match the module's
                 bloom_level (e.g. "apply" → "apply RAG to retrieve employee records";
                 "create" → "design a prompt pipeline for milling QC anomaly detection").

MATERIALS
  required_materials must include one PDF per module, plus fake_doc / tool_spec /
  agent_spec entries matching the playground domain assets and agent specs.
"""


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
    verbose: bool = True,
) -> tuple[CurriculumPlan, list[Module], list[AlignmentRow], list[MaterialSpec]]:
    """
    Produce or revise the curriculum.
    Returns a flat tuple: (plan_header, modules, alignment_rows, materials).
    The harness saves each piece independently to the WorkspaceStore.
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
        user_content += f"PREVIOUS JUDGE CRITIQUE — address all points:\n{critique}\n\n"

    user_content += (
        "Design a complete curriculum plan. "
        "Group related concepts into 4–8 modules with clear sequencing. "
        "Every concept must appear in exactly one module and one alignment row. "
        "Assign bloom_level to each module following the required ascending arc "
        "(remember → understand → apply → analyse → evaluate → create). "
        "The final module must be 'create'. "
        "Use playground agents and VFS data in means lists where relevant."
    )

    response = await chat(
        [
            {"role": "system", "content": _SYSTEM},
            {"role": "user", "content": user_content},
        ],
        schema=_FullCurriculumResponse,
        temperature=0.3,
        max_tokens=8000,
    )

    plan = CurriculumPlan(title=response.title, description=response.description)

    if verbose:
        print(
            f"[curriculum_agent] Plan: {len(response.modules)} modules, "
            f"{len(response.alignment_table)} alignment rows, "
            f"{len(response.required_materials)} materials."
        )

    return plan, response.modules, response.alignment_table, response.required_materials
