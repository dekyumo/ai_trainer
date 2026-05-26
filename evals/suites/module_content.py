"""
Module-content eval suite.

Measures how well the materials agent produces pedagogically sound, well-integrated,
and exercise-complete module markdown given a pre-fetched set of resource candidates.

Generate step:
  write_module_content(profile, module, concept, resource_candidates, alignment_rows)
  → serialises ModuleContent (markdown + vfs_files) to dict.
  No ResourceStore / Chroma required — candidates are part of the case input.
  Reranking, VFS generation, and module writing all run inside write_module_content.

Score step:
  LLM judge for pedagogical quality + resource integration;
  deterministic checks for section completeness, CCQ count, image embedding, VFS files.

Dataset: module_content_v1.json
  3 advanced HRK modules (Context Engineering, RAG, Agent Memory).
  Each case includes ~10-12 resource candidates with 2 cross-injected irrelevant
  resources so that the reranker is exercised during generation.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from curriculum_agent.agents.materials_agent import write_module_content
from curriculum_agent.models import AlignmentRow, Concept, LearnerProfile, Module, RetrievedResource
from evals.cache import EvalCache
from evals.metrics.module_content import ALL_METRICS
from evals.models import EvalRun
from evals.runner import run_eval
from traces import EvalCase

EVAL_NAME           = "module_content_quality"
DATASET_NAME        = "module_content_v1"
SCORES_OUTPUTS_FROM = "curriculum_agent.agents.materials_agent.write_module_content"

_DATASETS_DIR = Path(__file__).parent.parent / "datasets"


def load_cases(dataset_name: str = DATASET_NAME) -> list[EvalCase]:
    path = _DATASETS_DIR / f"{dataset_name}.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    return [EvalCase(**c) for c in data["cases"]]


async def generate(case: EvalCase, cache: EvalCache, registry_hash: str) -> dict[str, Any]:
    """
    Run the module writer (reranking + VFS + writing) and cache the result.

    No ResourceStore needed — resource_candidates are provided in case.input.
    The generate step is pure: same input + same registry_hash always produces
    the same cache key (modulo LLM temperature, which is low for the writer).
    """
    input_hash = EvalCache.input_hash(case.input)
    cached = cache.get(registry_hash, input_hash)
    if cached is not None:
        return cached

    profile    = LearnerProfile(**case.input["profile"])
    module     = Module(**case.input["module"])
    concept    = Concept(**case.input["concept"])
    align_rows = [AlignmentRow(**r) for r in case.input["alignment_rows"]]
    candidates = [RetrievedResource(**r) for r in case.input["resource_candidates"]]

    content = await write_module_content(
        profile,
        module,
        concept,
        candidates,
        align_rows,
        verbose=False,
    )

    output: dict[str, Any] = {
        "module_id":    content.module_id,
        "markdown":     content.markdown,
        "resource_urls": content.resource_urls,
        "vfs_files":    [f.model_dump() for f in content.vfs_files],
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
