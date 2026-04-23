"""
Materials agent — phase 4.

Takes a flat list of Modules (from the WorkspaceStore), queries the
ResourceStore for relevant sources, and writes a complete Markdown study
document per module in the learner's language(s).

Also generates the playground manifest data (VFS fake files).
"""

from __future__ import annotations

import json

from curriculum_agent.llm import chat
from curriculum_agent.models import (
    Concept,
    LearnerProfile,
    Module,
    ModuleContent,
    PlaygroundManifest,
    VFSFile,
    VFSFilesResponse,
)
from curriculum_agent.resource_store import ResourceStore


_SYSTEM = """\
You are an expert educational content writer.
Write a complete, rich study module in Markdown.
Follow the language instructions precisely.

The module has a TARGET BLOOM LEVEL (provided in the prompt). This determines the
cognitive depth of the entire module:
  - remember / understand → focus on clear explanations, definitions, analogies
  - apply / analyse       → emphasise worked examples, comparison, decision-making
  - evaluate / create     → learner designs, constructs, or critically judges something new;
                            exercises must ask them to produce an artefact (a prompt,
                            a pipeline, a specification, a workflow)

Include:
  - A motivating introduction anchored in the learner's professional domain
  - For each concept: a technical explanation followed immediately by its domain examples
    (provided in the prompt) — show exactly how the concept appears in the learner's work
  - Hands-on exercises drawn from the domain_exercises provided, pitched at the module's
    Bloom level — each exercise must be specific, actionable, and completable at the
    learner's desk with realistic domain data
  - Relevant resource links (YouTube videos, web pages) — use real URLs from the research
  - A summary table of key terms
Do NOT add any preamble or commentary outside the Markdown document.
Do NOT use generic AI industry examples — every example must be grounded in the learner's domain.
"""

_REWRITE_SYSTEM = """\
You are an expert educational content editor and rewriter.
You will receive a study module that did not pass a quality review, along with the
reviewer's detailed critique and concrete suggestions for improvement.

Your task: rewrite the module to address EVERY point in the critique.
Keep what works; improve or replace what does not.
Do NOT simply paraphrase the existing text — make substantive changes where the
critique calls for them.
Follow the language instructions precisely.
Do NOT add any preamble or commentary outside the Markdown document.
"""

_VFS_SYSTEM = """\
You are generating realistic fake data files for an AI learning playground.
The files will be used by learners experimenting with AI agents.
Return ONLY valid JSON:
{
  "files": [
    { "path": "/data/...", "content": "..." }
  ]
}
Generate 3–6 files appropriate to the domain. Use realistic but entirely fictional data.
Content may be CSV, plain text, or simple JSON strings.
"""


def _fmt_concept(c: "Concept") -> str:
    """Format a concept with its technical description, domain examples, and exercises."""
    lines = [f"- {c.name}: {c.description}"]
    if c.domain_examples:
        lines.append(f"  Domain examples:")
        lines.extend(f"    • {ex}" for ex in c.domain_examples)
    if c.domain_exercises:
        lines.append(f"  Domain exercises:")
        lines.extend(f"    • {ex}" for ex in c.domain_exercises)
    return "\n".join(lines)


def _clean_markdown(md: str) -> str:
    """
    Trim excessive whitespace from Markdown table cells.
    LLMs often pad table cells with spaces to visually align columns,
    which can result in hundreds of kilobytes of whitespace.
    """
    lines = []
    for line in md.splitlines():
        if "|" in line:
            line = "|".join(cell.strip() for cell in line.split("|"))
        lines.append(line.rstrip())
    return "\n".join(lines)


def _build_research_context(
    store: ResourceStore,
    concept_names: list[str],
    domain: str,
) -> tuple[str, str, str, list[str]]:
    """
    Query the store for all concepts and build a two-tier research context.

    Returns:
        card_deck   — numbered one-liner list (all resources, up to 20)
        detail_block — summary_200 for the top-6 by score (second disclosure tier)
        image_block  — image entries with embed URL (passed images only)
        ref_urls     — list of all cited URLs for ModuleContent
    """
    seen_urls: set[str] = set()
    resources = []

    for concept_name in concept_names:
        for _, r in store.search(f"{concept_name} {domain}", top_k=4):
            if r.url not in seen_urls:
                seen_urls.add(r.url)
                resources.append(r)

    text_results = [r for r in resources if r.type != "image"]
    image_results = [r for r in resources if r.type == "image"]

    # Tier 1 — card deck (one-liners, up to 20)
    card_lines: list[str] = []
    for i, r in enumerate(text_results[:20], 1):
        card_lines.append(f"[{i}] ({r.type}) {r.one_liner or r.title} — {r.url}")
    card_deck = "\n".join(card_lines) if card_lines else "(no resources found)"

    # Tier 2 — detail block (summary_200 for top-6)
    detail_parts: list[str] = []
    for i, r in enumerate(text_results[:6], 1):
        detail = r.summary_200 or r.full_text[:400]
        detail_parts.append(f"[{i}] {r.title}\n{r.url}\n\n{detail}")
    detail_block = "\n\n---\n\n".join(detail_parts) if detail_parts else ""

    # Image block — embeddable Markdown images
    img_lines: list[str] = []
    for r in image_results[:6]:
        description = r.one_liner or r.title
        img_lines.append(f"  ![{description}]({r.url})  ← {description}")
    image_block = "\n".join(img_lines) if img_lines else ""

    ref_urls = [r.url for r in resources]
    return card_deck, detail_block, image_block, ref_urls


async def _write_module(
    profile: LearnerProfile,
    module: Module,
    module_concepts: list[Concept],
    store: ResourceStore,
) -> ModuleContent:
    card_deck, detail_block, image_block, ref_urls = _build_research_context(
        store, module.concepts, profile.domain
    )

    concept_list = "\n".join(
        _fmt_concept(c) for c in module_concepts
    )

    image_instruction = (
        "\n\nAvailable images — embed with ![description](url) where pedagogically useful:\n"
        + image_block
    ) if image_block else ""

    user_prompt = (
        f"LANGUAGE INSTRUCTIONS: {profile.language_prompt}\n\n"
        f"Learner: {profile.name}\n"
        f"Background: {profile.background}\n"
        f"Domain: {profile.domain}\n\n"
        f"Module {module.sequence}: {module.title}\n"
        f"Module description: {module.description}\n"
        f"TARGET BLOOM LEVEL: {module.bloom_level.upper()} — pitch all explanations, "
        f"examples, and exercises at this cognitive level.\n\n"
        f"Concepts to teach (with domain grounding):\n{concept_list}\n\n"
        f"RESOURCE OVERVIEW (all available sources):\n{card_deck}\n\n"
        f"TOP RESOURCES — detailed summaries (cite and link these):\n{detail_block}"
        f"{image_instruction}\n\n"
        f"Write the complete study module Markdown now."
    )

    markdown = await chat(
        [
            {"role": "system", "content": _SYSTEM},
            {"role": "user", "content": user_prompt},
        ],
        temperature=0.4,
        max_tokens=12000,
    )

    return ModuleContent(
        module_id=module.id,
        markdown=_clean_markdown(markdown),
        resource_urls=ref_urls,
    )


async def rewrite_module(
    profile: LearnerProfile,
    module: Module,
    module_concepts: list[Concept],
    previous_content: ModuleContent,
    critique: str,
    suggestions: list[str],
    store: ResourceStore,
) -> ModuleContent:
    """
    Rewrite a module that failed the judge gate.
    Passes the previous Markdown and the full critique so the LLM can make
    targeted improvements rather than starting from scratch.
    """
    concept_list = "\n".join(_fmt_concept(c) for c in module_concepts)

    suggestions_block = "\n".join(f"  • {s}" for s in suggestions) if suggestions else "  (see critique above)"

    card_deck, detail_block, image_block, ref_urls = _build_research_context(
        store, module.concepts, profile.domain
    )
    # Preserve any URLs from the previous version that aren't already included
    for url in previous_content.resource_urls:
        if url not in ref_urls:
            ref_urls.append(url)

    image_instruction = (
        "\n\n=== AVAILABLE IMAGES ===\n"
        + image_block
    ) if image_block else ""

    user_prompt = (
        f"LANGUAGE INSTRUCTIONS: {profile.language_prompt}\n\n"
        f"Learner: {profile.name}\n"
        f"Background: {profile.background}\n"
        f"Domain: {profile.domain}\n\n"
        f"Module {module.sequence}: {module.title}\n"
        f"Module description: {module.description}\n"
        f"TARGET BLOOM LEVEL: {module.bloom_level.upper()}\n\n"
        f"Concepts to teach (with domain grounding):\n{concept_list}\n\n"
        f"=== REVIEWER CRITIQUE ===\n{critique}\n\n"
        f"=== SUGGESTED IMPROVEMENTS ===\n{suggestions_block}\n\n"
        f"=== PREVIOUS MODULE (rewrite this, addressing the critique) ===\n"
        f"{previous_content.markdown}\n\n"
        f"=== RESOURCE OVERVIEW ===\n{card_deck}\n\n"
        f"=== TOP RESOURCES — detailed summaries ===\n{detail_block}"
        f"{image_instruction}\n\n"
        f"Rewrite the full module Markdown now, implementing relevant improvements."
    )

    markdown = await chat(
        [
            {"role": "system", "content": _REWRITE_SYSTEM},
            {"role": "user", "content": user_prompt},
        ],
        temperature=0.4,
        max_tokens=12000,
    )

    return ModuleContent(
        module_id=module.id,
        markdown=_clean_markdown(markdown),
        resource_urls=ref_urls,
    )


async def _generate_vfs_files(
    profile: LearnerProfile,
) -> list[VFSFile]:
    asset_types = ", ".join(profile.vfs_domain_assets) or "generic domain data"

    user_prompt = (
        f"Domain: {profile.domain}\n"
        f"Course topic: {profile.course_topic}\n"
        f"Background: {profile.background}\n"
        f"Required asset types: {asset_types}\n\n"
        f"Generate realistic fake data files a learner will use when practising AI agents. "
        f"Include the types: {asset_types}."
    )

    response = await chat(
        [
            {"role": "system", "content": _VFS_SYSTEM},
            {"role": "user", "content": user_prompt},
        ],
        schema=VFSFilesResponse,
        temperature=0.5,
        max_tokens=4000,
    )
    return response.files


async def run_materials_agent(
    profile: LearnerProfile,
    modules: list[Module],
    concepts: list[Concept],
    store: ResourceStore,
    *,
    verbose: bool = True,
) -> tuple[list[ModuleContent], PlaygroundManifest]:
    """
    Write Markdown content for every module and generate playground VFS files.
    Returns (module_contents, playground_manifest).
    """
    concept_by_name = {c.name: c for c in concepts}

    module_contents: list[ModuleContent] = []
    for module in sorted(modules, key=lambda m: m.sequence):
        module_concepts = [concept_by_name[n] for n in module.concepts if n in concept_by_name]
        content = await _write_module(profile, module, module_concepts, store)
        module_contents.append(content)
        if verbose:
            print(f"[materials_agent] Wrote module {module.id}: {len(content.markdown)} chars")

    vfs_files = await _generate_vfs_files(profile)
    if verbose:
        print(f"[materials_agent] Generated {len(vfs_files)} VFS files.")

    manifest = PlaygroundManifest(
        domain=profile.domain,
        course_topic=profile.course_topic,
        vfs_files=vfs_files,
        domain_agents=profile.domain_agents,
    )

    return module_contents, manifest
