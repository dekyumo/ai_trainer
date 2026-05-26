"""
Eval runner — generate then score.

Three composable passes:
  generate_all  — call the generation function per case, using disk cache.
  score_all     — run all EvalMetric functions against (case, output) pairs.
  aggregate     — compute per-metric means across all CaseResults.

run_eval orchestrates all three for the standard dataset-driven flow.
score_traces skips generation entirely and scores ProdTrace objects directly.

Usage
-----
    from evals.runner import run_eval
    from evals.models import EvalCase, EvalMetric

    run = await run_eval(
        eval_name="retrieval_quality",
        dataset_name="learner_profiles_v1",
        cases=cases,
        generate=my_generate_fn,   # async (case, cache, registry_hash) -> dict
        metrics=[relevance_metric, coverage_metric],
        max_cases=5,               # None = all
    )
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Awaitable, Callable

from curriculum_agent.prompts import registry
from evals.cache import EvalCache
from evals.models import CaseResult, EvalMetric, EvalRun
from traces import EvalCase, ProdTrace

_RUNS_DIR = Path(__file__).parent / "runs"

GenerateFn = Callable[
    [EvalCase, EvalCache, str],   # (case, cache, registry_hash) -> output dict
    Awaitable[dict[str, Any]],
]


# ---------------------------------------------------------------------------
# Composable passes
# ---------------------------------------------------------------------------

async def generate_all(
    cases: list[EvalCase],
    generate: GenerateFn,
    cache: EvalCache,
    reg_hash: str,
) -> list[tuple[EvalCase, dict[str, Any]]]:
    """
    Generate outputs for all cases, using disk cache where available.

    If a case.input contains "forced_output", that dict is returned directly
    without any generation or cache interaction. This is a dataset-level escape
    hatch for calibration cases with known outputs; production completions should
    be captured as ProdTrace objects and scored via score_traces instead.
    """
    input_hashes = [EvalCache.input_hash(c.input) for c in cases]
    hits, total = cache.hit_rate(reg_hash, input_hashes)
    print(f"[runner] Cache: {hits}/{total} hits (registry_hash={reg_hash[:8]}…)")

    results: list[tuple[EvalCase, dict[str, Any]]] = []
    for case, inp_hash in zip(cases, input_hashes):
        if "forced_output" in case.input:
            print(f"  [forced] {case.id}")
            results.append((case, case.input["forced_output"]))
            continue

        cached = cache.get(reg_hash, inp_hash)
        if cached is not None:
            print(f"  [cache hit] {case.id}")
            results.append((case, cached))
        else:
            print(f"  [generate] {case.id} — {case.description}")
            output = await generate(case, cache, reg_hash)
            results.append((case, output))

    return results


async def score_all(
    case_outputs: list[tuple[EvalCase, dict[str, Any]]],
    metrics: list[EvalMetric],
) -> list[CaseResult]:
    """Score all (case, output) pairs against all metrics."""
    case_results: list[CaseResult] = []
    for case, output in case_outputs:
        print(f"  [score] {case.id}")
        scores: dict[str, float | bool] = {}
        details: dict[str, Any] = {}
        for metric in metrics:
            result = await metric.score(case, output)
            scores.update({k: v for k, v in result.items() if isinstance(v, (int, float, bool))})
            details[metric.name] = result
        case_results.append(CaseResult(case_id=case.id, scores=scores, details=details))
    return case_results


def aggregate(case_results: list[CaseResult]) -> dict[str, float]:
    """Compute mean score per metric across all cases."""
    buckets: dict[str, list[float]] = {}
    for cr in case_results:
        for metric_name, value in cr.scores.items():
            buckets.setdefault(metric_name, []).append(float(value))
    return {k: sum(v) / len(v) for k, v in buckets.items()}


# ---------------------------------------------------------------------------
# Orchestrated flows
# ---------------------------------------------------------------------------

async def run_eval(
    *,
    eval_name: str,
    dataset_name: str,
    cases: list[EvalCase],
    generate: GenerateFn,
    metrics: list[EvalMetric],
    max_cases: int | None = None,
    cache: EvalCache | None = None,
) -> EvalRun:
    """
    Run an eval end-to-end and persist the result to evals/runs/.

    Cases are processed sequentially to keep costs predictable and avoid
    rate-limit pressure. Generation is cached; only scoring is repeated
    when you re-run with the same prompts and inputs.
    """
    if cache is None:
        cache = EvalCache()

    reg_hash = registry.registry_hash()
    prompt_versions = {name: p.hash for name, p in registry.all().items()}

    active_cases = cases[:max_cases] if max_cases is not None else cases

    case_outputs = await generate_all(active_cases, generate, cache, reg_hash)
    case_results = await score_all(case_outputs, metrics)
    agg_means = aggregate(case_results)

    run = EvalRun(
        eval_name=eval_name,
        dataset_name=dataset_name,
        timestamp=datetime.now(tz=timezone.utc).isoformat(),
        prompt_registry_hash=reg_hash,
        prompt_versions=prompt_versions,
        case_results=case_results,
        aggregated=agg_means,
    )
    _persist(run)
    _print_summary(run)
    return run


async def score_traces(
    traces: list[ProdTrace],
    metrics: list[EvalMetric],
    eval_name: str,
) -> EvalRun:
    """
    Score a list of prod traces without any generation step.

    Used to run eval metrics on production outputs or human-annotated
    completions. The registry_hash on each trace records which prompts were
    active at generation time; the run's prompt_registry_hash records which
    judge prompts are active now (the two may differ).
    """
    reg_hash = registry.registry_hash()
    prompt_versions = {name: p.hash for name, p in registry.all().items()}

    case_outputs = [(t.case, t.output) for t in traces]
    case_results = await score_all(case_outputs, metrics)
    agg_means = aggregate(case_results)

    run = EvalRun(
        eval_name=eval_name,
        dataset_name="prod_traces",
        timestamp=datetime.now(tz=timezone.utc).isoformat(),
        prompt_registry_hash=reg_hash,
        prompt_versions=prompt_versions,
        case_results=case_results,
        aggregated=agg_means,
    )
    _persist(run)
    _print_summary(run)
    return run


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _persist(run: EvalRun) -> None:
    _RUNS_DIR.mkdir(parents=True, exist_ok=True)
    ts = run.timestamp.replace(":", "-").replace("+", "")[:19]
    filename = f"{ts}_{run.eval_name}.json"
    path = _RUNS_DIR / filename
    path.write_text(
        run.model_dump_json(indent=2),
        encoding="utf-8",
    )
    print(f"[runner] Run saved → {path}")


def _print_summary(run: EvalRun) -> None:
    print(f"\n{'='*60}")
    print(f"Eval: {run.eval_name}  |  dataset: {run.dataset_name}")
    print(f"Cases: {len(run.case_results)}  |  prompts: {run.prompt_registry_hash[:8]}…")
    print("Aggregated scores:")
    for metric, score in run.aggregated.items():
        bar = "█" * int(score * 20)
        print(f"  {metric:<30} {score:.3f}  {bar}")
    print("="*60)
