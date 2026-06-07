"""
Materials agent — phase 4.

For each module (one concept per module), this agent:
  1. Queries the ResourceStore for sources relevant to the concept
  2. Generates VFS data files tailored to that module's exercises
  3. Writes a structured Markdown module with fixed sections:
       ## The Problem
       ## How It Works
       ## Sources
       ## Check Your Understanding
       ## Guided Exercise
       ## Try It Yourself   (includes self-rubric: Did it work?)

VFS files from all modules are collected and merged into the PlaygroundManifest.
"""

from __future__ import annotations

from curriculum_agent.llm import chat
from curriculum_agent.models import (
    AlignmentRow,
    Concept,
    LearnerProfile,
    Module,
    ModuleContent,
    PlaygroundManifest,
    ResourceRerankResult,
    VFSFile,
    VFSFilesResponse,
)
from curriculum_agent.prompts.materials import (
    MODULE_WRITE_SYSTEM,
    MODULE_WRITE_USER,
    RERANK_SYSTEM,
    RERANK_USER,
    VFS_SYSTEM,
    VFS_USER,
)
from curriculum_agent.resource_store import ResourceStore


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _fmt_concept(c: Concept) -> str:
    lines = [f"Concept: {c.name}", f"Description: {c.description}"]
    if c.domain_examples:
        lines.append("Domain examples (seeds — develop these, do not just repeat):")
        lines.extend(f"  • {ex}" for ex in c.domain_examples)
    if c.domain_exercises:
        lines.append("Domain exercises (seeds — make these concrete and executable):")
        lines.extend(f"  • {ex}" for ex in c.domain_exercises)
    return "\n".join(lines)


def _fmt_alignment_table(rows: list[AlignmentRow], current_concept: str) -> str:
    lines = ["Full alignment table (other modules — do not repeat their exercise types):"]
    for row in rows:
        if row.concept == current_concept:
            continue
        means_str = " → ".join(row.means)
        lines.append(f"  [{row.concept}] {means_str} | outcome: {row.outcome}")
    return "\n".join(lines) if len(lines) > 1 else "(no other modules yet)"


def _clean_markdown(md: str) -> str:
    lines = []
    for line in md.splitlines():
        if "|" in line:
            line = "|".join(cell.strip() for cell in line.split("|"))
        lines.append(line.rstrip())
    return "\n".join(lines)


def _fetch_candidates(
    store: ResourceStore,
    concept_name: str,
) -> tuple[list, list]:
    """
    Query the resource store by concept name only (no domain suffix).
    Returns (text_resources, image_resources) — up to 12 candidates, unfiltered.
    """
    seen: set[str] = set()
    text_res, image_res = [], []
    for _, r in store.search(concept_name, top_k=12):
        if r.url in seen:
            continue
        seen.add(r.url)
        if r.type == "image":
            image_res.append(r)
        else:
            text_res.append(r)
    return text_res, image_res


async def _rerank_resources(
    concept: Concept,
    candidates: list,
    log_prefix: str,
) -> list:
    """
    LLM reranking pass: given candidate resources, return only those relevant
    to the concept. Makes one structured-output LLM call.
    """
    if not candidates:
        return []

    candidate_lines = "\n".join(
        f"{i + 1}. [{r.title}]({r.url})\n   {r.summary_200 or r.one_liner or r.title}"
        for i, r in enumerate(candidates)
    )

    try:
        result = await chat(
            [
                {"role": "system", "content": RERANK_SYSTEM.render()},
                {
                    "role": "user",
                    "content": RERANK_USER.render(
                        concept_name=concept.name,
                        concept_description=concept.description,
                        candidate_lines=candidate_lines,
                    ),
                },
            ],
            schema=ResourceRerankResult,
            temperature=0.0,
            max_tokens=500,
            log_prefix=log_prefix,
        )
        selected = {url.strip() for url in result.selected_urls}
        return [r for r in candidates if r.url in selected]
    except Exception:
        # Reranker failure is non-fatal — fall back to top-4 candidates
        return candidates[:4]


# ---------------------------------------------------------------------------
# VFS generation (per module)
# ---------------------------------------------------------------------------

async def _generate_module_vfs(
    profile: LearnerProfile,
    module: Module,
    concept: Concept,
    alignment_row: AlignmentRow | None,
    log_prefix: str,
) -> list[VFSFile]:
    exercise_context = ""
    if alignment_row:
        exercise_context = (
            f"Learning activities: {' → '.join(alignment_row.means)}\n"
            f"Learner action: {alignment_row.learner_action}\n"
        )

    domain_exercises_block = "\n".join(f"  • {ex}" for ex in concept.domain_exercises)

    response = await chat(
        [
            {"role": "system", "content": VFS_SYSTEM.render()},
            {
                "role": "user",
                "content": VFS_USER.render(
                    module_title=module.title,
                    module_id=module.id,
                    concept_name=concept.name,
                    concept_description=concept.description,
                    domain=profile.domain,
                    background=profile.background,
                    exercise_context=exercise_context,
                    domain_exercises_block=domain_exercises_block,
                ),
            },
        ],
        schema=VFSFilesResponse,
        temperature=0.5,
        max_tokens=3000,
        log_prefix=log_prefix,
    )
    return response.files


# ---------------------------------------------------------------------------
# Module writer
# ---------------------------------------------------------------------------

def _fmt_available_tools(domain_agents: list) -> str:
    """Format domain agents as a concise tool reference for the module writer."""
    if not domain_agents:
        return "(none — exercises must rely solely on the LLM reading VFS files)"
    lines = []
    for agent in domain_agents:
        param_str = ", ".join(
            f"{p.name}: {p.description}" for p in agent.params
        ) if agent.params else "no parameters"
        lines.append(f"  - {agent.id}: {agent.description} (params: {param_str})")
    return "\n".join(lines)


async def _write_module(
    profile: LearnerProfile,
    module: Module,
    concept: Concept,
    text_candidates: list,
    image_candidates: list,
    alignment_rows: list[AlignmentRow],
    vfs_files: list[VFSFile],
    log_prefix: str,
) -> str:
    """Write the structured Markdown for one module. Returns the markdown string."""
    # LLM reranking — keep only genuinely relevant resources
    text_res = await _rerank_resources(concept, text_candidates, log_prefix)
    image_res = image_candidates

    # Sources section: title + URL + one_liner for reranked resources
    sources_block = "\n".join(
        f"- [{r.title}]({r.url}) — {r.one_liner or r.title}"
        for r in text_res
    ) or "(no sources found — draw on the concept description and domain context)"

    # Detail block: summaries for writer background (not shown verbatim to learner)
    detail_parts = [
        f"[{i}] {r.title}\n{r.summary_200 or r.one_liner}"
        for i, r in enumerate(text_res, 1)
    ]
    detail_block = "\n\n".join(detail_parts) if detail_parts else "(none)"

    # VFS files with full content — writer needs actual data to produce consistent expected outcomes
    if vfs_files:
        vfs_files_block = "\n\n".join(
            f"  {f.path}\n  ```\n{f.content}\n  ```"
            for f in vfs_files
        )
    else:
        vfs_files_block = "  (no VFS files)"

    # Available domain tools — constrains which agents the module may reference
    available_tools_block = _fmt_available_tools(profile.domain_agents)

    # Images
    raw_image_lines = "\n".join(
        f"  ![{r.one_liner or r.title}]({r.url})" for r in image_res[:4]
    )
    image_block = (
        f"=== IMAGES (embed where useful) ===\n{raw_image_lines}\n\n"
        if raw_image_lines else ""
    )

    alignment_context = _fmt_alignment_table(alignment_rows, concept.name)

    return await chat(
        [
            {"role": "system", "content": MODULE_WRITE_SYSTEM.render()},
            {
                "role": "user",
                "content": MODULE_WRITE_USER.render(
                    language_prompt=profile.language_prompt,
                    learner_name=profile.name,
                    background=profile.background,
                    domain=profile.domain,
                    sequence=module.sequence,
                    module_title=module.title,
                    module_description=module.description,
                    concept_block=_fmt_concept(concept),
                    sources_block=sources_block,
                    detail_block=detail_block,
                    vfs_files_block=vfs_files_block,
                    available_tools_block=available_tools_block,
                    image_block=image_block,
                    alignment_context=alignment_context,
                ),
            },
        ],
        temperature=0.4,
        max_tokens=20000,
        log_prefix=log_prefix,
    )


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

async def run_materials_agent(
    profile: LearnerProfile,
    modules: list[Module],
    concepts: list[Concept],
    store: ResourceStore,
    alignment_rows: list[AlignmentRow],
    *,
    log_prefix: str = "",
    verbose: bool = True,
) -> tuple[list[ModuleContent], PlaygroundManifest, dict[str, list]]:
    """
    Write a structured Markdown module and generate VFS files for every module.

    Returns (module_contents, playground_manifest, candidates_by_module_id).

    candidates_by_module_id maps each module id to the flat list of
    RetrievedResource objects (text + image) that were fetched for it.
    The orchestrator uses this to construct ProdTrace objects without
    needing to re-query the ResourceStore.
    """
    _prefix = f"{log_prefix}-materials_agent" if log_prefix else "materials_agent"
    concept_by_name = {c.name: c for c in concepts}
    row_by_concept = {r.concept: r for r in alignment_rows}
    all_vfs: list[VFSFile] = []
    module_contents: list[ModuleContent] = []
    candidates_by_module: dict[str, list] = {}

    def _resolve_concept(name: str) -> Concept | None:
        """Exact match first, then case-insensitive prefix (handles bilingual names)."""
        if name in concept_by_name:
            return concept_by_name[name]
        lower = name.lower()
        for c in concepts:
            if c.name.lower().startswith(lower) or lower.startswith(c.name.lower()):
                return c
        return None

    for module in sorted(modules, key=lambda m: m.sequence):
        concept = _resolve_concept(module.concept)
        if concept is None:
            if verbose:
                print(f"[materials_agent] Skipping {module.id}: concept '{module.concept}' not found.")
            continue

        alignment_row = row_by_concept.get(module.concept)

        # Fetch candidates once — used for writing, resource_urls, and trace capture
        text_candidates, image_candidates = _fetch_candidates(store, concept.name)
        candidates_by_module[module.id] = text_candidates + image_candidates

        # Step 1: generate VFS files for this module's exercises
        vfs_files = await _generate_module_vfs(profile, module, concept, alignment_row, _prefix)
        all_vfs.extend(vfs_files)

        # Step 2: write the module markdown (reranking happens inside)
        markdown = await _write_module(
            profile, module, concept,
            text_candidates, image_candidates,
            alignment_rows, vfs_files, _prefix,
        )
        ref_urls = [r.url for r in image_candidates]

        content = ModuleContent(
            module_id=module.id,
            markdown=_clean_markdown(markdown),
            resource_urls=ref_urls,
            vfs_files=vfs_files,
        )
        module_contents.append(content)

        if verbose:
            print(
                f"[materials_agent] {module.id}: {len(content.markdown):,} chars, "
                f"{len(vfs_files)} VFS files."
            )

    manifest = PlaygroundManifest(
        domain=profile.domain,
        course_topic=profile.course_topic,
        vfs_files=all_vfs,
        domain_agents=profile.domain_agents,
    )

    return module_contents, manifest, candidates_by_module


async def write_module_content(
    profile: LearnerProfile,
    module: Module,
    concept: Concept,
    resource_candidates: list,
    alignment_rows: list[AlignmentRow],
    *,
    log_prefix: str = "",
    verbose: bool = False,
) -> ModuleContent:
    """
    Write one module from pre-fetched resource candidates — no ResourceStore required.

    This is the pure entry point used by the eval harness. The caller supplies
    resource_candidates (a flat list of RetrievedResource objects, typically the
    top-12 from a prior Chroma search). Reranking, VFS generation, and module
    writing all run here and are cached by the eval runner.

    Production code should use run_materials_agent instead (which fetches candidates
    from the ResourceStore automatically).
    """
    _prefix = f"{log_prefix}-materials_agent" if log_prefix else "materials_agent"

    text_candidates = [r for r in resource_candidates if r.type != "image"]
    image_candidates = [r for r in resource_candidates if r.type == "image"]
    alignment_row = next((r for r in alignment_rows if r.concept == concept.name), None)

    vfs_files = await _generate_module_vfs(profile, module, concept, alignment_row, _prefix)
    markdown = await _write_module(
        profile, module, concept,
        text_candidates, image_candidates,
        alignment_rows, vfs_files, _prefix,
    )

    if verbose:
        print(f"[write_module_content] {module.id}: {len(markdown):,} chars, {len(vfs_files)} VFS files.")

    return ModuleContent(
        module_id=module.id,
        markdown=_clean_markdown(markdown),
        resource_urls=[r.url for r in image_candidates],
        vfs_files=vfs_files,
    )


