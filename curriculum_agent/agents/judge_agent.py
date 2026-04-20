"""
Judge agent — phases 3 & 5.

Evaluates a CurriculumPlan or a set of ModuleContent objects against
multiple pedagogical frameworks and returns a JudgeVerdict.

Supports three modes:
  - "curriculum"  : evaluate the plan (used after phase 2)
  - "module"      : evaluate a single module's Markdown content (used in phase 4)
  - "coherence"   : evaluate the full set of modules for repetition and arc (phase 5)

Auto-retry loop is handled by the harness (harness.py), not here.
"""

from __future__ import annotations

import json

from pydantic import BaseModel

from curriculum_agent.llm import chat_structured
from curriculum_agent.models import (
    Concept,
    CurriculumPlan,
    FrameworkResult,
    JudgeVerdict,
    LearnerProfile,
    ModuleContent,
)


_FRAMEWORKS = [
    ("bloom", "Bloom's Taxonomy", "Are objectives spread across appropriate cognitive levels? Are higher-order skills reached by the end?"),
    ("zpd", "ZPD (Vygotsky)", "Is each module just beyond the learner's current level, with adequate scaffolding?"),
    ("i_plus_1", "i+1 (Krashen)", "Is the challenge level consistently one step above current competence, neither too easy nor overwhelming?"),
    ("kolb", "Kolb's Experiential Cycle", "Does each module include concrete experience, reflective observation, abstract conceptualisation, and active experimentation?"),
    ("biggs", "Biggs' Constructive Alignment", "Are learning objectives, teaching activities, and assessment tasks mutually aligned?"),
    ("bias", "Bias & Cultural Appropriateness", "Is content culturally appropriate for the learner's background? Are examples relevant and non-stereotyping?"),
    ("coherence", "Curriculum Coherence", "Is there a smooth progression? Are concepts repeated unnecessarily? Is the arc logical?"),
]

_SYSTEM = """\
You are a rigorous curriculum quality reviewer with deep expertise in instructional design.
Evaluate the provided curriculum artefact against each pedagogical framework listed by the user.
Be specific and constructive in your critique.

For each framework provide: its full name, whether it passed (score >= 0.7), a score (0–1),
and a specific critique.

Overall: passed is true only if ALL frameworks pass and overall score >= 0.75.
"""


# ---------------------------------------------------------------------------
# Internal structured-output response model
# (uses a list instead of dict to avoid additionalProperties schema issues)
# ---------------------------------------------------------------------------

class _FrameworkEntry(BaseModel):
    id: str
    framework: str
    passed: bool
    score: float
    critique: str


class _JudgeResponse(BaseModel):
    passed: bool
    score: float
    framework_results: list[_FrameworkEntry]
    overall_critique: str
    suggestions: list[str]


def _framework_list() -> str:
    return "\n".join(f"- {fid}: {name} — {desc}" for fid, name, desc in _FRAMEWORKS)


def _to_verdict(resp: _JudgeResponse, verbose: bool, label: str) -> JudgeVerdict:
    fw_results: dict[str, FrameworkResult] = {
        entry.id: FrameworkResult(
            framework=entry.framework,
            passed=entry.passed,
            score=entry.score,
            critique=entry.critique,
        )
        for entry in resp.framework_results
    }
    verdict = JudgeVerdict(
        passed=resp.passed,
        score=resp.score,
        framework_results=fw_results,
        overall_critique=resp.overall_critique,
        suggestions=resp.suggestions,
    )
    if verbose:
        status = "PASS" if verdict.passed else "FAIL"
        print(f"[judge_agent:{label}] {status} score={verdict.score:.2f}")
        if not verdict.passed:
            print(f"  Critique: {verdict.overall_critique[:200]}")
    return verdict


async def judge_curriculum(
    profile: LearnerProfile,
    concepts: list[Concept],
    plan: CurriculumPlan,
    *,
    verbose: bool = True,
) -> JudgeVerdict:
    """Evaluate a CurriculumPlan."""
    plan_json = json.dumps(
        {
            "title": plan.title,
            "description": plan.description,
            "modules": [m.model_dump() for m in plan.modules],
            "alignment_table": [r.model_dump() for r in plan.alignment_table],
            "required_materials": [m.model_dump() for m in plan.required_materials],
        },
        indent=2,
        ensure_ascii=False,
    )

    concept_names = [c.name for c in concepts]

    resp = await chat_structured(
        [
            {"role": "system", "content": _SYSTEM},
            {
                "role": "user",
                "content": (
                    f"Learner: {profile.name}, background: {profile.background}, "
                    f"domain: {profile.domain}, language context: {profile.language_prompt}\n\n"
                    f"Concepts to cover: {', '.join(concept_names)}\n\n"
                    f"Evaluate this curriculum plan against these frameworks:\n{_framework_list()}\n\n"
                    f"For each framework, use its id exactly as listed above.\n\n"
                    f"Curriculum plan:\n{plan_json}"
                ),
            },
        ],
        _JudgeResponse,
        temperature=0.1,
        max_tokens=4000,
    )
    return _to_verdict(resp, verbose, label="curriculum")


async def judge_module(
    profile: LearnerProfile,
    module_content: ModuleContent,
    concepts: list[Concept],
    *,
    verbose: bool = True,
) -> JudgeVerdict:
    """Evaluate a single module's Markdown content."""
    concept_names = [c.name for c in concepts]

    resp = await chat_structured(
        [
            {"role": "system", "content": _SYSTEM},
            {
                "role": "user",
                "content": (
                    f"Learner: {profile.name}, background: {profile.background}, "
                    f"domain: {profile.domain}, language: {profile.language_prompt}\n\n"
                    f"Module id: {module_content.module_id}\n"
                    f"Concepts this module should teach: {', '.join(concept_names)}\n\n"
                    f"Evaluate this module content against:\n{_framework_list()}\n\n"
                    f"For each framework, use its id exactly as listed above.\n\n"
                    f"Module Markdown:\n{module_content.markdown[:6000]}"
                ),
            },
        ],
        _JudgeResponse,
        temperature=0.1,
        max_tokens=3000,
    )
    return _to_verdict(resp, verbose, label=f"module:{module_content.module_id}")


async def judge_coherence(
    profile: LearnerProfile,
    all_contents: list[ModuleContent],
    *,
    verbose: bool = True,
) -> JudgeVerdict:
    """Evaluate the full set of modules for repetition, arc, and progression."""
    summaries = "\n\n---\n\n".join(
        f"Module {mc.module_id}:\n{mc.markdown[:1200]}" for mc in all_contents
    )

    resp = await chat_structured(
        [
            {"role": "system", "content": _SYSTEM},
            {
                "role": "user",
                "content": (
                    f"Learner: {profile.name}, domain: {profile.domain}\n\n"
                    f"Evaluate the FULL SET of {len(all_contents)} modules for coherence.\n"
                    f"Focus on: no unnecessary repetition, smooth conceptual arc, "
                    f"logical progression, consistent tone and language.\n\n"
                    f"Frameworks to apply:\n{_framework_list()}\n\n"
                    f"For each framework, use its id exactly as listed above.\n\n"
                    f"Module summaries:\n{summaries}"
                ),
            },
        ],
        _JudgeResponse,
        temperature=0.1,
        max_tokens=3000,
    )
    return _to_verdict(resp, verbose, label="coherence")
