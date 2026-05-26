"""
Shared trace models and store — used by production agents and the eval system.

Dependency direction
--------------------
    curriculum_agent/  →  traces   (agents write traces)
    evals/             →  traces   (runner reads traces for scoring)
    annotation site    →  traces   (reads + annotates)

traces/ has no dependency on curriculum_agent/ or evals/.

Store layout
------------
    traces/<case_id>.json   — one file per production completion
    (gitignored)

Typical lifecycle
-----------------
1. Production agent runs → orchestrator calls save_trace().
2. Offline: load_traces(provenance=SCORES_OUTPUTS_FROM) → score_traces().
3. Human annotator: load_trace(id) → save_trace(updated_with_annotation).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from pydantic import BaseModel

_TRACES_DIR = Path(__file__).parent / "traces"


# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------

class EvalCase(BaseModel):
    """
    The inputs to a single agent call, captured as a stable, scoreable case.

    id          — stable identifier for this completion
    description — human-readable summary (learner name + agent + module)
    input       — serialised agent arguments; schema matches the corresponding
                  eval suite's dataset cases exactly
    metadata    — provenance and any other call-site annotations.
                  metadata["provenance"] is the fully-qualified function name
                  that produced this output, e.g.
                  "curriculum_agent.agents.materials_agent.write_module_content"
                  Eval suites declare SCORES_OUTPUTS_FROM with the same string
                  so load_traces(provenance=...) filters correctly.
    """

    id: str
    description: str
    input: dict[str, Any]
    metadata: dict[str, Any] = {}


class HumanAnnotation(BaseModel):
    """Human judgement on a single production completion."""

    thumbs: bool                   # True = good output, False = bad
    score: float | None = None     # optional 0–1 fine grade
    comment: str = ""              # free text — the primary diagnostic signal


class ProdTrace(BaseModel):
    """
    A production completion, ready for offline evaluation and human annotation.

    registry_hash records which prompt versions were active at generation time,
    independent of whatever registry_hash is current when scoring later.
    """

    case: EvalCase
    output: dict[str, Any]
    registry_hash: str
    human_annotation: HumanAnnotation | None = None


# ---------------------------------------------------------------------------
# Store
# ---------------------------------------------------------------------------

def _next_trace_path(case_id: str) -> tuple[Path, str]:
    """
    Return (path, effective_id) for the next available trace slot.

    If traces/<case_id>.json does not exist, use it as-is.
    Otherwise append _1, _2, … until a free slot is found.
    The effective_id is the stem of the chosen path and is stored inside the
    trace so that load_trace(effective_id) always resolves back to it.
    """
    base = _TRACES_DIR / f"{case_id}.json"
    if not base.exists():
        return base, case_id
    n = 1
    while True:
        new_id = f"{case_id}_{n}"
        path = _TRACES_DIR / f"{new_id}.json"
        if not path.exists():
            return path, new_id
        n += 1


def save_trace(trace: ProdTrace) -> Path:
    """
    Persist a trace to disk.

    Never overwrites an existing file — if a trace with the same case id already
    exists, the filename (and case.id) is incremented (_1, _2, …) so all
    versions accumulate on disk.
    """
    _TRACES_DIR.mkdir(parents=True, exist_ok=True)
    path, effective_id = _next_trace_path(trace.case.id)
    if effective_id != trace.case.id:
        # Stamp the incremented id into the case so load_trace(effective_id) works
        trace = trace.model_copy(
            update={"case": trace.case.model_copy(update={"id": effective_id})}
        )
    path.write_text(trace.model_dump_json(indent=2), encoding="utf-8")
    return path


def load_trace(case_id: str) -> ProdTrace:
    """Load a single trace by case id. Raises FileNotFoundError if absent."""
    path = _TRACES_DIR / f"{case_id}.json"
    return ProdTrace.model_validate_json(path.read_text(encoding="utf-8"))


def load_traces(provenance: str | None = None) -> list[ProdTrace]:
    """
    Load all traces from disk, sorted by case id.

    If provenance is given, filter to traces whose
    case.metadata["provenance"] matches — this is the duck-typing link between
    production completions and the eval suites that can score them.
    Pass an eval suite's SCORES_OUTPUTS_FROM value to get only compatible traces.
    """
    _TRACES_DIR.mkdir(parents=True, exist_ok=True)
    traces = [
        ProdTrace.model_validate_json(p.read_text(encoding="utf-8"))
        for p in sorted(_TRACES_DIR.glob("*.json"))
    ]
    if provenance is not None:
        traces = [t for t in traces if t.case.metadata.get("provenance") == provenance]
    return traces
