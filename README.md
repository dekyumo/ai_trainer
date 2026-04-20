# AI Trainer

A two-part system that generates personalised AI-learning courseware and
provides a web playground for hands-on experimentation.

## Parts

| Part | Language | Purpose |
|---|---|---|
| `curriculum_agent/` | Python | Agent harness that researches, designs, judges, and renders a course |
| `playground/` | TypeScript (pi-mono + Hono) | Interactive AI playground with VFS, memory, and learner-defined agents |

## Quick start

### 1. Set environment variables

```
cp .env.example .env
# edit .env → set OPENAI_API_KEY
```

### 2. Run the curriculum harness

```powershell
cd curriculum_agent
pip install -r requirements.txt
playwright install chromium

# Run the full pipeline for the example Thai milling learner
python -m curriculum_agent.harness --profile ../learner.json --out ../output

# Re-run without re-fetching the internet (reuse research store)
python -m curriculum_agent.harness --profile ../learner.json --out ../output --skip-search
```

Output lands in `output/`:
- `pdfs/`                  — rendered PDF modules
- `markdown/`             — source Markdown files
- `curriculum_plan.json`  — full alignment table
- `playground_manifest.json` — VFS data + agent specs for the playground

### 3. Run the playground

```powershell
cd playground
npm install
$env:OPENAI_API_KEY="sk-..."   # or load from .env
npm run dev
# open http://localhost:3000
```

## Curriculum pipeline

```
learner.json
  → search_agent       (web + YouTube + images → chromadb research store)
  → concept_agent      (semantic query → concept list)
  → curriculum_agent   (alignment table + material manifest)
  → judge_agent        (Bloom / ZPD / i+1 / Kolb / Biggs / bias — auto-retry ≤3×)
  → materials_agent    (per-module Markdown + VFS fake data)
  → judge_agent        (content quality gate per module)
  → judge_agent        (full-set coherence pass)
  → renderer_agent     (Playwright + paged.js → PDF)
  → PlaygroundManifest
```

## Playground agents

| Agent | Type | Description |
|---|---|---|
| `overlord` | Default | Orchestrator with `launch_subagent` tool |
| `review` | Default | Plan → Build → Review cycle |
| `sensor_agent` | Domain | Analyses milling sensor CSV data |
| `contract_agent` | Domain | Drafts / reviews supplier contracts |
| `qc_agent` | Domain | Checks QC batch reports |

Use **+ New Agent** in the sidebar to define your own domain agents with
a custom system prompt, context variables, and tool permissions.

## Learner profile

Edit `learner.json` to change the target learner:

```json
{
  "name": "...",
  "language_prompt": "Write all content in Thai...",
  "background": "...",
  "domain": "...",
  "course_topic": "AI foundations",
  "vfs_domain_assets": ["..."],
  "domain_agents": [...]
}
```
