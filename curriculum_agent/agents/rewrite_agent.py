"""
Rewrite agent — quality improvement for module content.

Replaces the old judge_agent critique/rewrite cycle. Rather than scoring
against pedagogical frameworks and gating on a pass/fail verdict, this agent
reads a draft module, critiques it internally through the same pedagogical
lenses, and immediately produces an improved version in a single LLM call.

The frameworks (Bloom, ZPD/i+1, Kolb, Constructive Alignment, etc.) are used
as a structured thinking guide inside the prompt, not as a scoring rubric.
Scoring is the eval system's job; this agent's job is to improve the content.
"""

from __future__ import annotations

from curriculum_agent.llm import chat
from curriculum_agent.models import (
    AlignmentRow,
    Concept,
    LearnerProfile,
    Module,
    ModuleContent,
)
from curriculum_agent.prompts.rewrite import REWRITE_SYSTEM, REWRITE_USER


def _clean_markdown(md: str) -> str:
    lines = []
    for line in md.splitlines():
        if "|" in line:
            line = "|".join(cell.strip() for cell in line.split("|"))
        lines.append(line.rstrip())
    return "\n".join(lines)


def _strip_critique_preamble(md: str) -> str:
    """
    Remove any critique/stage preamble the LLM emits despite being told not to.
    Looks for the first top-level section heading (## ...) and discards everything
    before it, so the output always starts cleanly with the module content.
    """
    import re
    match = re.search(r"^##\s+", md, re.MULTILINE)
    if match and match.start() > 0:
        return md[match.start():]
    return md


async def rewrite_module(
    profile: LearnerProfile,
    module: Module,
    concept: Concept,
    content: ModuleContent,
    alignment_rows: list[AlignmentRow],
    *,
    log_prefix: str = "",
    verbose: bool = True,
) -> ModuleContent:
    """
    Critique and rewrite a module in a single LLM call.

    The draft markdown is improved in place — VFS file paths and source URLs
    are preserved. No ResourceStore access is needed; the rewriter works from
    what is already in the module.

    alignment_rows is accepted for context parity with write_module_content
    but is not passed to the LLM — the rewriter focuses on the existing
    module's internal quality, not variety across the full curriculum.
    """
    _prefix = f"{log_prefix}-rewrite_agent" if log_prefix else "rewrite_agent"
    total_modules = len(alignment_rows) if alignment_rows else module.sequence

    improved_markdown = await chat(
        [
            {"role": "system", "content": REWRITE_SYSTEM.render()},
            {
                "role": "user",
                "content": REWRITE_USER.render(
                    learner_name=profile.name,
                    background=profile.background,
                    domain=profile.domain,
                    language_prompt=profile.language_prompt,
                    concept_name=concept.name,
                    sequence=module.sequence,
                    total_modules=total_modules,
                    markdown=content.markdown,
                ),
            },
        ],
        temperature=0.4,
        max_tokens=12000,
        log_prefix=_prefix,
    )

    result = ModuleContent(
        module_id=module.id,
        markdown=_clean_markdown(_strip_critique_preamble(improved_markdown)),
        resource_urls=content.resource_urls,
        vfs_files=content.vfs_files,
    )

    if verbose:
        print(
            f"[rewrite_agent] {module.id}: {len(result.markdown):,} chars "
            f"(was {len(content.markdown):,})"
        )

    return result
