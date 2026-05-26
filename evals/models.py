"""
Eval-specific data models.

Shared trace models (EvalCase, HumanAnnotation, ProdTrace) live in the
top-level traces module and are re-exported here for backwards compatibility.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Awaitable, Callable

from pydantic import BaseModel

# Re-exported so existing `from evals.models import EvalCase` imports keep working.
from traces import EvalCase, HumanAnnotation, ProdTrace  # noqa: F401


# ---------------------------------------------------------------------------
# Scoring
# ---------------------------------------------------------------------------

class CaseResult(BaseModel):
    """All metric scores for one case after the score pass."""

    case_id: str
    scores: dict[str, float | bool]
    details: dict[str, Any] = {}


# ---------------------------------------------------------------------------
# Metric
# ---------------------------------------------------------------------------

@dataclass
class EvalMetric:
    """
    A named, async scoring function.

    score(case, output) receives the EvalCase and the raw generated output
    (whatever the generate function stored in the cache) and returns a dict
    of {metric_name: float | bool}.
    """

    name: str
    score: Callable[[EvalCase, dict[str, Any]], Awaitable[dict[str, float | bool]]]


# ---------------------------------------------------------------------------
# Run record
# ---------------------------------------------------------------------------

class EvalRun(BaseModel):
    """Persisted record of one eval execution."""

    eval_name: str
    dataset_name: str
    timestamp: str
    prompt_registry_hash: str
    prompt_versions: dict[str, str]          # full_name → hash
    case_results: list[CaseResult]
    aggregated: dict[str, float]             # metric_name → mean score
