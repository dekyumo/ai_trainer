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
import sys
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import StructuredTool, tool
from langchain_google_genai import ChatGoogleGenerativeAI

from curriculum_agent.agents.concept_agent import run_concept_agent
from curriculum_agent.agents.curriculum_agent import run_curriculum_agent
from curriculum_agent.agents.judge_agent import judge_coherence, judge_module
from curriculum_agent.agents.materials_agent import run_materials_agent, rewrite_module
from curriculum_agent.agents.renderer_agent import render_all_modules
from curriculum_agent.agents.retrieval_agent import run_retrieval_agent
from curriculum_agent.harness import _resolve_out_dir
from curriculum_agent.models import (
    Concept,
    CurriculumPlan,
    LearnerProfile,
    Module,
    ModuleContent,
)
from curriculum_agent.resource_store import ResourceStore
from curriculum_agent.workspace_store import WorkspaceStore
import curriculum_agent.workspace_tools as wt

load_dotenv()

# ---------------------------------------------------------------------------
# Module-level workspace state — set once at startup
# ---------------------------------------------------------------------------

_profile: LearnerProfile | None = None
_ws: WorkspaceStore | None = None
_rs: ResourceStore | None = None
_out_base: Path = Path("./output")


def _ctx() -> tuple[LearnerProfile, WorkspaceStore, ResourceStore]:
    assert _profile is not None and _ws is not None and _rs is not None
    return _profile, _ws, _rs


# ---------------------------------------------------------------------------
# LLM factory
# ---------------------------------------------------------------------------

def _make_llm() -> ChatGoogleGenerativeAI:
    return ChatGoogleGenerativeAI(
        model=os.environ.get("GEMINI_MODEL", "gemini-2.0-flash"),
        google_api_key=os.environ.get("GOOGLE_API_KEY"),
        temperature=0.2,
    )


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
- State what you are about to do in one sentence before calling a tool.
- Summarise the tool result in one or two sentences after.
- If a prerequisite stage is missing (e.g. no concepts yet), run it first.
- Ask clarifying questions when a request is ambiguous.
- Use data_agent for any read or write operation on workspace documents.
"""

# /full_run skill — injected as the user message verbatim
_SKILL_FULL_RUN = """\
Plan and execute a complete curriculum generation run. Follow these steps in order:

1. Choose 3–5 specific search query sets based on the learner's topic and domain.
   Call launch_retrieval_agent once per set of related queries.

2. Call launch_concept_agent to extract the concept list from gathered research.

3. Call launch_curriculum_agent to generate the curriculum structure.
   Review what was generated before continuing.

4. Call launch_writer_agent with no arguments to write content for all modules.

5. Call criticise_and_rewrite_all to run quality checks and improve weak modules.

6. Call render_pdfs to produce the final PDF outputs.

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

async def _impl_launch_retrieval(search_terms: list[str]) -> str:
    profile, ws, rs = _ctx()
    resources = await run_retrieval_agent(profile, rs, custom_queries=search_terms)
    passed = [r for r in resources if r.passed]
    lines = [f"  [{r.type}] {r.one_liner or r.title}" for r in passed[:20]]
    return (
        f"Retrieved and gated {len(passed)}/{len(resources)} resources:\n"
        + ("\n".join(lines) if lines else "  (none passed the gate)")
    )


async def _impl_launch_concept() -> str:
    profile, ws, rs = _ctx()
    concepts = await run_concept_agent(profile, rs)
    ws.replace_all(concepts)
    names = ", ".join(c.name for c in concepts)
    return f"Identified {len(concepts)} concepts: {names}"


async def _impl_launch_curriculum(critique: str = "") -> str:
    profile, ws, rs = _ctx()
    concepts = [c for _, c in ws.list_all(Concept)]
    if not concepts:
        return "No concepts in workspace. Run launch_concept_agent first."
    plan, modules, rows, materials = await run_curriculum_agent(
        profile, concepts, critique=critique or None
    )
    ws.upsert_singleton(plan)
    ws.replace_all(modules)
    ws.replace_all(rows)
    ws.replace_all(materials)
    module_lines = "\n".join(
        f"  {m.id}: {m.title}" for m in sorted(modules, key=lambda m: m.sequence)
    )
    return (
        f"Plan: '{plan.title}'\n{plan.description}\n\n"
        f"Modules ({len(modules)}):\n{module_lines}\n"
        f"Alignment rows: {len(rows)} | Materials: {len(materials)}"
    )


async def _impl_launch_writer(module_ids: list[str] | None = None) -> str:
    profile, ws, rs = _ctx()
    all_modules = [m for _, m in ws.list_all(Module)]
    concepts = [c for _, c in ws.list_all(Concept)]
    if not all_modules:
        return "No modules in workspace. Run launch_curriculum_agent first."
    targets = [m for m in all_modules if m.id in module_ids] if module_ids else all_modules
    contents, manifest = await run_materials_agent(profile, targets, concepts, rs)
    for mc in contents:
        ws.save(mc)
    ws.upsert_singleton(manifest)
    lines = [f"  {mc.module_id}: {len(mc.markdown):,} chars" for mc in contents]
    return f"Wrote {len(contents)} modules:\n" + "\n".join(lines)


async def _impl_criticise_all() -> str:
    profile, ws, rs = _ctx()
    concept_by_name = {c.name: c for _, c in ws.list_all(Concept)}
    module_map = {id_: m for id_, m in ws.list_all(Module)}
    contents = [mc for _, mc in ws.list_all(ModuleContent)]
    if not contents:
        return "No module content in workspace. Run launch_writer_agent first."

    results: list[str] = []
    for mc in contents:
        mod = module_map.get(mc.module_id)
        mod_concepts = [concept_by_name[n] for n in (mod.concepts if mod else []) if n in concept_by_name]
        try:
            verdict = await judge_module(profile, mc, mod_concepts)
            if verdict.passed:
                results.append(f"  {mc.module_id}: passed (score {verdict.score:.2f})")
            else:
                revised = await rewrite_module(
                    profile, mod, mod_concepts, mc,
                    verdict.overall_critique, verdict.suggestions, rs,
                )
                ws.save(revised)
                results.append(f"  {mc.module_id}: rewritten (was {verdict.score:.2f})")
        except Exception as exc:
            results.append(f"  {mc.module_id}: judge unavailable — {exc}")

    try:
        all_contents = [mc for _, mc in ws.list_all(ModuleContent)]
        cv = await judge_coherence(profile, all_contents)
        results.append(
            f"Coherence: {'passed' if cv.passed else 'failed — ' + cv.overall_critique[:120]}"
        )
    except Exception as exc:
        results.append(f"Coherence judge unavailable: {exc}")

    return "\n".join(results)


async def _impl_criticise(module_id: str) -> str:
    profile, ws, rs = _ctx()
    mc = ws.get(ModuleContent, module_id)
    if mc is None:
        return f"No content found for {module_id}."
    mod = ws.get(Module, module_id)
    concept_by_name = {c.name: c for _, c in ws.list_all(Concept)}
    mod_concepts = [concept_by_name[n] for n in (mod.concepts if mod else []) if n in concept_by_name]
    try:
        verdict = await judge_module(profile, mc, mod_concepts)
        if verdict.passed:
            return f"{module_id}: passed (score {verdict.score:.2f}) — no rewrite needed."
        revised = await rewrite_module(
            profile, mod, mod_concepts, mc,
            verdict.overall_critique, verdict.suggestions, rs,
        )
        ws.save(revised)
        return (
            f"{module_id}: rewritten.\n"
            f"Critique: {verdict.overall_critique[:200]}\n"
            f"New length: {len(revised.markdown):,} chars"
        )
    except Exception as exc:
        return f"{module_id}: judge unavailable — {exc}"


async def _impl_render() -> str:
    profile, ws, rs = _ctx()
    contents = ws.list_all(ModuleContent)
    if not contents:
        return "No module content to render. Run launch_writer_agent first."
    out_dir = _resolve_out_dir(_out_base, profile.name)
    md_dir = out_dir / "markdown"
    md_dir.mkdir(parents=True, exist_ok=True)
    markdowns = {}
    for id_, mc in contents:
        (md_dir / f"{id_}.md").write_text(mc.markdown, encoding="utf-8")
        markdowns[id_] = mc.markdown
    await render_all_modules(markdowns, out_dir / "pdfs")
    return f"Rendered {len(markdowns)} PDFs → {out_dir.resolve()}"


async def _impl_data_agent(query: str) -> str:
    """Separate mini-LLM session with all workspace CRUD tools."""
    llm = _make_llm().bind_tools(_DATA_TOOLS)
    history: list = [
        SystemMessage(content=_DATA_AGENT_SYSTEM),
        HumanMessage(content=query),
    ]
    for _ in range(12):
        response = await llm.ainvoke(history)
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
async def launch_retrieval_agent(search_terms: list[str]) -> str:
    """
    Search the web, YouTube, and image sources for educational resources.
    Each term in search_terms becomes a separate Tavily query.
    Returns a summary of resources that passed the quality gate.
    Run this before launch_concept_agent to populate the research base.
    """
    return await _impl_launch_retrieval(search_terms)


@tool
async def launch_concept_agent() -> str:
    """
    Extract learning concepts from the gathered research resources.
    Queries the resource store semantically and returns Bloom-tagged concepts.
    Run after launch_retrieval_agent. Saves concepts to the workspace.
    """
    return await _impl_launch_concept()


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
    Render all written modules to PDF using Playwright + paged.js.
    Creates a new auto-numbered output directory (e.g. output_Narin_001/).
    Returns the output path. Requires written module content in the workspace.
    """
    return await _impl_render()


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
    launch_retrieval_agent,
    launch_concept_agent,
    launch_curriculum_agent,
    launch_writer_agent,
    criticise_and_rewrite_all,
    criticise_and_rewrite,
    render_pdfs,
    data_agent,
]

# Manual dispatch: tool name → async implementation
_IMPL_DISPATCH: dict[str, Any] = {
    "launch_retrieval_agent": _impl_launch_retrieval,
    "launch_concept_agent": _impl_launch_concept,
    "launch_curriculum_agent": _impl_launch_curriculum,
    "launch_writer_agent": _impl_launch_writer,
    "criticise_and_rewrite_all": _impl_criticise_all,
    "criticise_and_rewrite": _impl_criticise,
    "render_pdfs": _impl_render,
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
    wt.list_materials,      wt.get_material,       wt.upsert_material,      wt.delete_material,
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
  launch_retrieval_agent(search_terms)  — web + YouTube + image search
  launch_concept_agent()                — concept extraction from research
  launch_curriculum_agent(critique?)    — curriculum structure + alignment table
  launch_writer_agent(module_ids?)      — write module Markdown content
  criticise_and_rewrite_all()           — quality check + rewrite all modules
  criticise_and_rewrite(module_id)      — quality check + rewrite one module
  render_pdfs()                         — generate PDF outputs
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
        return _SKILL_FULL_RUN
    print(f"Unknown command '{cmd}'. Type /help.")
    return None


# ---------------------------------------------------------------------------
# Main loop
# ---------------------------------------------------------------------------

async def _agent_loop(llm: Any, history: list) -> None:
    """
    Agentic tool loop: call the LLM, execute any tool calls, feed results back,
    repeat until the LLM returns a plain text response with no tool calls.
    """
    empty_streak = 0  # consecutive empty non-tool responses
    for _step in range(30):  # hard cap — prevents runaway loops
        response = await llm.ainvoke(history)
        history.append(response)

        has_tools = bool(response.tool_calls)
        content = (response.content or "").strip()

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
            args_preview = args_preview[:80] + ("…" if len(args_preview) > 80 else "")
            print(f"  ⟳  {tc['name']}({args_preview})")

            impl = _IMPL_DISPATCH.get(tc["name"])
            if impl is None:
                result = f"Unknown tool: {tc['name']}"
                print(f"  ✗  {result}")
            else:
                try:
                    result = await impl(**tc["args"])
                    indented = "\n".join(f"     {line}" for line in str(result).splitlines())
                    print(f"  ✓\n{indented}")
                except Exception as exc:
                    result = f"Tool error: {exc}"
                    print(f"  ✗  {result}")

            history.append(ToolMessage(content=str(result), tool_call_id=tc["id"]))

    print("\n[Agent loop reached step limit — stopping.]\n")


async def _run(profile: LearnerProfile, out_dir_base: Path) -> None:
    global _profile, _ws, _rs, _out_base
    _profile = profile
    _ws = WorkspaceStore(profile.name)
    _rs = ResourceStore(profile.name)
    _out_base = out_dir_base
    wt.init_tools(profile.name)

    llm = _make_llm().bind_tools(_ORCHESTRATOR_TOOLS)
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
    greeting = await llm.ainvoke(history)
    history.append(greeting)
    print(f"\n{greeting.content}\n")
    print("Type /help for commands. Ctrl+C to exit.\n")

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

        history.append(HumanMessage(content=msg))

        # keep calling until no more tool calls
        try:
            await _agent_loop(llm, history)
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
