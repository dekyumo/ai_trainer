# Codebase Structure

## Repository layout

```
ai_trainer/
├── .env.example                        # Environment variable template
├── learner.json                        # Active learner profile (drives both systems)
├── traces.py                           # Shared trace models + store (EvalCase, ProdTrace, HumanAnnotation)
├── README.md                           # Quick-start guide
├── annotation_site/                    # Flask annotation UI — view + annotate prod traces
│   ├── app.py                          # Three routes: list / view / annotate
│   └── requirements.txt               # flask, markdown
├── documentation/                      # Project docs and reference examples
│   ├── codebase.md                     # This file
│   ├── overview.md                     # Original project brief
│   ├── example_course_item.md          # Sample module output (Thai milling learner)
│   ├── example_pdf_rendering/
│   │   ├── pdf_renderer.py             # Playwright + paged.js PDF renderer prototype
│   │   └── modern-style.css            # Print CSS used for all PDFs
│   └── example_youtube_transcript/
│       └── transcript_service.py       # Reference: proxy-aware YouTubeTranscriptApi usage
├── evals/                              # Offline eval harness — datasets, metrics, suites, CLI
│   ├── models.py                       # CaseResult, EvalMetric, EvalRun (+ re-exports from traces.py)
│   ├── cache.py                        # Disk cache — keyed by prompt-registry hash + input hash
│   ├── runner.py                       # generate_all / score_all / aggregate / run_eval / score_traces
│   ├── run_eval.py                     # CLI: python -m evals.run_eval --eval <name> [--cases N]
│   ├── datasets/                       # JSON datasets (cases + metadata); grow over time
│   ├── metrics/                        # Per-metric scoring (LLM judges + deterministic checks)
│   └── suites/                         # Named evals — declare SCORES_OUTPUTS_FROM + wire dataset → generate → metrics
├── curriculum_agent/                   # Python package — course generation harness
│   ├── orchestrator.py                 # ✦ Primary entry point — conversational orchestrator CLI
│   ├── models.py                       # Shared Pydantic data models
│   ├── llm.py                          # Gemini client (langchain_google_genai) + LLM call logger
│   ├── workspace_store.py              # Per-learner JSON store for all curriculum artefacts
│   ├── resource_store.py               # Per-learner chromadb store for RetrievedResource objects
│   ├── workspace_tools.py              # LLM-callable tool surface wrapping workspace + resource stores
│   ├── requirements.txt
│   ├── prompts/                        # Versioned Prompt objects — templates register on import
│   │   ├── __init__.py                 # Prompt model + PromptRegistry + registry singleton
│   │   ├── concept.py                  # concept_agent system + user templates
│   │   ├── retrieval.py                # page/video gate prompts for retrieval_agent
│   │   ├── curriculum.py               # curriculum_agent system + user templates
│   │   ├── materials.py                # materials_agent (writer, rerank, VFS)
│   │   ├── rewrite.py                  # rewrite_agent — REWRITE_SYSTEM + REWRITE_USER
│   │   └── playground.py               # playground_agent clustering prompt
│   ├── agents/
│   │   ├── concept_agent.py            # Phase 1 — concept list from learner profile (no retrieval needed)
│   │   ├── retrieval_agent.py          # Phase 2 — concept-driven search, two passes, language-aware
│   │   ├── curriculum_agent.py         # Phase 3 — plan header + modules (1 per concept) + alignment rows
│   │   ├── materials_agent.py          # Phase 4 — LLM reranking + write structured modules + VFS files
│   │   ├── rewrite_agent.py            # Phase 5 (optional) — critique + rewrite a module in one LLM call
│   │   ├── renderer_agent.py           # Phase 6 — MD → HTML → PDF
│   │   └── playground_agent.py         # Phase 7 — generate deployable learner playground
│   ├── logs/
│   │   └── llm_calls.txt               # Auto-generated: every LLM call appended with ==== separators
│   └── tools/
│       ├── tavily_search.py            # Tavily web + image search (requires TAVILY_API_KEY)
│       ├── youtube_search.py           # YouTube Data API v3 search + transcript fetch
│       └── fetcher.py                  # fetch_page_text (trafilatura)
└── playground/                         # TypeScript — shared playground template
    ├── package.json
    ├── tsconfig.json
    ├── firebase.json                   # Firebase Hosting + Cloud Functions config
    ├── .firebaserc                     # Firebase project ID (fill in before deploying)
    └── src/
        ├── app.ts                      # Hono app — all /api/* routes; shared by server + function
        ├── server.ts                   # Local dev entry point — adds static serving, calls serve()
        ├── firebase_function.ts        # Firebase Cloud Function entry point (Gen 1, free tier)
        ├── mcp_server.ts               # MCP mode — exposes ALL_TOOLS as an MCP server over stdio
        ├── agents/
        │   ├── overlord_agent.ts       # Default — orchestrator with launch_subagent tool
        │   ├── review_agent.ts         # Default — plan/build/review loop
        │   ├── registry.ts             # Loads domain agent defs: generated → manifest → defaults
        │   └── domain_agents/
        │       └── index.ts            # Domain agent factory; merges generated + built-in tools
        ├── tools/
        │   ├── vfs.ts                  # Virtual FS (list_files / read_file); merges generated VFS
        │   └── memory.ts               # Key-value memory; writes to /tmp in Cloud Functions
        ├── generated/                  # Stubs in template; overwritten by playground_agent
        │   ├── vfs.ts                  # GENERATED_VFS: Record<string, string>
        │   ├── agents.ts               # GENERATED_AGENT_DEFS: DomainAgentDef[]
        │   └── tools/
        │       ├── index.ts            # GENERATED_TOOLS: AgentTool<any>[]
        │       └── <tool_id>.ts        # One file per domain tool (generated)
        └── client/
            └── index.html              # Single-page chat UI with BYOK key panel
```

**Runtime-generated directories (gitignored):**
- `traces/` — one JSON file per production completion (`{learner}_{agent_or_module_id}.json`); read by the annotation site and eval `score_traces`
- `curriculum_agent/workspaces/<learner>/` — per-learner JSON workspace (concepts, modules, alignment rows, module contents)
- `curriculum_agent/.resource_db/` — per-learner chromadb stores for `RetrievedResource` objects (collection name is slugified learner name — eval suites pass synthetic names such as `eval_retrieval_quality_<case_id>` so eval runs do not overwrite production stores)
- `evals/cache/` — cached generation outputs per eval (invalidates when any registered prompt changes)
- `evals/runs/` — persisted `EvalRun` JSON summaries (timestamp, metrics, prompt hashes)
- `output_<learner>_<NNN>/` — one directory per session, shared by all output tools in that run:
  - `markdown/` — source Markdown for each module
  - `pdfs/` — one PDF per module
  - `playground/` — deployable copy of the playground with generated VFS, tools, and agents

---

## `traces.py` — shared trace contract

`traces.py` sits at the repo root with **no dependency on `curriculum_agent/` or `evals/`**. Both packages import from it; neither owns it.

### Models

| Model | Owner | Purpose |
|---|---|---|
| `EvalCase` | shared | Serialised agent inputs — `id`, `description`, `input: dict`, `metadata: dict`. `metadata["provenance"]` is the fully-qualified function name that produced the output (e.g. `"curriculum_agent.agents.materials_agent.write_module_content"`). Eval suites declare `SCORES_OUTPUTS_FROM` with the same string. |
| `HumanAnnotation` | shared | Human judgement on one completion — `thumbs: bool`, `score: float \| None`, `comment: str` |
| `ProdTrace` | shared | `case: EvalCase` + `output: dict` + `registry_hash: str` + `human_annotation: HumanAnnotation \| None` |

`registry_hash` on a trace records which prompt versions were active **at generation time**, independent of whatever hash is current when scoring later.

### Store functions

| Function | Caller |
|---|---|
| `save_trace(trace)` | Orchestrator (after each agent call) |
| `load_trace(case_id)` | Annotation site |
| `load_traces(provenance=None)` | Annotation site (list view) + `score_traces` in runner |

`load_traces(provenance=SCORES_OUTPUTS_FROM)` is the duck-typing link: each eval suite filters to only the traces it knows how to score, by matching the provenance string.

### Trace IDs

The orchestrator writes one trace per output unit using the pattern `{learner_slug}_{agent_or_module_id}`:
- `miss_k_concept` — concept list for learner Miss K
- `miss_k_retrieval` — retrieval run
- `miss_k_module_03` — module 3 content

Overwritten on re-run. Traces are dev/internal artefacts, not versioned.

---

## `annotation_site/` — human annotation UI

Minimal Flask app. Run with:

```powershell
pip install flask markdown
python annotation_site/app.py   # → http://localhost:5050
```

| Route | What it shows |
|---|---|
| `GET /` | Table of all traces — ID, description, agent, annotation badge (👍/👎/—), comment preview |
| `GET /traces/<id>` | Input key-value summary, rendered output (markdown → HTML for modules), current annotation, annotation form |
| `POST /traces/<id>/annotate` | Saves `HumanAnnotation` via `load_trace → model_copy → save_trace`, redirects back to view |

The output rendering adapts to provenance: module content is rendered as HTML from Markdown; concept traces show a bullet list; retrieval traces show pass/fail counts and resource one-liners.

---

## `learner.json` — shared config

Both systems are driven by a single JSON file describing the target learner.

```jsonc
{
  "name": "Miss K",
  "language_prompt": "Write all content in Thai. Retain English technical terms in their original form, immediately followed by a Thai gloss in parentheses.",
  "background": "Food science degree, 4 years at a wheat flour mill in Thailand",
  "domain": "Give all examples in the domain: food science, Thai food industry, flour milling",  // free-text
  "course_topic": "AI for professional use",
  "vfs_domain_assets": ["milling_sensor_logs", "supplier_contracts", "qc_reports"],  // seed hints for playground_agent
  "domain_agents": [                          // seed hints; playground_agent generates richer versions
    {
      "id": "sensor_agent",
      "description": "Retrieves milling sensor data",
      "tools": ["list_files", "read_file"],
      "params": [
        { "name": "metric", "description": "Sensor metric to retrieve" },
        { "name": "time_range", "description": "Date range" }
      ]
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

All output tools (`render_pdfs`, `make_playground`) share a single auto-numbered output
directory per orchestrator session (`output_<learner>_<NNN>/`), resolved on first use
and cached for the lifetime of that session.

After each agent call the orchestrator saves a `ProdTrace` to `traces/` via `save_trace()` from `traces.py`. No agent imports from `evals/` or `traces.py` directly — the orchestrator is the only integration point.

### Prompt versioning (`curriculum_agent/prompts/`)

Every agent-facing LLM template is a frozen **Prompt** Pydantic model: `name`, human `version`,
`template` string, optional `variables` list. Placeholders use **double curly braces**
(`{{variable}}`) so literal `{` `}` in JSON examples inside the template do not conflict with
substitution. At construction time each prompt registers with a process-wide **`registry`**
singleton (`curriculum_agent.prompts`). Identity:

| Field | Meaning |
|---|---|
| `hash` | SHA-256 of the stripped **template text only** (first 8 hex chars) — independent of `name` / `version` labels |
| `full_name` | `{name}-v{version}-{hash}` — stable fingerprint even if the version label is not bumped |

Agents call `prompt.render(key=value, …)`; missing declared variables raise `ValueError`.

**Registry hash:** `registry.registry_hash()` returns a 16-character aggregate hash over all
registered prompts (sorted by `full_name`). Any change to any imported prompt changes this value.
The eval harness uses it as part of the **generation cache key** so cached agent outputs are
invalidated whenever production or judge prompts change. The `registry_hash` is also stored on
every `ProdTrace` so you can tell whether a trace was produced with current or stale prompts.

Prompts are organised one module per agent phase (`concept.py`, `retrieval.py`, …). Importing a
prompt module instantiates the prompt objects at module load — only prompts from imported modules
appear in the registry.

### Pipeline (agent stages)

```
learner.json
    │
    ▼  Step 1
concept_agent       learner profile → list[Concept] with domain_examples + domain_exercises
    │               no resource store access — LLM derives concepts from course topic + domain
    │               → saved to WorkspaceStore
    │               → ProdTrace saved to traces/
    ▼  Step 2
retrieval_agent     driven by the concept list
    │               Pass A — per concept, in learner's native language:
    │                 Tavily: "{concept} tutorial explained"
    │                 YouTube Data API v3: "{concept} {native_language}"
    │               Pass B — per concept, domain-grounded:
    │                 Tavily: "{concept} {domain} {native_language}"  (authentic documents for VFS)
    │               Plus one general course-level Tavily search
    │               → LLM gate + summarise pages and videos (one_liner + summary_200)
    │               → Tavily images accepted from caption (no vision gate)
    │               → accepted resources saved to ResourceStore (per-learner chromadb)
    │               → ProdTrace saved to traces/
    ▼  Step 3
curriculum_agent    → CurriculumPlan header (title + description)
                    → list[Module]       ┐  one module per concept,
                    → list[AlignmentRow] ┘  sequenced by conceptual dependency
                         each saved individually to WorkspaceStore
    ▼  Step 4
materials_agent     per module (one concept each):
                      1. fetch resource candidates from ResourceStore (concept name only, top-12)
                      2. generate VFS data files tailored to that module's exercises
                      3. LLM reranking call — selects only genuinely relevant resources
                      4. write structured Markdown with six enforced sections:
                           ## The Problem          — domain scenario exposing the knowledge gap
                           ## How It Works         — intuitive explanation with domain analogy
                           ## Sources              — reranked, concept-relevant resources only
                           ## Check Your Understanding — 1–2 mechanism-testing questions (CCQ)
                           ## Guided Exercise      — step-by-step playground task using VFS files
                           ## Try It Yourself      — open-ended task + self-rubric (Did it work?)
                      → ModuleContent (markdown + vfs_files) saved to WorkspaceStore
                      → all VFS files merged into PlaygroundManifest singleton
                      → one ProdTrace per module saved to traces/
    │
    ▼  Step 5 (optional — criticise_and_rewrite_all / criticise_and_rewrite)
rewrite_agent       per module: reads draft markdown, critiques along pedagogical frameworks
                    as internal CoT, then produces an improved version in a single LLM call
                    → no structured output, no pass/fail gate
                    → updated ModuleContent saved back to WorkspaceStore
    │
    ├──────────────────────────────────────────────────┐
    ▼  Step 6                                         ▼  Step 7
renderer_agent      MD → HTML → PDF                playground_agent (can run in parallel with Step 6)
    │               (Playwright + paged.js)             1. LLM clustering: maps VFS files to domain agents
    ▼                                                   2. Writes physical VFS files to public/vfs/
output_<learner>_<NNN>/                                 3. Generates TypeScript tool files (one per agent)
  pdfs/                                                 4. Generates agents.ts with LLM-written system prompts
  markdown/                                             5. Validates with tsc --noEmit
                                                        ▼
                                               output_<learner>_<NNN>/
                                                 playground/          ← deployable copy
                                                   public/vfs/data/   ← physical VFS files
                                                   src/generated/     ← TS tools + agents + VFS
                                                   generated_manifest.json
```

### Resource retrieval design

Resources serve two distinct purposes that require different search strategies:

| Resource type | Purpose | Query style | Search tool |
|---|---|---|---|
| **Tutorial / conceptual** | Teach the AI concept to the learner | `"{concept} tutorial explained"` + `"{concept} {native_lang}"` | Tavily pages + YouTube |
| **Domain / authentic** | Ground VFS exercises in real-world documents | `"{concept} {domain} {native_lang}"` | Tavily pages only |

Searches run in the learner's **native language** (derived from `language_prompt`). The native-language
suffix (e.g. `ภาษาไทย` for Thai) is appended to YouTube queries and domain searches to surface
content the learner can read/watch without additional cognitive load.

Because some tutorial resources (e.g. a video on LLM fundamentals) are relevant to multiple
concepts, retrieval runs once across all concepts and stores everything in the per-learner
ResourceStore. Per-module reranking (Phase 4) then pulls and filters relevant resources for
each individual module.

### Source reranking in Phase 4

Before writing each module, `materials_agent` runs a **two-step source selection**:

1. **Embedding search** — queries the ResourceStore with the concept name only (no domain suffix),
   retrieves the top-12 candidates by cosine similarity.
2. **LLM reranking** — a separate structured-output LLM call receives the candidate summaries and
   the concept name/description, and returns only the URLs that genuinely teach that concept.
   Resources about unrelated subjects (e.g. food safety regulations when the concept is CoT Prompting)
   are dropped. Falls back to top-4 candidates if the reranker call fails.

This prevents the Sources section from citing topically irrelevant "nearest-neighbour" results
that happen to share domain keywords.

### Module section structure

Every module produced by `materials_agent` follows this fixed structure, written in the learner's
language (bilingual section headings where appropriate):

| Section | Content |
|---|---|
| **The Problem** | 2–4 sentence domain scenario — the learner feels the gap before the concept is named |
| **How It Works** | Concise intuitive explanation with a domain analogy; develops the concept seeds (150–250 words) |
| **Sources** | Reranked, concept-relevant reading/watching list — resources that actually teach this concept |
| **Check Your Understanding** | 1–2 CCQ questions unanswerable by guessing; test the mechanism in domain terms |
| **Guided Exercise** | Step-by-step playground task: starting state (VFS path + agent), numbered steps, expected outcome |
| **Try It Yourself** | Open-ended task; deliberately ambiguous; learner defines success criteria before querying; ends with self-rubric |

The self-rubric at the end of **Try It Yourself** contains:
- 2–3 countable checks (e.g. *"Did the agent identify items A, B, C?"*, *"How many corrections did you make?"*)
- 1 professional judgment question (*"Does this output make sense to you as a [domain] professional?"*)

VFS files are generated **per module** and placed under `/data/<module_id>/` — they are tailored to
what that module's exercises actually require. All module VFS files are merged into the
`PlaygroundManifest` singleton at the end of Phase 4.

### Rewrite agent — quality improvement

`rewrite_agent.py` replaces the old judge/rewrite cycle. Rather than scoring against pedagogical frameworks and gating on a pass/fail verdict, the rewrite agent reads a draft module, uses the same frameworks as **internal chain-of-thought scaffolding** ("debate with yourself along these lenses before rewriting"), and produces an improved module in a single LLM call.

The frameworks used as CoT thinking guides:

| Framework | What the LLM checks internally |
|---|---|
| Bloom arc | Does the module move awareness → understanding → reflection → application? |
| Info gap | Does "The Problem" make the learner feel the gap *before* naming the concept? |
| ZPD / i+1 | Is the explanation pitched at exactly the right level for this specific learner? |
| Kolb's Experiential Cycle | Are all four modes present — experience, reflection, abstraction, experimentation? |
| Constructive Alignment | Do the exercises actually test the stated concept, not something adjacent? |
| Self-rubric quality | Are "Did it work?" checks concrete, countable, and self-assessable? |
| Cultural fit | Are examples relevant and non-stereotyping for this learner's domain? |

No structured output, no `passed: bool`. **Scoring is the eval system's job; improving content is the rewrite agent's job.** The eval metrics use the same framework names as scoring criteria; the rewrite agent uses them as a thinking guide. The two systems are independent.

---

### Key files

#### `models.py`
Pydantic models shared across all agents:

| Model | Purpose |
|---|---|
| `AgentParam` | One parameter of a domain agent spec (`name` + `description`) |
| `DomainAgentSpec` | A domain agent entry in `learner.json` — `id`, `description`, `tools`, `params` |
| `LearnerProfile` | Full learner config loaded from `learner.json` |
| `Resource` | A concept reference — `type`, `url`, `title`, `description`, `concept_tags` |
| `Concept` | A learning concept — see field notes below |
| `AlignmentRow` | One row of the constructive alignment table |
| `Module` | One concept, one module — `concept: str` + `sequence: int` |
| `CurriculumPlan` | Curriculum header — **title and description only** |
| `VFSFile` | A virtual filesystem file (`path` + `content`) |
| `ModuleContent` | A module's Markdown source + resource URLs + per-module VFS files |
| `PlaygroundManifest` | Merged VFS files + domain agent specs — singleton in WorkspaceStore |
| `ConceptListResponse` | Structured-output wrapper for `concept_agent` |
| `VFSFilesResponse` | Structured-output wrapper for VFS file generation |
| `ResourceAnalysis` | LLM gate + summarisation result for pages and videos |
| `RetrievedResource` | Fully processed resource — all disclosure tiers (`one_liner`, `summary_200`, `full_text`) |
| `ResourceRerankResult` | Structured-output wrapper for the materials-agent reranker (`selected_urls: list[str]`) |
| `ToolParam` | One parameter of a generated domain tool (`name` + `description`) |
| `ToolSpec` | Full spec for one generated domain tool — produced by the clustering LLM call |
| `PlaygroundClusterResult` | Output of the clustering call: tool specs, unassigned files, agent system prompts |

> **`CurriculumPlan` note:** Holds only `title` and `description`. Modules and alignment rows are
> stored as individually addressable documents. To read the full curriculum combine
> `get_singleton(CurriculumPlan)` with `list_all(Module)` and `list_all(AlignmentRow)`.

**`Concept` field notes:**
- `description` — technical definition of the concept
- `domain_examples` — `list[str]`: **seeds** — 2–4 concrete illustrations of the concept in the learner's own domain (not generic AI examples). The materials agent develops these into the *How It Works* section. e.g. for RAG + milling: *"injecting this morning's QC sensor readings into a prompt before asking the model to flag anomalies"*.
- `domain_exercises` — `list[str]`: **seeds** — 2–3 specific hands-on tasks the learner can complete in their domain. The materials agent develops these into the Guided and Free exercises.
- `references` — always an empty list; resources live in the ResourceStore (chromadb) and are queried per-module during writing, not stored back on Concept objects.

**`Module` field notes:**
- `concept: str` — the single concept this module teaches (one module per concept).
- `sequence: int` — ordering within the course. Modules are sequenced by conceptual dependency (foundational first), not by Bloom level.
- The Bloom arc is the **internal structure of each module** (Problem → Explanation → CCQ → Guided → Free), not a property of the module itself.

**`AlignmentRow` field notes:**
- `means` — `list[str]`: ordered learning activities for this concept. Must vary across modules — no two modules should share the same exercise type or primary playground agent.
- `learner_action` — what the learner concretely does at the end of these activities.
- `outcome` — measurable learning outcome; one observable capability statement.
- The full alignment table is passed to the materials agent when writing each module, so the writer can avoid repeating exercise patterns already allocated to other modules.

#### `llm.py`
Two async functions backed by **Gemini** via `langchain_google_genai`:

```python
await chat(messages, schema=..., tools=..., image_bytes=..., temperature=..., max_tokens=..., log_prefix=...)
await chat_agentic(lc_messages, tools=..., log_prefix=..., temperature=..., max_tokens=...)
```

| Function | Use case | Returns |
|---|---|---|
| `chat()` | All agent LLM calls — takes plain `list[dict]` messages | `str` or Pydantic `T` (structured output) |
| `chat_agentic()` | Orchestrator tool loop + data_agent — takes langchain `BaseMessage` objects | `AIMessage` with `.tool_calls` |

| `chat()` parameter | Effect |
|---|---|
| `schema: Type[T]` | Structured output — result validated into a Pydantic model, returns `T` |
| `tools: list` | Bind tools to the model for tool-calling flows |
| `image_bytes: bytes` | Embed image into the last user message (vision) |
| `log_prefix: str` | Caller-supplied prefix for the structured log ID (see below) |

**Structured log IDs**

Every call is appended to `curriculum_agent/logs/llm_calls.txt`. Each entry header carries a structured ID built in layers — each layer appends its name before passing down to `chat()`:

```
==== 2026-05-03 00:39:00  [a3f1c2e4-1-materials_agent-17]  [chat+schema]  model=gemini-2.0-flash ====
```

| Layer | Produces | Example |
|---|---|---|
| Module load | `_PROCESS_HASH` — 8-char hex from `uuid4()`, fixed per process | `a3f1c2e4` |
| `make_log_prefix(n)` | `{hash}-{user_input_number}` (0 = startup greeting, 1+ = user turns) | `a3f1c2e4-1` |
| Agent entry point | `f"{log_prefix}-{agent_name}"` | `a3f1c2e4-1-materials_agent` |
| `chat()` / `chat_agentic()` | `f"{log_prefix}-{call_number}"` (process-wide monotonic counter) | `a3f1c2e4-1-materials_agent-17` |

`make_log_prefix(user_input_number)` is exported from `llm.py`; the orchestrator calls it to start a new chain at each user turn. All `run_*` agent functions accept `log_prefix: str = ""` and extend it with their own name before forwarding to `chat()`. If an agent were to call another agent the chain extends automatically (e.g. `…-materials_agent-concept_agent-42`).

Required env vars: `GOOGLE_API_KEY`, `TAVILY_API_KEY`, `YOUTUBE_API_KEY`. Optional: `GEMINI_MODEL` (default `gemini-2.0-flash`).

#### `prompts/__init__.py`
Defines **`Prompt`** (frozen Pydantic model with `render()`), **`PromptRegistry`**, and the
global **`registry`** singleton. All prompt modules import from here; agent code imports concrete
prompts from `curriculum_agent.prompts.<module>`.

#### `workspace_store.py`
Per-learner JSON document store. Layout: `curriculum_agent/workspaces/<learner>/`.

Two document kinds:

| Kind | Types | API |
|---|---|---|
| **List** | `Concept`, `Module`, `AlignmentRow`, `ModuleContent` | `save`, `get`, `list_all`, `update`, `delete`, `replace_all` |
| **Singleton** | `LearnerProfile`, `CurriculumPlan`, `PlaygroundManifest` | `upsert_singleton`, `get_singleton` |

Each list-type document is a separate JSON file, addressable by a natural ID (slugified name for
concepts, module IDs for modules, etc.). No network calls — pure file I/O with Pydantic serialisation.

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
Plain Python functions that expose the full workspace surface to an orchestrator LLM. Each function
has a docstring written for LLM consumption.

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
| Module contents | `list_module_contents`, `get_module_content`, `update_module_content`, `delete_module_content` |
| Resources (chromadb) | `list_resources`, `get_resource`, `search_resources`, `delete_resource` |

#### `orchestrator.py` ✦ primary entry point

Conversational `> ` interface.

```
python -m curriculum_agent.orchestrator --profile ../learner.json [--out ./output]
```

The orchestrator LLM holds a persistent conversation (context never compressed in v1). It greets
with a workspace status summary so it always knows what has already been done. All LLM calls go
through `chat_agentic()` from `llm.py` — the orchestrator has no local LLM factory of its own.

The output directory (`output_<learner>_<NNN>/`) is resolved once on first use within a session
and shared by all output tools — `render_pdfs` and `make_playground` always land in the same directory.

After each agent call, the orchestrator saves a `ProdTrace` to `traces/`. For `launch_writer_agent`, one trace is saved per module (the fetched resource candidates are included in `case.input` so the trace is fully self-contained for offline scoring).

**Slash commands** (intercepted before the LLM):

| Command | Effect |
|---|---|
| `/full_run` | Injects a step-by-step planning prompt — the LLM calls tools in sequence |
| `/status` | Prints a workspace summary and loads it into context |
| `/help` | Lists commands and available tools |

**Orchestrator tools** (9 total):

| Tool | What it does |
|---|---|
| `launch_concept_agent()` | Generates concept list from learner profile; saves to workspace + trace |
| `launch_retrieval_agent()` | Concept-driven web + YouTube search; requires concepts in workspace; saves trace |
| `launch_curriculum_agent(critique?)` | Generates/revises curriculum; returns plan + module/concept list |
| `launch_writer_agent(module_ids?)` | Writes all or specific modules (structure + VFS); saves one trace per module |
| `criticise_and_rewrite_all()` | Rewrites all modules via rewrite_agent (critique + improve in one call) |
| `criticise_and_rewrite(module_id)` | Rewrites one module via rewrite_agent |
| `render_pdfs()` | Renders Markdown → PDF; returns output path |
| `make_playground()` | Generates deployable learner playground; requires writer agent to have run |
| `data_agent(query)` | Separate mini-LLM session with all workspace CRUD tools |

The `data_agent` tool keeps the orchestrator context lean: only 9 high-level tools live there,
while the data agent handles all fine-grained reads/writes internally.

#### `agents/concept_agent.py`
Step 1 — runs **before** retrieval.

Generates the concept list from the learner profile alone (name, background, domain, course_topic,
language_prompt). No resource store access — the LLM derives concepts from its knowledge of the
course topic, grounded in the learner's domain context via the profile.

```python
concepts = await run_concept_agent(profile, log_prefix=...)
```

Each concept has:
- `description` — technical definition
- `domain_examples` — seeds: how the concept appears in the learner's actual domain work
- `domain_exercises` — seeds: specific hands-on tasks a professional in that domain can do
- `references` — always an empty list; resources live in the ResourceStore (chromadb) and are never written back to Concept objects

The Bloom progression is the **internal structure of each module**, not a property of concepts.

#### `agents/retrieval_agent.py`
Step 2 — runs **after** concept_agent, driven by the concept list.

```python
resources = await run_retrieval_agent(profile, concepts, store, log_prefix=...)
```

Builds language-aware queries for each concept (English technical term + native-language suffix
extracted from `profile.language_prompt`), then runs two passes:

| Pass | Query template | Tool | What it finds |
|---|---|---|---|
| **A — Tutorial** | `"{concept} tutorial explained"` | Tavily pages | Explanations, guides, blog posts |
| **A — Video** | `"{concept} {native_lang}"` | YouTube Data API v3 | Lecture videos in the learner's language |
| **B — Domain** | `"{concept} {domain} {native_lang}"` | Tavily pages | Authentic domain documents for VFS exercises |

Plus one general Tavily search at the course topic level. All passes run for every concept;
duplicate URLs are deduplicated before processing.

Pages and videos are gated by an LLM `ResourceAnalysis` call (gate + one_liner + summary_200).
Images are accepted directly from Tavily captions. Only resources that pass the gate are saved
to the ResourceStore.

#### `agents/curriculum_agent.py`
Step 3. Produces or revises the curriculum:

```python
plan, modules, alignment_rows = await run_curriculum_agent(profile, concepts, log_prefix=...)
```

One module is created per concept. Modules are sequenced by conceptual dependency (prerequisite
concepts first). The alignment table is the planning skeleton for the course — its `means` lists
must vary across all rows so no two modules use the same exercise type or primary playground agent.

#### `agents/materials_agent.py`
Step 4. Two public functions:

| Function | Purpose |
|---|---|
| `run_materials_agent(profile, modules, concepts, store, alignment_rows, log_prefix=...)` | Write all modules + generate per-module VFS files (production entry point). Returns `(module_contents, manifest, candidates_by_module_id)` — the third element maps each module id to the fetched `RetrievedResource` list so the orchestrator can build complete `ProdTrace` objects. |
| `write_module_content(profile, module, concept, resource_candidates, alignment_rows, log_prefix=...)` | Write a single module from pre-fetched candidates — **no `ResourceStore` required** (eval entry point used by `module_content` suite) |

Per module, the agent runs **three sequential LLM calls**:
1. **VFS generation** — produces 2–4 data files under `/data/<module_id>/` matched to the module's exercise needs
2. **Reranking** — given candidate `RetrievedResource` objects (top-12 from the store in production; provided directly by the caller in `write_module_content`), an LLM selects only those genuinely relevant to the concept (`ResourceRerankResult`)
3. **Module writing** — produces the six-section Markdown, receiving: the reranked source list, VFS file paths, the full alignment table (variety guard), and the concept seeds

`write_module_content` is the pure interface used by the eval harness: the caller supplies `resource_candidates` (a flat list of `RetrievedResource` objects), so no Chroma DB is needed at eval time. `run_materials_agent` fetches candidates from the store automatically and then delegates to the same internal write path.

The concept lookup uses a fuzzy prefix match to tolerate minor name variations between the
curriculum agent's module output and the concept agent's stored names (common with bilingual names
like `"AI Agents (เอเจนต์ AI)"`).

#### `agents/rewrite_agent.py`
Step 5 — optional quality improvement pass, triggered by `criticise_and_rewrite` or `criticise_and_rewrite_all`.

```python
revised = await rewrite_module(profile, module, concept, content, alignment_rows, log_prefix=...)
```

Single LLM call: reads the draft markdown, works through pedagogical frameworks as internal CoT, and returns an improved `ModuleContent`. No structured output, no pass/fail gate, no ResourceStore access. VFS file paths and source URLs are preserved from the original.

This replaces the old `judge_agent` critique/rewrite cycle. The distinction: **scoring** (measuring quality numerically) is the eval system's job; **improving** content is the rewrite agent's job. The two use the same pedagogical frameworks but for different purposes.

#### `agents/playground_agent.py`
Step 7 — runs **after** `materials_agent` (which produces the `PlaygroundManifest` singleton).
Can run in parallel with `renderer_agent` since both depend only on module content.

```python
result = await run_playground_agent(profile, ws, out_dir, log_prefix=...)
```

Steps:
1. Read `PlaygroundManifest` from `WorkspaceStore.get_singleton(PlaygroundManifest)`.
2. Run LLM **clustering call** (`PlaygroundClusterResult`) — maps VFS files to domain agents and
   identifies files not owned by any tool (`unassigned_files`). Also generates a rich system prompt
   for each domain agent referencing its specific files.
3. Copy the shared `playground/` template into `out_dir/playground/` (excludes `node_modules`).
4. Write physical VFS files to `out_dir/playground/public/vfs/` (paths mirror the manifest, e.g.
   `/data/M6/sensor.json` → `public/vfs/data/M6/sensor.json`).
5. Generate `src/generated/vfs.ts` — all VFS content as a static `Record<string, string>`.
6. Generate `src/generated/tools/<tool_id>.ts` — one TypeScript `AgentTool` per domain agent,
   embedding only its assigned files. Tool handlers return all assigned file content with params
   as context; the LLM does the actual analysis.
7. Generate `src/generated/tools/index.ts` — re-exports all generated tools as `GENERATED_TOOLS`.
8. Generate `src/generated/agents.ts` — `GENERATED_AGENT_DEFS` with LLM-written system prompts.
9. Write `generated_manifest.json` for auditing (tool specs, unassigned files, warnings).
10. Validate with `tsc --noEmit` (best-effort; warns if tsc not found).

The generated playground is self-contained: `cd out_dir/playground && npm install && npm run dev`.

#### `tools/youtube_search.py`
Searches YouTube via the **YouTube Data API v3** (`/youtube/v3/search`) using `httpx`.
Returns video metadata (title, URL, video_id) which is then used to fetch transcripts via
`YouTubeTranscriptApi`. Supports optional Webshare proxy for transcript reliability.

Requires `YOUTUBE_API_KEY`. Returns `[]` gracefully if the key is absent.

```python
results = youtube_search(query, max_results=6, languages=["th", "en"])
# → list of {url, title, video_id, transcript, language}
```

---

## Evals — `evals/`

Top-level package (alongside `curriculum_agent/`). Offline evaluation runs **datasets** of
`EvalCase` inputs through a **generate** function, then a **score** pass using one or more
**EvalMetric** async functions (each returns a dict of scalar scores — typically floats and
booleans).

**Dependency direction:** `evals/` imports from `curriculum_agent/` (suites call agent functions)
and from `traces.py` (shared models). `curriculum_agent/` never imports from `evals/`.

Design principles:

- **Separate generate from score** — generation results are written to `evals/cache/` keyed by
  `(registry_hash, input_hash)` where `input_hash` is derived from the JSON-serialised case input.
  Re-running scores metrics without re-calling Tavily/YouTube/agents unless the cache misses.
- **Judge prompts are Prompts too** — eval metrics define their own `Prompt` objects so judge instructions participate in `registry.registry_hash()` and cache invalidation.
- **Cases processed sequentially** — the runner loops cases one after another (async functions,
  single concurrency) to keep cost and rate limits predictable.
- **Provenance matching** — each suite declares `SCORES_OUTPUTS_FROM` (a fully-qualified function name). `load_traces(provenance=SCORES_OUTPUTS_FROM)` returns only the prod traces that suite can score, without any explicit registration.

**CLI**

```
python -m evals.run_eval --eval retrieval [--cases N]
python -m evals.run_eval --list
```

**Layout**

| Path | Role |
|---|---|
| `datasets/*.json` | Named datasets with a `cases` array (`id`, `description`, `input`, optional `metadata`) |
| `metrics/<name>.py` | `EvalMetric` callables + any LLM-judge `Prompt` definitions |
| `suites/<name>.py` | Wires dataset loading → `generate(case)` → `run_eval(...)`; declares `SCORES_OUTPUTS_FROM` |
| `runs/*.json` | One JSON record per run: per-case scores, aggregated means, `prompt_registry_hash`, `prompt_versions` |

Datasets are expected to **grow over time** (add a case when production or an eval surfaces a
failure). There is no separate dataset version field — drill-down is by case id and cached
artefacts.

**Existing suites**

| CLI name | `EVAL_NAME` | `SCORES_OUTPUTS_FROM` | Dataset | Generate boundary |
|---|---|---|---|---|
| `retrieval` | `retrieval_quality` | `run_retrieval_agent` | `learner_profiles_v1` | Needs live `ResourceStore` (Chroma) — use per-case namespace |
| `concept` | `concept_quality` | `run_concept_agent` | `learner_profiles_v1` | Pure — only `profile` from case input; no store |
| `module_content` | `module_content_quality` | `write_module_content` | `module_content_v1` | Pure — `resource_candidates` pre-fetched in case input; no store |

**Metrics by suite**

`retrieval_quality`: `relevance`, `coverage` (LLM judge) · `min_resources`, `type_coverage` (deterministic)

`concept_quality`: `pedagogical_quality` (LLM — ZPD/i+1, Constructive Alignment, Tyler's Rationale, Threshold Concepts, Progression Coherence) · `exhaustiveness` (LLM — model generates its own ideal list then compares) · `concept_count`, `domain_seeding` (deterministic)

`module_content_quality`: `pedagogical_quality` (LLM — Bloom arc + info gap, learner calibration, Kolb cycle, exercise chain, self-rubric quality) · `resource_integration` (LLM — image relevance, source precision) · `section_completeness`, `ccq_count`, `has_embedded_image`, `has_vfs_files` (deterministic)

### Runner — `evals/runner.py`

Three composable functions plus two orchestrated flows:

| Function | Purpose |
|---|---|
| `generate_all(cases, generate_fn, cache, reg_hash)` | Call the generate function per case; handles cache hits and `forced_output` dataset overrides |
| `score_all(case_outputs, metrics)` | Run all metrics on each `(case, output)` pair; returns `list[CaseResult]` |
| `aggregate(case_results)` | Compute per-metric means across all cases |
| `run_eval(...)` | Standard flow: `generate_all → score_all → aggregate → persist` |
| `score_traces(traces, metrics, eval_name)` | Score prod traces without generation; loads `ProdTrace` objects from `traces/` and calls `score_all` directly |

`score_traces` is the bridge between production observability and offline eval. Once traces have human annotations, the human scores and LLM judge scores can be compared across the same completions to calibrate eval metrics against human judgement.

### `evals/models.py`

Owns eval-specific models only: `CaseResult`, `EvalMetric`, `EvalRun`. The shared models (`EvalCase`, `HumanAnnotation`, `ProdTrace`) live in root `traces.py` and are re-exported here for backwards compatibility.

---

## TypeScript playground — `playground/`

The `playground/` directory is the **shared template**. It is never run directly in production —
`make_playground` copies it into `output_<learner>_<NNN>/playground/` and overwrites the
`src/generated/` stubs with learner-specific content before the learner runs it.

### Running the playground

The playground has two local modes plus Firebase deployment, all sharing the same `app.ts` route surface.

```powershell
# Dev mode — Hono web server + chat UI (http://localhost:3000)
cd output_Miss_K_001\playground
npm install
npm run dev

# MCP mode — exposes all tools as an MCP server over stdio
npm run mcp
```

```powershell
# Production build (local)
npm run build        # tsc + copies index.html to dist/client/
npm start
```

```powershell
# Firebase deployment (Blaze plan required — free-tier allowances cover typical learner use)
# 1. Fill in .firebaserc with your Firebase project ID
# 2. Log in once:  firebase login
# 3. Grant public invoke access once (first deploy only):
#    gcloud functions add-iam-policy-binding api --region=us-central1 \
#      --member="allUsers" --role="roles/cloudfunctions.invoker" --project=<project-id>
npm run deploy:firebase   # build + firebase deploy
```

The learner enters their Google API key in the sidebar (BYOK). The key is held in browser session
memory only and never written to disk or local storage.

**Firebase deployment architecture:**
- Firebase Hosting serves `dist/client/index.html` (static).
- All `/api/**` requests are rewritten to a Gen 1 Cloud Function (`api`) running the Hono app.
- SSE streaming (`/api/chat`) passes through Firebase Hosting rewrites without buffering because
  the proxy honours `Content-Type: text/event-stream`.
- Agent sessions and memory are in-process. Sessions survive within a warm function instance but
  are lost on cold start. Memory is written to `/tmp/memory.json` (writable in Cloud Functions)
  instead of the local filesystem. Neither limitation affects typical learner use.

#### On Windows — SSL proxy note

If `npm install` fails with `UNABLE_TO_VERIFY_LEAF_SIGNATURE` (corporate SSL proxy), run once:

```powershell
npm config set strict-ssl false
```

#### Cursor MCP config (`.cursor/mcp.json`)

Because Cursor's `cwd` field is unreliable on Windows, use absolute paths and invoke the tsx CLI
directly via `node` (avoids the bash `.bin/tsx` wrapper):

```json
{
  "mcpServers": {
    "ai-trainer-playground": {
      "command": "node",
      "args": [
        "C:\\<path>\\playground\\node_modules\\tsx\\dist\\cli.mjs",
        "C:\\<path>\\playground\\src\\mcp_server.ts"
      ]
    }
  }
}
```

### MCP server — `src/mcp_server.ts`

Started with `npm run mcp`. Connects via stdio and registers every tool in `ALL_TOOLS` as an MCP
tool with the same name, description, and parameters.

**Purpose:** lets an external model (e.g. a Cursor agent) attempt the playground exercises using
the exact same tool surface available to the learner — a quick way to verify whether the generated
exercises are actually solvable with the provided tools and VFS data.

**Tools exposed** (same set as `ALL_TOOLS` in `domain_agents/index.ts`):

| Tool | Source |
|---|---|
| `list_files` | `tools/vfs.ts` |
| `read_file` | `tools/vfs.ts` |
| `save_memory` | `tools/memory.ts` |
| `recall_memory` | `tools/memory.ts` |
| `list_memories` | `tools/memory.ts` |
| `<domain_tool_id>` | `generated/tools/<id>.ts` (one per domain agent) |

Schema conversion: TypeBox `TObject` schemas are walked property-by-property and converted to Zod
shapes for MCP registration. All current playground tools use `Type.String` fields only, so the
converter is a simple loop.

### `src/app.ts` — shared Hono application

All `/api/*` routes, agent registries, and session management live here. Imported by both
`server.ts` (local dev) and `firebase_function.ts` (Cloud Function). Exports `app`,
`agentRegistry`, and `MODEL_ID`.

### `src/server.ts` — local dev entry point

Thin wrapper around `app.ts`. Adds `serveStatic` for `/assets/*` and a `/*` catch-all that serves
`src/client/index.html`. Calls `serve()` from `@hono/node-server`. Not used in Firebase deployment.

### `src/firebase_function.ts` — Cloud Function entry point

Wraps `app.ts` as a Firebase Gen 1 HTTPS function using `getRequestListener` from
`@hono/node-server`. Configured with a 300 s timeout and 512 MB memory. `package.json`'s `main`
field points to the compiled output (`dist/firebase_function.js`) so the Firebase CLI finds the
function automatically.

Firebase Hosting rewrites `/api/**` to the function and preserves the full path, so the Hono app
receives `/api/...` routes unchanged — no path-stripping wrapper is needed.

#### API surface (`app.ts`)

Hono app, runs on `http://localhost:3000` by default (local) or behind Firebase Hosting rewrites.

| Endpoint | Method | Description |
|---|---|---|
| `/api/chat` | POST | SSE stream — `{ agent_id, message }` + `x-api-key` header → events (`delta`, `tool_start`, `tool_end`, `done`, `error`) |
| `/api/agents` | GET | List all agents (default + domain) |
| `/api/agents/:id` | GET | Get a single agent definition |
| `/api/agents/:id` | PUT | Create or update a domain agent definition (learner-writable) |
| `/api/tools` | GET | List all available tool names |
| `/api/vfs/list` | POST | `{ path }` → array of entries |
| `/api/vfs/read` | POST | `{ path }` → file content string |
| `/api/memory` | GET | All stored memories as `{ key: value }` |
| `/api/memory/save` | POST | `{ key, value }` |
| `/api/memory/recall` | POST | `{ key }` → value |
| `/api/memory/:key` | DELETE | Remove a memory entry |
| `/*` | GET | Serves `src/client/index.html` (local dev only; Firebase Hosting serves this in deployment) |

The API key is read from the `x-api-key` request header and falls back to `GOOGLE_API_KEY` env var.
If neither is present, `/api/chat` returns 401. Starting the server without an env key is allowed
(BYOK mode — learner provides the key via the UI).

The model is `gemini-2.5-flash-lite` by default; override with the `GEMINI_MODEL` env var.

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
- Grants only the tools listed in `def.tools` — built-in tools plus any generated domain tools
- `ALL_TOOLS` merges `GENERATED_TOOLS` (from `src/generated/tools/index.ts`) over the built-in set

#### `registry.ts`
Loads domain agent definitions in priority order:
1. `GENERATED_AGENT_DEFS` from `src/generated/agents.ts` (non-empty after `make_playground`)
2. Legacy `output/playground_manifest.json` on disk
3. Built-in milling demo defaults

### Tools

#### `src/tools/vfs.ts`
Virtual filesystem. Resolves VFS content in priority order:
1. `GENERATED_VFS` from `src/generated/vfs.ts` (non-empty after `make_playground`)
2. Legacy `output/playground_manifest.json` on disk
3. Built-in milling demo data (`DEFAULT_VFS`)

Two tools exposed to all LLM agents:
- `list_files(path)` → newline-separated list of entries
- `read_file(path)` → file content (or error message)

#### `src/tools/memory.ts`
In-process `Map<string, string>` persisted to `playground/memory.json`.
Detects Cloud Functions environment (`FUNCTION_NAME` env var) and writes to `/tmp/memory.json`
instead to respect the read-only filesystem.

Three tools:
- `save_memory(key, value)` — overwrites existing
- `recall_memory(key)` → value or "not found" message
- `list_memories()` → all keys

### Generated content — `src/generated/`

These files are stubs in the shared template and are overwritten by `playground_agent` during
`make_playground`. Do not edit them manually in a generated playground — re-run `make_playground`.

| File | Content |
|---|---|
| `vfs.ts` | `GENERATED_VFS` — all learner VFS files as a static TS Record |
| `agents.ts` | `GENERATED_AGENT_DEFS` — domain agent definitions with LLM-written system prompts |
| `tools/index.ts` | `GENERATED_TOOLS` — re-exports all generated domain tools |
| `tools/<tool_id>.ts` | One `AgentTool` per domain agent; embeds its assigned VFS file contents |

Physical copies of VFS files also live under `public/vfs/` for browsability.

### Client — `src/client/index.html`

Single-file SPA (no build step). Dark-theme chat UI:
- **Left sidebar** — agent switcher (overlord, review, domain agents) + **+ New Agent** button + memory inspector + **API key panel** (BYOK)
- **Main area** — chat messages with user/assistant bubbles, tool-call chips (amber while running, green when done), typing indicator
- **Input** — auto-resizing textarea, Enter to send / Shift+Enter for newline
- **Agent builder modal** — learner writes system prompt, sets tool permissions, defines context variable names; saves to `PUT /api/agents/:id`
- **Memory panel** — live list of all stored memories with per-entry delete buttons; refreshes after each agent turn
- **API key** — entered in sidebar, held in JS session memory only, sent as `x-api-key` header on every `/api/chat` request
