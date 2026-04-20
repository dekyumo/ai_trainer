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
│   ├── harness.py                      # CLI entry point (runs the full pipeline)
│   ├── models.py                       # Shared Pydantic data models
│   ├── llm.py                          # Gemini client (langchain_google_genai) + LLM call logger
│   ├── research_store.py               # chromadb embeddings store
│   ├── requirements.txt
│   ├── agents/
│   │   ├── search_agent.py             # Phase 0 — web/YouTube/image ingestion
│   │   ├── concept_agent.py            # Phase 1 — concept list from research store
│   │   ├── curriculum_agent.py         # Phase 2 — alignment table + material manifest
│   │   ├── judge_agent.py              # Phases 3/5 — pedagogical quality gates
│   │   ├── materials_agent.py          # Phase 4 — write + rewrite Markdown modules + VFS fake data
│   │   └── renderer_agent.py           # Phase 6 — MD → HTML → PDF
│   ├── logs/
│   │   ├── llm_calls.txt               # Auto-generated: every LLM call appended with ==== separators
│   │   └── curriculum_plan.json        # Auto-generated: approved curriculum plan dumped before phase 4
│   └── tools/
│       ├── web_search.py               # DuckDuckGo web search + page text fetch
│       ├── youtube_search.py           # YouTube search + Webshare-proxy-aware transcript fetch
│       └── image_search.py             # DuckDuckGo image search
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

### Pipeline

```
learner.json
    │
    ▼  Phase 0
search_agent        web + YouTube transcripts + images
    │               → pushed into research_store (chromadb on disk)
    ▼  Phase 1
concept_agent       semantic queries to research_store
    │               → list of Concept objects (name, tags, bloom_level, references)
    ▼  Phase 2
curriculum_agent    → CurriculumPlan
                        • alignment table: concept | means | learner action | outcome | process
                        • required_materials list (pdfs, fake_docs, tool_specs, agent_specs)
    │
    ▼  Phase 3
judge_agent         multi-framework evaluation (see below)
    │  fail + critique → back to curriculum_agent (≤3 auto retries, then human gate)
    │  pass
    │               → logs/curriculum_plan.json  (approved plan dumped for inspection)
    ▼  Phase 4
materials_agent     per-module Markdown (language-prompt-aware, resource links)
                    + VFS fake data files (LLM-generated, domain-appropriate)
    │
    ▼  Phase 5
judge_agent         per-module content quality gate
    │  fail + critique → rewrite_module (≤3 auto retries, then human gate)
    │                    rewriter receives previous Markdown + full critique + suggestions
    │  all pass
    ▼
judge_agent         full-set coherence pass — no repetition, smooth arc
    │  fail + critique → rewrite_module on flagged modules (≤3 retries, then human gate)
    │  pass
    ▼  Phase 6
renderer_agent      MD → HTML → PDF  (Playwright + paged.js + modern-style.css)
    │
    ▼
output/
  pdfs/                   one PDF per module
  markdown/               source Markdown
  curriculum_plan.json    full alignment table
  playground_manifest.json  VFS files + domain agent specs → consumed by playground
```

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
| `Concept` | A learning concept with `bloom_level`, `tags`, `references`, `prerequisite_concepts` |
| `AlignmentRow` | One row of the constructive alignment table (see field notes below) |
| `CurriculumPlan` | Full plan: modules + alignment table + required materials |
| `Module` | A grouping of concepts with `sequence` order |
| `MaterialSpec` | An item in the required materials list (`pdf`, `fake_doc`, `tool_spec`, `agent_spec`) |
| `JudgeVerdict` | `passed`, `score`, per-framework results, critique, suggestions |
| `ModuleContent` | A module's Markdown source + resource URLs |
| `PlaygroundManifest` | VFS files + domain agent specs, written to `output/playground_manifest.json` |
| `ConceptListResponse` | Structured-output wrapper for `concept_agent` |
| `VFSFilesResponse` | Structured-output wrapper for VFS file generation |

**`AlignmentRow` field notes:**
- `means` — `list[str]`: an ordered sequence of learning activities for a concept, designed to move the learner up Bloom's hierarchy step by step (e.g. `["introductory video", "concept reading", "playground exercise with sensor_agent"]`). A concept is expected to have several activities, not one.
- `process` — `str`: a free-text, learner-centric description of how the learner experiences and integrates the concept. Not a closed Kolb label — describes the actual journey from the learner's perspective.

#### `llm.py`
Three helper coroutines used by all agents, backed by **Gemini** via `langchain_google_genai`:
- `chat(messages)` — plain text response
- `chat_json(messages)` — parsed JSON response (uses `response_mime_type: application/json`); kept for legacy use
- `chat_structured(messages, schema)` — response validated into a Pydantic model via `with_structured_output`; preferred for all structured outputs

Every call is appended to `curriculum_agent/logs/llm_calls.txt` with `====` separators (timestamp, model, all messages, response).

Required env var: `GOOGLE_API_KEY`. Optional: `GEMINI_MODEL` (default `gemini-2.0-flash`).

#### `research_store.py`
Wraps a **chromadb** `PersistentClient` with **local** `sentence-transformers` embeddings (`all-MiniLM-L6-v2` — no API key needed, model cached on first run).
- `add(url, title, content, source_type, concept_tags)` — upserts by URL hash, truncates at 12 000 chars
- `query(text, top_k)` — returns top-K semantically similar documents with score
- Persists to `curriculum_agent/.research_db/` — subsequent runs reuse it with `--skip-search`

#### `harness.py`
CLI orchestrator. Usage:
```
python -m curriculum_agent.harness --profile ../learner.json --out ../output [--skip-search]
```
Implements the retry/human-gate loop: auto-retries up to 3 times on judge failure,
then prints the full critique and asks `[y/N]` to override.

After the curriculum judge passes, the approved plan is dumped to `logs/curriculum_plan.json`
before any module writing begins — useful for inspecting or debugging the plan independently.

On module or coherence judge failure, calls `rewrite_module` (not `_write_module`) so the
LLM receives the previous draft and the judge's critique on every retry — each attempt
has the full context of what was wrong and what to improve.

#### `agents/curriculum_agent.py`
Produces or revises a `CurriculumPlan`. The system prompt informs the model that an **AI playground** is available as a first-class teaching tool: learners can chat with domain agents (e.g. `sensor_agent`, `contract_agent`) and browse virtual domain data files via `list_files` / `read_file`. The curriculum is expected to include playground-based exercises in the `means` sequences where hands-on experimentation adds value.

#### `agents/materials_agent.py`
Two public functions:

| Function | Purpose |
|---|---|
| `run_materials_agent(profile, plan, concepts, store)` | First-pass write of all modules + VFS fake data |
| `rewrite_module(profile, module, concepts, previous_content, critique, suggestions, store)` | Targeted rewrite of a single failing module |

`rewrite_module` uses a dedicated `_REWRITE_SYSTEM` prompt (editor mode, not first-draft mode) and
builds the user message as: language instructions → learner context → **REVIEWER CRITIQUE** →
**SUGGESTED IMPROVEMENTS** → **PREVIOUS MODULE** → additional research snippets. This gives the
model everything it needs to make substantive improvements rather than regenerating from scratch.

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
