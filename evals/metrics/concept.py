"""
Concept-list eval metrics.

Four metrics:

  pedagogical_quality  — LLM judge across five instructional-design frameworks:
                         ZPD/i+1, Constructive Alignment, Tyler's Rationale,
                         Threshold Concepts, Progression Coherence
  exhaustiveness       — LLM judge: the model first generates its own ideal concept
                         list for the learner profile, then scores the actual list
                         against it for coverage of essential concepts
  concept_count        — deterministic: is the concept count in the expected range?
  domain_seeding       — deterministic: fraction of concepts with ≥1 domain_example
                         AND ≥1 domain_exercise

Judge prompts are versioned Prompt objects so any wording change invalidates the
generation cache automatically via the registry hash.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from curriculum_agent.llm import chat
from curriculum_agent.prompts import Prompt
from evals.models import EvalCase, EvalMetric


# ---------------------------------------------------------------------------
# Versioned judge prompts — pedagogical quality
# ---------------------------------------------------------------------------

CONCEPT_PEDAGOGY_JUDGE_SYSTEM = Prompt(
    name="eval_concept_pedagogy_judge_system",
    version="2",
    template="""\
You are an expert instructional designer evaluating a list of concepts generated for a professional AI course.

You will receive:
  - A learner profile (name, background, domain, course topic)
  - A generated concept list (name, description, domain_examples, domain_exercises, prerequisite_concepts)

Evaluate the concept list against five pedagogical frameworks, each scored 0.0–1.0:

zpd_i_plus_one (0–1):
  Are concepts calibrated to one step beyond this learner's current knowledge?
  1.0 — every concept is new to a professional with this background but not overwhelming;
         none is trivially basic or unreachably advanced for someone with this background
  0.7 — most concepts are well-calibrated; 1–2 are slightly off-level
  0.4 — noticeable mismatch: several concepts underestimate or overestimate the learner
  0.0 — the list is fundamentally inappropriate for this learner's level

constructive_alignment (0–1):
  Are all concepts directly aligned to the stated course topic and teachable as discrete units?
  1.0 — every concept is in scope, has a clear learning outcome, and is teachable in one module
  0.7 — most concepts are aligned; 1–2 are tangential or too broad for a single module
  0.4 — several concepts are out of scope or too vague to assess
  0.0 — most concepts are misaligned with the course topic

tylers_rationale (0–1):
  Were concepts derived from all three of Tyler's curriculum sources simultaneously?
  Source 1 — Learner needs: do the concepts address genuine gaps in this learner's professional
             knowledge given their background?
  Source 2 — Subject matter: does the list reflect the internal logic and structure of the field
             (key ideas, foundational before advanced, no glaring disciplinary gaps)?
  Source 3 — Social/professional context: are concepts relevant to real tasks this professional
             encounters, not just academically interesting?
  1.0 — all three sources are clearly represented across the concept list
  0.7 — two sources are well-represented; one is weak or absent
  0.4 — only one source is reflected; the list is skewed (e.g. pure textbook, no professional context)
  0.0 — the list ignores the learner and the professional context entirely

threshold_concepts (0–1):
  Does the list identify and sequence the genuinely transformative gateway concepts for this topic?
  Threshold concepts are ideas that, once understood, fundamentally change how a learner sees
  the field — often troublesome at first, but unlocking everything that follows (e.g. "embeddings"
  unlocks RAG, similarity search, and semantic retrieval; "the LLM as a reasoning engine" unlocks
  agents and chain-of-thought).
  1.0 — all major threshold concepts for this topic are present and sequenced before the concepts
         that depend on the transformation they enable
  0.7 — most threshold concepts are present; 1 is missing or placed too late
  0.4 — key threshold concepts are absent or buried after dependent concepts
  0.0 — the list has no identifiable threshold concepts, or they are critically misplaced

progression_coherence (0–1):
  Do prerequisite_concepts correctly capture learning dependencies?
  1.0 — prerequisites form a coherent DAG; following the implied order a learner always
         has the necessary foundations before each new concept
  0.7 — mostly correct; 1–2 dependency edges are missing or slightly wrong
  0.4 — prerequisite structure is incomplete or internally inconsistent
  0.0 — no meaningful prerequisite structure, or clearly wrong dependencies

A concept that falls outside the course topic scope should score 0 on constructive_alignment.
overall_quality is your holistic assessment weighted across all frameworks; it need not be the
arithmetic mean of the five scores.\
""",
)

CONCEPT_PEDAGOGY_JUDGE_USER = Prompt(
    name="eval_concept_pedagogy_judge_user",
    version="1",
    variables=["learner_name", "background", "domain", "course_topic", "concept_count", "concept_list"],
    template="""\
Learner: {{learner_name}}
Background: {{background}}
Domain: {{domain}}
Course topic: {{course_topic}}

Generated concept list ({{concept_count}} concepts):
{{concept_list}}

Evaluate this concept list against the five pedagogical frameworks and provide your overall quality score.\
""",
)


# ---------------------------------------------------------------------------
# Versioned judge prompts — exhaustiveness
# ---------------------------------------------------------------------------

CONCEPT_EXHAUSTIVENESS_JUDGE_SYSTEM = Prompt(
    name="eval_concept_exhaustiveness_judge_system",
    version="1",
    template="""\
You are an expert instructional designer assessing whether a generated concept list is exhaustive
for a professional AI course.

Work in two explicit steps:

STEP 1 — Generate your own ideal concept list.
Based solely on the learner profile (background, domain, course topic), independently decide which
concepts an ideal course must cover. Include only concepts that are:
  - Essential to the stated course topic's learning goals
  - Appropriate for a learner with this background (not trivially known, not unreachably advanced)
  - Teachable as a discrete, self-contained module
List these in `ideal_concept_names` — use short canonical names.

STEP 2 — Compare and score.
Compare your ideal list to the actual generated list. A concept counts as "covered" if the
generated list contains it or a clearly equivalent concept (same idea under a different name is
fine; a merely adjacent concept does not count).
  - `missing_critical_concepts`: names from your ideal list absent from the actual list
  - `exhaustiveness_score`: covered_count / len(ideal_concept_names), rounded to two decimal places
  - `reasoning`: 2–4 sentences explaining the key gaps or confirming completeness

Scoring guide:
  1.0 — every essential concept is present (or a clear equivalent)
  0.7 — 1–2 important concepts are missing
  0.4 — several important concepts are absent
  0.0 — the generated list omits the majority of essential concepts

Be demanding about what counts as "essential" — include only concepts you would put in your own
ideal syllabus for this learner and topic.\
""",
)

CONCEPT_EXHAUSTIVENESS_JUDGE_USER = Prompt(
    name="eval_concept_exhaustiveness_judge_user",
    version="1",
    variables=["learner_name", "background", "domain", "course_topic", "concept_count", "concept_names"],
    template="""\
Learner: {{learner_name}}
Background: {{background}}
Domain: {{domain}}
Course topic: {{course_topic}}

Actual generated concept list ({{concept_count}} concepts):
{{concept_names}}

Step 1: Independently determine the ideal concept list for this learner and course topic.
Step 2: Compare the actual list to yours and score exhaustiveness.\
""",
)


# ---------------------------------------------------------------------------
# Response models
# ---------------------------------------------------------------------------

class _FrameworkScore(BaseModel):
    passed: bool
    score: float
    reasoning: str


class _PedagogicalJudgeScore(BaseModel):
    zpd_i_plus_one: _FrameworkScore
    constructive_alignment: _FrameworkScore
    tylers_rationale: _FrameworkScore
    threshold_concepts: _FrameworkScore
    progression_coherence: _FrameworkScore
    overall_quality: float
    overall_reasoning: str


class _ExhaustivenessJudgeScore(BaseModel):
    ideal_concept_names: list[str]
    missing_critical_concepts: list[str]
    exhaustiveness_score: float
    reasoning: str


# ---------------------------------------------------------------------------
# Formatting helpers
# ---------------------------------------------------------------------------

def _format_concept_list(concepts: list[dict]) -> str:
    """Full concept detail — used for the pedagogical quality judge."""
    lines = []
    for i, c in enumerate(concepts, 1):
        examples = "; ".join(c.get("domain_examples", [])) or "none"
        exercises = "; ".join(c.get("domain_exercises", [])) or "none"
        prereqs = ", ".join(c.get("prerequisite_concepts", [])) or "none"
        lines.append(
            f"{i}. **{c['name']}**\n"
            f"   Description: {c['description']}\n"
            f"   Domain examples: {examples}\n"
            f"   Domain exercises: {exercises}\n"
            f"   Prerequisites: {prereqs}"
        )
    return "\n\n".join(lines)


def _format_concept_names(concepts: list[dict]) -> str:
    """Names only — used for the exhaustiveness judge's comparison step."""
    return "\n".join(f"  {i}. {c['name']}" for i, c in enumerate(concepts, 1))


# ---------------------------------------------------------------------------
# Metric implementations
# ---------------------------------------------------------------------------

async def _score_pedagogical_quality(
    case: EvalCase, output: dict[str, Any]
) -> dict[str, float | bool]:
    """LLM judge: five pedagogical frameworks → per-framework scores + overall."""
    profile = case.input["profile"]
    concepts = output.get("concepts", [])

    if not concepts:
        return {
            "zpd_score": 0.0, "zpd_pass": False,
            "alignment_score": 0.0, "alignment_pass": False,
            "tyler_score": 0.0, "tyler_pass": False,
            "threshold_score": 0.0, "threshold_pass": False,
            "progression_score": 0.0, "progression_pass": False,
            "pedagogical_quality": 0.0, "pedagogical_quality_pass": False,
        }

    result: _PedagogicalJudgeScore = await chat(
        [
            {"role": "system", "content": CONCEPT_PEDAGOGY_JUDGE_SYSTEM.render()},
            {
                "role": "user",
                "content": CONCEPT_PEDAGOGY_JUDGE_USER.render(
                    learner_name=profile["name"],
                    background=profile["background"],
                    domain=profile["domain"],
                    course_topic=profile["course_topic"],
                    concept_count=str(len(concepts)),
                    concept_list=_format_concept_list(concepts),
                ),
            },
        ],
        schema=_PedagogicalJudgeScore,
        temperature=0.0,
        max_tokens=2000,
        log_prefix="eval-concept-pedagogy-judge",
    )

    return {
        "zpd_score": result.zpd_i_plus_one.score,
        "zpd_pass": result.zpd_i_plus_one.passed,
        "alignment_score": result.constructive_alignment.score,
        "alignment_pass": result.constructive_alignment.passed,
        "tyler_score": result.tylers_rationale.score,
        "tyler_pass": result.tylers_rationale.passed,
        "threshold_score": result.threshold_concepts.score,
        "threshold_pass": result.threshold_concepts.passed,
        "progression_score": result.progression_coherence.score,
        "progression_pass": result.progression_coherence.passed,
        "pedagogical_quality": result.overall_quality,
        "pedagogical_quality_pass": result.overall_quality >= 0.7,
    }


async def _score_exhaustiveness(
    case: EvalCase, output: dict[str, Any]
) -> dict[str, float | bool]:
    """LLM judge: generates its own ideal concept list, then scores coverage."""
    profile = case.input["profile"]
    concepts = output.get("concepts", [])

    if not concepts:
        return {
            "exhaustiveness": 0.0,
            "exhaustiveness_pass": False,
            "missing_critical_count": 0.0,
        }

    result: _ExhaustivenessJudgeScore = await chat(
        [
            {"role": "system", "content": CONCEPT_EXHAUSTIVENESS_JUDGE_SYSTEM.render()},
            {
                "role": "user",
                "content": CONCEPT_EXHAUSTIVENESS_JUDGE_USER.render(
                    learner_name=profile["name"],
                    background=profile["background"],
                    domain=profile["domain"],
                    course_topic=profile["course_topic"],
                    concept_count=str(len(concepts)),
                    concept_names=_format_concept_names(concepts),
                ),
            },
        ],
        schema=_ExhaustivenessJudgeScore,
        temperature=0.0,
        max_tokens=1500,
        log_prefix="eval-concept-exhaustiveness-judge",
    )

    return {
        "exhaustiveness": result.exhaustiveness_score,
        "exhaustiveness_pass": result.exhaustiveness_score >= 0.7,
        "missing_critical_count": float(len(result.missing_critical_concepts)),
    }


async def _score_concept_count(
    case: EvalCase, output: dict[str, Any]
) -> dict[str, float | bool]:
    """Deterministic: concept count within the expected range (default 5–15)."""
    concepts = output.get("concepts", [])
    count = len(concepts)
    min_expected = case.metadata.get("expected_min_concepts", 5)
    max_expected = case.metadata.get("expected_max_concepts", 15)
    return {
        "concept_count": float(count),
        "has_min_concepts": count >= min_expected,
        "has_max_concepts": count <= max_expected,
    }


async def _score_domain_seeding(
    case: EvalCase, output: dict[str, Any]
) -> dict[str, float | bool]:
    """Deterministic: fraction of concepts with ≥1 domain_example AND ≥1 domain_exercise."""
    concepts = output.get("concepts", [])
    if not concepts:
        return {"domain_seeding_rate": 0.0, "domain_seeding_pass": False}
    seeded = sum(
        1 for c in concepts
        if c.get("domain_examples") and c.get("domain_exercises")
    )
    rate = seeded / len(concepts)
    return {
        "domain_seeding_rate": rate,
        "domain_seeding_pass": rate >= 0.9,
    }


# ---------------------------------------------------------------------------
# Public metrics
# ---------------------------------------------------------------------------

PEDAGOGICAL_QUALITY = EvalMetric(name="pedagogical_quality", score=_score_pedagogical_quality)
EXHAUSTIVENESS = EvalMetric(name="exhaustiveness", score=_score_exhaustiveness)
CONCEPT_COUNT = EvalMetric(name="concept_count", score=_score_concept_count)
DOMAIN_SEEDING = EvalMetric(name="domain_seeding", score=_score_domain_seeding)

ALL_METRICS = [PEDAGOGICAL_QUALITY, EXHAUSTIVENESS, CONCEPT_COUNT, DOMAIN_SEEDING]
