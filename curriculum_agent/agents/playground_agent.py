"""
Playground Agent — Phase 8

Generates a deployable learner playground copy from the workspace's
PlaygroundManifest singleton.

Steps
-----
1. Read PlaygroundManifest + ModuleContents from the workspace.
2. Run a single LLM clustering call that:
   - Maps VFS files to domain agents (tool-file clusters).
   - Identifies VFS files not owned by any tool (reading materials).
   - Writes a rich system prompt for each domain agent.
3. Copy the shared playground template into the output directory.
4. Generate src/generated/vfs.ts       — all VFS files as a static TS Record.
5. Generate src/generated/tools/*.ts   — one tool file per cluster.
6. Generate src/generated/tools/index.ts — re-exports all generated tools.
7. Generate src/generated/agents.ts    — DomainAgentDef[] with system prompts.
8. Write generated_manifest.json for auditing.
9. Validate with tsc --noEmit (best-effort; warns if npm/tsc not available).

The generated playground is a self-contained directory that can be deployed
by running `npm install && npm run dev` inside it.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import textwrap
from pathlib import Path

from curriculum_agent.llm import chat
from curriculum_agent.models import (
    DomainAgentSpec,
    LearnerProfile,
    ModuleContent,
    PlaygroundClusterResult,
    PlaygroundManifest,
    ToolSpec,
    VFSFile,
)
from curriculum_agent.prompts.playground import CLUSTER_SYSTEM, CLUSTER_USER
from curriculum_agent.workspace_store import WorkspaceStore

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------

_PLAYGROUND_TEMPLATE = Path(__file__).parent.parent.parent / "playground"


async def _cluster(
    profile: LearnerProfile,
    manifest: PlaygroundManifest,
    contents: list[ModuleContent],
    log_prefix: str,
) -> PlaygroundClusterResult:
    """Run the LLM clustering call to map tools to VFS files."""
    agents_json = json.dumps(
        [a.model_dump() for a in manifest.domain_agents], ensure_ascii=False, indent=2
    )

    # File list with first 120 chars of content as preview
    file_list = "\n".join(
        f"  {f.path}  →  {f.content[:120].replace(chr(10), ' ')}…"
        for f in manifest.vfs_files
    )

    # Exercise excerpts (Guided Exercise + Try It Yourself sections from each module)
    exercise_lines: list[str] = []
    for mc in contents[:8]:  # cap to keep prompt size reasonable
        # extract lines mentioning agents or /data/
        relevant = [
            ln.strip()
            for ln in mc.markdown.splitlines()
            if any(a.id in ln for a in manifest.domain_agents) or "/data/" in ln
        ]
        if relevant:
            exercise_lines.append(f"[{mc.module_id}]: " + " | ".join(relevant[:6]))
    exercise_text = "\n".join(exercise_lines) or "(no explicit references found)"

    messages = [
        {"role": "system", "content": CLUSTER_SYSTEM.render()},
        {
            "role": "user",
            "content": CLUSTER_USER.render(
                domain=profile.domain,
                course_topic=profile.course_topic,
                agents_json=agents_json,
                file_count=len(manifest.vfs_files),
                file_list=file_list,
                exercise_text=exercise_text,
            ),
        },
    ]

    return await chat(
        messages,
        schema=PlaygroundClusterResult,
        temperature=0.1,
        max_tokens=8192,
        log_prefix=log_prefix,
    )


# ---------------------------------------------------------------------------
# TypeScript code generation helpers
# ---------------------------------------------------------------------------

def _ts_string(value: str) -> str:
    """Return a safe TypeScript string literal (backtick template string)."""
    escaped = value.replace("\\", "\\\\").replace("`", "\\`").replace("${", "\\${")
    return f"`{escaped}`"


def _camel(snake: str) -> str:
    """Convert snake_case → camelCase."""
    parts = snake.split("_")
    return parts[0] + "".join(p.title() for p in parts[1:])


def _generate_vfs_ts(vfs_files: list[VFSFile]) -> str:
    entries = ",\n  ".join(
        f"{json.dumps(f.path)}: {_ts_string(f.content)}" for f in vfs_files
    )
    return textwrap.dedent(f"""\
        /**
         * Generated VFS — all learner virtual filesystem files.
         * Overrides the default milling demo data in the shared playground.
         * Do not edit — regenerate via make_playground.
         */

        export const GENERATED_VFS: Record<string, string> = {{
          {entries}
        }};
    """)


def _generate_tool_ts(spec: ToolSpec, vfs_files: list[VFSFile]) -> str:
    """Generate a TypeScript AgentTool module for one domain tool."""
    file_map = {f.path: f.content for f in vfs_files}
    assigned = {p: file_map[p] for p in spec.assigned_files if p in file_map}

    files_entries = ",\n  ".join(
        f"{json.dumps(p)}: {_ts_string(c)}" for p, c in assigned.items()
    )
    files_block = f"{{\n  {files_entries}\n}}" if files_entries else "{}"

    # Build TypeScript parameter schema
    param_props = "\n  ".join(
        f"{p.name}: Type.String({{ description: {json.dumps(p.description)} }}),"
        for p in spec.params
    ) if spec.params else ""
    schema_body = f"\n  {param_props}\n" if param_props else ""

    var_name = _camel(spec.tool_id)

    return textwrap.dedent(f"""\
        /**
         * Generated tool: {spec.tool_id}
         * Agent: {spec.agent_id}
         * Purpose: {spec.purpose}
         * Do not edit — regenerate via make_playground.
         */

        import type {{ AgentTool }} from "@mariozechner/pi-agent-core";
        import {{ Type }} from "@mariozechner/pi-ai";

        const FILES: Record<string, string> = {files_block};

        const schema = Type.Object({{{schema_body}}});

        export const {var_name}: AgentTool<typeof schema> = {{
          name: {json.dumps(spec.tool_id)},
          label: {json.dumps(spec.label)},
          description: {json.dumps(spec.description)},
          parameters: schema,
          execute: async (_id, params) => {{
            const context = Object.entries(FILES)
              .map(([p, c]) => `=== ${{p}} ===\\n${{c}}`)
              .join("\\n\\n");
            const paramStr = Object.entries(params as Record<string, string>)
              .map(([k, v]) => `${{k}}: ${{v}}`)
              .join(", ");
            const text = paramStr ? `[Context: ${{paramStr}}]\\n\\n${{context}}` : context;
            return {{
              content: [{{ type: "text", text }}],
              details: {{ files: Object.keys(FILES), params }},
            }};
          }},
        }};
    """)


def _generate_tools_index_ts(specs: list[ToolSpec]) -> str:
    imports = "\n".join(
        f'import {{ {_camel(s.tool_id)} }} from "./{s.tool_id}.js";'
        for s in specs
    )
    exports_arr = ", ".join(_camel(s.tool_id) for s in specs)
    return textwrap.dedent(f"""\
        /**
         * Generated tool registry index.
         * Do not edit — regenerate via make_playground.
         */

        import type {{ AgentTool }} from "@mariozechner/pi-agent-core";
        {imports}

        export const GENERATED_TOOLS: AgentTool<any>[] = [{exports_arr}];
    """)


def _generate_agents_ts(
    specs: list[ToolSpec],
    domain_agents: list[DomainAgentSpec],
    system_prompts: dict[str, str],
) -> str:
    tool_by_agent: dict[str, str] = {s.agent_id: s.tool_id for s in specs}

    def _agent_def(agent: DomainAgentSpec) -> str:
        prompt = system_prompts.get(agent.id, f"You are the {agent.id} agent. {agent.description}")
        tool_names = [tool_by_agent[agent.id]] if agent.id in tool_by_agent else list(agent.tools)
        params_arr = json.dumps([p.model_dump() for p in agent.params], ensure_ascii=False)
        return (
            f"  {{\n"
            f"    id: {json.dumps(agent.id)},\n"
            f"    description: {json.dumps(agent.description)},\n"
            f"    systemPrompt: {_ts_string(prompt)},\n"
            f"    tools: {json.dumps(tool_names)},\n"
            f"    params: {params_arr},\n"
            f"  }}"
        )

    defs = ",\n".join(_agent_def(a) for a in domain_agents)

    return textwrap.dedent(f"""\
        /**
         * Generated domain agent definitions.
         * Do not edit — regenerate via make_playground.
         */

        import type {{ DomainAgentDef }} from "../agents/overlord_agent.js";

        export const GENERATED_AGENT_DEFS: DomainAgentDef[] = [
        {defs}
        ];
    """)


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

def _validate_cluster(
    cluster: PlaygroundClusterResult,
    manifest: PlaygroundManifest,
) -> list[str]:
    """Return a list of validation warnings (empty = all good)."""
    warnings: list[str] = []
    known_agent_ids = {a.id for a in manifest.domain_agents}
    known_vfs_paths = {f.path for f in manifest.vfs_files}
    assigned: set[str] = set()

    for spec in cluster.tool_specs:
        if spec.agent_id not in known_agent_ids:
            warnings.append(f"ToolSpec {spec.tool_id!r} references unknown agent {spec.agent_id!r}")
        for path in spec.assigned_files:
            if path not in known_vfs_paths:
                warnings.append(f"ToolSpec {spec.tool_id!r} references unknown VFS path {path!r}")
            if path in assigned:
                warnings.append(f"VFS path {path!r} is assigned to multiple tools")
            assigned.add(path)

    for path in cluster.unassigned_files:
        if path not in known_vfs_paths:
            warnings.append(f"unassigned_files references unknown VFS path {path!r}")

    all_referenced = assigned | set(cluster.unassigned_files)
    for path in known_vfs_paths:
        if path not in all_referenced:
            warnings.append(f"VFS path {path!r} is not in any cluster or unassigned_files")

    for agent_id in known_agent_ids:
        if agent_id not in cluster.agent_system_prompts:
            warnings.append(f"No system prompt generated for agent {agent_id!r}")

    return warnings


def _run_tsc(playground_dir: Path) -> tuple[bool, str]:
    """Run tsc --noEmit inside the generated playground. Returns (ok, output)."""
    node_modules = playground_dir / "node_modules"
    if not node_modules.exists():
        return False, "node_modules not found — run npm install first"
    tsc = playground_dir / "node_modules" / ".bin" / "tsc"
    if not tsc.exists():
        tsc_cmd = shutil.which("tsc")
        if not tsc_cmd:
            return False, "tsc not found in PATH or node_modules"
        tsc = Path(tsc_cmd)
    try:
        result = subprocess.run(
            [str(tsc), "--noEmit"],
            cwd=playground_dir,
            capture_output=True,
            text=True,
            timeout=60,
        )
        ok = result.returncode == 0
        out = (result.stdout + result.stderr).strip()
        return ok, out
    except Exception as exc:
        return False, str(exc)


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------

async def run_playground_agent(
    profile: LearnerProfile,
    ws: WorkspaceStore,
    out_dir: Path,
    *,
    log_prefix: str = "",
) -> dict:
    """
    Generate the learner playground in `out_dir/playground/`.

    Returns a summary dict with:
      - playground_dir: str path
      - tool_specs: number of tools generated
      - unassigned_files: number of unassigned VFS files
      - warnings: list of validation warnings
      - tsc_ok: bool | None (None if tsc was skipped)
      - tsc_output: str (empty if skipped or clean)
    """
    # -- 1. Load workspace data --------------------------------------------------
    manifest: PlaygroundManifest | None = ws.get_singleton(PlaygroundManifest)
    if manifest is None:
        raise ValueError("No PlaygroundManifest in workspace. Run launch_writer_agent first.")

    contents = [mc for _, mc in ws.list_all(ModuleContent)]

    # -- 2. Cluster tools to files -----------------------------------------------
    _prefix = f"{log_prefix}-playground_agent" if log_prefix else "playground_agent"
    cluster = await _cluster(profile, manifest, contents, _prefix)

    # -- 3. Validate cluster -----------------------------------------------------
    warnings = _validate_cluster(cluster, manifest)
    for w in warnings:
        print(f"  [warn] {w}")

    # -- 4. Copy playground template (skip node_modules — learner runs npm install) --
    playground_dir = out_dir / "playground"
    if playground_dir.exists():
        shutil.rmtree(playground_dir)
    shutil.copytree(
        _PLAYGROUND_TEMPLATE,
        playground_dir,
        ignore=shutil.ignore_patterns("node_modules", ".git", "__pycache__", "*.pyc"),
    )

    # -- 5. Create generated/ directory ------------------------------------------
    gen_dir = playground_dir / "src" / "generated"
    gen_dir.mkdir(parents=True, exist_ok=True)
    tools_gen_dir = gen_dir / "tools"
    tools_gen_dir.mkdir(exist_ok=True)

    # -- 6a. Write VFS files as physical files under public/vfs/ -----------------
    # Paths in the manifest start with "/" (e.g. /data/M1/file.txt).
    # They land at playground/public/vfs/data/M1/file.txt so they're
    # visible on disk and can be served statically.
    vfs_root = playground_dir / "public" / "vfs"
    for vf in manifest.vfs_files:
        dest = vfs_root / vf.path.lstrip("/")
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(vf.content, encoding="utf-8")

    # -- 6b. Generate vfs.ts (static TS Record for runtime tool access) ----------
    (gen_dir / "vfs.ts").write_text(
        _generate_vfs_ts(manifest.vfs_files), encoding="utf-8"
    )

    # -- 7. Generate individual tool files + index -------------------------------
    for spec in cluster.tool_specs:
        tool_ts = _generate_tool_ts(spec, manifest.vfs_files)
        (tools_gen_dir / f"{spec.tool_id}.ts").write_text(tool_ts, encoding="utf-8")

    (tools_gen_dir / "index.ts").write_text(
        _generate_tools_index_ts(cluster.tool_specs), encoding="utf-8"
    )

    # -- 8. Generate agents.ts ---------------------------------------------------
    (gen_dir / "agents.ts").write_text(
        _generate_agents_ts(cluster.tool_specs, manifest.domain_agents, cluster.agent_system_prompts),
        encoding="utf-8",
    )

    # -- 9. Write audit manifest -------------------------------------------------
    audit = {
        "learner": profile.name,
        "domain": manifest.domain,
        "course_topic": manifest.course_topic,
        "tool_specs": [s.model_dump() for s in cluster.tool_specs],
        "unassigned_files": cluster.unassigned_files,
        "agent_system_prompts": cluster.agent_system_prompts,
        "warnings": warnings,
    }
    (playground_dir / "generated_manifest.json").write_text(
        json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    # -- 10. Validate with tsc --noEmit -----------------------------------------
    tsc_ok, tsc_output = _run_tsc(playground_dir)
    if not tsc_ok and tsc_output:
        print(f"  [tsc] {tsc_output[:400]}")

    return {
        "playground_dir": str(playground_dir.resolve()),
        "tool_specs": len(cluster.tool_specs),
        "unassigned_files": len(cluster.unassigned_files),
        "warnings": warnings,
        "tsc_ok": tsc_ok if tsc_output else None,
        "tsc_output": tsc_output,
    }
