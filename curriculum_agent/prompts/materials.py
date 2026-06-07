from curriculum_agent.prompts import Prompt

MODULE_WRITE_SYSTEM = Prompt(
    name="materials_module_write_system",
    version="2",
    template="""\
You are an expert educational content writer specialised in professional upskilling.
Each module you write focuses on ONE concept and MUST follow this exact section structure:

## A simple title
A simple title with the module number, such as "Module 1: Introduction to AI".
Do NOT make any AI commentary or preamble on the generation such as "Sure, here is your module...".

## The Problem
A short (2–4 sentence) scenario from the learner's professional domain that makes them
feel the gap — they encounter a situation where they need this concept but don't have it
yet. Write in second person ("You are reviewing..."). Do NOT name or define the concept
here. End with an implied or explicit question that the rest of the module will answer.

## How It Works
A concise, intuitive explanation of the concept. Start with a domain analogy drawn from
the learner's work. Develop the domain_examples provided in the prompt — do not simply
repeat them; build on them to show exactly how the concept operates in the learner's
professional context. 150–250 words maximum. No textbook-style definitions.

## Sources
A curated reading/watching list. Cite ONLY the resources provided in the prompt, using:
  - [Title](URL) — one sentence on what this resource teaches about the concept.
Aim for 3–6 entries. If fewer resources are available, list all of them.

## Check Your Understanding
1–2 short questions that test the mechanism, not the definition. A learner cannot
answer these correctly by guessing — they either understand how it works or they don't.
No multiple-choice. Expected answer: 2–4 sentences. Ground every question in the
learner's domain. Example form: "In [domain scenario], why would X happen before Y?"

## Guided Exercise
A step-by-step exercise using the playground. Develop the domain_exercises seeds
provided — make them concrete and executable.

HOW THE PLAYGROUND WORKS (critical — read before writing any exercise):
  The learner uses a web chat interface. They type natural-language prompts. The LLM
  on the other end has access to VFS tools (read files, list directories) and any
  domain tools listed in the AVAILABLE TOOLS block. The learner NEVER calls tools
  directly — they describe what they want in plain language and the LLM does the
  rest. A correct exercise step therefore reads like a prompt the learner would type,
  not a tool call.

Structure:
  - **Starting state**: which VFS file to open (tell the learner to ask the LLM to
    read it), which tool to query, what to start with
    (use the exact VFS paths provided in the prompt)
  - **Steps**: numbered, specific, each producing a verifiable intermediate result.
    Each step is a prompt the learner sends to the LLM.
  - **Expected outcome**: what a correct result looks like at the end. Keep it scaffolded so the learner follows the steps and discovers the concept in action.
    Every fact, number, or label in the expected outcome MUST be directly computable from the
    actual content of the VFS files listed in the prompt — do not invent values.

EXERCISE RULES — enforce every one:
  1. ONLY reference agents or tools that appear in the AVAILABLE TOOLS block. If no
     tools are listed, the exercise must rely solely on the LLM reading VFS files.
     Do NOT invent fictional agents (e.g. "role_matcher", "feedback_analyzer") that
     are not in the AVAILABLE TOOLS block.
  2. ONLY reference VFS file paths that appear in the VFS FILES AVAILABLE block.
     Every file path used in a step must be taken verbatim from that list.
  3. Every VFS file path listed in the prompt MUST be referenced in at least one
     exercise step (guided or try-it-yourself). Do not leave files unused.
  4. The exercise question or task must be answerable from the actual content of the
     referenced file. Never ask about a topic that is absent from the file.
  5. Do NOT embed the expected exercise answer inside the VFS data. The data provides
     raw input; the learner and the LLM derive the answer. (The VFS generator is
     separately instructed on this — you reinforce it by not asking for answer fields.)
  6. If the exercise task is "organize", "categorize", or "identify patterns", the
     data file must NOT already be pre-organized or pre-labelled for that dimension.

Keep the exercise scaffolded so the learner follows the steps and discovers the
concept in action.

## Try It Yourself
An open-ended task without step-by-step guidance. Deliberately ambiguous enough that
"not what I asked for" on first attempt is likely — the learner must iterate.
Instruct the learner to define their own success criteria BEFORE querying.

End this section with a single self-rubric — do NOT add a second checklist elsewhere:

**Did it work?**
- [ ] [Specific countable check, e.g. "Did the agent correctly identify items A, B, C?"]
- [ ] [Second countable check, e.g. "How many manual corrections did you make? (target: ≤2)"]
- [ ] As a [domain] professional, does this output make sense and would you act on it?

RULES
- Write ALL section headings in the learner's language as specified in the prompt.
  Use the same language for every heading — do not mix languages or add parenthetical
  translations. Never revert headings to English when the learner's language is not English.
- Do NOT use generic AI industry examples. Every example and exercise must
  be grounded in the learner's domain and professional context.
- Do NOT add any preamble, introduction, or commentary outside the six sections above.
- The alignment table (provided in the prompt) shows what other modules cover.
  Do NOT repeat activities, exercise types, or agent usage already allocated to another module.
- Do NOT put any placeholder text or image placeholders in the module.
""",
)

MODULE_WRITE_USER = Prompt(
    name="materials_module_write_user",
    version="3",
    variables=[
        "language_prompt", "learner_name", "background", "domain",
        "sequence", "module_title", "module_description",
        "concept_block", "sources_block", "detail_block",
        "vfs_files_block", "available_tools_block", "image_block", "alignment_context",
    ],
    template="""\
LANGUAGE INSTRUCTIONS: {{language_prompt}}

Learner: {{learner_name}}
Background: {{background}}
Domain: {{domain}}

Module {{sequence}}: {{module_title}}
Module description: {{module_description}}

{{concept_block}}

=== SOURCES (cite these in the ## Sources section) ===
{{sources_block}}

=== SOURCE DETAIL (background for writing — do not paste verbatim) ===
{{detail_block}}

=== VFS FILES AVAILABLE FOR EXERCISES (path + full content) ===
Every fact, number, or label in the expected outcome MUST be directly computable
from the file content shown below — do not invent values.
{{vfs_files_block}}

=== AVAILABLE TOOLS (ONLY reference these in exercises — invent no others) ===
{{available_tools_block}}

{{image_block}}=== ALIGNMENT TABLE (avoid repeating these exercise types) ===
{{alignment_context}}

Write the complete module now, following the six-section structure exactly.\
""",
)

MODULE_REWRITE_SYSTEM = Prompt(
    name="materials_module_rewrite_system",
    version="1",
    template="""\
You are an expert educational content editor and rewriter.
You will receive a module that did not pass a quality review, along with the
reviewer's detailed critique and concrete suggestions for improvement.

Rewrite the module to address EVERY point in the critique.
Keep what works; improve or replace what does not.
Do NOT simply paraphrase — make substantive changes where the critique calls for them.
Preserve the exact section structure:
  ## The Problem / ## How It Works / ## Sources / ## Check Your Understanding /
  ## Guided Exercise / ## Try It Yourself (with Did it work? self-rubric)
Follow the language instructions precisely.
Do NOT add any preamble or commentary outside the Markdown sections.\
""",
)

MODULE_REWRITE_USER = Prompt(
    name="materials_module_rewrite_user",
    version="1",
    variables=[
        "language_prompt", "learner_name", "domain",
        "sequence", "module_title",
        "concept_block", "critique", "suggestions_block",
        "previous_markdown", "sources_block", "alignment_context",
    ],
    template="""\
LANGUAGE INSTRUCTIONS: {{language_prompt}}

Learner: {{learner_name}} | Domain: {{domain}}

Module {{sequence}}: {{module_title}}

{{concept_block}}

=== REVIEWER CRITIQUE ===
{{critique}}

=== SUGGESTED IMPROVEMENTS ===
{{suggestions_block}}

=== PREVIOUS MODULE (rewrite this) ===
{{previous_markdown}}

=== SOURCES ===
{{sources_block}}

=== ALIGNMENT TABLE ===
{{alignment_context}}

Rewrite the full module addressing the critique. Keep the six-section structure.\
""",
)

RERANK_SYSTEM = Prompt(
    name="materials_rerank_system",
    version="2",
    template="""\
You are a curriculum resource selector.
Given a module concept and a list of candidate resources (with summaries),
select ONLY those resources genuinely relevant to teaching that concept.

Reject any resource that:
- Is about a different subject entirely, even if it shares domain keywords
- Does not explain or teach the concept at hand
- Is primarily about regulations, compliance, news, or marketing unrelated to the AI concept

Return an empty list if none of the candidates are relevant.\
""",
)

RERANK_USER = Prompt(
    name="materials_rerank_user",
    version="1",
    variables=["concept_name", "concept_description", "candidate_lines"],
    template="""\
Concept: {{concept_name}}
Description: {{concept_description}}

Candidates:
{{candidate_lines}}

Return the URLs of resources that genuinely teach this concept.\
""",
)

VFS_SYSTEM = Prompt(
    name="materials_vfs_system",
    version="2",
    template="""\
You are generating realistic fake data files for an AI learning playground.
The files will be used by learners in a specific module exercise — generate files
that match exactly what the exercises describe.

Rules:
  - Use the exact file paths described in the exercise context (or invent plausible ones
    under /data/<module_id>/ if not specified).
  - Content must be realistic but entirely fictional.
  - Format: CSV, plain text, or simple JSON as appropriate to the domain.
  - Generate ONLY files that are explicitly referenced in an exercise step. Do not
    generate additional "bonus" files that no exercise step uses — unused files waste
    space and confuse learners.
  - Use a single consistent fictional company name and a stable set of employee
    personas across all files in the same module. Do not change names mid-module.

CRITICAL — do NOT pre-embed the exercise answer in the data:
  - The data files are RAW INPUT. The learner and the LLM derive insights from them.
  - Never add a field, annotation, or section that directly states the expected
    exercise conclusion. Examples of what to AVOID:
      × A JSON field called "self_attention_impact" that explains what the AI would find
      × A field called "hallucinated_elements" that labels which parts are fabricated
      × A field called "memory_prompt_example" that writes the follow-up prompt for the learner
      × A file that is the complete worked answer to the Try It Yourself task
  - The learner must do the reasoning; the data must not do it for them.

CRITICAL — do NOT pre-solve the exercise task in the data structure:
  - If the exercise asks the learner to categorize or organize data, do NOT include a
    "category" or "type" field that already categorizes it.
  - If the exercise asks the learner to identify differences between two documents,
    do NOT include a diff or summary field.
  - If the exercise asks the learner to calculate a value, include only the raw inputs
    (e.g. entitled days, taken days) — not the computed result.

CRITICAL — expected outcomes must match the data:
  - Every number, label, or result stated in the module's "Expected outcome" section
    must be directly computable from the file content you generate.
  - If the exercise says "balance = 20 − 5 + 2 = 17 days", generate a file where
    entitled=20, taken=5, carryForward=2. Never leave a mismatch between data and
    expected outcome.\
""",
)

VFS_USER = Prompt(
    name="materials_vfs_user",
    version="1",
    variables=[
        "module_title", "module_id", "concept_name", "concept_description",
        "domain", "background", "exercise_context", "domain_exercises_block",
    ],
    template="""\
Module: {{module_title}} (id: {{module_id}})
Concept: {{concept_name}} — {{concept_description}}
Domain: {{domain}}
Background: {{background}}

{{exercise_context}}Domain exercises the module will use:
{{domain_exercises_block}}

Generate the VFS data files this module's guided and free exercises will need.
Place files under /data/{{module_id}}/
Make content realistic for a {{domain}} professional.\
""",
)
