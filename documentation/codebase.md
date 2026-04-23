# Codebase Structure

## Repository layout

```
ai_trainer/
├── .env.example                        # Environment variable template
├── learner.json                        # Active learner profile (drives both systems)
├── README.md                           # Quick-start guide
├── documentation/                      # Project docs and reference examples
│   ├── codebase.md                     # This file
│   ├── overview.md                     # Original project brief
│   ├── example_course_item.md          # Sample module output (Thai milling learner)
│   ├── example_pdf_rendering/
│   │   ├── pdf_renderer.py             # Playwright + paged.js PDF renderer prototype
│   │   └── modern-style.css            # Print CSS used for all PDFs
│   └── example_youtube_transcript/
│       └── transcript_service.py       # Reference: proxy-aware YouTubeTranscriptApi usage
├── curriculum_agent/                   # Python package — course generation harness
│   ├── orchestrator.py                 # ✦ Primary entry point — conversational orchestrator CLI
│   ├── harness.py                      # Legacy fixed-pipeline CLI (kept for reference)
│   ├── models.py                       # Shared Pydantic data models
│   ├── llm.py                          # Gemini client (langchain_google_genai) + LLM call logger
│   ├── workspace_store.py              # Per-learner JSON store for all curriculum artefacts
│   ├── resource_store.py               # Per-learner chromadb store for RetrievedResource objects
│   ├── workspace_tools.py              # LLM-callable tool surface wrapping workspace + resource stores
│   ├── requirements.txt
│   ├── agents/
│   │   ├── retrieval_agent.py          # Phase 0 — search + gate + summarise all resources
│   │   ├── concept_agent.py            # Phase 1 — concept list with domain grounding from resource store
│   │   ├── curriculum_agent.py         # Phase 2 — plan header + modules + alignment rows + materials
│   │   ├── judge_agent.py              # Phases 3/5/6 — pedagogical quality gates  [currently broken]
│   │   ├── materials_agent.py          # Phase 4 — write + rewrite Markdown modules + VFS fake data
│   │   └── renderer_agent.py           # Phase 7 — MD → HTML → PDF
│   ├── logs/
│   │   ├── llm_calls.txt               # Auto-generated: every LLM call appended with ==== separators
│   │   └── curriculum_plan.json        # Auto-generated: approved curriculum dump before phase 4
│   └── tools/
│       ├── tavily_search.py            # Tavily web + image search (requires TAVILY_API_KEY)
│       ├── web_search.py               # DuckDuckGo web search (legacy / fallback)
│       ├── youtube_search.py           # YouTube search + Webshare-proxy-aware transcript fetch
│       └── fetcher.py                  # fetch_page_text (trafilatura)
└── playground/                         # TypeScript — interactive AI playground
    ├── package.json
    ├── tsconfig.json
    └── src/
        ├── server.ts                   # Hono backend + SSE streaming
        ├── agents/
        │   ├── overlord_agent.ts       # Default — orchestrator with launch_subagent tool
        │   ├── review_agent.ts         # Default — plan/build/review loop
        │   ├── registry.ts             # Loads domain agent defs from manifest or defaults
        │   └── domain_agents/
        │       └── index.ts            # Domain agent factory + default prompts
        ├── tools/
        │   ├── vfs.ts                  # Virtual FS (list_files / read_file tools)
        │   └── memory.ts               # Key-value memory (save/recall/list tools)
        └── client/
            └── index.html              # Single-page chat UI
```

**Runtime-generated directories (gitignored):**
- `curriculum_agent/workspaces/<learner>/` — per-learner JSON workspace (concepts, modules, alignment rows, etc.)
- `curriculum_agent/.resource_db/` — per-learner chromadb stores for `RetrievedResource` objects
- `output_<learner>_<NNN>/` — run-specific output (PDFs, Markdown, JSON manifests)

---

## `learner.json` — shared config

Both systems are driven by a single JSON file describing the target learner.

```jsonc
{
  "name": "Narin",
  "language_prompt": "Write all content in Thai...",   // free-text, drives materials language
  "background": "food science, flour mill operations",
  "domain": "milling",
  "course_topic": "AI foundations",
  "vfs_domain_assets": ["milling_sensor_logs", "supplier_contracts", "qc_reports"],
  "domain_agents": [                                   // spawned in the playground
    {
      "id": "sensor_agent",
      "description": "...",
      "tools": ["list_files", "read_file"],
      "params": [{ "name": "metric", "description": "..." }]
    }
  ]
}
```

---

## Python harness — `curriculum_agent/`

### Interaction model

The orchestrator (`orchestrator.py`) is the primary entry point. It exposes the pipeline
as a set of conversational tools rather than a fixed sequence. The user drives execution:
a `/full_run` skill injects a planning prompt that leads the LLM through all stages in order,
but any stage can be re-run independently, with custom inputs, at any time.

The legacy `harness.py` fixed pipeline is kept for reference and for `_resolve_out_dir`,
which `orchestrator.py` imports.

### Pipeline (agent stages)

```
learner.json
    │
    ▼  Phase 0
retrieval_agent     Tavily (pages + captioned images) + YouTube (videos)
    │               → thin pages fetched via trafilatura
    │               → LLM gate + summarise pages and videos (one_liner + summary_200)
    │               → Tavily images accepted directly from caption (no vision gate)
    │               → accepted resources saved to ResourceStore (per-learner chromadb)
    ▼  Phase 1
concept_agent       semantic search of ResourceStore
    │               → list[Concept] with domain_examples + domain_exercises
    │               → saved to WorkspaceStore
    ▼  Phase 2
curriculum_agent    → CurriculumPlan header (title + description)
                    → list[Module]          ┐
                    → list[AlignmentRow]    ├── each saved individually to WorkspaceStore
                    → list[MaterialSpec]    ┘
    │
    ▼  Phase 3
judge_agent         multi-framework evaluation  [currently broken — see note below]
    │  fail + critique → back to curriculum_agent (≤3 auto retries, errors caught gracefully)
    │  pass
    │               → logs/curriculum_plan.json  (full dump: plan + modules + rows + materials)
    ▼  Phase 4
materials_agent     per-module Markdown using concept domain grounding + two-tier research context:
                      concepts  — description + domain_examples + domain_exercises per concept
                      tier 1    — numbered one-liner card deck (up to 20 resources)
                      tier 2    — summary_200 detail block for top 6 by relevance
                      images    — embeddable ![desc](url) entries
                    + VFS fake data files (LLM-generated, domain-appropriate)
                    → ModuleContent objects saved to WorkspaceStore
    │
    ▼  Phase 5
judge_agent         per-module content quality gate  [currently broken]
    │  fail + critique → rewrite_module (≤3 auto retries, errors caught gracefully)
    │                    rewriter receives previous Markdown + full critique + suggestions
    │  all pass
    ▼
judge_agent         full-set coherence pass — no repetition, smooth arc  [currently broken]
    │  fail + critique → rewrite_module on flagged modules (≤3 retries, then human gate)
    │  pass
    ▼  Phase 7
renderer_agent      MD → HTML → PDF  (Playwright async + paged.js + modern-style.css)
    │
    ▼
output_<learner>_<NNN>/
  pdfs/                     one PDF per module
  markdown/                 source Markdown
  curriculum_plan.json      plan header + all modules / rows / materials
  playground_manifest.json  VFS files + domain agent specs → consumed by playground
```

> **Note on judges:** `judge_agent.py` references `plan.modules`, `plan.alignment_table`, and
> `plan.required_materials`, which no longer exist on `CurriculumPlan`. The judges will be
> redesigned to work with the flat WorkspaceStore model (they will notify the orchestrator LLM
> rather than triggering automated retries). Until then, judge calls are wrapped in `try/except`
> and failures are logged rather than crashing the pipeline.

### Judge frameworks

Every judge call evaluates against all of these simultaneously:

| Framework | What it checks |
|---|---|
| Bloom's Taxonomy | Cognitive levels distributed appropriately; higher-order reached by course end |
| ZPD (Vygotsky) | Content just beyond learner's current level, adequate scaffolding |
| i+1 (Krashen) | Challenge one step above competence — not too easy, not overwhelming |
| Kolb's Experiential Cycle | Each module covers experience → reflection → conceptualisation → experimentation |
| Biggs' Constructive Alignment | Objectives, activities, and assessments are mutually aligned |
| Bias & Cultural Appropriateness | Examples relevant and non-stereotyping for learner's context |
| Curriculum Coherence | Smooth arc, no unnecessary repetition across modules |

### Key files

#### `models.py`
Pydantic models shared across all agents:

| Model | Purpose |
|---|---|
| `LearnerProfile` | Full learner config loaded from `learner.json` |
| `Concept` | A learning concept — see field notes below |
| `AlignmentRow` | One row of the constructive alignment table — see field notes below |
| `CurriculumPlan` | Curriculum header — **title and description only** (see note below) |
| `Module` | A grouping of concepts with `sequence` order and a `bloom_level` target |
| `MaterialSpec` | An item in the required materials list (`pdf`, `fake_doc`, `tool_spec`, `agent_spec`) |
| `ModuleContent` | A module's Markdown source + resource URLs |
| `JudgeVerdict` | `passed`, `score`, per-framework results, critique, suggestions |
| `PlaygroundManifest` | VFS files + domain agent specs, written to `output/playground_manifest.json` |
| `ConceptListResponse` | Structured-output wrapper for `concept_agent` |
| `VFSFilesResponse` | Structured-output wrapper for VFS file generation |
| `ResourceAnalysis` | LLM gate + summarisation result for pages and videos (`passed`, `gate_reason`, `one_liner`, `summary_200`) |
| `RetrievedResource` | Fully processed resource — all disclosure tiers (`one_liner`, `summary_200`, `full_text`) |

> **`CurriculumPlan` note:** The model holds only `title` and `description`. Modules, alignment
> rows, and materials are stored as individually addressable documents in `WorkspaceStore`. To
> read the full curriculum, combine `get_singleton(CurriculumPlan)` with `list_all(Module)`,
> `list_all(AlignmentRow)`, and `list_all(MaterialSpec)`.

**`Concept` field notes:**
- `description` — technical definition of the concept
- `domain_examples` — `list[str]`: 2–4 concrete illustrations of the concept in the learner's own professional domain. These are not generic AI examples — each one shows how the concept manifests in real work the learner already does. e.g. for RAG + HR specialist: *"querying an employee's benefit history before answering a paternity leave question"*.
- `domain_exercises` — `list[str]`: 2–3 specific hands-on tasks the learner can complete at their desk. e.g. *"write a prompt that chunks an employment contract into retrievable sections"*, *"compare model answers with and without injected employee profile context"*.

Concepts do **not** carry a `bloom_level`. Bloom levels belong to modules, not to concepts — the same concept can be taught at any cognitive level depending on the module context.

**`Module` field notes:**
- `bloom_level` — one of `remember | understand | apply | analyse | evaluate | create`. Represents the **culminating cognitive demand** of the module — the highest-order thinking required at its end.
- Modules must form a strictly ascending Bloom arc across the course: early modules at remember/understand, mid-course at apply/analyse, late modules at evaluate/create. The final module must reach **create**.
- The `outcome` field on each `AlignmentRow` in this module must use a Bloom action verb matching the module's `bloom_level` (e.g. `apply` → *"apply RAG to retrieve employee records"*; `create` → *"design a prompt pipeline for QC anomaly detection"*).

**`AlignmentRow` field notes:**
- `means` — `list[str]`: ordered sequence of learning activities (e.g. `["introductory video", "concept reading", "playground exercise with sensor_agent"]`). Multiple activities per concept, not just one.
- `learner_action` — what the learner concretely does at the culmination of these activities.
- `outcome` — measurable learning outcome; action verb must match the enclosing module's `bloom_level`.

#### `llm.py`
Five helper coroutines backed by **Gemini** via `langchain_google_genai`:

| Function | Use |
|---|---|
| `chat(messages)` | Plain text response |
| `chat_json(messages)` | Parsed JSON (legacy; kept for compatibility) |
| `chat_structured(messages, schema)` | Structured output validated into a Pydantic model — preferred |
| `chat_vision(prompt, image_bytes)` | Multimodal text response from an image + prompt |
| `chat_vision_structured(prompt, image_bytes, schema)` | Multimodal structured output into a Pydantic model |

Every call is appended to `curriculum_agent/logs/llm_calls.txt` with `====` separators (timestamp, model, all messages, response).

Required env vars: `GOOGLE_API_KEY`, `TAVILY_API_KEY`. Optional: `GEMINI_MODEL` (default `gemini-2.0-flash`).

#### `workspace_store.py`
Per-learner JSON document store. Layout: `curriculum_agent/workspaces/<learner>/`.

Two document kinds:

| Kind | Types | API |
|---|---|---|
| **List** | `Concept`, `Module`, `AlignmentRow`, `MaterialSpec`, `ModuleContent` | `save`, `get`, `list_all`, `update`, `delete`, `replace_all` |
| **Singleton** | `LearnerProfile`, `CurriculumPlan`, `PlaygroundManifest` | `upsert_singleton`, `get_singleton` |

Each list-type document is a separate JSON file, addressable by a natural ID (slugified name for concepts, `module_01` / `module_02` for modules, etc.). No network calls — pure file I/O with Pydantic serialisation.

#### `resource_store.py`
Per-learner **chromadb** store for `RetrievedResource` objects.
The collection name is the slugified learner name, giving full isolation between learners.

- `save(resource)` — upserts by URL hash; embeds `full_text` for semantic search
- `get(id)` / `get_by_url(url)` — point lookups
- `list_all(type_filter)` — browse all resources, optionally by `'page'` / `'image'` / `'video'`
- `search(query, top_k, type_filter)` — semantic search, returns ranked `(id, resource)` pairs
- `delete(id)` — remove a specific resource
- Persists to `curriculum_agent/.resource_db/`; reusable across runs

#### `workspace_tools.py`
Plain Python functions that expose the full workspace surface to an orchestrator LLM. Each function has a docstring written for LLM consumption (what it does, when to use it, what it returns).

Initialise once at orchestrator startup:
```python
from curriculum_agent.workspace_tools import init_tools
init_tools(learner_name)
```

Tool groups:

| Group | Functions |
|---|---|
| Status | `get_workspace_status` |
| Singletons | `get_learner_profile`, `get_curriculum_plan`, `upsert_curriculum_plan` |
| Concepts | `list_concepts`, `get_concept`, `upsert_concept`, `patch_concept`, `delete_concept` |
| Modules | `list_modules`, `get_module`, `upsert_module`, `patch_module`, `delete_module` |
| Alignment rows | `list_alignment_rows`, `get_alignment_row`, `upsert_alignment_row`, `patch_alignment_row`, `delete_alignment_row` |
| Materials | `list_materials`, `get_material`, `upsert_material`, `delete_material` |
| Module contents | `list_module_contents`, `get_module_content`, `update_module_content`, `delete_module_content` |
| Resources (chromadb) | `list_resources`, `get_resource`, `search_resources`, `delete_resource` |

#### `orchestrator.py` ✦ primary entry point

Conversational `> ` interface that replaces the fixed pipeline.

```
python -m curriculum_agent.orchestrator --profile ../learner.json [--out ./output]
```

The orchestrator LLM holds a persistent conversation (context never compressed in v1). It greets with a workspace status summary so it always knows what has already been done.

**Slash commands** (intercepted before the LLM):

| Command | Effect |
|---|---|
| `/full_run` | Injects a step-by-step planning prompt — the LLM then calls tools in sequence |
| `/status` | Prints a workspace summary (concepts, resource one-liners, module titles) and loads it into context |
| `/help` | Lists commands and available tools |

**Orchestrator tools** (8 total — each returns a concise summary to keep context clean):

| Tool | What it does |
|---|---|
| `launch_retrieval_agent(search_terms)` | Calls `run_retrieval_agent` with custom queries; returns gated resource summaries |
| `launch_concept_agent()` | Runs concept extraction; returns concepts with domain examples and exercises |
| `launch_curriculum_agent(critique?)` | Generates/revises curriculum; returns plan + module titles with Bloom arc |
| `launch_writer_agent(module_ids?)` | Writes all or specific modules; returns char counts |
| `criticise_and_rewrite_all()` | Runs judge + rewrite loop on all modules + coherence pass |
| `criticise_and_rewrite(module_id)` | Judge + rewrite for one module |
| `render_pdfs()` | Renders Markdown → PDF; returns output path |
| `data_agent(query)` | Separate mini-LLM session with all 30+ workspace CRUD tools; answers plain-language queries |

The `data_agent` tool keeps the orchestrator context lean: only 8 high-level tools live there, while the data agent handles all fine-grained reads/writes internally.

The tool loop (`_agent_loop`) calls the LLM, dispatches all tool calls, appends `ToolMessage` results, then calls the LLM again — iterating until the LLM returns a plain text response. A hard cap of 30 steps prevents runaway loops. Tool schemas are declared with `@tool` for `bind_tools`; dispatch uses a plain `dict` rather than langchain's agent executor.

#### `agents/retrieval_agent.py`
Phase 0. Orchestrates two parallel source pipelines:

| Source | Tool | Processing |
|---|---|---|
| Pages | Tavily (per custom query, 5 results each) | Thin content → trafilatura fetch; LLM `ResourceAnalysis` gate + one_liner + summary_200 |
| Images | Tavily `include_images=True` (collected alongside each page query) | Caption used directly as one_liner + full_text; no vision gate, no download |
| Videos | YouTube (3 queries × 5 results) | Transcript length gate → LLM `ResourceAnalysis` |

Only resources that pass their gate are saved to `ResourceStore`. Pages and videos run concurrently under `asyncio.Semaphore` (5 for pages, 5 for LLM calls). Images are lightweight — processed synchronously, no I/O.

Accepts an optional `custom_queries: list[str]` parameter: when provided, these strings replace the built-in profile-based page query templates. This is how `launch_retrieval_agent(search_terms)` drives targeted searches.

#### `agents/concept_agent.py`
Produces the concept list from a semantic search of the resource store. Each concept has:
- `description` — technical definition of the concept
- `domain_examples` — how the concept appears in the learner's actual domain work (not generic AI examples)
- `domain_exercises` — specific hands-on tasks a professional in that domain can do at their desk

Concepts do **not** have a `bloom_level`. The system prompt explicitly tells the LLM not to assign one — Bloom levels are a module concern, not a concept concern.

#### `agents/curriculum_agent.py`
Produces or revises the curriculum. The LLM generates the full nested structure via an internal
`_FullCurriculumResponse` model, which is then unpacked into a flat tuple before returning:

```python
plan, modules, alignment_rows, materials = await run_curriculum_agent(profile, concepts)
```

Each `Module` is assigned a `bloom_level` representing its culminating cognitive demand. The system prompt enforces a **strict ascending Bloom arc** across the module sequence:

| Sequence position | Expected Bloom level |
|---|---|
| Early modules (1–2) | remember, understand |
| Mid modules (3–4) | apply, analyse |
| Late modules (5+) | evaluate, create |

The final module must reach **create** — the learner produces a tangible artefact (a prompt pipeline, an agent specification, a domain AI workflow). Each `AlignmentRow.outcome` must use a Bloom action verb matching its module's level.

The system prompt also tells the model that an **AI playground** is available — learners can chat with domain agents and browse VFS domain data. Playground exercises appear in `means` sequences where hands-on experimentation adds value.

#### `agents/materials_agent.py`
Two public functions:

| Function | Purpose |
|---|---|
| `run_materials_agent(profile, modules, concepts, store)` | First-pass write of all modules + VFS fake data |
| `rewrite_module(profile, module, concepts, previous_content, critique, suggestions, store)` | Targeted rewrite of a single failing module |

Both use `_build_research_context` to construct the writer prompt from three layers:
- **Concepts block:** description + domain_examples + domain_exercises per concept (via `_fmt_concept`)
- **Tier 1 (card deck):** numbered one-liner list of all relevant resources (up to 20)
- **Tier 2 (detail):** `summary_200` for the top 6 by semantic relevance
- **Images:** listed as embeddable `![description](url)` entries

The prompt also injects the module's `bloom_level` as `TARGET BLOOM LEVEL`. The system prompt explains what each level implies in practice — at `create`, every exercise must ask the learner to produce an artefact. Generic AI industry examples are explicitly forbidden; all content must be grounded in the learner's domain.

`rewrite_module` uses a dedicated `_REWRITE_SYSTEM` prompt (editor mode) and prepends the full reviewer critique and suggested improvements before the previous draft.

---

## TypeScript playground — `playground/`

### Server — `src/server.ts`

Hono app, runs on `http://localhost:3000` by default.

| Endpoint | Method | Description |
|---|---|---|
| `/api/chat` | POST | SSE stream — `{ agent_id, message }` → events (`delta`, `tool_start`, `tool_end`, `done`, `error`) |
| `/api/agents` | GET | List all agents (default + domain) |
| `/api/agents/:id` | GET | Get a single agent definition |
| `/api/agents/:id` | PUT | Create or update a domain agent definition (learner-writable) |
| `/api/vfs/list` | POST | `{ path }` → array of entries |
| `/api/vfs/read` | POST | `{ path }` → file content string |
| `/api/memory` | GET | All stored memories as `{ key: value }` |
| `/api/memory/save` | POST | `{ key, value }` |
| `/api/memory/recall` | POST | `{ key }` → value |
| `/api/memory/:key` | DELETE | Remove a memory entry |
| `/*` | GET | Serves `src/client/index.html` |

### Agents

#### `overlord_agent.ts`
The meta-orchestrator. Has one generated tool: `launch_subagent(agent_id, context_vars, task)`.
- Domain agent list is built dynamically from the registry at construction time
- Runs each sub-agent to completion and returns its text response as the tool result
- Also has access to `save_memory` / `recall_memory` / `list_memories`

#### `review_agent.ts`
Methodical problem-solver with VFS + memory tools.
Internal loop: **Plan → Build → Review** before delivering output.

#### `domain_agents/index.ts`
Factory function `createDomainAgent(def, contextVars, apiKey)`:
- Substitutes `{param_name}` placeholders in the system prompt with the `contextVars` provided by the overlord
- Grants only the tools listed in `def.tools`
- Default system prompts for `sensor_agent`, `contract_agent`, `qc_agent` live here

#### `registry.ts`
Loads domain agent definitions from `output/playground_manifest.json` (generated by the harness)
and falls back to built-in milling defaults if the file is absent.

### Tools

#### `src/tools/vfs.ts`
Static virtual filesystem. Default data includes:
- `/data/sensor_logs/2024-01-01.csv` — hourly milling sensor readings
- `/data/sensor_logs/2024-01-07.csv` — readings with anomalies (high temp/moisture)
- `/data/supplier_contracts/siamwheat_2024.txt` — premium wheat contract
- `/data/supplier_contracts/charoenwang_2024.txt` — standard soft wheat contract
- `/data/qc_reports/B-2024-0312.txt` — passing batch
- `/data/qc_reports/B-2024-0401.txt` — rejected batch (multiple spec failures)

If `output/playground_manifest.json` exists and has `vfs_files`, those replace the defaults.

Two tools exposed to all LLM agents:
- `list_files(path)` → newline-separated list of entries
- `read_file(path)` → file content (or error message)

#### `src/tools/memory.ts`
In-process `Map<string, string>` persisted to `playground/memory.json`.

Three tools:
- `save_memory(key, value)` — overwrites existing
- `recall_memory(key)` → value or "not found" message
- `list_memories()` → all keys

### Client — `src/client/index.html`

Single-file SPA (no build step). Dark-theme chat UI:
- **Left sidebar** — agent switcher (overlord, review, domain agents) + **+ New Agent** button + memory inspector
- **Main area** — chat messages with user/assistant bubbles, tool-call chips (amber while running, green when done), typing indicator
- **Input** — auto-resizing textarea, Enter to send / Shift+Enter for newline
- **Agent builder modal** — learner writes system prompt, sets tool permissions, defines context variable names; saves to `PUT /api/agents/:id`
- **Memory panel** — live list of all stored memories with per-entry delete buttons; refreshes after each agent turn
