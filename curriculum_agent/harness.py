"""
AI Trainer — Curriculum Harness CLI

Usage:
    python -m curriculum_agent.harness --profile learner.json --out ./output

Pipeline stages:
    0. retrieval_agent  — ingest web/YouTube/image research into ResourceStore
    1. concept_agent    — query store → concept list
    2. curriculum_agent — concepts → plan header + modules + alignment rows + materials
    3. judge_agent (curriculum) — pedagogical gate, retry ≤3×  [currently broken — see docs]
    4. materials_agent  — write Markdown per module + VFS fake data
    5. judge_agent (per module) — content quality gate, retry ≤3×  [currently broken]
    6. judge_agent (coherence)  — full-set coherence pass, retry ≤3×  [currently broken]
    7. renderer_agent   — MD → PDF

All artefacts are checkpointed to WorkspaceStore (JSON files, per learner).
Retrieved resources live in ResourceStore (chromadb, per learner).

Output structure:
    <out>/
        pdfs/                 ← rendered PDFs
        markdown/             ← source Markdown files
        curriculum_plan.json  ← plan header + all modules/rows/materials
        playground_manifest.json
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
from pathlib import Path

from curriculum_agent.agents.concept_agent import run_concept_agent
from curriculum_agent.agents.curriculum_agent import run_curriculum_agent
from curriculum_agent.agents.judge_agent import (
    judge_coherence,
    judge_curriculum,
    judge_module,
)
from curriculum_agent.agents.materials_agent import run_materials_agent, rewrite_module
from curriculum_agent.agents.renderer_agent import render_all_modules
from curriculum_agent.agents.retrieval_agent import run_retrieval_agent
from curriculum_agent.models import (
    AlignmentRow,
    Concept,
    JudgeVerdict,
    LearnerProfile,
    MaterialSpec,
    Module,
    ModuleContent,
)
from curriculum_agent.resource_store import ResourceStore
from curriculum_agent.workspace_store import WorkspaceStore

_MAX_RETRIES = 3


def _resolve_out_dir(base: Path, learner_name: str) -> Path:
    """Return <base>_<learner>_<NNN>, auto-incrementing N to avoid collisions."""
    safe_name = re.sub(r"[^\w]", "_", learner_name).strip("_")
    parent = base.parent
    prefix = f"{base.name}_{safe_name}_"
    existing: list[int] = []
    if parent.exists():
        existing = [
            int(d.name[len(prefix):])
            for d in parent.iterdir()
            if d.is_dir() and d.name.startswith(prefix) and d.name[len(prefix):].isdigit()
        ]
    n = max(existing, default=0) + 1
    return parent / f"{prefix}{n:03d}"


def _human_gate(label: str, verdict: JudgeVerdict) -> bool:
    """Ask the human whether to override a failing judge verdict."""
    print(f"\n{'='*60}")
    print(f"HUMAN REVIEW REQUIRED — {label}")
    print(f"Score: {verdict.score:.2f}")
    print(f"Critique: {verdict.overall_critique}")
    print("Suggestions:")
    for s in verdict.suggestions:
        print(f"  • {s}")
    print(f"{'='*60}")
    answer = input("Override and continue anyway? [y/N]: ").strip().lower()
    return answer == "y"


def _extract_flagged_ids(verdict: JudgeVerdict, contents: list[ModuleContent]) -> set[str]:
    """Heuristically find module IDs mentioned in judge suggestions."""
    all_ids = {mc.module_id for mc in contents}
    flagged: set[str] = set()
    text = verdict.overall_critique + " ".join(verdict.suggestions)
    for mid in all_ids:
        if mid in text:
            flagged.add(mid)
    if not flagged:
        flagged = set([mc.module_id for mc in contents][-2:])
    return flagged


async def _run(profile: LearnerProfile, out_dir: Path, skip_search: bool) -> None:
    ws = WorkspaceStore(profile.name)
    rs = ResourceStore(profile.name)

    ws.upsert_singleton(profile)

    # Stage 0 — retrieval
    if skip_search:
        print(f"[harness] Skipping retrieval (--skip-search). Store has {rs.count()} docs.")
    else:
        await run_retrieval_agent(profile, rs)

    # Stage 1 — concepts
    concepts = await run_concept_agent(profile, rs)
    ws.replace_all(concepts)

    # Stage 2 — curriculum
    print("[harness] Generating curriculum plan…")
    plan, modules, alignment_rows, materials = await run_curriculum_agent(profile, concepts)
    ws.upsert_singleton(plan)
    ws.replace_all(modules)
    ws.replace_all(alignment_rows)
    ws.replace_all(materials)

    # Stage 3 — curriculum judge loop
    # NOTE: judges are temporarily broken (see documentation/codebase.md).
    # They still run but errors are caught gracefully.
    critique_acc: list[str] = []
    for attempt in range(1, _MAX_RETRIES + 2):
        try:
            verdict = await judge_curriculum(profile, concepts, plan)
        except Exception as exc:
            print(f"[harness] Curriculum judge skipped (broken): {exc}")
            break
        if verdict.passed:
            break
        if attempt > _MAX_RETRIES:
            break
        print(f"[harness] Curriculum judge FAIL (attempt {attempt}). Revising…")
        critique_acc.append(verdict.overall_critique)
        plan, modules, alignment_rows, materials = await run_curriculum_agent(
            profile, concepts, critique="\n".join(critique_acc)
        )
        ws.upsert_singleton(plan)
        ws.replace_all(modules)
        ws.replace_all(alignment_rows)
        ws.replace_all(materials)

    # Dump approved curriculum to logs
    _log_dir = Path(__file__).parent / "logs"
    _log_dir.mkdir(parents=True, exist_ok=True)
    curriculum_dump = {
        "plan": plan.model_dump(),
        "modules": [m.model_dump() for m in modules],
        "alignment_rows": [r.model_dump() for r in alignment_rows],
        "materials": [m.model_dump() for m in materials],
    }
    (_log_dir / "curriculum_plan.json").write_text(
        json.dumps(curriculum_dump, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print("[harness] Curriculum plan dumped to logs/curriculum_plan.json")

    # Stage 4 — materials + VFS
    print("[harness] Writing module materials…")
    module_contents, manifest = await run_materials_agent(profile, modules, concepts, rs)
    for mc in module_contents:
        ws.save(mc)
    ws.upsert_singleton(manifest)

    # Stage 5 — per-module judge loop
    concept_by_name = {c.name: c for c in concepts}
    module_map = {m.id: m for m in modules}
    revised_contents: list[ModuleContent] = []

    for mc in module_contents:
        module = module_map.get(mc.module_id)
        if not module:
            revised_contents.append(mc)
            continue
        module_concepts = [concept_by_name[n] for n in module.concepts if n in concept_by_name]
        current = mc
        for attempt in range(1, _MAX_RETRIES + 2):
            try:
                verdict = await judge_module(profile, current, module_concepts)
            except Exception as exc:
                print(f"[harness] Module judge skipped (broken): {exc}")
                break
            if verdict.passed:
                break
            if attempt > _MAX_RETRIES:
                break
            print(
                f"[harness] Module {mc.module_id} judge FAIL "
                f"(attempt {attempt}, score={verdict.score:.2f}). Rewriting…"
            )
            current = await rewrite_module(
                profile, module, module_concepts,
                previous_content=current,
                critique=verdict.overall_critique,
                suggestions=verdict.suggestions,
                store=rs,
            )
        revised_contents.append(current)

    module_contents = revised_contents
    for mc in module_contents:
        ws.save(mc)

    # Stage 6 — coherence judge
    print("[harness] Running coherence judge…")
    for attempt in range(1, _MAX_RETRIES + 2):
        try:
            verdict = await judge_coherence(profile, module_contents)
        except Exception as exc:
            print(f"[harness] Coherence judge skipped (broken): {exc}")
            break
        if verdict.passed:
            break
        if attempt > _MAX_RETRIES:
            if not _human_gate("coherence_judge", verdict):
                sys.exit(1)
            break
        print(f"[harness] Coherence FAIL (attempt {attempt}). Rewriting flagged modules…")
        for i, mc in enumerate(module_contents):
            if mc.module_id in _extract_flagged_ids(verdict, module_contents):
                mod = module_map.get(mc.module_id)
                if mod:
                    module_contents[i] = await rewrite_module(
                        profile, mod,
                        [concept_by_name[n] for n in mod.concepts if n in concept_by_name],
                        previous_content=mc,
                        critique=verdict.overall_critique,
                        suggestions=verdict.suggestions,
                        store=rs,
                    )
                    ws.save(module_contents[i])

    # Stage 7 — render PDFs
    print("[harness] Rendering PDFs…")
    md_dir = out_dir / "markdown"
    md_dir.mkdir(parents=True, exist_ok=True)
    pdf_dir = out_dir / "pdfs"

    markdowns: dict[str, str] = {}
    for mc in module_contents:
        (md_dir / f"{mc.module_id}.md").write_text(mc.markdown, encoding="utf-8")
        markdowns[mc.module_id] = mc.markdown

    await render_all_modules(markdowns, pdf_dir)

    # Write final JSON artefacts to output dir
    (out_dir / "curriculum_plan.json").write_text(
        json.dumps(curriculum_dump, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    (out_dir / "playground_manifest.json").write_text(
        manifest.model_dump_json(indent=2), encoding="utf-8"
    )

    print(f"\n[harness] Done! Output in: {out_dir.resolve()}")
    print(f"  PDFs:      {pdf_dir}")
    print(f"  Markdown:  {md_dir}")
    print(f"  Manifest:  {out_dir / 'playground_manifest.json'}")
    print(f"  Workspace: {ws.status()['root']}")


def main() -> None:
    parser = argparse.ArgumentParser(description="AI Trainer curriculum harness")
    parser.add_argument("--profile", required=True, help="Path to learner.json")
    parser.add_argument("--out", default="./output", help="Output directory base name")
    parser.add_argument(
        "--skip-search",
        action="store_true",
        help="Skip web search phase (reuse existing resource store)",
    )
    args = parser.parse_args()

    profile_path = Path(args.profile)
    if not profile_path.exists():
        print(f"Error: profile file not found: {profile_path}")
        sys.exit(1)

    profile = LearnerProfile.model_validate_json(profile_path.read_text(encoding="utf-8"))
    out_dir = _resolve_out_dir(Path(args.out), profile.name)
    print(f"[harness] Output directory: {out_dir}")

    asyncio.run(_run(profile, out_dir, args.skip_search))


if __name__ == "__main__":
    main()
