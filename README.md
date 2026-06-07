# AI Trainer

Builds personalised AI literacy courses for domain professionals (e.g. a Thai flour mill worker).

**Python harness (`curriculum_agent/`)** — 7-phase pipeline: concept extraction → web/YouTube retrieval → curriculum plan → module writing → optional rewrite → PDF rendering → deployable playground.

**TypeScript playground (`playground/`)** — Hono web server with a chat UI, virtual filesystem, and domain-specific agents. Learners work through exercises by talking to AI agents that have access to domain-tailored data files.

**Evals (`evals/`)** — offline eval harness with LLM judges and deterministic metrics.

**Annotation site (`annotation_site/`)** — minimal Flask UI for human review of production traces.

Everything is driven by a single `learner.json` profile.

---

## Quick start

```powershell
# 1. Install dependencies
pip install -r curriculum_agent/requirements.txt

# 2. Configure environment
copy .env.example .env
# Fill in GOOGLE_API_KEY, TAVILY_API_KEY, YOUTUBE_API_KEY

# 3. Write a learner profile (see learner.json for an example)

# 4. Run the orchestrator
python -m curriculum_agent.orchestrator --profile learner.json

# 5. Inside the prompt, run the full pipeline
> /full_run
```

Output lands in `output_<learner>_001/` — Markdown modules, PDFs, and a ready-to-run playground.

---

## Annotation site

```powershell
python -m annotation_site.app   # → http://localhost:5050
```

---

## Bugs and improvements

Type `Please read the documentation @documentation/codebase.md` in any Cursor chat to give the agent full project context before making changes.
