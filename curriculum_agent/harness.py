"""
AI Trainer — Curriculum Harness CLI

Usage:
    python -m curriculum_agent.harness --profile learner.json --out ./output

Pipeline stages:
    0. search_agent  — ingest web/YouTube/image research into chromadb
    1. concept_agent — query store → concept list
    2. curriculum_agent — concepts → alignment table + material manifest
    3. judge_agent (curriculum) — gate with pedagogical frameworks, retry ≤3×
    4. materials_agent — write Markdown per module + VFS fake data
    5. judge_agent (per module) — content quality gate, retry ≤3×
    6. judge_agent (coherence) — full-set coherence pass, retry ≤3×
    7. renderer_agent — MD → PDF

Output structure:
    <out>/
        pdfs/            ← rendered PDFs
        markdown/        ← source Markdown files
        curriculum_plan.json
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
from curriculum_agent.agents.search_agent import run_search_agent
from curriculum_agent.models import (
    Concept,
    CurriculumPlan,
    JudgeVerdict,
    LearnerProfile,
    ModuleContent,
)
from curriculum_agent.research_store import ResearchStore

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
    print(f"Suggestions:")
    for s in verdict.suggestions:
        print(f"  • {s}")
    print(f"{'='*60}")
    answer = input("Override and continue anyway? [y/N]: ").strip().lower()
    return answer == "y"


async def _judge_with_retry(
    label: str,
    judge_fn,
    fix_fn,
    profile: LearnerProfile,
    concepts: list[Concept],
    **judge_kwargs,
) -> tuple[JudgeVerdict, any]:
    """
    Generic retry loop.
    judge_fn(**judge_kwargs) -> JudgeVerdict
    fix_fn(critique) -> new artefact to judge
    Returns (final_verdict, final_artefact).
    """
    artefact = judge_kwargs.pop("artefact")
    for attempt in range(1, _MAX_RETRIES + 2):
        verdict = await judge_fn(profile=profile, concepts=concepts, artefact=artefact, **judge_kwargs)
        if verdict.passed:
            return verdict, artefact
        if attempt > _MAX_RETRIES:
            if not _human_gate(label, verdict):
                print(f"Aborting at {label}.")
                sys.exit(1)
            return verdict, artefact
        print(f"[harness] {label} failed (attempt {attempt}/{_MAX_RETRIES}). Revising…")
        artefact = await fix_fn(verdict.overall_critique)
    return verdict, artefact  # unreachable


async def _run(profile: LearnerProfile, out_dir: Path, skip_search: bool) -> None:
    store = ResearchStore()

    # Stage 0 — research
    if skip_search:
        print(f"[harness] Skipping search (--skip-search). Store has {store.count()} docs.")
    else:
        await run_search_agent(profile, store)

    # Stage 1 — concepts
    concepts = await run_concept_agent(profile, store)

    # Stage 2+3 — curriculum with judge loop
    print("[harness] Generating curriculum plan…")
    plan: CurriculumPlan = await run_curriculum_agent(profile, concepts)
    critique_acc: list[str] = []

    for attempt in range(1, _MAX_RETRIES + 2):
        verdict = await judge_curriculum(profile, concepts, plan)
        if verdict.passed:
            break
        if attempt > _MAX_RETRIES:
            ######
            break
            if not _human_gate("curriculum_judge", verdict):
                sys.exit(1)
            break
        print(f"[harness] Curriculum judge FAIL (attempt {attempt}). Revising…")
        critique_acc.append(verdict.overall_critique)
        plan = await run_curriculum_agent(profile, concepts, critique="\n".join(critique_acc))

    # Dump approved curriculum plan to logs for inspection
    _log_dir = Path(__file__).parent / "logs"
    _log_dir.mkdir(parents=True, exist_ok=True)
    (_log_dir / "curriculum_plan.json").write_text(
        plan.model_dump_json(indent=2), encoding="utf-8"
    )
    print("[harness] Curriculum plan dumped to logs/curriculum_plan.json")

    # Stage 4 — materials + VFS
    print("[harness] Writing module materials…")
    module_contents, manifest = await run_materials_agent(profile, plan, concepts, store)

    # Stage 5 — per-module content judge
    concept_by_name = {c.name: c for c in concepts}
    module_map = {m.id: m for m in plan.modules}
    revised_contents: list[ModuleContent] = []

    for mc in module_contents:
        module = module_map.get(mc.module_id)
        if not module:
            revised_contents.append(mc)
            continue
        module_concepts = [concept_by_name[n] for n in module.concepts if n in concept_by_name]
        current = mc
        for attempt in range(1, _MAX_RETRIES + 2):
            verdict = await judge_module(profile, current, module_concepts)
            if verdict.passed:
                break
            if attempt > _MAX_RETRIES:
                ########
                break
                if not _human_gate(f"module_judge:{mc.module_id}", verdict):
                    sys.exit(1)
                break
            print(
                f"[harness] Module {mc.module_id} judge FAIL "
                f"(attempt {attempt}, score={verdict.score:.2f}). Rewriting with critique…"
            )
            current = await rewrite_module(
                profile, module, module_concepts,
                previous_content=current,
                critique=verdict.overall_critique,
                suggestions=verdict.suggestions,
                store=store,
            )
        revised_contents.append(current)

    module_contents = revised_contents

    # Stage 6 — coherence judge
    print("[harness] Running coherence judge…")
    for attempt in range(1, _MAX_RETRIES + 2):
        verdict = await judge_coherence(profile, module_contents)
        if verdict.passed:
            break
        if attempt > _MAX_RETRIES:
            if not _human_gate("coherence_judge", verdict):
                sys.exit(1)
            break
        print(f"[harness] Coherence judge FAIL (attempt {attempt}). Rewriting flagged modules with critique…")
        flagged_ids = _extract_flagged_ids(verdict, module_contents)
        for i, mc in enumerate(module_contents):
            if mc.module_id in flagged_ids:
                module = module_map.get(mc.module_id)
                if module:
                    module_concepts = [concept_by_name[n] for n in module.concepts if n in concept_by_name]
                    module_contents[i] = await rewrite_module(
                        profile, module, module_concepts,
                        previous_content=mc,
                        critique=verdict.overall_critique,
                        suggestions=verdict.suggestions,
                        store=store,
                    )

    # Stage 7 — render PDFs
    print("[harness] Rendering PDFs…")
    md_dir = out_dir / "markdown"
    md_dir.mkdir(parents=True, exist_ok=True)
    pdf_dir = out_dir / "pdfs"

    markdowns = {}
    for mc in module_contents:
        (md_dir / f"{mc.module_id}.md").write_text(mc.markdown, encoding="utf-8")
        markdowns[mc.module_id] = mc.markdown

    await render_all_modules(markdowns, pdf_dir)

    # Write JSON outputs
    (out_dir / "curriculum_plan.json").write_text(
        plan.model_dump_json(indent=2), encoding="utf-8"
    )
    (out_dir / "playground_manifest.json").write_text(
        manifest.model_dump_json(indent=2), encoding="utf-8"
    )

    print(f"\n[harness] Done! Output in: {out_dir.resolve()}")
    print(f"  PDFs:     {pdf_dir}")
    print(f"  Markdown: {md_dir}")
    print(f"  Manifest: {out_dir / 'playground_manifest.json'}")


def _extract_flagged_ids(verdict: JudgeVerdict, contents: list[ModuleContent]) -> set[str]:
    """Heuristically find module ids mentioned in judge suggestions."""
    all_ids = {mc.module_id for mc in contents}
    flagged: set[str] = set()
    text = verdict.overall_critique + " ".join(verdict.suggestions)
    for mid in all_ids:
        if mid in text:
            flagged.add(mid)
    # If none found specifically, flag the last two modules as a conservative choice
    if not flagged:
        sorted_ids = [mc.module_id for mc in contents]
        flagged = set(sorted_ids[-2:])
    return flagged


def main() -> None:
    parser = argparse.ArgumentParser(description="AI Trainer curriculum harness")
    parser.add_argument("--profile", required=True, help="Path to learner.json")
    parser.add_argument("--out", default="./output", help="Output directory")
    parser.add_argument(
        "--skip-search",
        action="store_true",
        help="Skip web search phase (reuse existing research store)",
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
