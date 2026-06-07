# Writing Evals

This guide is for adding new eval suites, datasets, and metrics.
The architecture overview is in `codebase.md`; this guide is the recipe.

---

## When to add a case vs. a new suite

| Situation | Action |
|---|---|
| A production run produced bad output for a specific input | Add a case to an existing dataset |
| You want to measure a new quality dimension of an existing agent | Add a metric to an existing suite |
| You want to evaluate an agent that has no suite yet | Create a new suite (follow the 4-file recipe below) |

---

## Adding a case to an existing dataset

Dataset files live in `evals/datasets/<name>.json`. Each case has:

```jsonc
{
  "id": "unique_snake_case_id",        // stable — never change once committed
  "description": "One sentence.",      // what this case tests
  "input": { ... },                    // whatever the generate function expects
  "metadata": { ... }                  // hints for metrics (thresholds, expected types, etc.)
}
```

**Rules:**
- `id` is permanent. Changing it breaks cache lookups for that case.
- `input` must be JSON-serialisable — it is hashed to form the cache key.
- Add a case every time a real production failure is observed. The dataset is a living regression suite.
- `metadata` fields are conventions within a suite, not enforced by the framework. Document them in the dataset's top-level `"description"` field.

---

## Creating a new eval suite

A suite wires together four things: a dataset, a generate function, metrics, and a CLI entry.

### 1. Dataset — `evals/datasets/<suite_name>.json`

```json
{
  "name": "<suite_name>",
  "description": "What this dataset tests. How to add cases.",
  "cases": []
}
```

### 2. Metrics — `evals/metrics/<suite_name>.py`

Each metric is an `EvalMetric` dataclass wrapping an async scoring function:

```python
from evals.models import EvalCase, EvalMetric

async def _score_something(case: EvalCase, output: dict) -> dict[str, float | bool]:
    # output is whatever the generate function returned for this case
    value = ...
    return {"my_metric": value, "my_metric_pass": value >= 0.7}

MY_METRIC = EvalMetric(name="my_metric", score=_score_something)
ALL_METRICS = [MY_METRIC]
```

**LLM-as-judge metrics:**

Use versioned `Prompt` objects for judge instructions so that any change to judge wording
invalidates the generation cache automatically:

```python
from curriculum_agent.llm import chat
from curriculum_agent.prompts import Prompt
from pydantic import BaseModel

JUDGE_SYSTEM = Prompt(name="eval_<suite>_judge_system", version="1", template="...")
JUDGE_USER   = Prompt(name="eval_<suite>_judge_user",   version="1",
                      variables=["var1"], template="{{var1}}")

class _Score(BaseModel):
    quality: float
    reasoning: str

async def _judge(case, output):
    return await chat(
        [
            {"role": "system", "content": JUDGE_SYSTEM.render()},
            {"role": "user",   "content": JUDGE_USER.render(var1=...)},
        ],
        schema=_Score,
        temperature=0.0,
        log_prefix="eval-<suite>-judge",   # keep eval calls separate from production logs
    )
```

The `log_prefix` convention `"eval-<suite>-judge"` is important: it keeps eval LLM calls
identifiable and separate from production pipeline calls in `logs/llm_calls.txt`.

**Deterministic metrics** (no LLM call) are straightforward — just inspect `output` and
`case.metadata` directly. They're cheap to re-run and are never cached.

### 3. Suite — `evals/suites/<suite_name>.py`

```python
from evals.models import EvalCase, EvalRun
from evals.cache import EvalCache
from evals.runner import run_eval
from evals.metrics.<suite_name> import ALL_METRICS
import json
from pathlib import Path

EVAL_NAME    = "<suite_name>"
DATASET_NAME = "<dataset_file_stem>"

_DATASETS_DIR = Path(__file__).parent.parent / "datasets"


def load_cases(dataset_name: str = DATASET_NAME) -> list[EvalCase]:
    data = json.loads((_DATASETS_DIR / f"{dataset_name}.json").read_text(encoding="utf-8"))
    return [EvalCase(**c) for c in data["cases"]]


async def generate(case: EvalCase, cache: EvalCache, registry_hash: str) -> dict:
    input_hash = EvalCache.input_hash(case.input)
    cached = cache.get(registry_hash, input_hash)
    if cached is not None:
        return cached

    # --- run the agent ---
    output = { ... }   # must be JSON-serialisable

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
```

### 4. Register in `run_eval.py`

Add one line to the `_SUITES` dict:

```python
_SUITES = {
    "retrieval":      "evals.suites.retrieval",
    "concept":        "evals.suites.concept",
    "module_content": "evals.suites.module_content",
    "<suite_name>":   "evals.suites.<suite_name>",   # add this
}
```

---

## Resource store isolation

Only evals whose generate step calls an agent that **writes to a `ResourceStore`** (i.e. `retrieval`) need this. When required, always use a per-case namespace:

```python
store = ResourceStore(learner_name=f"eval_{EVAL_NAME}_{case.id}")
```

This prevents eval runs from polluting the production store (keyed by real learner names) and keeps cases isolated from each other.

**Evals that don't need a ResourceStore** — if the agent under test accepts pre-fetched resources as direct arguments (e.g. `write_module_content` takes `resource_candidates: list[RetrievedResource]`), or if it generates outputs from the learner profile alone (e.g. `run_concept_agent`), the generate function is pure and no store is needed. In these cases the dataset case `input` should include the pre-fetched data so the cache key fully captures the inputs.

When building a dataset for a pure-generate suite, extract the resource candidates once from a real production ResourceStore run and embed them in the dataset JSON. The eval then re-runs reranking and writing (but not retrieval) on every cache miss.

---

## Running and reading results

```powershell
cd c:\Users\Raph\Prj\ai_trainer

# Run all cases for a suite
python -m evals.run_eval --eval retrieval
python -m evals.run_eval --eval concept
python -m evals.run_eval --eval module_content

# Run one case (fast iteration while writing a new metric)
python -m evals.run_eval --eval module_content --cases 1

# List available suites
python -m evals.run_eval --list
```

> **Note (Windows / conda):** the `module_content` suite loads the sentence-transformer model
> from local cache. If HuggingFace is unreachable due to SSL, set `TRANSFORMERS_OFFLINE=1`
> before running:
> ```powershell
> $env:TRANSFORMERS_OFFLINE="1"
> python -m evals.run_eval --eval module_content
> ```

Results are printed to stdout and persisted to `evals/runs/<timestamp>_<eval_name>.json`.
Each run record contains:

- `prompt_registry_hash` — which version of the prompts was used
- `prompt_versions` — individual `full_name → hash` for every registered prompt
- `case_results` — per-case metric scores and per-metric details
- `aggregated` — mean of each metric across all cases

**Cache behaviour:** generation is cached by `(registry_hash, input_hash)`. If you change any
registered `Prompt` (production or judge), `registry_hash` changes and all generation caches are
invalidated. Changing only a metric implementation does not invalidate the cache — generation
is replayed with the new scoring code on existing outputs.

---

## Checklist for a new suite

- [ ] Dataset file with at least one real case
- [ ] Metrics file — at least one deterministic check, one LLM judge if quality requires it
- [ ] Judge prompts as `Prompt` objects with `version="1"`
- [ ] Suite file with `generate` that writes to the cache
- [ ] If generate calls an agent that writes to Chroma: use per-case `ResourceStore` namespace `f"eval_{EVAL_NAME}_{case.id}"`
- [ ] If generate calls a pure agent (no Chroma write): embed pre-fetched inputs in the dataset case `input` directly
- [ ] `run_eval.py` registration
- [ ] `log_prefix="eval-<suite>-judge"` on all judge `chat()` calls
