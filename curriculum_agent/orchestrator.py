"""
AI Trainer — Orchestrator

Conversational `> ` interface that replaces the fixed harness pipeline.
The orchestrator LLM has tools to launch sub-agents and steer the course
generation process interactively. Context accumulates and is never compressed.

Usage:
    python -m curriculum_agent.orchestrator --profile learner.json [--out ./output]

Slash commands:
    /full_run   — inject a planning prompt for a complete end-to-end run
    /status     — print a workspace summary and load it into context
    /help       — list commands and tools
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys
from pathlib import Path
from typing import Any  # noqa: F401 — retained for _IMPL_DISPATCH type hint

from dotenv import load_dotenv
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import StructuredTool, tool

from curriculum_agent.llm import chat_agentic, make_log_prefix
from curriculum_agent.agents.concept_agent import run_concept_agent
from curriculum_agent.agents.curriculum_agent import run_curriculum_agent
from curriculum_agent.agents.materials_agent import run_materials_agent
from curriculum_agent.agents.playground_agent import run_playground_agent
from curriculum_agent.agents.renderer_agent import render_all_modules
from curriculum_agent.agents.retrieval_agent import run_retrieval_agent
from curriculum_agent.agents.rewrite_agent import rewrite_module
from curriculum_agent.models import (
    AlignmentRow,
    Concept,
    CurriculumPlan,
    LearnerProfile,
    Module,
    ModuleContent,
)
from curriculum_agent.prompts import registry as prompt_registry
from curriculum_agent.resource_store import ResourceStore
from curriculum_agent.workspace_store import WorkspaceStore
import curriculum_agent.workspace_tools as wt
from traces import EvalCase, ProdTrace, save_trace

load_dotenv()

# ---------------------------------------------------------------------------
# Module-level workspace state — set once at startup
# ---------------------------------------------------------------------------

_profile: LearnerProfile | None = None
_ws: WorkspaceStore | None = None
_rs: ResourceStore | None = None
_out_base: Path = Path("./output")
_out_dir: Path | None = None   # resolved once per session, shared by all output tools


def _ctx() -> tuple[LearnerProfile, WorkspaceStore, ResourceStore]:
    assert _profile is not None and _ws is not None and _rs is not None
    return _profile, _ws, _rs


def _learner_slug() -> str:
    assert _profile is not None
    return re.sub(r"[^\w]", "_", _profile.name).strip("_").lower()


def _get_out_dir() -> Path:
    """Return (and cache) the session output directory, creating it on first call."""
    global _out_dir
    if _out_dir is None:
        assert _profile is not None
        _out_dir = _resolve_out_dir(_out_base, _profile.name)
        _out_dir.mkdir(parents=True, exist_ok=True)
    return _out_dir


def _resolve_out_dir(base: Path, learner_name: str) -> Path:
    """Return <base>_<learner>_<NNN>, auto-incrementing N to avoid collisions."""
    safe_name = re.sub(r"[^\w]", "_", learner_name).strip("_")
    parent = base.parent
    prefix = f"{base.name}_{safe_name}_"
    existing = [
        int(d.name[len(prefix):])
        for d in parent.iterdir()
        if parent.exists() and d.is_dir() and d.name.startswith(prefix) and d.name[len(prefix):].isdigit()
    ]
    return parent / f"{prefix}{max(existing, default=0) + 1:03d}"


# ---------------------------------------------------------------------------
# Prompts and skills
# ---------------------------------------------------------------------------

_SYSTEM = """\
You are the AI Trainer orchestrator — a conversational assistant for building
personalised AI courses. You manage a persistent workspace (JSON files per learner)
and a research resource store (chromadb).

Available tools handle all heavy lifting. Each returns a concise summary so the
conversation context stays clean.

Guidelines:
- Summarise the tool result in one or two sentences after.
- If a prerequisite stage is missing (e.g. no concepts yet), run it first.
- Ask clarifying questions when a request is ambiguous.
- Use data_agent for any read or write operation on workspace documents.
"""

# /full_run skill — injected as the user message verbatim
_SKILL_FULL_RUN = """\
Plan and execute a complete curriculum generation run. Follow these steps in order:

1. Call launch_concept_agent to generate the concept list from the learner profile.

2. Call launch_retrieval_agent to search for learning resources and domain documents
   tailored to those concepts (in the learner's native language). This MUST be in the learner's native language.

3. Call launch_curriculum_agent to generate the curriculum structure.
   Review what was generated before continuing.

4. Call launch_writer_agent with no arguments to write content for all modules.

5. Call criticise_and_rewrite_all to run quality checks and improve weak modules.

6. Call render_pdfs to produce the final PDF outputs.

7. Call make_playground to generate the deployable learner playground (can run
   in parallel with step 6 since both depend only on module content).

Think step by step. After each tool call, briefly note what was produced.
"""

_DATA_AGENT_SYSTEM = """\
You are a data access agent for an AI course workspace.
Use the provided tools to answer the user's query accurately.
- To show something: retrieve it and present it clearly.
- To modify something: call the right upsert/patch tool, then confirm.
Return a concise, well-formatted plain-text answer — no raw JSON blobs.
"""


# ---------------------------------------------------------------------------
# Orchestrator tool implementations (async, not decorated)
# ---------------------------------------------------------------------------

async def _impl_launch_concept(log_prefix: str = "") -> str:
    profile, ws, rs = _ctx()
    concepts = await run_concept_agent(profile, log_prefix=log_prefix)
    ws.replace_all(concepts)

    slug = _learner_slug()
    save_trace(ProdTrace(
        case=EvalCase(
            id=f"{slug}_concept",
            description=f"{profile.name} — concept list",
            input={"profile": profile.model_dump()},
            metadata={"provenance": "curriculum_agent.agents.concept_agent.run_concept_agent"},
        ),
        output={"concepts": [c.model_dump() for c in concepts], "concept_count": len(concepts)},
        registry_hash=prompt_registry.registry_hash(),
    ))

    names = ", ".join(c.name for c in concepts)
    return f"Identified {len(concepts)} concepts: {names}"


async def _impl_launch_retrieval(log_prefix: str = "") -> str:
    profile, ws, rs = _ctx()
    concepts = [c for _, c in ws.list_all(Concept)]
    if not concepts:
        return "No concepts in workspace. Run launch_concept_agent first."
    resources = await run_retrieval_agent(profile, concepts, rs, log_prefix=log_prefix)
    passed = [r for r in resources if r.passed]

    slug = _learner_slug()
    save_trace(ProdTrace(
        case=EvalCase(
            id=f"{slug}_retrieval",
            description=f"{profile.name} — retrieval",
            input={
                "profile": profile.model_dump(),
                "concepts": [c.model_dump() for c in concepts],
            },
            metadata={"provenance": "curriculum_agent.agents.retrieval_agent.run_retrieval_agent"},
        ),
        output={
            "resources": [r.model_dump() for r in resources],
            "total_fetched": len(resources),
            "total_passed": len(passed),
        },
        registry_hash=prompt_registry.registry_hash(),
    ))

    lines = [f"  [{r.type}] {r.one_liner or r.title}" for r in passed[:20]]
    return (
        f"Retrieved and gated {len(passed)}/{len(resources)} resources:\n"
        + ("\n".join(lines) if lines else "  (none passed the gate)")
    )


async def _impl_launch_curriculum(critique: str = "", log_prefix: str = "") -> str:
    profile, ws, rs = _ctx()
    concepts = [c for _, c in ws.list_all(Concept)]
    if not concepts:
        return "No concepts in workspace. Run launch_concept_agent first."
    plan, modules, rows = await run_curriculum_agent(
        profile, concepts, critique=critique or None, log_prefix=log_prefix
    )
    ws.upsert_singleton(plan)
    ws.replace_all(modules)
    ws.replace_all(rows)
    module_lines = "\n".join(
        f"  {m.id}: [{m.concept}] {m.title}"
        for m in sorted(modules, key=lambda m: m.sequence)
    )
    return (
        f"Plan: '{plan.title}'\n{plan.description}\n\n"
        f"Modules ({len(modules)}):\n{module_lines}\n"
        f"Alignment rows: {len(rows)}"
    )


async def _impl_launch_writer(module_ids: list[str] | None = None, log_prefix: str = "") -> str:
    profile, ws, rs = _ctx()
    all_modules = [m for _, m in ws.list_all(Module)]
    concepts = [c for _, c in ws.list_all(Concept)]
    alignment_rows = [r for _, r in ws.list_all(AlignmentRow)]
    if not all_modules:
        return "No modules in workspace. Run launch_curriculum_agent first."
    targets = [m for m in all_modules if m.id in module_ids] if module_ids else all_modules
    contents, manifest, candidates_by_module = await run_materials_agent(
        profile, targets, concepts, rs, alignment_rows, log_prefix=log_prefix
    )
    for mc in contents:
        ws.save(mc)
    ws.upsert_singleton(manifest)

    slug = _learner_slug()
    concept_by_name = {c.name: c for c in concepts}
    module_map = {m.id: m for m in targets}
    reg_hash = prompt_registry.registry_hash()
    for mc in contents:
        mod = module_map.get(mc.module_id)
        concept = concept_by_name.get(mod.concept) if mod else None
        if mod is None:
            print(f"  [trace] skipped {mc.module_id}: module not found in targets")
            continue
        if concept is None:
            print(f"  [trace] skipped {mc.module_id}: concept '{mod.concept}' not in concept_by_name — keys: {list(concept_by_name)[:5]}")
            continue
        candidates = candidates_by_module.get(mc.module_id, [])
        save_trace(ProdTrace(
            case=EvalCase(
                id=f"{slug}_{mc.module_id}",
                description=f"{profile.name} — {mc.module_id} ({concept.name})",
                input={
                    "profile": profile.model_dump(),
                    "module": mod.model_dump(),
                    "concept": concept.model_dump(),
                    "alignment_rows": [r.model_dump() for r in alignment_rows],
                    "resource_candidates": [r.model_dump() for r in candidates],
                },
                metadata={"provenance": "curriculum_agent.agents.materials_agent.write_module_content"},
            ),
            output={
                "module_id": mc.module_id,
                "markdown": mc.markdown,
                "resource_urls": mc.resource_urls,
                "vfs_files": [f.model_dump() for f in mc.vfs_files],
            },
            registry_hash=reg_hash,
        ))

    lines = [
        f"  {mc.module_id}: {len(mc.markdown):,} chars, {len(mc.vfs_files)} VFS files"
        for mc in contents
    ]
    return f"Wrote {len(contents)} modules:\n" + "\n".join(lines)


def _update_module_trace(slug: str, revised: ModuleContent, reg_hash: str) -> None:
    """Overwrite the output.markdown in an existing module trace after a rewrite."""
    from traces import load_trace
    try:
        trace = load_trace(f"{slug}_{revised.module_id}")
        updated = trace.model_copy(update={
            "output": {**trace.output, "markdown": revised.markdown},
            "registry_hash": reg_hash,
        })
        save_trace(updated)
    except FileNotFoundError:
        pass  # no prior trace to update (e.g. first run or trace was cleared)


async def _impl_criticise_all(log_prefix: str = "") -> str:
    profile, ws, rs = _ctx()
    slug = _learner_slug()
    concept_by_name = {c.name: c for _, c in ws.list_all(Concept)}
    module_map = {id_: m for id_, m in ws.list_all(Module)}
    contents = [mc for _, mc in ws.list_all(ModuleContent)]
    if not contents:
        return "No module content in workspace. Run launch_writer_agent first."

    alignment_rows = [r for _, r in ws.list_all(AlignmentRow)]
    results: list[str] = []
    for mc in contents:
        mod = module_map.get(mc.module_id)
        mod_concept = concept_by_name.get(mod.concept) if mod else None
        if mod is None or mod_concept is None:
            results.append(f"  {mc.module_id}: skipped (concept not found)")
            continue
        try:
            revised = await rewrite_module(
                profile, mod, mod_concept, mc,
                alignment_rows=alignment_rows,
                log_prefix=log_prefix,
            )
            ws.save(revised)
            _update_module_trace(slug, revised, prompt_registry.registry_hash())
            results.append(
                f"  {mc.module_id}: rewritten "
                f"({len(mc.markdown):,} → {len(revised.markdown):,} chars)"
            )
        except Exception as exc:
            results.append(f"  {mc.module_id}: rewrite failed — {exc}")

    return "\n".join(results)


async def _impl_criticise(module_id: str, log_prefix: str = "") -> str:
    profile, ws, rs = _ctx()
    mc = ws.get(ModuleContent, module_id)
    if mc is None:
        return f"No content found for {module_id}."
    mod = ws.get(Module, module_id)
    concept_by_name = {c.name: c for _, c in ws.list_all(Concept)}
    alignment_rows = [r for _, r in ws.list_all(AlignmentRow)]
    mod_concept = concept_by_name.get(mod.concept) if mod else None
    if mod is None or mod_concept is None:
        return f"{module_id}: concept not found in workspace."
    try:
        revised = await rewrite_module(
            profile, mod, mod_concept, mc,
            alignment_rows=alignment_rows,
            log_prefix=log_prefix,
        )
        ws.save(revised)
        _update_module_trace(_learner_slug(), revised, prompt_registry.registry_hash())
        return (
            f"{module_id}: rewritten.\n"
            f"Length: {len(mc.markdown):,} → {len(revised.markdown):,} chars"
        )
    except Exception as exc:
        return f"{module_id}: rewrite failed — {exc}"


async def _impl_render(log_prefix: str = "") -> str:  # noqa: ARG001
    profile, ws, rs = _ctx()
    contents = ws.list_all(ModuleContent)
    if not contents:
        return "No module content to render. Run launch_writer_agent first."
    out_dir = _get_out_dir()
    md_dir = out_dir / "markdown"
    md_dir.mkdir(parents=True, exist_ok=True)
    markdowns = {}
    for id_, mc in contents:
        (md_dir / f"{id_}.md").write_text(mc.markdown, encoding="utf-8")
        markdowns[id_] = mc.markdown
    await render_all_modules(markdowns, out_dir / "pdfs")
    return f"Rendered {len(markdowns)} PDFs → {out_dir.resolve()}"


async def _impl_make_playground(log_prefix: str = "") -> str:
    profile, ws, rs = _ctx()
    out_dir = _get_out_dir()
    result = await run_playground_agent(profile, ws, out_dir, log_prefix=log_prefix)
    lines = [
        f"Playground generated → {result['playground_dir']}",
        f"  Tools: {result['tool_specs']}",
        f"  Unassigned VFS files: {result['unassigned_files']}",
    ]
    if result["warnings"]:
        lines.append(f"  Warnings ({len(result['warnings'])}):")
        lines.extend(f"    · {w}" for w in result["warnings"])
    if result["tsc_ok"] is True:
        lines.append("  TypeScript: OK")
    elif result["tsc_ok"] is False:
        lines.append(f"  TypeScript errors:\n    {result['tsc_output'][:300]}")
    else:
        lines.append("  TypeScript: skipped (npm install first)")
    return "\n".join(lines)


async def _impl_data_agent(query: str, log_prefix: str = "") -> str:
    """Separate mini-LLM session with all workspace CRUD tools."""
    _prefix = f"{log_prefix}-data_agent" if log_prefix else "data_agent"
    history: list = [
        SystemMessage(content=_DATA_AGENT_SYSTEM),
        HumanMessage(content=query),
    ]
    for _ in range(12):
        response = await chat_agentic(
            history,
            tools=_DATA_TOOLS,
            log_prefix=_prefix,
        )
        history.append(response)
        if not response.tool_calls:
            return response.content or "(empty response)"
        for tc in response.tool_calls:
            tool_obj = _DATA_TOOLS_MAP.get(tc["name"])
            if tool_obj is None:
                result = f"Unknown tool: {tc['name']}"
            else:
                try:
                    raw = tool_obj.invoke(tc["args"])
                    result = json.dumps(raw, default=str, ensure_ascii=False, indent=2)
                except Exception as exc:
                    result = f"Error: {exc}"
            history.append(ToolMessage(content=result, tool_call_id=tc["id"]))
    return "Data agent reached iteration limit without a final answer."


# ---------------------------------------------------------------------------
# Langchain @tool declarations — schemas for bind_tools; execution is manual
# ---------------------------------------------------------------------------

@tool
async def launch_concept_agent() -> str:
    """
    Generate the learning concept list from the learner profile.
    No prior retrieval needed — concepts are derived from the course topic and
    learner background. Run this FIRST, before launch_retrieval_agent.
    Saves concepts to the workspace.
    """
    return await _impl_launch_concept()


@tool
async def launch_retrieval_agent() -> str:
    """
    Search for learning resources tailored to the concept list.
    Runs two passes per concept in the learner's native language:
      A) Tutorial/explanation pages (Tavily) + lecture videos (YouTube)
      B) Authentic domain documents (Tavily) for VFS/exercise grounding
    Requires concepts in the workspace — run launch_concept_agent first.
    Returns a summary of resources that passed the quality gate.
    """
    return await _impl_launch_retrieval()


@tool
async def launch_curriculum_agent(critique: str = "") -> str:
    """
    Generate (or revise) the curriculum structure and constructive alignment table.
    critique: optional feedback from a previous quality check (leave empty for a fresh run).
    Returns the plan title, module list, alignment row count, and material count.
    Requires concepts in the workspace.
    """
    return await _impl_launch_curriculum(critique)


@tool
async def launch_writer_agent(module_ids: list[str] = []) -> str:  # noqa: B006
    """
    Write Markdown content for course modules using gathered research resources.
    module_ids: specific modules to write, e.g. ["module_02", "module_05"].
                Omit (or pass an empty list) to write ALL modules.
    Returns character counts per module. Saves content to the workspace.
    """
    return await _impl_launch_writer(module_ids or None)


@tool
async def criticise_and_rewrite_all() -> str:
    """
    Run pedagogical quality checks on every written module and rewrite those that fail.
    Also runs a full-set coherence check across all modules.
    Returns a per-module verdict summary. Requires written module content.
    """
    return await _impl_criticise_all()


@tool
async def criticise_and_rewrite(module_id: str) -> str:
    """
    Run a quality check on a single module and rewrite it if it fails.
    module_id: the target module (e.g. "module_03").
    Returns: passed/rewritten with a short critique summary.
    """
    return await _impl_criticise(module_id)


@tool
async def render_pdfs() -> str:
    """
    Render all modules written in markdown to PDF.
    Creates a new auto-numbered output directory.
    Returns the output path. Requires written module content in the workspace.
    """
    return await _impl_render()


@tool
async def make_playground() -> str:
    """
    Generate a deployable learner playground in the output directory.
    Reads the PlaygroundManifest from the workspace, clusters VFS files to domain
    agents, generates TypeScript tool files and agent definitions, and copies the
    shared playground template into output_<learner>_<NNN>/playground/.
    Run this after launch_writer_agent (which produces the PlaygroundManifest).
    Returns the playground path, tool count, and any validation warnings.
    """
    return await _impl_make_playground()


@tool
async def data_agent(query: str) -> str:
    """
    Answer a plain-language question about the workspace or modify workspace data.
    Can read and update concepts, modules, alignment rows, materials, module content,
    and research resources. Uses a separate LLM session to keep the main context clean.
    Examples:
      "show me module 4"
      "list all concepts with bloom level apply or above"
      "update the title of module_02 to Applied Machine Learning"
    """
    return await _impl_data_agent(query)


_ORCHESTRATOR_TOOLS = [
    launch_concept_agent,
    launch_retrieval_agent,
    launch_curriculum_agent,
    launch_writer_agent,
    criticise_and_rewrite_all,
    criticise_and_rewrite,
    render_pdfs,
    make_playground,
    data_agent,
]

# Manual dispatch: tool name → async implementation
_IMPL_DISPATCH: dict[str, Any] = {
    "launch_concept_agent": _impl_launch_concept,
    "launch_retrieval_agent": _impl_launch_retrieval,
    "launch_curriculum_agent": _impl_launch_curriculum,
    "launch_writer_agent": _impl_launch_writer,
    "criticise_and_rewrite_all": _impl_criticise_all,
    "criticise_and_rewrite": _impl_criticise,
    "render_pdfs": _impl_render,
    "make_playground": _impl_make_playground,
    "data_agent": _impl_data_agent,
}


# ---------------------------------------------------------------------------
# Data agent tools — all workspace_tools functions as StructuredTools
# ---------------------------------------------------------------------------

_DATA_TOOL_FNS = [
    wt.get_workspace_status,
    wt.get_learner_profile,
    wt.get_curriculum_plan,
    wt.upsert_curriculum_plan,
    wt.list_concepts,       wt.get_concept,       wt.upsert_concept,       wt.patch_concept,       wt.delete_concept,
    wt.list_modules,        wt.get_module,         wt.upsert_module,        wt.patch_module,        wt.delete_module,
    wt.list_alignment_rows, wt.get_alignment_row,  wt.upsert_alignment_row, wt.patch_alignment_row, wt.delete_alignment_row,
    wt.list_module_contents, wt.get_module_content, wt.update_module_content, wt.delete_module_content,
    wt.list_resources,      wt.get_resource,       wt.search_resources,    wt.delete_resource,
]
_DATA_TOOLS = [StructuredTool.from_function(fn) for fn in _DATA_TOOL_FNS]
_DATA_TOOLS_MAP = {t.name: t for t in _DATA_TOOLS}


# ---------------------------------------------------------------------------
# Slash commands
# ---------------------------------------------------------------------------

def _build_status() -> str:
    assert _ws is not None and _rs is not None
    lines: list[str] = []

    profile_obj = _ws.get_singleton(LearnerProfile)
    if profile_obj:
        lines.append(f"Learner: {profile_obj.name}  |  {profile_obj.domain} / {profile_obj.course_topic}")

    plan = _ws.get_singleton(CurriculumPlan)
    if plan:
        lines.append(f"Plan:    {plan.title}")

    concepts = _ws.list_all(Concept)
    lines.append(
        f"\nConcepts ({len(concepts)}): "
        + (", ".join(c.name for _, c in concepts) if concepts else "none")
    )

    rc = _rs.count()
    lines.append(
        f"\nResearch ({rc} total: "
        f"{_rs.count('page')} pages, {_rs.count('image')} images, {_rs.count('video')} videos)"
    )
    for _, r in (_rs.list_all("page")[:5] + _rs.list_all("video")[:3]):
        lines.append(f"  [{r.type}] {r.one_liner or r.title}")
    if rc > 8:
        lines.append(f"  … +{rc - 8} more")

    modules = _ws.list_all(Module)
    written = {id_ for id_, _ in _ws.list_all(ModuleContent)}
    lines.append(f"\nModules ({len(modules)}) | {len(written)} written:")
    if modules:
        for id_, m in sorted(modules, key=lambda x: x[1].sequence):
            mark = "✓" if id_ in written else "·"
            lines.append(f"  {mark} {id_}: {m.title}")
    else:
        lines.append("  (none)")

    return "\n".join(lines)


def _print_help() -> None:
    print("""
Slash commands:
  /full_run   — inject a full-run planning prompt
  /status     — print workspace summary and load it into context
  /help       — show this message

Orchestrator tools (called automatically):
  launch_concept_agent()                — concept list from learner profile
  launch_retrieval_agent()              — concept-driven web + YouTube search
  launch_curriculum_agent(critique?)    — curriculum structure + alignment table
  launch_writer_agent(module_ids?)      — write module Markdown content
  criticise_and_rewrite_all()           — quality check + rewrite all modules
  criticise_and_rewrite(module_id)      — quality check + rewrite one module
  render_pdfs()                         — generate PDF outputs
  make_playground()                     — generate deployable learner playground
  data_agent(query)                     — read / modify workspace data
""")


def _handle_slash(raw: str) -> str | None:
    """Return the user message to inject, or None to skip the LLM turn."""
    cmd = raw.split()[0].lower()
    if cmd == "/help":
        _print_help()
        return None
    if cmd == "/status":
        summary = _build_status()
        print(f"\n{summary}\n")
        return f"[WORKSPACE STATUS — loaded into context]\n{summary}"
    if cmd == "/full_run":
        prompt = _SKILL_FULL_RUN
        _, _, rest = raw.partition(' ')
        rest = rest.strip()
        if rest:
            prompt = prompt + "\nAdditional user instructions: " + rest
        return prompt
    print(f"Unknown command '{cmd}'. Type /help.")
    return None


# ---------------------------------------------------------------------------
# Main loop
# ---------------------------------------------------------------------------

async def _agent_loop(history: list, log_prefix: str) -> None:
    """
    Agentic tool loop: call the LLM, execute any tool calls, feed results back,
    repeat until the LLM returns a plain text response with no tool calls.
    """
    _orch_prefix = f"{log_prefix}-orchestrator" if log_prefix else "orchestrator"
    empty_streak = 0  # consecutive empty non-tool responses
    for _step in range(30):  # hard cap — prevents runaway loops
        response = await chat_agentic(
            history,
            tools=_ORCHESTRATOR_TOOLS,
            log_prefix=_orch_prefix,
        )
        history.append(response)

        has_tools = bool(response.tool_calls)

        result = response.content or ""
        if isinstance(result, list):
            result = result[0]["text"]
        content = str(result).strip()

        if not has_tools:
            if content:
                empty_streak = 0
                print(f"\n{content}\n")
                return
            # Empty response — nudge the LLM once before giving up
            empty_streak += 1
            if empty_streak >= 2:
                print("\n[LLM returned two consecutive empty responses — stopping.]\n")
                return
            history.append(HumanMessage(content="Please summarise what was just done and what the next step is."))
            continue

        # Print any inline commentary the LLM included alongside its tool calls
        if content:
            print(f"\n{content}")

        for tc in response.tool_calls:
            args_preview = json.dumps(tc["args"], ensure_ascii=False)
            args_preview = args_preview[:180] + ("…" if len(args_preview) > 80 else "")
            print(f"  ⟳  {tc['name']}({args_preview})")

            impl = _IMPL_DISPATCH.get(tc["name"])
            if impl is None:
                result = f"Unknown tool: {tc['name']}"
                print(f"  ✗  {result}")
            else:
                try:
                    result = await impl(**tc["args"], log_prefix=log_prefix)
                    indented = "\n".join(f"     {line}" for line in str(result).splitlines())
                    print(f"  ✓\n{indented}")
                except Exception as exc:
                    result = f"Tool error: {exc}"
                    print(f"  ✗  {result}")

            history.append(ToolMessage(content=str(result), tool_call_id=tc["id"]))

    print("\n[Agent loop reached step limit — stopping.]\n")


async def _run(profile: LearnerProfile, out_dir_base: Path) -> None:
    global _profile, _ws, _rs, _out_base, _out_dir
    _profile = profile
    _ws = WorkspaceStore(profile.name)
    _rs = ResourceStore(profile.name)
    _out_base = out_dir_base
    _out_dir = None  # reset so a new directory is allocated for this session
    wt.init_tools(profile.name)

    history: list = [SystemMessage(content=_SYSTEM)]

    # Greet with current workspace status so the LLM knows what already exists
    status_dict = _ws.status()
    status_dict["resources"] = _rs.count()
    history.append(
        HumanMessage(
            content=(
                f"Learner loaded: {profile.name}, {profile.background}, "
                f"{profile.domain} / {profile.course_topic}. "
                f"Workspace: {json.dumps(status_dict, ensure_ascii=False)}"
            )
        )
    )
    greeting = await chat_agentic(
        history,
        tools=_ORCHESTRATOR_TOOLS,
        log_prefix=f"{make_log_prefix(0)}-orchestrator",
    )
    history.append(greeting)
    result = greeting.content or ""
    if isinstance(result, list):
        result = result[0]["text"]
    content = str(result).strip()
    print(f"\n{greeting.content}\n")
    print("Type /help for commands. Ctrl+C to exit.\n")

    user_input_number = 0

    while True:
        try:
            raw = input("> ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nExiting.")
            break
        if not raw:
            continue

        if raw.startswith("/"):
            msg = _handle_slash(raw)
            if msg is None:
                continue
        else:
            msg = raw

        user_input_number += 1
        history.append(HumanMessage(content=msg))

        # keep calling until no more tool calls
        try:
            await _agent_loop(history, make_log_prefix(user_input_number))
        except Exception as exc:
            print(f"\n[orchestrator error] {exc}\n")


def main() -> None:
    parser = argparse.ArgumentParser(description="AI Trainer — Orchestrator")
    parser.add_argument("--profile", required=True, help="Path to learner.json")
    parser.add_argument("--out", default="./output", help="Output base directory")
    args = parser.parse_args()

    profile_path = Path(args.profile)
    if not profile_path.exists():
        print(f"Error: profile not found: {profile_path}")
        sys.exit(1)

    profile = LearnerProfile.model_validate_json(profile_path.read_text(encoding="utf-8"))
    asyncio.run(_run(profile, Path(args.out)))


if __name__ == "__main__":
    main()
