"""
Module-content eval metrics.

LLM judges (one call each, two total — pedagogy + resource integration):

  bloom_arc_and_info_gap   — Does "The Problem" create a genuine felt need?
                             Does the module arc run awareness → understanding
                             → reflection → application → creation?
  learner_calibration      — ZPD/i+1: is the explanation pitched at the right
                             level for this specific learner's background?
  kolb_cycle               — Does the module cover all four experiential-learning
                             modes: concrete experience, abstract conceptualisation,
                             reflective observation, active experimentation?
  exercise_chain           — Clear chain: concept seeds → VFS files → playground
                             agent → concept fully exercised. Constructive
                             alignment: exercises test the stated concept, not
                             something adjacent.
  self_rubric_quality      — "Did it work?" checks are concrete, countable, and
                             self-assessable. Professional judgment question present.

Deterministic checks (no LLM cost):

  section_completeness     — All 6 required sections present.
  ccq_count                — 1–2 CCQ questions found.
  has_embedded_image       — At least one ![...](url) in the markdown body.
  has_vfs_files            — At least one VFS file generated.
"""

from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel

from curriculum_agent.llm import chat
from curriculum_agent.prompts import Prompt
from evals.models import EvalCase, EvalMetric


# ---------------------------------------------------------------------------
# Versioned judge prompts — pedagogical quality (5 frameworks)
# ---------------------------------------------------------------------------

MODULE_PEDAGOGY_JUDGE_SYSTEM = Prompt(
    name="eval_module_pedagogy_judge_system",
    version="1",
    template="""\
You are an expert instructional designer evaluating a single AI course module written for a professional learner.

You will receive:
  - The learner profile (name, background, domain, language)
  - The concept being taught (name, description, domain_examples, domain_exercises)
  - The full module markdown (six sections: The Problem, How It Works, Sources,
    Check Your Understanding, Guided Exercise, Try It Yourself)

Evaluate against five pedagogical dimensions, each scored 0.0–1.0:

bloom_arc_and_info_gap (0–1):
  Does "The Problem" create a genuine felt need BEFORE naming the concept?
  (A good problem makes the learner feel the gap; a bad one just says "today we learn X".)
  Does the module arc then progress through: awareness (Problem) → conceptual understanding
  (How It Works) → reflective check (CCQ) → guided application (Guided Exercise) →
  autonomous creation/evaluation (Try It Yourself)?
  1.0 — problem is immersive and domain-authentic; arc runs cleanly through all five stages
  0.7 — problem is decent; arc has a minor gap (e.g. CCQ tests recall, not mechanism)
  0.4 — problem names the concept upfront or is generic; arc skips a stage
  0.0 — no meaningful arc; module is an essay with tagged headings

learner_calibration (0–1):
  Is "How It Works" pitched exactly one step beyond this learner's current knowledge?
  Consider the learner's stated background — not a generic reader.
  1.0 — explanation assumes the right prior knowledge; analogies are from their domain;
         no jargon introduced without explanation; not patronisingly simple
  0.7 — mostly correct level; one passage is slightly too technical or too basic
  0.4 — noticeable mismatch: explanation is either above or below this learner's level
  0.0 — explanation is entirely inappropriate for this learner

kolb_cycle (0–1):
  Does the module visit all four modes of Kolb's experiential learning cycle?
  Concrete Experience (CE) = "The Problem" puts the learner in a situation
  Abstract Conceptualisation (AC) = "How It Works" builds the mental model
  Reflective Observation (RO) = CCQ tests the mechanism, not just recall
  Active Experimentation (AE) = exercises let the learner apply and iterate
  1.0 — all four modes are clearly present and substantive
  0.7 — three modes are strong; one is thin (e.g. CCQ is superficial)
  0.4 — two or more modes are absent or perfunctory
  0.0 — module is a lecture with no experiential or reflective component

exercise_chain (0–1):
  Is there a clear, traceable chain: concept seeds → VFS files → playground agent → concept exercised?
  Does the Guided Exercise reference a specific VFS file path and a specific agent?
  Does it exercise the stated concept (not a tangentially related one)?
  Does Try It Yourself extend the guided task appropriately (open-ended, learner-defined success)?
  1.0 — chain is unbroken; VFS paths are named; agent is specified; concept is directly exercised;
         free exercise is a genuine extension with a learner-defined success criterion
  0.7 — chain is mostly intact; one link is weak (e.g. VFS path is vague)
  0.4 — chain is broken: exercise drifts to a different concept, or VFS file is not used
  0.0 — exercises are disconnected from the concept and VFS structure

self_rubric_quality (0–1):
  Does the "Did it work?" self-rubric let the learner assess themselves independently?
  Ideal: 2–3 concrete, countable checks + 1 professional judgment question.
  1.0 — checks are specific and verifiable without external help; professional judgment
         question is present and domain-authentic
  0.7 — most checks are concrete; one is vague or circular
  0.4 — checks are generic ("did you complete the task?") or depend on external validation
  0.0 — no rubric, or rubric is entirely circular (asks the learner to confirm the AI worked)\
""",
)

MODULE_PEDAGOGY_JUDGE_USER = Prompt(
    name="eval_module_pedagogy_judge_user",
    version="1",
    variables=["learner_name", "background", "domain", "language_prompt",
               "concept_name", "concept_description", "domain_examples",
               "domain_exercises", "module_markdown"],
    template="""\
Learner: {{learner_name}}
Background: {{background}}
Domain: {{domain}}
Language instruction: {{language_prompt}}

Concept being taught: {{concept_name}}
Concept description: {{concept_description}}
Domain examples (seeds): {{domain_examples}}
Domain exercises (seeds): {{domain_exercises}}

--- MODULE MARKDOWN ---
{{module_markdown}}
--- END MODULE ---

Evaluate the module against the five pedagogical dimensions.\
""",
)


# ---------------------------------------------------------------------------
# Versioned judge prompts — resource integration
# ---------------------------------------------------------------------------

MODULE_RESOURCE_JUDGE_SYSTEM = Prompt(
    name="eval_module_resource_judge_system",
    version="1",
    template="""\
You are an expert instructional designer evaluating how well a course module integrates its sources.

You will receive:
  - The full module markdown
  - The list of resource URLs that were available as candidates

Evaluate two dimensions, each scored 0.0–1.0:

image_relevance (0–1):
  Are images embedded in the markdown body actually illustrating the concept being explained?
  (Images may appear as ![alt text](url) anywhere in the markdown.)
  1.0 — every embedded image is a diagram, infographic, or screenshot that directly
         illustrates the concept or a step in the explanation
  0.7 — most images are relevant; one is a stock photo or loosely related
  0.4 — images are decorative or illustrate a different concept (e.g. a psychology
         diagram in a module about AI hallucinations)
  0.0 — no images embedded, or images are entirely off-topic
  N/A — if no images are embedded, score 0.5 (neutral)

source_integration (0–1):
  Are the Sources section entries described precisely enough for the learner to navigate them?
  Does the module body reference specific sources at relevant points (rather than dumping them
  all in a list with no connection to the surrounding text)?
  1.0 — each source has a specific description stating what the learner will find there;
         sources are relevant to the concept (not just keyword-adjacent)
  0.7 — most sources are described well; 1–2 have generic one-liners ("explains X")
  0.4 — sources are listed without meaningful descriptions, or include clearly
         irrelevant resources that should have been filtered
  0.0 — no sources, or sources are entirely unrelated to the concept\
""",
)

MODULE_RESOURCE_JUDGE_USER = Prompt(
    name="eval_module_resource_judge_user",
    version="1",
    variables=["concept_name", "candidate_urls", "module_markdown"],
    template="""\
Concept: {{concept_name}}

Available candidate resource URLs (not all may appear in the module):
{{candidate_urls}}

--- MODULE MARKDOWN ---
{{module_markdown}}
--- END MODULE ---

Evaluate image relevance and source integration.\
""",
)


# ---------------------------------------------------------------------------
# Response models
# ---------------------------------------------------------------------------

class _PedagogyScore(BaseModel):
    bloom_arc_and_info_gap: float
    bloom_arc_and_info_gap_reasoning: str
    learner_calibration: float
    learner_calibration_reasoning: str
    kolb_cycle: float
    kolb_cycle_reasoning: str
    exercise_chain: float
    exercise_chain_reasoning: str
    self_rubric_quality: float
    self_rubric_quality_reasoning: str


class _ResourceScore(BaseModel):
    image_relevance: float
    image_relevance_reasoning: str
    source_integration: float
    source_integration_reasoning: str


# ---------------------------------------------------------------------------
# Formatting helpers
# ---------------------------------------------------------------------------

def _fmt_list(items: list) -> str:
    return "\n".join(f"  • {x}" for x in items) if items else "  (none)"


# ---------------------------------------------------------------------------
# Metric implementations
# ---------------------------------------------------------------------------

async def _score_pedagogical_quality(
    case: EvalCase, output: dict[str, Any]
) -> dict[str, float | bool]:
    """LLM judge: five pedagogical frameworks against the generated module markdown."""
    profile = case.input["profile"]
    concept = case.input["concept"]
    markdown = output.get("markdown", "")

    if not markdown:
        return {
            "bloom_score": 0.0, "bloom_pass": False,
            "calibration_score": 0.0, "calibration_pass": False,
            "kolb_score": 0.0, "kolb_pass": False,
            "exercise_chain_score": 0.0, "exercise_chain_pass": False,
            "self_rubric_score": 0.0, "self_rubric_pass": False,
            "pedagogical_quality": 0.0, "pedagogical_quality_pass": False,
        }

    result: _PedagogyScore = await chat(
        [
            {"role": "system", "content": MODULE_PEDAGOGY_JUDGE_SYSTEM.render()},
            {
                "role": "user",
                "content": MODULE_PEDAGOGY_JUDGE_USER.render(
                    learner_name=profile["name"],
                    background=profile["background"],
                    domain=profile["domain"],
                    language_prompt=profile["language_prompt"],
                    concept_name=concept["name"],
                    concept_description=concept["description"],
                    domain_examples=_fmt_list(concept.get("domain_examples", [])),
                    domain_exercises=_fmt_list(concept.get("domain_exercises", [])),
                    module_markdown=markdown[:8000],  # cap to avoid token overflow
                ),
            },
        ],
        schema=_PedagogyScore,
        temperature=0.0,
        max_tokens=2500,
        log_prefix="eval-module-pedagogy-judge",
    )

    scores = [
        result.bloom_arc_and_info_gap,
        result.learner_calibration,
        result.kolb_cycle,
        result.exercise_chain,
        result.self_rubric_quality,
    ]
    overall = sum(scores) / len(scores)

    return {
        "bloom_score": result.bloom_arc_and_info_gap,
        "bloom_pass": result.bloom_arc_and_info_gap >= 0.7,
        "bloom_reasoning": result.bloom_arc_and_info_gap_reasoning,
        "calibration_score": result.learner_calibration,
        "calibration_pass": result.learner_calibration >= 0.7,
        "calibration_reasoning": result.learner_calibration_reasoning,
        "kolb_score": result.kolb_cycle,
        "kolb_pass": result.kolb_cycle >= 0.7,
        "kolb_reasoning": result.kolb_cycle_reasoning,
        "exercise_chain_score": result.exercise_chain,
        "exercise_chain_pass": result.exercise_chain >= 0.7,
        "exercise_chain_reasoning": result.exercise_chain_reasoning,
        "self_rubric_score": result.self_rubric_quality,
        "self_rubric_pass": result.self_rubric_quality >= 0.7,
        "self_rubric_reasoning": result.self_rubric_quality_reasoning,
        "pedagogical_quality": overall,
        "pedagogical_quality_pass": overall >= 0.7,
    }


async def _score_resource_integration(
    case: EvalCase, output: dict[str, Any]
) -> dict[str, float | bool]:
    """LLM judge: image relevance + source integration quality."""
    concept = case.input["concept"]
    candidates = case.input.get("resource_candidates", [])
    markdown = output.get("markdown", "")

    if not markdown:
        return {
            "image_relevance": 0.5,
            "source_integration": 0.0,
            "source_integration_pass": False,
        }

    candidate_urls = "\n".join(
        f"  [{r['type']}] {r['title'][:60]} — {r['url'][:80]}"
        for r in candidates
    )

    result: _ResourceScore = await chat(
        [
            {"role": "system", "content": MODULE_RESOURCE_JUDGE_SYSTEM.render()},
            {
                "role": "user",
                "content": MODULE_RESOURCE_JUDGE_USER.render(
                    concept_name=concept["name"],
                    candidate_urls=candidate_urls,
                    module_markdown=markdown[:8000],
                ),
            },
        ],
        schema=_ResourceScore,
        temperature=0.0,
        max_tokens=1000,
        log_prefix="eval-module-resource-judge",
    )

    return {
        "image_relevance": result.image_relevance,
        "image_relevance_pass": result.image_relevance >= 0.6,
        "image_relevance_reasoning": result.image_relevance_reasoning,
        "source_integration": result.source_integration,
        "source_integration_pass": result.source_integration >= 0.7,
        "source_integration_reasoning": result.source_integration_reasoning,
    }


# ---------------------------------------------------------------------------
# Deterministic metrics
# ---------------------------------------------------------------------------

_REQUIRED_SECTIONS = [
    "the problem",
    "how it works",
    "sources",
    "check your understanding",
    "guided exercise",
    "try it yourself",
]


async def _score_section_completeness(
    case: EvalCase, output: dict[str, Any]
) -> dict[str, float | bool]:
    """All 6 required sections present (case-insensitive heading match)."""
    markdown = output.get("markdown", "").lower()
    found = sum(1 for s in _REQUIRED_SECTIONS if s in markdown)
    rate = found / len(_REQUIRED_SECTIONS)
    return {
        "section_completeness": rate,
        "section_completeness_pass": found == len(_REQUIRED_SECTIONS),
    }


async def _score_ccq_count(
    case: EvalCase, output: dict[str, Any]
) -> dict[str, float | bool]:
    """1–2 numbered/bulleted questions in the CCQ section."""
    markdown = output.get("markdown", "")
    # Find CCQ section content (between its heading and the next ##)
    match = re.search(
        r"##[^\n]*check your understanding[^\n]*\n(.*?)(?=\n##|\Z)",
        markdown,
        re.IGNORECASE | re.DOTALL,
    )
    if not match:
        return {"ccq_count": 0.0, "ccq_count_pass": False}
    section = match.group(1)
    # Count numbered items (1. / 2.) or bullet items (- / *)
    questions = re.findall(r"(?:^|\n)\s*(?:\d+\.|[-*])\s+\S", section)
    count = len(questions)
    return {
        "ccq_count": float(count),
        "ccq_count_pass": 1 <= count <= 2,
    }


async def _score_has_embedded_image(
    case: EvalCase, output: dict[str, Any]
) -> dict[str, float | bool]:
    """At least one ![alt](url) image embedded in the markdown body."""
    markdown = output.get("markdown", "")
    has_image = bool(re.search(r"!\[[^\]]*\]\(https?://[^\)]+\)", markdown))
    return {"has_embedded_image": has_image}


async def _score_has_vfs_files(
    case: EvalCase, output: dict[str, Any]
) -> dict[str, float | bool]:
    """At least one VFS file generated for this module."""
    vfs_files = output.get("vfs_files", [])
    count = len(vfs_files)
    return {
        "vfs_file_count": float(count),
        "has_vfs_files": count >= 1,
    }


# ---------------------------------------------------------------------------
# Public metrics
# ---------------------------------------------------------------------------

PEDAGOGICAL_QUALITY  = EvalMetric(name="pedagogical_quality",  score=_score_pedagogical_quality)
RESOURCE_INTEGRATION = EvalMetric(name="resource_integration", score=_score_resource_integration)
SECTION_COMPLETENESS = EvalMetric(name="section_completeness", score=_score_section_completeness)
CCQ_COUNT            = EvalMetric(name="ccq_count",            score=_score_ccq_count)
HAS_EMBEDDED_IMAGE   = EvalMetric(name="has_embedded_image",   score=_score_has_embedded_image)
HAS_VFS_FILES        = EvalMetric(name="has_vfs_files",        score=_score_has_vfs_files)

ALL_METRICS = [
    PEDAGOGICAL_QUALITY,
    RESOURCE_INTEGRATION,
    SECTION_COMPLETENESS,
    CCQ_COUNT,
    HAS_EMBEDDED_IMAGE,
    HAS_VFS_FILES,
]
