"""
Materials agent — phase 4.

For each Module in a CurriculumPlan, queries the research store for
relevant resources and uses an LLM to write a complete Markdown study
document in the learner's language(s).

Also generates the playground manifest data (VFS fake files).
"""

from __future__ import annotations

import json

from curriculum_agent.llm import chat, chat_structured
from curriculum_agent.models import VFSFilesResponse

from curriculum_agent.models import (
    Concept,
    CurriculumPlan,
    LearnerProfile,
    Module,
    ModuleContent,
    PlaygroundManifest,
    VFSFile,
)
from curriculum_agent.research_store import ResearchStore


_SYSTEM = """\
You are an expert educational content writer.
Write a complete, rich study module in Markdown.
Follow the language instructions precisely.
Include:
  - A motivating introduction anchored in the learner's professional domain
  - Concept explanations with analogies from the learner's background
  - Relevant resource links (YouTube videos, web pages) — use real URLs from the research
  - Exercises and reflection questions
  - A summary table of key terms
Do NOT add any preamble or commentary outside the Markdown document.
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


async def _write_module(
    profile: LearnerProfile,
    module: Module,
    module_concepts: list[Concept],
    store: ResearchStore,
) -> ModuleContent:
    # Retrieve relevant research for this module's concepts
    snippets: list[str] = []
    urls_seen: set[str] = set()
    ref_urls: list[str] = []

    for concept_name in module.concepts:
        results = store.query(f"{concept_name} {profile.domain}", top_k=3)
        for r in results:
            if r["url"] not in urls_seen:
                urls_seen.add(r["url"])
                snippets.append(
                    f"[{r['source_type']}] {r['title']}\n{r['url']}\n{r['content'][:600]}"
                )
                ref_urls.append(r["url"])

    research_block = "\n\n---\n\n".join(snippets[:12])

    concept_list = "\n".join(
        f"- {c.name} ({c.bloom_level}): {c.description}" for c in module_concepts
    )

    user_prompt = (
        f"LANGUAGE INSTRUCTIONS: {profile.language_prompt}\n\n"
        f"Learner: {profile.name}\n"
        f"Background: {profile.background}\n"
        f"Domain: {profile.domain}\n\n"
        f"Module {module.sequence}: {module.title}\n"
        f"Module description: {module.description}\n\n"
        f"Concepts to teach:\n{concept_list}\n\n"
        f"Research material (use these URLs and content as your sources):\n{research_block}\n\n"
        f"Write the complete study module Markdown now."
    )

    markdown = await chat(
        [
            {"role": "system", "content": _SYSTEM},
            {"role": "user", "content": user_prompt},
        ],
        temperature=0.4,
        max_tokens=6000,
    )

    return ModuleContent(
        module_id=module.id,
        markdown=markdown,
        resource_urls=ref_urls,
    )


async def rewrite_module(
    profile: LearnerProfile,
    module: Module,
    module_concepts: list[Concept],
    previous_content: ModuleContent,
    critique: str,
    suggestions: list[str],
    store: ResearchStore,
) -> ModuleContent:
    """
    Rewrite a module that failed the judge gate.
    Passes the previous Markdown and the full critique so the LLM can make
    targeted improvements rather than starting from scratch.
    """
    concept_list = "\n".join(
        f"- {c.name} ({c.bloom_level}): {c.description}" for c in module_concepts
    )

    suggestions_block = "\n".join(f"  • {s}" for s in suggestions) if suggestions else "  (see critique above)"

    # Fetch fresh research snippets so the rewriter has sources to cite
    snippets: list[str] = []
    urls_seen: set[str] = set(previous_content.resource_urls)
    ref_urls: list[str] = list(previous_content.resource_urls)

    for concept_name in module.concepts:
        results = store.query(f"{concept_name} {profile.domain}", top_k=3)
        for r in results:
            if r["url"] not in urls_seen:
                urls_seen.add(r["url"])
                snippets.append(
                    f"[{r['source_type']}] {r['title']}\n{r['url']}\n{r['content'][:600]}"
                )
                ref_urls.append(r["url"])

    research_block = "\n\n---\n\n".join(snippets[:8])

    user_prompt = (
        f"LANGUAGE INSTRUCTIONS: {profile.language_prompt}\n\n"
        f"Learner: {profile.name}\n"
        f"Background: {profile.background}\n"
        f"Domain: {profile.domain}\n\n"
        f"Module {module.sequence}: {module.title}\n"
        f"Module description: {module.description}\n\n"
        f"Concepts to teach:\n{concept_list}\n\n"
        f"=== REVIEWER CRITIQUE ===\n{critique}\n\n"
        f"=== SUGGESTED IMPROVEMENTS ===\n{suggestions_block}\n\n"
        f"=== PREVIOUS MODULE (rewrite this, addressing the critique) ===\n"
        f"{previous_content.markdown}\n\n"
        f"=== ADDITIONAL RESEARCH (use where helpful) ===\n{research_block}\n\n"
        f"Rewrite the full module Markdown now, implementing relevant improvements."
    )

    markdown = await chat(
        [
            {"role": "system", "content": _REWRITE_SYSTEM},
            {"role": "user", "content": user_prompt},
        ],
        temperature=0.4,
        max_tokens=6000,
    )

    return ModuleContent(
        module_id=module.id,
        markdown=markdown,
        resource_urls=ref_urls,
    )


async def _generate_vfs_files(
    profile: LearnerProfile,
    plan: CurriculumPlan,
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

    response = await chat_structured(
        [
            {"role": "system", "content": _VFS_SYSTEM},
            {"role": "user", "content": user_prompt},
        ],
        VFSFilesResponse,
        temperature=0.5,
        max_tokens=4000,
    )
    return response.files


async def run_materials_agent(
    profile: LearnerProfile,
    plan: CurriculumPlan,
    concepts: list[Concept],
    store: ResearchStore,
    *,
    verbose: bool = True,
) -> tuple[list[ModuleContent], PlaygroundManifest]:
    """
    Write Markdown content for every module and generate playground VFS files.
    Returns (module_contents, playground_manifest).
    """
    concept_by_name = {c.name: c for c in concepts}

    module_contents: list[ModuleContent] = []
    for module in sorted(plan.modules, key=lambda m: m.sequence):
        module_concepts = [concept_by_name[n] for n in module.concepts if n in concept_by_name]
        content = await _write_module(profile, module, module_concepts, store)
        module_contents.append(content)
        if verbose:
            print(f"[materials_agent] Wrote module {module.id}: {len(content.markdown)} chars")

    vfs_files = await _generate_vfs_files(profile, plan)
    if verbose:
        print(f"[materials_agent] Generated {len(vfs_files)} VFS files.")

    manifest = PlaygroundManifest(
        domain=profile.domain,
        course_topic=profile.course_topic,
        vfs_files=vfs_files,
        domain_agents=profile.domain_agents,
    )

    return module_contents, manifest
