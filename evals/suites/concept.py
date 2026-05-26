"""
Concept-list eval suite.

Measures how well the concept agent produces a pedagogically sound, exhaustive,
and domain-grounded concept list from a learner profile.

Generate step: run_concept_agent(profile) → serialise concept list to dict.
Score step:    LLM judge for pedagogical quality + exhaustiveness;
               deterministic checks for concept count and domain seeding.

Dataset: learner_profiles_v1.json (shared with the retrieval eval).
Only case.input["profile"] is used — the pre-seeded concepts in the dataset
are inputs to the retrieval eval, not to this one.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from curriculum_agent.agents.concept_agent import run_concept_agent
from curriculum_agent.models import LearnerProfile
from evals.cache import EvalCache
from evals.metrics.concept import ALL_METRICS
from evals.models import EvalRun
from evals.runner import run_eval
from traces import EvalCase

EVAL_NAME = "concept_quality"
DATASET_NAME = "learner_profiles_v1"
SCORES_OUTPUTS_FROM = "curriculum_agent.agents.concept_agent.run_concept_agent"

_DATASETS_DIR = Path(__file__).parent.parent / "datasets"


def load_cases(dataset_name: str = DATASET_NAME) -> list[EvalCase]:
    path = _DATASETS_DIR / f"{dataset_name}.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    return [EvalCase(**c) for c in data["cases"]]


async def generate(case: EvalCase, cache: EvalCache, registry_hash: str) -> dict[str, Any]:
    """
    Run the concept agent for this learner profile and cache the result.

    The full case.input is used as the cache key (consistent with the runner's
    own cache-hit check). The pre-seeded concepts from the retrieval dataset
    are part of the key but are not passed to the agent.
    """
    input_hash = EvalCache.input_hash(case.input)
    cached = cache.get(registry_hash, input_hash)
    if cached is not None:
        return cached

    profile = LearnerProfile(**case.input["profile"])
    concepts = await run_concept_agent(profile, verbose=False)

    output: dict[str, Any] = {
        "concepts": [c.model_dump() for c in concepts],
        "concept_count": len(concepts),
    }
    cache.set(registry_hash, input_hash, output)
    return output


async def run(max_cases: int | None = None) -> EvalRun:
    cases = load_cases()
    return await run_eval(
        eval_name=EVAL_NAME,
        dataset_name=DATASET_NAME,
        cases=cases,
        generate=generate,
        metrics=ALL_METRICS,
        max_cases=max_cases,
    )
