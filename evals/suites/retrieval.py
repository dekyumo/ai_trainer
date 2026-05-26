"""
Retrieval eval suite.

Measures how well the retrieval agent finds relevant, high-quality resources
for a given learner profile and concept list.

Generate step: run_retrieval_agent → serialize passed resources to dict.
Score step:    LLM judge for relevance + coverage; deterministic checks for
               resource count and type coverage.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from curriculum_agent.agents.retrieval_agent import run_retrieval_agent
from curriculum_agent.models import Concept, LearnerProfile, RetrievedResource
from curriculum_agent.resource_store import ResourceStore
from evals.cache import EvalCache
from evals.metrics.retrieval import ALL_METRICS
from evals.models import EvalRun
from evals.runner import run_eval
from traces import EvalCase

EVAL_NAME = "retrieval_quality"
DATASET_NAME = "learner_profiles_v1"
SCORES_OUTPUTS_FROM = "curriculum_agent.agents.retrieval_agent.run_retrieval_agent"

_DATASETS_DIR = Path(__file__).parent.parent / "datasets"


def load_cases(dataset_name: str = DATASET_NAME) -> list[EvalCase]:
    path = _DATASETS_DIR / f"{dataset_name}.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    return [EvalCase(**c) for c in data["cases"]]


async def generate(case: EvalCase, cache: EvalCache, registry_hash: str) -> dict[str, Any]:
    """
    Run the retrieval agent and cache the result.

    The ResourceStore is namespaced per-case to prevent cross-contamination.
    """
    input_hash = EvalCache.input_hash(case.input)
    cached = cache.get(registry_hash, input_hash)
    if cached is not None:
        return cached

    profile = LearnerProfile(**case.input["profile"])
    concepts = [Concept(**c) for c in case.input["concepts"]]

    store = ResourceStore(learner_name=f"eval_{EVAL_NAME}_{case.id}")
    resources = await run_retrieval_agent(
        profile, concepts, store, verbose=False
    )

    output: dict[str, Any] = {
        "resources": [r.model_dump() for r in resources],
        "total_fetched": len(resources),
        "total_passed": sum(1 for r in resources if r.passed),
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
