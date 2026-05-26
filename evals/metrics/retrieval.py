"""
Retrieval eval metrics — LLM-as-judge.

Two metrics, each producing a float in [0, 1]:

  relevance   — are the retrieved resources genuinely about the target concepts?
  coverage    — does the set of resources cover the key aspects of each concept?

Judge prompts are themselves versioned Prompt objects so that changes to the
judge's instructions are reflected in the cache key (via the registry hash).
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from curriculum_agent.llm import chat
from curriculum_agent.models import RetrievedResource
from curriculum_agent.prompts import Prompt
from evals.models import EvalCase, EvalMetric

# ---------------------------------------------------------------------------
# Versioned judge prompts
# ---------------------------------------------------------------------------

RETRIEVAL_JUDGE_SYSTEM = Prompt(
    name="eval_retrieval_judge_system",
    version="1",
    template="""\
You are an expert evaluator assessing the quality of web and video resources
retrieved for a course on AI for professionals.

You will receive:
  - The target concept(s) the retrieval should cover.
  - A list of retrieved resources (title, URL, type, summary).

Evaluate along two dimensions, each scored 0.0–1.0:

relevance (0–1):
  1.0 — every resource is clearly about the target concept(s)
  0.7 — most resources are relevant; 1-2 are marginal but not harmful
  0.4 — many resources are off-topic or only tangentially related
  0.0 — resources are entirely unrelated

coverage (0–1):
  1.0 — the set collectively covers the concept well: definition, intuition,
         examples, and at least one practical application angle
  0.7 — core concept is covered but some important aspects are missing
  0.4 — only surface-level coverage; a learner could not build understanding from this
  0.0 — concept is not meaningfully covered

Be strict. A resource that mentions the concept keyword but does not teach it
should reduce relevance. A set with only one shallow resource has low coverage.\
""",
)

RETRIEVAL_JUDGE_USER = Prompt(
    name="eval_retrieval_judge_user",
    version="1",
    variables=["concept_names", "concept_descriptions", "resource_list", "resource_count"],
    template="""\
Target concepts:
{{concept_names}}

Concept descriptions:
{{concept_descriptions}}

Retrieved resources ({{resource_count}} total):
{{resource_list}}

Score relevance and coverage for this retrieval result.\
""",
)


# ---------------------------------------------------------------------------
# Judge response model
# ---------------------------------------------------------------------------

class _JudgeScore(BaseModel):
    relevance: float
    coverage: float
    relevance_reasoning: str
    coverage_reasoning: str


# ---------------------------------------------------------------------------
# Metric implementations
# ---------------------------------------------------------------------------

async def _judge(case: EvalCase, output: dict[str, Any]) -> _JudgeScore:
    concepts = case.input.get("concepts", [])
    concept_names = ", ".join(c["name"] for c in concepts)
    concept_descriptions = "\n".join(
        f"  - {c['name']}: {c['description']}" for c in concepts
    )

    resources = [RetrievedResource(**r) for r in output.get("resources", [])]
    if not resources:
        return _JudgeScore(
            relevance=0.0,
            coverage=0.0,
            relevance_reasoning="No resources retrieved.",
            coverage_reasoning="No resources retrieved.",
        )

    resource_list = "\n".join(
        f"{i+1}. [{r.title}]({r.url}) [{r.type}]\n   {r.summary_200 or r.one_liner or '(no summary)'}"
        for i, r in enumerate(resources)
    )

    return await chat(
        [
            {"role": "system", "content": RETRIEVAL_JUDGE_SYSTEM.render()},
            {
                "role": "user",
                "content": RETRIEVAL_JUDGE_USER.render(
                    concept_names=concept_names,
                    concept_descriptions=concept_descriptions,
                    resource_list=resource_list,
                    resource_count=len(resources),
                ),
            },
        ],
        schema=_JudgeScore,
        temperature=0.0,
        max_tokens=800,
        log_prefix="eval-retrieval-judge",
    )


async def _score_relevance(case: EvalCase, output: dict[str, Any]) -> dict[str, float | bool]:
    score = await _judge(case, output)
    return {
        "relevance": score.relevance,
        "relevance_pass": score.relevance >= 0.7,
    }


async def _score_coverage(case: EvalCase, output: dict[str, Any]) -> dict[str, float | bool]:
    score = await _judge(case, output)
    return {
        "coverage": score.coverage,
        "coverage_pass": score.coverage >= 0.7,
    }


async def _score_min_resources(case: EvalCase, output: dict[str, Any]) -> dict[str, float | bool]:
    resources = output.get("resources", [])
    expected_min = case.metadata.get("expected_min_resources", 1)
    count = len(resources)
    return {
        "resource_count": float(count),
        "has_min_resources": count >= expected_min,
    }


async def _score_type_coverage(case: EvalCase, output: dict[str, Any]) -> dict[str, float | bool]:
    """Check that expected resource types (page/video/image) are all represented."""
    expected_types: list[str] = case.metadata.get("expected_resource_types", [])
    if not expected_types:
        return {"type_coverage": 1.0}
    actual_types = {r["type"] for r in output.get("resources", [])}
    covered = sum(1 for t in expected_types if t in actual_types)
    return {"type_coverage": covered / len(expected_types)}


# ---------------------------------------------------------------------------
# Public metrics
# ---------------------------------------------------------------------------

RELEVANCE = EvalMetric(name="relevance", score=_score_relevance)
COVERAGE = EvalMetric(name="coverage", score=_score_coverage)
MIN_RESOURCES = EvalMetric(name="min_resources", score=_score_min_resources)
TYPE_COVERAGE = EvalMetric(name="type_coverage", score=_score_type_coverage)

ALL_METRICS = [RELEVANCE, COVERAGE, MIN_RESOURCES, TYPE_COVERAGE]
